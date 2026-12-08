"""Optional OpenTelemetry export: traces to Grafana Tempo, metrics for Prometheus to scrape.

Tracing is deliberately disabled unless ``FPL_OBSERVABILITY_ENABLED=1``. Span attributes
contain operational metadata only; prompts, model responses, credentials and player data must
never be attached to spans.
"""

from __future__ import annotations

import json
import logging
import os
from urllib.parse import quote, urlsplit

from opentelemetry import metrics
from opentelemetry.exporter.prometheus import PrometheusMetricReader
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.view import ExplicitBucketHistogramAggregation, View
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SpanExporter
from opentelemetry.sdk.trace.sampling import ALWAYS_OFF

_metrics_provider: MeterProvider | None = None


def setup_tracing(
    *,
    enabled: bool | None = None,
    exporter: SpanExporter | None = None,
) -> TracerProvider:
    """Create a provider; export nothing by default and never persist trace data locally.

    ``exporter`` is the seam used by tests. Production export targets Tempo's OTLP/HTTP endpoint,
    which needs no credentials.
    """
    active = enabled if enabled is not None else os.getenv("FPL_OBSERVABILITY_ENABLED") == "1"
    provider = TracerProvider(
        resource=Resource.create({"service.name": "fpl-agent"}),
        sampler=None if active else ALWAYS_OFF,
    )
    if not active:
        if os.getenv("FPL_METRICS_ENABLED") == "1" and _metrics_provider is None:
            setup_metrics()
        return provider
    root_logger = logging.getLogger()
    if not root_logger.handlers:
        logging.basicConfig(
            format=(
                "%(asctime)s %(levelname)s [trace_id=%(trace_id)s span_id=%(span_id)s] "
                "%(name)s %(message)s"
            )
        )
    for handler in root_logger.handlers:
        handler.addFilter(TraceContextLogFilter())
    if exporter is None:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        endpoint = os.getenv(
            "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", "http://localhost:4318/v1/traces"
        )
        if not _is_local_http_url(endpoint):
            raise RuntimeError("OTLP trace endpoint must use localhost or a loopback address")
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
    else:
        from opentelemetry.sdk.trace.export import SimpleSpanProcessor

        provider.add_span_processor(SimpleSpanProcessor(exporter))
    if os.getenv("FPL_METRICS_ENABLED") == "1" and _metrics_provider is None:
        setup_metrics()
    return provider


def setup_metrics() -> MeterProvider:
    """Collect OTel metrics into the Prometheus registry that ``/metrics`` serves."""
    global _metrics_provider
    if _metrics_provider is not None:
        return _metrics_provider
    meter_provider = MeterProvider(
        resource=Resource.create({"service.name": "fpl-agent"}),
        metric_readers=[PrometheusMetricReader()],
        views=[
            View(
                instrument_name="http.server.request.duration",
                meter_name="fastapi",
                attribute_keys={"http.request.method", "http.route", "http.response.status_code"},
                aggregation=ExplicitBucketHistogramAggregation(
                    boundaries=(0.005, 0.01, 0.025, 0.05, 0.1, 0.2, 0.5, 1, 2.5, 5, 10, 30, 60)
                ),
            )
        ],
    )
    metrics.set_meter_provider(meter_provider)
    _metrics_provider = meter_provider
    return meter_provider


def metrics_text() -> bytes:
    """The Prometheus exposition text for the process-wide registry."""
    from prometheus_client import generate_latest

    return generate_latest()


def shutdown_metrics() -> None:
    """Flush and stop the process-wide metrics exporter during graceful shutdown."""
    if _metrics_provider is not None:
        _metrics_provider.shutdown()


def record_llm_metrics(
    *, provider: str, outcome: str, input_tokens: int | None, output_tokens: int | None
) -> None:
    """Record only bounded provider/outcome dimensions and numeric token/cost values."""
    meter = metrics.get_meter("fpl_agent.llm")
    meter.create_counter("fpl_llm_calls_total").add(1, {"provider": provider, "outcome": outcome})
    if input_tokens is not None:
        meter.create_counter("fpl_llm_input_tokens_total").add(input_tokens)
    if output_tokens is not None:
        meter.create_counter("fpl_llm_output_tokens_total").add(output_tokens)
    meter.create_counter("fpl_llm_cost_units_total").add(llm_cost(input_tokens, output_tokens))


def llm_cost(input_tokens: int | None, output_tokens: int | None) -> float:
    """Estimated cost in the configured units; zero unless per-million rates are set."""
    input_rate = float(os.getenv("FPL_LLM_INPUT_COST_PER_MILLION", "0"))
    output_rate = float(os.getenv("FPL_LLM_OUTPUT_COST_PER_MILLION", "0"))
    return ((input_tokens or 0) * input_rate + (output_tokens or 0) * output_rate) / 1_000_000


def trace_url(trace_id: str | None) -> str | None:
    """Grafana Explore link to the trace in Tempo, when the Grafana URL is configured."""
    host = os.getenv("FPL_GRAFANA_URL", "").rstrip("/")
    if not trace_id or not host or not _is_local_http_url(host):
        return None
    pane = {
        "datasource": "tempo",
        "queries": [{"refId": "A", "queryType": "traceql", "query": trace_id}],
    }
    return f"{host}/explore?left={quote(json.dumps(pane, separators=(',', ':')))}"


def _is_local_http_url(value: str) -> bool:
    parsed = urlsplit(value)
    return (
        parsed.scheme in {"http", "https"}
        and parsed.hostname in {"localhost", "127.0.0.1", "::1", "tempo"}
        and parsed.username is None
        and parsed.password is None
    )


class TraceContextLogFilter(logging.Filter):
    """Add the active trace identifiers to log records without recording request contents."""

    def filter(self, record: logging.LogRecord) -> bool:
        from opentelemetry import trace

        context = trace.get_current_span().get_span_context()
        record.trace_id = f"{context.trace_id:032x}" if context.is_valid else ""
        record.span_id = f"{context.span_id:016x}" if context.is_valid else ""
        return True
