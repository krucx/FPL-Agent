import pytest
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from fpl_agent.api import create_app
from fpl_agent.telemetry import llm_cost, record_llm_metrics, setup_tracing, trace_url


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
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", "https://collector.example/v1/traces")

    with pytest.raises(RuntimeError, match="localhost"):
        setup_tracing(enabled=True)


def test_enabled_tracing_accepts_the_tempo_service(monkeypatch) -> None:
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", "http://tempo:4318/v1/traces")

    provider = setup_tracing(enabled=True)
    provider.shutdown()


def test_trace_url_opens_the_trace_in_grafana_tempo(monkeypatch) -> None:
    monkeypatch.setenv("FPL_GRAFANA_URL", "http://localhost:3001")

    url = trace_url("abc123")

    assert url is not None
    assert url.startswith("http://localhost:3001/explore?")
    assert "abc123" in url and "tempo" in url


def test_trace_url_is_absent_without_a_grafana_url(monkeypatch) -> None:
    monkeypatch.delenv("FPL_GRAFANA_URL", raising=False)

    assert trace_url("abc123") is None
    assert trace_url(None) is None


def test_llm_cost_uses_the_configured_rates(monkeypatch) -> None:
    monkeypatch.setenv("FPL_LLM_INPUT_COST_PER_MILLION", "3")
    monkeypatch.setenv("FPL_LLM_OUTPUT_COST_PER_MILLION", "15")

    assert llm_cost(1_000_000, 100_000) == pytest.approx(4.5)
    assert llm_cost(None, None) == 0


def test_metrics_endpoint_exposes_prometheus_text(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("FPL_METRICS_ENABLED", "1")
    client = TestClient(create_app(tmp_path), base_url="http://localhost")
    record_llm_metrics(provider="claude", outcome="ok", input_tokens=10, output_tokens=5)

    body = client.get("/metrics")

    assert body.status_code == 200
    assert "fpl_llm_calls_total" in body.text
    assert "fpl_llm_input_tokens_total" in body.text


def test_metrics_endpoint_is_absent_unless_enabled(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("FPL_METRICS_ENABLED", raising=False)
    client = TestClient(create_app(tmp_path, frontend_dist=None), base_url="http://localhost")

    assert client.get("/metrics").status_code == 404


def test_extra_allowed_hosts_let_prometheus_scrape_by_service_name(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("FPL_METRICS_ENABLED", "1")
    monkeypatch.setenv("FPL_ALLOWED_HOSTS", "backend")
    client = TestClient(create_app(tmp_path), base_url="http://backend:8000")

    assert client.get("/metrics").status_code == 200
