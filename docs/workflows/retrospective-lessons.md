# Retrospective and Lessons

> This page describes the existing Retrospective. The [approved Gameweek Workflow](gameweek-workflow.md#5-retrospective-and-learning) describes final-results review, Lessons, and the no-transfer comparison.

## 1. Information sources

The Retrospective fetches FPL's `/bootstrap-static/`, `/entry/{entry}/event/{gw}/picks/`, `/event/{gw}/live/`, and `/fixtures/` data. It combines the finished Gameweek's saved [Plan](../GLOSSARY.md#plan), projections and Run history with actual picks and results, stored Swipes, and existing [Lessons](../GLOSSARY.md#lesson). The owner can open `GET /api/retrospectives` and start one with `POST /api/retrospectives/{gameweek}`.

## 2. Strategy

The comparison reports what was projected, what the agent recommended, what the owner did, and the actual result. Lessons are bounded, expiring adjustments derived from the comparison; they can be disabled in Settings. Example: a documented recurring projection miss can become an adjustment to later projections for a limited number of Gameweeks. A Lesson informs later projections, it does not directly prescribe a transfer.

## 3. Memory and reasoning

**Deterministic code** computes points, projection deltas, captain outcome, bench points, chip outcome, transfer and Swipe comparisons, and attribution signals. **LLM** adds the narrative only, using prompt: `retrospective@v1`; the numeric comparisons remain deterministic and grounding checked. Retrospectives, Lessons, and enabled state are stored in the agent database. `PUT /api/lessons/{lesson_id}` enables or disables one Lesson.

```mermaid
flowchart LR
  A[POST /api/retrospectives/gw] --> B[Fetch finished picks, live points and fixtures]
  C[Load saved Plan, Run and Swipes from agent.db] --> D[Deterministic comparison and attribution]
  B --> D
  D --> E[Optional grounded retrospective narrative]
  E --> F[Write report to retrospectives.json]
  F --> G[Derive bounded Lessons]
  G --> H[Save Lessons and settings in agent.db]
  H --> I[Next Recommendation lessons node]
```

## 4. Examples

The deterministic comparison and service tests are in [`backend/tests/retro`](../../backend/tests/retro). Metrics include `fpl_llm_calls_total`, `fpl_llm_input_tokens_total`, `fpl_llm_output_tokens_total`, and `fpl_llm_cost_units_total`; the latter is an estimate and stays zero unless rates are configured. View them on **FPL LLM Cost**. A narrative trace is available through its Run Trace link in Grafana (Tempo); deterministic-only retrospectives may have no LLM call.

