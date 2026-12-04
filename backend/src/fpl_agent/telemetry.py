"""OpenTelemetry baseline: spans are appended as JSON lines under the data dir."""

from __future__ import annotations

from pathlib import Path
from typing import IO

from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import ConsoleSpanExporter, SimpleSpanProcessor


def setup_tracing(data_dir: Path) -> tuple[TracerProvider, IO[str]]:
    data_dir.mkdir(parents=True, exist_ok=True)
    out = (data_dir / "traces.jsonl").open("a")
    provider = TracerProvider(resource=Resource.create({"service.name": "fpl-agent"}))
    provider.add_span_processor(
        SimpleSpanProcessor(
            ConsoleSpanExporter(out=out, formatter=lambda s: s.to_json(indent=None) + "\n")
        )
    )
    return provider, out
