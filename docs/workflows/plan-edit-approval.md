# Plan edit and Approval

## 1. Information sources

Review combines the current Run's [Snapshot](../GLOSSARY.md#snapshot) and the team it read (squad, captains, used Chips), planning Preferences, and the [Plan](../GLOSSARY.md#plan). `GET /api/review` serves it without reading FPL; only when there is no Run for an open Gameweek does it fetch live data for a provisional Plan. Opening the Approval screen reads nothing from FPL. **Confirm approval** (`POST /api/plans/{plan_id}/approve`) reads FPL live once, and the prices and availability of the squad and planned players, and the squad, bank and free transfers, are compared. With no difference, that press approves using the same read. Otherwise nothing is approved: every difference is listed and the Plan is rechecked on the data just read; one that still stands is kept, with its edits, and the next press can approve it; otherwise the rechecked Plan is offered as a diff. The differences stay listed until the Plan is approved. If FPL cannot be read, nothing is approved and the screen says what to do. Plan edits are sent to `POST /api/plans/{plan_id}/edit`.

## 2. Strategy

The owner can shape the proposed XI, bench order, transfers, captain, and vice-captain. A Lock and Ban describe Constraints; they are surfaced when an edit overrides the agent's original constraint source. A manual edit applies exactly the requested legal change and recomputes derived values from the Snapshot. Approval records the owner's decision; the [Approval](../GLOSSARY.md#approval) does not itself submit a change to FPL. The Plan states its [Hit](../GLOSSARY.md#hit) cost before confirmation.

The Current pitch shows the [Bank](../GLOSSARY.md#bank), and the Proposed pitch shows [Bank after](../GLOSSARY.md#bank-after). Both figures appear next to the phone's team toggle. Manual transfers can save a negative Bank after, and the draft stays saved when you leave and return. The club limit still applies to every edit. Above the pitches, a red warning gives the amount you need to free. For example, “£1.5m over budget: replace players to free at least £1.5m.” The warning clears and Approve becomes available when Bank after reaches £0.0m or more. Approval checks the saved Bank after before reading FPL.

Every player card on the Current and Proposed pitches shows a price below the name, including the bench. Owned players show their [Selling price](../GLOSSARY.md#selling-price). If the Snapshot's current FPL price differs, the card also shows “now £X.Xm” on desktop and in the player tooltip on phones. Incoming players show their current FPL price. A saved review from an older version gets each player's `current_price` filled once from its own Snapshot (see `BACKFILLS` in `review/service.py`), keeping the Plan, edits, undo and Approval. The Bank after credits Selling prices for outgoing players and charges current prices for incoming players.

### Replacing a player

Every card on the Proposed pitch, bench included, has a **⇄ Replace** button. It, and dropping or tapping a picked-up player on the **Add player** slot, opens one replacement modal for that player. Tapping a card and then another card is still the starter/bench swap. The modal is full screen on phones. It stays open until the owner picks a player, presses Close or presses Escape; scrolling or clicking inside does not close it. The list is locked to the outgoing player's position, with search by name and filters for club, max price and availability. Each row shows price, form, the agent's projected points for the Gameweek, the next 3 fixtures, ownership % and availability; the default sort is projected points, with a toggle for form or price. A player who would make a fourth from one club stays listed, greyed out, with "Already 3 from <club>". Each row also shows what the swap does to the Bank: Bank after + the outgoing player's Selling price − the row price. At £0.0m or more the row shows a green ✓ and "£0.3m left"; below it, a red "£1.2m over". Over-budget rows can be picked, which gives the over-budget Plan with its banner; only the club limit greys a row out. A player the Plan is already selling costs his Selling price (picking him cancels the sale), and his row, the label and the max price filter all use that figure, with the current price shown as "now £…". The sums are in whole tenths. The header reads "£X to spend on this swap", or "£X over budget before this swap" when the Bank after is already negative. Picking a player sends the same `{"transfer": {"out", "in"}}` edit as before. Form, ownership, fixtures and projections come from `replacement_insights` in `GET /api/review` (a saved review from an older version that lacks it is filled once from its own Snapshot when the backend loads it, keeping the Plan, edits, undo and Approval; see `BACKFILLS` in `review/service.py`; a player without it shows "–", never another projection), computed from the Snapshot by `replacement_insights` in `backend/src/fpl_agent/review/view.py`; the modal is `frontend/src/review/ReplaceModal.tsx`.

## 3. Memory and reasoning

**Deterministic code** loads the Plan, validates edits against Snapshot squad rules, recomputes bank, hit, free transfers, and projected totals, then revalidates before Approval. The review cache and edits live in the backend process and `review-state.json`, keyed by the Run, its Snapshot and the Plan revision, and saved once per change; a new Run, or a recomputed Plan, invalidates the cached review. A revisit or restart reopens the saved review without recomputing projections or the Plan. No LLM call is made for a manual edit or Approval. `POST /api/plans/{plan_id}/approve` records Approval of that exact revision in the Run's checkpoint and writes nothing to FPL; [Apply](apply.md) is a separate confirmation. A Plan with a Chip is approved only with the `play_chip` confirmation described in [Chips](chips.md); declining the Chip returns to the Plan, recalculated without it. An edit that changes the Plan's revision withdraws an earlier Approval. Confirm approval reads FPL's current data and the owner's squad once, live (never from the FPL client's 60-second response cache, which serves other reads; concurrent identical requests still share one download), before taking the review and Apply locks, so the Apply stage and Plan views stay responsive while FPL is read. Its steps (reading FPL, checking the team, checking the Plan still fits, saving the Approval) appear on the Approval screen.

```mermaid
flowchart LR
  A[GET /api/review] --> B[Load Plan and Snapshot]
  B --> C[POST /api/plans/id/edit]
  C --> D[Validate squad rules; recompute Plan]
  D --> E[review-state.json cache]
  E --> F[POST /api/plans/id/approve]
  F --> K{Bank after is zero or higher?}
  K -->|Yes| G[Freshness check and record Approval]
  K -->|No| L[Refuse Approval with amount to free]
  G --> H[Separate play_chip confirmation or Chip declined]
  H --> I[Approval recorded in the Run checkpoint]
  I --> J[Separate Apply confirmation]
```

## 4. Examples

The review fixture is [`frontend/src/review/fixtures.ts`](../../frontend/src/review/fixtures.ts). The edit legality and revalidation examples are in [`backend/tests/review/test_review_api.py`](../../backend/tests/review/test_review_api.py). The review endpoint records `fpl_stale_plan_checks_total`; inspect it in Prometheus or **FPL Agent Health** alongside `fpl_run_total`. The run's Trace link opens its recommendation trace in Grafana (Tempo); review edits do not create an LLM trace.

