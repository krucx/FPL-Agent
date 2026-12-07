# Workflow walkthroughs

> For the approved design, see the [Gameweek Workflow walkthrough](gameweek-workflow.md) and [consolidation requirements](../requirement-spec/gameweek-workflow-v0.1.md). The walkthroughs below document the existing app while the implementation issues are open.

These pages follow one Gameweek through the app. Start with [Recommendation](recommendation.md), then use [Swipe review](swipe-review.md), [Plan edit and Approval](plan-edit-approval.md), [Chips](chips.md), [scheduled re-check](scheduled-recheck.md), [Past a Deadline](past-deadline.md), [Apply](apply.md), and [Retrospective and Lessons](retrospective-lessons.md). The order reflects the usual path; retrospective runs after a Gameweek finishes.

## Find the examples

- Sanitized FPL-shaped inputs used by the tests: [`backend/tests/fixtures/bootstrap-static.json`](../../backend/tests/fixtures/bootstrap-static.json) and [`backend/tests/fixtures/fixtures.json`](../../backend/tests/fixtures/fixtures.json). The trimmed example is [snapshot-excerpt.json](snapshot-excerpt.json).
- Workflow traces: when a Run finishes, open its Trace link in the saved Runs of that Gameweek (Workflow) to view that Run in Grafana's Tempo data source. The backend sends traces straight to Tempo and Prometheus scrapes its `/metrics` endpoint; setup and local URLs are in [`infra/README.md`](../../infra/README.md). Traces are created by real Runs and are not committed as personal or fabricated screenshots.
- Metrics and Grafana dashboards: [`infra/grafana/dashboards/runs.json`](../../infra/grafana/dashboards/runs.json), [`llm-cost.json`](../../infra/grafana/dashboards/llm-cost.json), and [`health.json`](../../infra/grafana/dashboards/health.json). Metric names are listed on each relevant page.
- UI and API sample payloads: [`frontend/src/review/fixtures.ts`](../../frontend/src/review/fixtures.ts), backend tests under [`backend/tests/workflow`](../../backend/tests/workflow), and [`backend/tests/review`](../../backend/tests/review).

```mermaid
flowchart LR
  A[POST /api/runs] --> B[Recommendation graph]
  B --> C[Shortlist swipe pause and resume]
  C --> D[GET /api/review and Plan edits]
  D --> E[Separate chip confirmation]
  E --> F[Approval records the Plan revision]
  F --> O[Separate Apply confirmation and read-back]
  G[Scheduler from Snapshot deadline] --> B
  H[Finished Gameweek] --> I[Retrospective]
  I --> J[Lessons in agent.db]
  J --> B
  B --> K[Spans to Tempo]
  B --> L[Metrics at /metrics]
  K --> M[Grafana]
  L --> N[Prometheus]
  N --> M
```

Each walkthrough answers four questions: sources, strategy, memory and reasoning (with the deterministic and LLM steps called out), and where to inspect working examples. Domain vocabulary links to the [Glossary](../GLOSSARY.md).

