# Chips

## 1. Information sources

Chip availability and windows come from the season rules in the current [Snapshot](../GLOSSARY.md#snapshot). Signed-in used-chip history comes from `/my-team/{entry}/`: `status_for_entry: "played"` records, and `"active"` ones for a chip played this Gameweek before its Deadline, carry the Gameweeks in `played_by_entry`. An active chip counts as used, so it is not offered again in a new Run. The public `/entry/{entry}/history/` chip list cross-checks the played records when it is available; it lists an active chip only after the Deadline, so its absence there is not a disagreement. The local fallback is `chips_used` in `team.json`. If neither source can establish history, chip icons and recommendations are withheld with “Chip history unavailable: sign in to check”; unknown history is never treated as an empty used-chip list. Projection inputs are computed from the same Snapshot. No season window or chip count is hard-coded. The review includes chip advice with the Plan; the owner confirms a chip through the `play_chip` field on `POST /api/plans/{plan_id}/approve`, or declines it, which recalculates a consistent no-Chip Plan before Approval.

## 2. Strategy

The engine recommends whether to play an available [Chip](../GLOSSARY.md#chip) now and gives unused chips a provisional [Chip schedule](../GLOSSARY.md#chip-schedule). Targets are scored using projected value over published fixtures; two chips cannot share a target Gameweek, and an expiring chip can receive a use-it-or-lose-it verdict. Example: if the current Gameweek's projected gain is lower than a later published target and the window remains open, advice can be Hold. Advice is not a commitment; a Plan that includes a Chip is approved only with the Chip's own confirmation. Declining it is a Plan edit that removes the Chip and recalculates the Plan before Approval can proceed.

## 3. Memory and reasoning

**Deterministic code** builds chip slots from API windows, matches used-chip records, computes Horizon projections, scores targets, and builds the advice and schedule. The Plan and chip report are saved in review state. Confirmation validates the requested chip against the current Plan; only a confirmed Chip is recorded with the Approval and shown on [Apply](apply.md). There is no LLM prompt in chip selection or scheduling.

```mermaid
flowchart LR
  A[Recommendation graph chips node] --> B[Snapshot season windows and used chips]
  B --> C[Score projected current and future targets]
  C --> D[Chip report saved with Run in agent.db]
  D --> E[GET /api/review displays advice]
  E --> F[Owner confirms play_chip on Approval request]
  F --> G[Confirmed Chip recorded with the Approval]
```

## 4. Examples

Chip behavior and schedule cases are covered under [`backend/tests/chips`](../../backend/tests/chips); API confirmation cases are in [`backend/tests/review/test_review_api.py`](../../backend/tests/review/test_review_api.py). The `fpl_workflow_stage_duration_seconds` and `fpl_run_total` series help distinguish workflow runs from the deterministic review advice; see **FPL Runs** and **FPL Agent Health**. Run traces are linked from History; chip advice itself does not make a model call.

