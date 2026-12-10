from __future__ import annotations

import json
from collections.abc import Callable

import pytest
from support import FakeBackend, fake, snap  # noqa: F401

from fpl_agent.llm.backends import BackendError, BackendResult, UsageLimitError
from fpl_agent.llm.grounding import Problem
from fpl_agent.llm.router import (
    AllProvidersFailed,
    CallCapReached,
    GroundingRejected,
    LlmUnavailable,
    NodeConfig,
    ProviderChoice,
    RetryCapReached,
    Router,
    RouterConfig,
)

SCHEMA = {
    "type": "object",
    "properties": {"n": {"type": "integer"}},
    "required": ["n"],
    "additionalProperties": False,
}


def ok(obj: object, **kw: int) -> BackendResult:
    return BackendResult(json.dumps(obj), **kw)


def make(backends: list[FakeBackend], *, call_cap: int = 12, retry_cap: int = 3) -> Router:
    chain = tuple(ProviderChoice(b.name, f"{b.name}-model") for b in backends)
    cfg = RouterConfig(nodes={"explain": NodeConfig(chain)}, call_cap=call_cap, retry_cap=retry_cap)
    ticks = iter(x * 0.5 for x in range(1000))
    return Router({b.name: b for b in backends}, cfg, clock=lambda: next(ticks))


def test_defaults_match_the_decisions() -> None:
    cfg = RouterConfig(nodes={})
    assert (cfg.call_cap, cfg.retry_cap) == (12, 3)


def test_first_provider_answers_and_call_is_recorded(fake: Callable[..., FakeBackend]) -> None:
    a = fake("claude", [ok({"n": 1}, input_tokens=5, output_tokens=2)])
    r = make([a])
    res = r.call("explain", "hi", prompt_version="explain@1", schema=SCHEMA)
    assert res.data == {"n": 1} and res.provider == "claude"
    assert a.calls[0]["model"] == "claude-model"
    rec = r.records[0]
    assert (rec.node, rec.provider, rec.model, rec.prompt_version, rec.outcome) == (
        "explain",
        "claude",
        "claude-model",
        "explain@1",
        "ok",
    )
    assert rec.latency_s == 0.5 and (rec.input_tokens, rec.output_tokens) == (5, 2)
    assert "hi" not in repr(rec)  # prompts are not trace data


def test_llm_call_is_inside_its_trace_span(fake: Callable[..., FakeBackend]) -> None:
    from opentelemetry import trace
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    class SpanAwareBackend(FakeBackend):
        def complete(self, prompt, *, system, schema, model):
            self.called_in_span = trace.get_current_span().is_recording()
            return BackendResult('{"n": 1}')

    backend = SpanAwareBackend("fake", [])
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    config = RouterConfig({"explain": NodeConfig((ProviderChoice("fake", "model"),))}, call_cap=1)
    router = Router({"fake": backend}, config, tracer=provider.get_tracer("test"))

    router.call("explain", "private prompt", prompt_version="explain-v2", prompt_name="explain")

    assert backend.called_in_span is True
    assert router.records[0].prompt_name == "explain"
    span = exporter.get_finished_spans()[0]
    assert span.name == "llm.call"
    assert span.attributes["llm.prompt_name"] == "explain"
    assert span.attributes["llm.prompt_version"] == "explain-v2"
    assert span.attributes["llm.model"] == "model"
    assert "llm.latency_s" in span.attributes and "llm.cost" in span.attributes
    assert "private prompt" not in repr(span.attributes)
    provider.shutdown()


def test_a_rejected_reply_puts_the_broken_rules_on_its_span_without_the_reply(
    fake: Callable[..., FakeBackend],
) -> None:
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    config = RouterConfig({"explain": NodeConfig((ProviderChoice("claude"),))})
    router = Router(
        {"claude": fake("claude", [ok({"n": 1}), ok({"n": 2})])},
        config,
        tracer=provider.get_tracer("test"),
    )
    found = [Problem("number_not_cited", "Raya costs 99.7"), "Saka is both Locked and Banned"]

    router.call(
        "explain",
        "p",
        prompt_version="v1",
        schema=SCHEMA,
        validator=lambda data: found * 30 if data["n"] == 1 else [],
    )

    spans = [s for s in exporter.get_finished_spans() if s.name == "grounding.validate"]
    assert spans[0].attributes["grounding.rules"] == ("number_not_cited", "other")
    assert spans[0].attributes["grounding.problem_count"] == 60
    assert "grounding.rules" not in spans[1].attributes
    assert not any(word in repr(spans[0].attributes) for word in ("Raya", "99.7", "Saka"))
    provider.shutdown()


def test_failure_falls_back_to_next_provider(fake: Callable[..., FakeBackend]) -> None:
    a = fake("claude", [BackendError("boom")])
    b = fake("codex", [ok({"n": 2})])
    r = make([a, b])
    assert r.call("explain", "x", prompt_version="v").provider == "codex"
    assert [x.outcome for x in r.records] == ["error", "ok"]


def test_usage_limit_falls_back_and_provider_is_skipped_afterwards(
    fake: Callable[..., FakeBackend],
) -> None:
    a = fake("claude", [UsageLimitError("limit")])
    b = fake("codex", [ok({"n": 1}), ok({"n": 2})])
    r = make([a, b])
    r.call("explain", "x", prompt_version="v")
    r.call("explain", "x", prompt_version="v")
    assert len(a.calls) == 1
    assert r.records[0].outcome == "usage_limit"


def test_all_providers_failing_signals_deterministic_fallback(
    fake: Callable[..., FakeBackend],
) -> None:
    r = make([fake("claude", [BackendError("x")]), fake("codex", [BackendError("y")])])
    with pytest.raises(AllProvidersFailed) as e:
        r.call("explain", "x", prompt_version="v")
    assert isinstance(e.value, LlmUnavailable)


def test_schema_violation_is_retried_then_succeeds(fake: Callable[..., FakeBackend]) -> None:
    a = fake("claude", [ok({"n": "nope"}), BackendResult("not json"), ok({"n": 3})])
    r = make([a])
    res = r.call("explain", "x", prompt_version="v", schema=SCHEMA)
    assert res.data == {"n": 3}
    assert [x.outcome for x in r.records] == ["invalid_output", "invalid_output", "ok"]


def test_retry_cap_stops_retries(fake: Callable[..., FakeBackend]) -> None:
    a = fake("claude", [ok({"n": "x"})] * 10)
    r = make([a], retry_cap=3)
    with pytest.raises(RetryCapReached):
        r.call("explain", "x", prompt_version="v", schema=SCHEMA)
    assert len(a.calls) == 4  # first try plus 3 retries


def test_retry_cap_is_per_run_not_per_call(fake: Callable[..., FakeBackend]) -> None:
    a = fake("claude", [ok({"n": "x"}), ok({"n": 1}), ok({"n": "x"}), ok({"n": 1})])
    r = make([a], retry_cap=1)
    r.call("explain", "x", prompt_version="v", schema=SCHEMA)
    with pytest.raises(RetryCapReached):
        r.call("explain", "x", prompt_version="v", schema=SCHEMA)


def test_call_cap_signals_continue_without_narrative(fake: Callable[..., FakeBackend]) -> None:
    a = fake("claude", [ok({"n": 1})] * 5)
    r = make([a], call_cap=2)
    r.call("explain", "x", prompt_version="v")
    r.call("explain", "x", prompt_version="v")
    with pytest.raises(CallCapReached) as e:
        r.call("explain", "x", prompt_version="v")
    assert isinstance(e.value, LlmUnavailable) and "raise the call cap in Settings" in str(e.value)
    assert len(a.calls) == 2


def test_validator_rejection_retries_with_feedback_then_accepts(
    fake: Callable[..., FakeBackend],
) -> None:
    a = fake("claude", [ok({"n": 1}), ok({"n": 2})])
    r = make([a])
    res = r.call(
        "explain",
        "x",
        prompt_version="v",
        schema=SCHEMA,
        validator=lambda d: [] if d["n"] == 2 else ["n must be 2"],
    )
    assert res.data == {"n": 2}
    assert "n must be 2" in str(a.calls[1]["prompt"])
    assert [x.outcome for x in r.records] == ["ungrounded", "ok"]


def test_validator_rejecting_twice_gives_grounding_rejected(
    fake: Callable[..., FakeBackend],
) -> None:
    a = fake("claude", [ok({"n": 1}), ok({"n": 1}), ok({"n": 1})])
    r = make([a])
    with pytest.raises(GroundingRejected):
        r.call("explain", "x", prompt_version="v", schema=SCHEMA, validator=lambda d: ["bad"])
    assert len(a.calls) == 2


def test_unknown_node_is_a_config_error(fake: Callable[..., FakeBackend]) -> None:
    r = make([fake("claude", [])])
    with pytest.raises(KeyError):
        r.call("nope", "x", prompt_version="v")


def test_errors_do_not_leak_prompt_into_records(fake: Callable[..., FakeBackend]) -> None:
    a = fake("claude", [BackendError("fail sk-ant-oat01-SECRETSECRET")])
    r = make([a])
    with pytest.raises(AllProvidersFailed) as e:
        r.call("explain", "my prompt", prompt_version="v")
    assert "SECRET" not in str(e.value)
    assert "SECRET" not in repr(r.records)


def test_stored_answers_serve_the_same_question_without_a_call(
    fake: Callable[..., FakeBackend],
) -> None:
    a = fake("claude", [ok({"n": 1}), ok({"n": 2}), ok({"n": 3})])
    r = make([a])
    r.answers = {}

    def ask(prompt: str, version: str = "explain-v1") -> object:
        return r.call("explain", prompt, prompt_version=version, schema=SCHEMA).data

    assert ask("hi") == ask("hi") == {"n": 1}
    assert len(a.calls) == len(r.records) == 1
    assert ask("other facts") == {"n": 2}
    assert ask("hi", "explain-v2") == {"n": 3}
    stored = next(iter(r.answers.values()))
    assert stored["prompt_version"] == "explain-v1" and len(stored["inputs_hash"]) == 64


def test_a_stored_answer_must_still_pass_grounding(fake: Callable[..., FakeBackend]) -> None:
    a = fake("claude", [ok({"n": 1}), ok({"n": 2})])
    r = make([a])
    r.answers = {}
    r.call("explain", "hi", prompt_version="v1", schema=SCHEMA)

    res = r.call(
        "explain",
        "hi",
        prompt_version="v1",
        schema=SCHEMA,
        validator=lambda data: [] if data["n"] == 2 else ["stale"],
    )

    assert res.data == {"n": 2} and len(a.calls) == 2


def test_when_no_call_may_be_made_only_stored_answers_serve(
    fake: Callable[..., FakeBackend],
) -> None:
    a = fake("claude", [ok({"n": 1})])
    r = make([a])
    r.answers = {}
    r.call("explain", "hi", prompt_version="v1", schema=SCHEMA)
    r.stored_only = "Out of time."

    assert r.call("explain", "hi", prompt_version="v1", schema=SCHEMA).data == {"n": 1}
    with pytest.raises(LlmUnavailable, match="Out of time"):
        r.call("explain", "new", prompt_version="v1", schema=SCHEMA)
    assert len(a.calls) == 1


def test_a_router_without_stored_answers_asks_every_time(
    fake: Callable[..., FakeBackend],
) -> None:
    # Evaluations repeat a question on purpose.
    a = fake("claude", [ok({"n": 1}), ok({"n": 2})])
    r = make([a])

    for _ in range(2):
        r.call("explain", "hi", prompt_version="v1", schema=SCHEMA)

    assert len(a.calls) == 2


def test_only_the_research_node_gets_web_search(fake: Callable[..., FakeBackend]) -> None:
    a = fake("claude", [ok({"n": 1}), ok({"n": 2}), ok({"n": 3})])
    cfg = RouterConfig(
        nodes={
            "explain": NodeConfig((ProviderChoice("claude"),)),
            "research_experts": NodeConfig((ProviderChoice("claude"),)),
            "curate_shortlist": NodeConfig((ProviderChoice("claude"),)),
        }
    )
    r = Router({"claude": a}, cfg)
    r.call("explain", "a", prompt_version="v1", schema=SCHEMA)
    r.call("research_experts", "b", prompt_version="v1", schema=SCHEMA)
    r.call("curate_shortlist", "c", prompt_version="v1", schema=SCHEMA)
    assert [c.get("web_search", False) for c in a.calls] == [False, True, False]
