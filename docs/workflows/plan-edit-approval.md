# Plan edit and Approval

> This page describes the existing review endpoints. [Issue #153](https://github.com/krucx/FPL-Agent/issues/153) tracks the [approved separate Approval and Apply flow](gameweek-workflow.md#4-plan-approval-and-apply).

## 1. Information sources

Review combines the latest stored [Snapshot](../GLOSSARY.md#snapshot), the owner's team and captain choices from `my-team` (or `data/team.json` fallback), planning Preferences, and the latest Run's [Plan](../GLOSSARY.md#plan). `GET /api/review` serves the review. Before Approval, the app checks that planned players' statuses and relevant target prices still match current FPL data. Plan edits are sent to `POST /api/plans/{plan_id}/edit`.

## 2. Strategy

The owner can shape the proposed XI, bench order, transfers, captain, and vice-captain. A Lock and Ban describe Constraints; they are surfaced when an edit overrides the agent's original constraint source. A manual edit applies exactly the requested legal change and recomputes derived values from the Snapshot. Approval records the owner's decision; the [Approval](../GLOSSARY.md#approval) does not itself submit a change to FPL. The Plan states its [Hit](../GLOSSARY.md#hit) cost before confirmation.

## 3. Memory and reasoning

**Deterministic code** loads the Plan, validates edits against Snapshot squad rules, recomputes bank, hit, free transfers, and projected totals, then revalidates before Approval. The review cache and edits live in the backend process and `review-state.json`; a new Run invalidates the cached review. No LLM call is made for a manual edit or Approval. `POST /api/plans/{plan_id}/approve` records Approval and starts Apply if an applier is configured. Its request's `play_chip` field is the separate chip confirmation described in [Chips](chips.md).

```mermaid
flowchart LR
  A[GET /api/review] --> B[Load Plan and Snapshot]
  B --> C[POST /api/plans/id/edit]
  C --> D[Validate squad rules; recompute Plan]
  D --> E[review-state.json cache]
  E --> F[POST /api/plans/id/approve]
  F --> G[Freshness check and record Approval]
  G --> H[Separate play_chip confirmation]
  H --> I[Configured isolated applier]
```

## 4. Examples

The review fixture is [`frontend/src/review/fixtures.ts`](../../frontend/src/review/fixtures.ts). The edit legality and revalidation examples are in [`backend/tests/review/test_review_api.py`](../../backend/tests/review/test_review_api.py). The review endpoint records `fpl_stale_plan_checks_total`; inspect it in Prometheus or **FPL Agent Health** alongside `fpl_run_total`. The run's Trace link opens its recommendation trace in Grafana (Tempo); review edits do not create an LLM trace.

