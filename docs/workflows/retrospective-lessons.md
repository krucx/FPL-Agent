# Retrospective and Lessons

A [Retrospective](../GLOSSARY.md#retrospective) is the review of one finished Gameweek. The next-Gameweek gate, in-app notifications and the no-transfer comparison of the [approved Gameweek Workflow](gameweek-workflow.md#5-retrospective-and-learning) are not built yet.

## 1. Information sources

It reads FPL's `/bootstrap-static/`, `/entry/{entry}/event/{gw}/picks/`, `/entry/{entry}/history/`, `/entry/{entry}/transfers/`, `/event/{gw}/live/` and `/fixtures/`, and what the app saved for that Gameweek: the Run's [Plan](../GLOSSARY.md#plan) and projections, [Swipes](../GLOSSARY.md#swipe), Approvals (`approvals.jsonl`), verified Apply events (`apply-events.jsonl`) and [Lessons](../GLOSSARY.md#lesson).

## 2. Strategy

**Eligibility** needs both final results (FPL's `finished` and `data_checked`, never provisional points) and a choice by the owner or the agent that the app recorded: a Run's Plan or Strategy override, a Swipe or an Approval. A Plan that was never approved or applied still counts. A Gameweek the app recorded nothing for is not reviewed.

**One per Gameweek.** The backend checks every 15 minutes, starting when it starts, so results that became final while Compose was down are reviewed after the restart. This reads saved Runs only: it starts no Run and leaves the current checkpoint alone. A past Gameweek with a pending Retrospective can also be run from its Retrospective stage (`POST /api/retrospectives/{gameweek}`). A saved report is never generated again.

**Generation and review are separate.** A generated report is *to review*; reading it changes nothing. Only **Done** (`POST /api/retrospectives/{gameweek}/done`) records the review. `GET /api/retrospectives/{gameweek}` reports `not_final`, `not_eligible`, `ready`, `generating`, `review` or `done`.

**Choices** are shown side by side: what the agent recommended, what the owner approved and what the FPL team did (automatic substitutions undone). The report says whether the Plan was applied, approved but never verified, never approved, or absent. The projected points are the recommended team's for that Gameweek alone, not the Horizon.

**Lessons** are bounded, expiring adjustments derived from the comparisons. They need no approval: a new Lesson follows the Lessons value in Settings, and one that was switched off stays off. A Lesson informs later Projections; it does not directly prescribe a transfer.

## 3. Memory and reasoning

**Deterministic code** decides eligibility and computes points, projection differences, choices, captain outcome, bench points, Chip outcome and attribution signals. **LLM** adds the narrative only, using prompt: `retrospective@v1`, grounding checked. Reports with their review status are in `retrospectives.json`; Lessons and the setting are in `agent.db`.

```mermaid
flowchart LR
  A[Final results and recorded choices] --> B[Deterministic comparison and choices]
  B --> C[Optional grounded narrative]
  C --> D[Save one report, to review]
  D --> E[Save Lessons]
  D --> F[Owner selects Done]
  E --> G[Next Recommendation lessons node]
```

## 4. Examples

The comparison, eligibility, restart and review tests are in [`backend/tests/retro`](../../backend/tests/retro), and the browser flow is [`frontend/e2e/retrospective.spec.ts`](../../frontend/e2e/retrospective.spec.ts). Metrics include `fpl_llm_calls_total`, `fpl_llm_input_tokens_total`, `fpl_llm_output_tokens_total`, and `fpl_llm_cost_units_total`; the latter is an estimate and stays zero unless rates are configured. View them on **FPL LLM Cost**. A narrative trace is available through its Run Trace link in Grafana (Tempo); deterministic-only retrospectives may have no LLM call.

