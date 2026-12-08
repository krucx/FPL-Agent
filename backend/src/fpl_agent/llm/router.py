"""The one LLM router (ADR 0002).

Per node, a chain of providers from config: a failure or usage limit moves to the next one.
Run-wide call and retry caps keep a run inside subscription limits; hitting any of them (or
running out of providers, or a grounding rejection twice) raises `LlmUnavailable`, the signal
to continue deterministically with no narrative. Records hold no prompts or secrets.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass
from typing import Any

import jsonschema
from opentelemetry.trace import Tracer

from fpl_agent.llm.backends import Backend, BackendError, ProviderStatus, UsageLimitError, redact
from fpl_agent.telemetry import llm_cost, record_llm_metrics

MAX_GROUNDING_ATTEMPTS = 2


class LlmUnavailable(Exception):
    """Continue deterministically with no narrative."""


class CallCapReached(LlmUnavailable):
    pass


class RetryCapReached(LlmUnavailable):
    pass


class AllProvidersFailed(LlmUnavailable):
    pass


class SubscriptionSetupRequired(AllProvidersFailed):
    pass


class GroundingRejected(LlmUnavailable):
    pass


@dataclass(frozen=True)
class ProviderChoice:
    provider: str
    model: str | None = None


@dataclass(frozen=True)
class NodeConfig:
    providers: tuple[ProviderChoice, ...]


@dataclass(frozen=True)
class RouterConfig:
    nodes: dict[str, NodeConfig]
    call_cap: int = 12
    retry_cap: int = 3


@dataclass(frozen=True)
class CallRecord:
    node: str
    prompt_name: str
    provider: str
    model: str | None
    prompt_version: str
    latency_s: float
    input_tokens: int | None
    output_tokens: int | None
    outcome: str  # ok | error | usage_limit | invalid_output | ungrounded


@dataclass(frozen=True)
class RouterResult:
    text: str
    data: Any
    provider: str
    model: str | None


class Router:
    def __init__(
        self,
        backends: dict[str, Backend],
        config: RouterConfig,
        *,
        tracer: Tracer | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.backends, self.config, self.tracer, self.clock = backends, config, tracer, clock
        self.records: list[CallRecord] = []
        self._calls = 0
        self._retries = 0
        self._exhausted: set[str] = set()

    def call(
        self,
        node: str,
        prompt: str,
        *,
        prompt_version: str,
        prompt_name: str | None = None,
        grounding_retry_template: str | None = None,
        system: str | None = None,
        schema: dict[str, Any] | None = None,
        validator: Callable[[Any], list[str]] | None = None,
        on_grounding_check: Callable[[], None] | None = None,
    ) -> RouterResult:
        chain = self.config.nodes[node].providers
        rejections = 0
        text = prompt
        while True:
            outcome, result = self._attempt(
                node, chain, text, prompt_version, prompt_name or node, system, schema
            )
            if result is not None and validator is not None:
                if on_grounding_check:
                    on_grounding_check()
                if self.tracer is None:
                    problems = validator(result.data)
                else:
                    with self.tracer.start_as_current_span("grounding.validate") as span:
                        problems = validator(result.data)
                        span.set_attribute("grounding.valid", not problems)
                        span.set_attribute("grounding.rejected", bool(problems))
                if problems:
                    self._amend(outcome, "ungrounded")
                    rejections += 1
                    if rejections >= MAX_GROUNDING_ATTEMPTS:
                        raise GroundingRejected("output was ungrounded twice; no narrative")
                    text = _with_feedback(prompt, problems, grounding_retry_template)
                    self._use_retry()
                    continue
            if result is not None:
                return result
            self._use_retry()  # invalid output: try again

    def _use_retry(self) -> None:
        if self._retries >= self.config.retry_cap:
            raise RetryCapReached("retry cap reached; continue with no narrative")
        self._retries += 1

    def _attempt(
        self,
        node: str,
        chain: tuple[ProviderChoice, ...],
        prompt: str,
        version: str,
        prompt_name: str,
        system: str | None,
        schema: dict[str, Any] | None,
    ) -> tuple[CallRecord, RouterResult | None]:
        failures: set[ProviderStatus] = set()
        for choice in chain:
            if choice.provider in self._exhausted:
                failures.add(ProviderStatus.USAGE_LIMIT)
                continue
            if self._calls >= self.config.call_cap:
                raise CallCapReached("LLM call cap reached; continue with no narrative")
            self._calls += 1
            backend = self.backends[choice.provider]
            span_scope = (
                self.tracer.start_as_current_span("llm.call") if self.tracer else nullcontext(None)
            )
            with span_scope as span:
                start = self.clock()
                tokens: tuple[int | None, int | None] = (None, None)
                data: Any = None
                text = ""
                try:
                    res = backend.complete(prompt, system=system, schema=schema, model=choice.model)
                    text, tokens = res.text, (res.input_tokens, res.output_tokens)
                    data = _parse(text, schema)
                    outcome = "ok"
                except UsageLimitError:
                    outcome = "usage_limit"
                    failures.add(ProviderStatus.USAGE_LIMIT)
                    self._exhausted.add(choice.provider)
                except BackendError as e:
                    failures.add(e.status)
                    outcome = "error"
                except ValueError:
                    outcome = "invalid_output"
                rec = CallRecord(
                    node,
                    prompt_name,
                    choice.provider,
                    choice.model,
                    version,
                    self.clock() - start,
                    tokens[0],
                    tokens[1],
                    outcome,
                )
                if span is not None:
                    for key, value in rec.__dict__.items():
                        if value is not None:
                            span.set_attribute(f"llm.{key}", value)
                    span.set_attribute("llm.cost", llm_cost(rec.input_tokens, rec.output_tokens))
                self._record(rec)
                record_llm_metrics(
                    provider=choice.provider,
                    outcome=outcome,
                    input_tokens=rec.input_tokens,
                    output_tokens=rec.output_tokens,
                )
                if outcome == "ok":
                    return rec, RouterResult(text, data, choice.provider, choice.model)
                if outcome == "invalid_output":
                    return rec, None
        if failures and failures <= {
            ProviderStatus.CLI_MISSING,
            ProviderStatus.NOT_LOGGED_IN,
            ProviderStatus.TOKEN_EXPIRED,
        }:
            raise SubscriptionSetupRequired("LLM not set up or sign-in expired")
        raise AllProvidersFailed("no provider could answer; continue with no narrative")

    def _amend(self, rec: CallRecord, outcome: str) -> None:
        self.records[self.records.index(rec)] = CallRecord(**{**rec.__dict__, "outcome": outcome})

    def _record(self, rec: CallRecord) -> None:
        self.records.append(rec)


def _parse(text: str, schema: dict[str, Any] | None) -> Any:
    if schema is None:
        return text
    try:
        data = json.loads(text)
        jsonschema.validate(data, schema)
    except (json.JSONDecodeError, jsonschema.ValidationError) as e:
        raise ValueError(redact(str(e))) from e
    return data


def _with_feedback(prompt: str, problems: list[str], template: str | None = None) -> str:
    listed = "\n".join(f"- {p}" for p in problems)
    if template is not None:
        return template.replace("{prompt}", prompt).replace("{feedback}", listed)
    return f"{prompt}\n\n{listed}"
