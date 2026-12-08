# Retrospective and Lessons

A [Retrospective](../GLOSSARY.md#retrospective) is the review of one finished Gameweek. Planning the next Gameweek waits for a pending one ([Recommendation](recommendation.md#2-strategy)). A generated report appears in the [in-app notifications](gameweek-workflow.md#3-progress-and-recovery).

## 1. Information sources

It reads FPL's `/bootstrap-static/`, `/entry/{entry}/event/{gw}/picks/`, `/entry/{entry}/history/`, `/entry/{entry}/transfers/`, `/event/{gw}/live/` and `/fixtures/`, and what the app saved for that Gameweek: the Run's [Plan](../GLOSSARY.md#plan) and projections, [Swipes](../GLOSSARY.md#swipe), Approvals (`approvals.jsonl`), verified Apply events (`apply-events.jsonl`) and [Lessons](../GLOSSARY.md#lesson).

## 2. Strategy

**Eligibility** needs both final results (FPL's `finished` and `data_checked`, never provisional points) and a choice by the owner or the agent that the app recorded: a Run's Plan or Strategy override, a Swipe or an Approval. A Plan that was never approved or applied still counts. A Gameweek the app recorded nothing for is not reviewed.

**One per Gameweek.** The backend checks every 15 minutes, starting when it starts, so results that became final while Compose was down are reviewed after the restart. This reads saved Runs only: it starts no Run and leaves the current checkpoint alone. A past Gameweek with a pending Retrospective can also be run from its Retrospective stage (`POST /api/retrospectives/{gameweek}`). A saved report is never generated again.

**Generation and review are separate.** A generated report is *to review*; reading it changes nothing. Only **Done** (`POST /api/retrospectives/{gameweek}/done`) records the review. `GET /api/retrospectives/{gameweek}` reports `not_final`, `not_eligible`, `ready`, `generating`, `review` or `done`.

**Choices** are shown side by side: what the agent recommended, what the owner approved and what the FPL team did (automatic substitutions undone). The report says whether the Plan was applied, approved but never verified, never approved, or absent. The projected points are the recommended team's for that Gameweek alone, not the Horizon.

**Net points against the [No-transfer baseline](../GLOSSARY.md#no-transfer-baseline).** Each Run saves its pre-Run squad and transfer state (free transfers, transfers already made, hit per extra transfer, all from FPL). The Plan compared is the approved one, else the recommendation. The baseline keeps the pre-Run squad with the Plan's captain, vice-captain, starting XI and bench order; a player the Plan bought is replaced in that role by the player sold for them, and the report states each such fallback. Bench Boost and Triple Captain carry over; a Wildcard or Free Hit baseline has no Chip. Both are scored on final results with FPL's rules: transfer hits, automatic substitutions in bench order within FPL's formation limits, captaincy passing to the vice-captain, and Chip rules. The report shows both net totals and the signed [Net points delta](../GLOSSARY.md#net-points-delta). The Plan's points are the actual FPL result only when Apply was verified and FPL still matches the Plan; otherwise they are labelled a replay. Bench Boost bench points, Triple Captain's extra captain points, Wildcard hit savings and Free Hit points against the hold team are shown beside the delta, already part of it. When the saved inputs cannot give a legal baseline (an older Run without its pre-Run squad, missing final data, a Plan that does not start from the saved squad), the comparison shows as unavailable with the reason.

**Lessons** are bounded, expiring adjustments derived from the comparisons. They need no approval: a new Lesson follows the Lessons value in Settings, and one that was switched off stays off. A Lesson informs later Projections; it does not directly prescribe a transfer.

## 3. Memory and reasoning

**Deterministic code** decides eligibility and computes points, projection differences, choices, captain outcome, bench points, Chip outcome, the no-transfer baseline and attribution signals. **LLM** adds the narrative only, using prompt: `retrospective@v1`, grounding checked. The narrative is saved in the report with its prompt version and a hash of what the model was sent; because a saved report is never generated again, reading it never calls the LLM and a later prompt version does not rewrite it. Reports with their review status are in `retrospectives.json`; Lessons and the setting are in `agent.db`.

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

