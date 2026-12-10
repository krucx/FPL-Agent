"""The one LLM router (ADR 0002).

Per node, a chain of providers from config: a failure or usage limit moves to the next one.
Run-wide call and retry caps keep a run inside subscription limits; hitting any of them (or
running out of providers, or a grounding rejection twice) raises `LlmUnavailable`, the signal
to continue deterministically with no narrative. Records hold no prompts or secrets.

A router given `answers` asks each question once: an accepted reply is kept under its node,
prompt version and a hash of what the model was sent, and returned without a call while those
are unchanged. Failed and rejected replies are not kept.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass, replace
from typing import Any

import jsonschema
from opentelemetry.trace import Tracer

from fpl_agent.llm.backends import Backend, BackendError, ProviderStatus, UsageLimitError, redact
from fpl_agent.telemetry import llm_cost, record_llm_metrics

MAX_GROUNDING_ATTEMPTS = 2
# The one node whose calls may search the web and open public pages (ADR 0011); no other has tools.
WEB_SEARCH_NODE = "research_experts"

TIME_BUDGET_NOTICE = (
    "The Run's time budget for LLM calls was used up. Start a fresh Run to try again."
)

_SETUP_FAILURES = {
    ProviderStatus.CLI_MISSING,
    ProviderStatus.NOT_LOGGED_IN,
    ProviderStatus.TOKEN_EXPIRED,
}
_RECOVERY = {
    ProviderStatus.CLI_MISSING: ("CLI missing", "Rebuild the backend with make up"),
    ProviderStatus.NOT_LOGGED_IN: ("sign-in required", "Run make llm-login"),
    ProviderStatus.TOKEN_EXPIRED: ("sign-in expired", "Run make llm-login"),
    ProviderStatus.USAGE_LIMIT: ("usage limit reached", "Try again or wait for the limit to reset"),
    ProviderStatus.TIMED_OUT: (
        "timed out",
        "Check the connection and retry the Plan from Strategy",
    ),
    ProviderStatus.UNAVAILABLE: ("request failed", "Check subscriptions in Settings and try again"),
}
_PROVIDER_LABELS = {"claude": "Claude Code", "codex": "Codex"}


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
    inputs_hash: str = ""


# Plain JSON, so the owner of the answers can save them with its own state.
Answers = dict[str, dict[str, Any]]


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
        self.answers: Answers | None = None
        # Why no new call may be made now (a time budget, say); stored answers still serve.
        self.stored_only: str | None = None
        self._calls = 0
        self._retries = 0
        self._exhausted: set[str] = set()

    def restore_call_count(self, previous_calls: int) -> None:
        """Carry the Run's consumed call budget into a new router after a checkpoint."""
        self._calls = previous_calls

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

        def validate(data: Any) -> list[str]:
            if validator is None:
                return []
            if on_grounding_check:
                on_grounding_check()
            if self.tracer is None:
                return validator(data)
            with self.tracer.start_as_current_span("grounding.validate") as span:
                problems = validator(data)
                span.set_attribute("grounding.valid", not problems)
                span.set_attribute("grounding.rejected", bool(problems))
                if problems:
                    # Rule names only: the messages quote the reply and player data (ADR 0008).
                    rules = dict.fromkeys(getattr(p, "rule", "other") for p in problems)
                    span.set_attribute("grounding.rules", tuple(rules))
                    span.set_attribute("grounding.problem_count", len(problems))
                return problems

        inputs_hash = _inputs_hash(prompt, system, schema)
        slot = f"{node}:{prompt_version}:{inputs_hash}"
        stored = (self.answers or {}).get(slot)
        if stored is not None:
            reused = _reuse(stored, schema, validate)
            if reused is not None:
                return reused
        if self.stored_only is not None:
            raise LlmUnavailable(self.stored_only)

        while True:
            result, problems = self._attempt(
                node, chain, text, prompt_version, prompt_name or node, system, schema, validate
            )
            if result is not None:
                result = replace(result, inputs_hash=inputs_hash)
                if self.answers is not None:
                    self.answers[slot] = {
                        "node": node,
                        "prompt_version": prompt_version,
                        "inputs_hash": inputs_hash,
                        "text": result.text,
                        "provider": result.provider,
                        "model": result.model,
                    }
                return result
            if problems:
                rejections += 1
                if rejections >= MAX_GROUNDING_ATTEMPTS:
                    raise GroundingRejected(
                        "The model's replies failed the FPL data checks. Try again to "
                        "generate a grounded reply."
                    )
                text = _with_feedback(prompt, problems, grounding_retry_template)
            self._use_retry()

    def _use_retry(self) -> None:
        if self._retries >= self.config.retry_cap:
            raise RetryCapReached(
                "The LLM retry cap was used up after replies failed validation. "
                "Try again with a fresh Run or raise the retry cap in Settings."
            )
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
        validate: Callable[[Any], list[str]],
    ) -> tuple[RouterResult | None, list[str]]:
        failures: dict[str, ProviderStatus] = {}
        invalid_reply = False
        grounding_problems: list[str] = []
        for choice in chain:
            if choice.provider in self._exhausted:
                failures[choice.provider] = ProviderStatus.USAGE_LIMIT
                continue
            if self._calls >= self.config.call_cap:
                raise CallCapReached(
                    "The LLM call cap was used up. Start a fresh Run or raise the call cap "
                    "in Settings."
                )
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
                    extra = {"web_search": True} if node == WEB_SEARCH_NODE else {}
                    res = backend.complete(
                        prompt, system=system, schema=schema, model=choice.model, **extra
                    )
                    text, tokens = res.text, (res.input_tokens, res.output_tokens)
                    data = _parse(text, schema)
                    outcome = "ok"
                except UsageLimitError:
                    outcome = "usage_limit"
                    failures[choice.provider] = ProviderStatus.USAGE_LIMIT
                    self._exhausted.add(choice.provider)
                except BackendError as e:
                    failures[choice.provider] = e.status
                    outcome = "error"
                except ValueError:
                    outcome = "invalid_output"
                latency = self.clock() - start
                if outcome == "ok":
                    problems = validate(data)
                    if problems:
                        grounding_problems.extend(problems)
                        outcome = "ungrounded"
                invalid_reply |= outcome in {"invalid_output", "ungrounded"}
                rec = CallRecord(
                    node,
                    prompt_name,
                    choice.provider,
                    choice.model,
                    version,
                    latency,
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
                    return RouterResult(text, data, choice.provider, choice.model), []
        if invalid_reply:
            return None, list(dict.fromkeys(grounding_problems))
        details = []
        steps = []
        for provider, status in failures.items():
            reason, step = _RECOVERY[status]
            details.append(f"{_PROVIDER_LABELS.get(provider, provider)} {reason}")
            if step not in steps:
                steps.append(step)
        message = ". ".join([*details, *steps]) + "."
        if failures and set(failures.values()) <= _SETUP_FAILURES:
            raise SubscriptionSetupRequired(message)
        raise AllProvidersFailed(message)

    def _record(self, rec: CallRecord) -> None:
        self.records.append(rec)


def _inputs_hash(prompt: str, system: str | None, schema: dict[str, Any] | None) -> str:
    sent = json.dumps([prompt, system, schema], sort_keys=True)
    return hashlib.sha256(sent.encode()).hexdigest()


def _reuse(
    stored: dict[str, Any],
    schema: dict[str, Any] | None,
    validate: Callable[[Any], list[str]],
) -> RouterResult | None:
    """A stored answer, if it still passes the checks a new reply would have to pass."""
    try:
        data = _parse(stored["text"], schema)
    except ValueError:
        return None
    if validate(data):
        return None
    return RouterResult(
        stored["text"], data, stored["provider"], stored["model"], stored["inputs_hash"]
    )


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
