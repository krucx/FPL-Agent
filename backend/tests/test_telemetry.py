import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from fpl_agent.telemetry import setup_tracing


def test_tracing_is_off_by_default() -> None:
    provider = setup_tracing()
    with provider.get_tracer("test").start_as_current_span("recommendation.run") as span:
        assert not span.is_recording()
    provider.shutdown()


def test_enabled_tracing_exports_to_injected_exporter() -> None:
    exporter = InMemorySpanExporter()
    provider = setup_tracing(enabled=True, exporter=exporter)
    with provider.get_tracer("test").start_as_current_span("recommendation.run"):
        pass
    provider.force_flush()
    provider.shutdown()
    assert [span.name for span in exporter.get_finished_spans()] == ["recommendation.run"]


def test_enabled_tracing_refuses_a_non_local_export_endpoint(monkeypatch) -> None:
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "public")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "secret")
    monkeypatch.setenv(
        "LANGFUSE_OTLP_ENDPOINT", "https://collector.example/api/public/otel/v1/traces"
    )

    with pytest.raises(RuntimeError, match="localhost"):
        setup_tracing(enabled=True)
