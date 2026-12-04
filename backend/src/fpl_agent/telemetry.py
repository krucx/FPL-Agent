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

from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SpanExporter
from opentelemetry.sdk.trace.sampling import ALWAYS_OFF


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
    return provider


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
        and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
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
