# Workflow walkthroughs

These pages follow one Gameweek through the app. Start with [Recommendation](recommendation.md), then use [Swipe review](swipe-review.md), [Plan edit and Approval](plan-edit-approval.md), [Chips](chips.md), [scheduled re-check](scheduled-recheck.md), [Past a Deadline](past-deadline.md), [Apply](apply.md), and [Retrospective and Lessons](retrospective-lessons.md). The order reflects the usual path; retrospective runs after a Gameweek finishes.

## Find the examples

- Sanitized FPL-shaped inputs used by the tests: [`backend/tests/fixtures/bootstrap-static.json`](../../backend/tests/fixtures/bootstrap-static.json) and [`backend/tests/fixtures/fixtures.json`](../../backend/tests/fixtures/fixtures.json). The trimmed example is [snapshot-excerpt.json](snapshot-excerpt.json).
- Workflow traces: when a Run finishes, open its Trace link in History to view that Run in the configured Langfuse project. Compose sends traces through the OpenTelemetry Collector; setup and local URLs are in [`infra/README.md`](../../infra/README.md). Traces are created by real Runs and are not committed as personal or fabricated screenshots.
- Metrics and Grafana dashboards: [`infra/grafana/dashboards/runs.json`](../../infra/grafana/dashboards/runs.json), [`llm-cost.json`](../../infra/grafana/dashboards/llm-cost.json), and [`health.json`](../../infra/grafana/dashboards/health.json). Metric names are listed on each relevant page.
- UI and API sample payloads: [`frontend/src/review/fixtures.ts`](../../frontend/src/review/fixtures.ts), backend tests under [`backend/tests/workflow`](../../backend/tests/workflow), and [`backend/tests/review`](../../backend/tests/review).

```mermaid
flowchart LR
  A[POST /api/runs] --> B[Recommendation graph]
  B --> C[Shortlist swipe pause and resume]
  C --> D[GET /api/review and Plan edits]
  D --> E[Separate chip confirmation]
  E --> F[Approval and isolated Apply]
  G[Scheduler from Snapshot deadline] --> B
  H[Finished Gameweek] --> I[Retrospective]
  I --> J[Lessons in agent.db]
  J --> B
```

Each walkthrough answers four questions: sources, strategy, memory and reasoning (with the deterministic and LLM steps called out), and where to inspect working examples. Domain vocabulary links to the [Glossary](../GLOSSARY.md).

