from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from fpl_agent.telemetry import setup_tracing


def test_tracing_is_off_by_default(tmp_path) -> None:
    provider = setup_tracing(tmp_path)
    assert list(tmp_path.iterdir()) == []
    provider.shutdown()


def test_enabled_tracing_exports_to_injected_exporter(tmp_path) -> None:
    exporter = InMemorySpanExporter()
    provider = setup_tracing(tmp_path, enabled=True, exporter=exporter)
    with provider.get_tracer("test").start_as_current_span("recommendation.run"):
        pass
    provider.force_flush()
    provider.shutdown()
    assert [span.name for span in exporter.get_finished_spans()] == ["recommendation.run"]
