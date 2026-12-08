# ADR 0008: Slim Compose stack of four containers

> The four default services remain the approved design. [ADR 0009](0009-single-active-gameweek-workflow.md) supersedes the native runtime, host helper, and backend launch command, and [ADR 0010](0010-phoenix-local-evaluation-profile.md) supersedes local JSON evaluation storage with an opt-in Phoenix profile.

- **Status:** accepted
- **Date:** 2026-12-05
- **Context:** the Compose stack had twelve containers: backend, an nginx frontend, an OpenTelemetry
  Collector, Prometheus, Grafana and a self-hosted Langfuse (web, worker, Postgres, ClickHouse,
  Redis, MinIO). For one owner on one Mac that was heavy to start, to back up and to keep secure,
  and most of it served a single use: seeing LLM calls and a few charts.

## Decision

- Four services: `backend`, `prometheus`, `grafana`, `tempo`.
- The backend serves the API, the scheduler and the built page itself (`fpl-agent serve`). The
  frontend is built in a stage of the backend image; the nginx service, its Dockerfile and
  `nginx.conf` are gone. The app is at `http://127.0.0.1:8080`, bound to loopback only; port 8000
  stays free for a native run.
- The OpenTelemetry Collector is removed. Prometheus scrapes the backend's `/metrics` endpoint
  directly (metric names are unchanged). The backend exports traces over OTLP/HTTP straight to
  Tempo (`tempo:4318`).
- Langfuse is removed, with its code paths and environment variables. LLM calls are `llm.call`
  spans in Tempo with model, prompt name and version, token counts, cost and latency. Prompt and
  response text and player data are never attached to spans or metrics. Grafana provisions
  Prometheus and Tempo data sources and the existing dashboards; a Run's Trace link opens the
  trace in Grafana Explore.
- The credential directory bind mount (ADR 0007), the data directory, the host notification helper
  and dry-run by default are unchanged.

## Consequences

Starting the stack takes seconds, not minutes, and there are no service keys to create. We lose
Langfuse's prompt and dataset UI; prompt versions stay in `prompt_files/` and on spans, and eval
reports stay in `docs/`. The Collector's buffering is gone, so a Tempo outage drops spans after the
exporter's retries; metrics are unaffected because Prometheus pulls. Tempo keeps seven days of
traces on a named volume. Adding a Collector back later is possible without code changes by
pointing the OTLP endpoint at it.
