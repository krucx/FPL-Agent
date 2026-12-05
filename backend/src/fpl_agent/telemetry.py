"""Optional OpenTelemetry export to a local Langfuse instance.

Tracing is deliberately disabled unless ``FPL_OBSERVABILITY_ENABLED=1``. Span attributes
contain operational metadata only; prompts, model responses, credentials and player data must
never be attached to spans.
"""

from __future__ import annotations

import base64
import logging
import os
from urllib.parse import urlsplit

from opentelemetry import metrics
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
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

    ``exporter`` is the seam used by tests. Production export targets Langfuse's OTLP/HTTP
    endpoint and obtains the auth credentials only from the process environment.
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
        public_key = os.getenv("LANGFUSE_PUBLIC_KEY")
        secret_key = os.getenv("LANGFUSE_SECRET_KEY")
        if not public_key or not secret_key:
            raise RuntimeError(
                "Langfuse tracing requires LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY"
            )
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        endpoint = os.getenv(
            "LANGFUSE_OTLP_ENDPOINT",
            "http://localhost:3000/api/public/otel/v1/traces",
        )
        if not _is_local_http_url(endpoint):
            raise RuntimeError("Langfuse OTLP endpoint must use localhost or a loopback address")
        auth = base64.b64encode(f"{public_key}:{secret_key}".encode()).decode()
        exporter = OTLPSpanExporter(
            endpoint=endpoint,
            headers={
                "Authorization": f"Basic {auth}",
                "x-langfuse-ingestion-version": "4",
            },
        )
        provider.add_span_processor(BatchSpanProcessor(exporter))
    else:
        from opentelemetry.sdk.trace.export import SimpleSpanProcessor

        provider.add_span_processor(SimpleSpanProcessor(exporter))
    if os.getenv("FPL_METRICS_ENABLED") == "1" and _metrics_provider is None:
        setup_metrics()
    return provider


def setup_metrics() -> MeterProvider:
    """Export operational OTel metrics to the local collector via OTLP/HTTP."""
    global _metrics_provider
    if _metrics_provider is not None:
        return _metrics_provider
    from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter

    endpoint = os.getenv("OTEL_EXPORTER_OTLP_METRICS_ENDPOINT", "http://localhost:4318/v1/metrics")
    if not _is_local_http_url(endpoint):
        raise RuntimeError("OTel metrics endpoint must use localhost or a loopback address")
    reader = PeriodicExportingMetricReader(OTLPMetricExporter(endpoint=endpoint))
    meter_provider = MeterProvider(
        resource=Resource.create({"service.name": "fpl-agent"}), metric_readers=[reader]
    )
    metrics.set_meter_provider(meter_provider)
    _metrics_provider = meter_provider
    return meter_provider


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
    input_rate = float(os.getenv("FPL_LLM_INPUT_COST_PER_MILLION", "0"))
    output_rate = float(os.getenv("FPL_LLM_OUTPUT_COST_PER_MILLION", "0"))
    cost = ((input_tokens or 0) * input_rate + (output_tokens or 0) * output_rate) / 1_000_000
    meter.create_counter("fpl_llm_cost_units_total").add(cost)


def trace_url(trace_id: str | None) -> str | None:
    """Return the private project trace link when its non-secret ID is configured."""
    project_id = os.getenv("LANGFUSE_PROJECT_ID")
    if not trace_id or not project_id:
        return None
    host = os.getenv("LANGFUSE_HOST", "http://localhost:3000").rstrip("/")
    if not _is_local_http_url(host):
        return None
    return f"{host}/project/{project_id}/traces/{trace_id}"


def _is_local_http_url(value: str) -> bool:
    parsed = urlsplit(value)
    return (
        parsed.scheme in {"http", "https"}
        and parsed.hostname in {"localhost", "127.0.0.1", "::1", "otel-collector", "langfuse-web"}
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
