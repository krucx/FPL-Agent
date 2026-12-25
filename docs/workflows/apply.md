# Apply

## 1. Information sources

Apply consumes the [Approval](../GLOSSARY.md#approval) of one exact [Plan](../GLOSSARY.md#plan) revision and its Chip choice, recorded in the current Run's durable checkpoint; the owner's signed-in FPL team (`my-team`), read before and after every write; and current FPL data, to confirm the approved revision still stands. Compose credentials come from the external secret file described in [ADR 0007](../adr/0007-credential-file-is-the-only-token-store.md).

## 2. Strategy

Approval and [Apply](../GLOSSARY.md#apply) are separate actions. `POST /api/plans/{plan_id}/approve` records the Plan revision and Chip choice and never writes to FPL. The Apply stage then shows the exact changes (transfers, starting XI, bench order, captain, vice-captain, confirmed Chip, Hit cost, bank) and asks for its own explicit confirmation, `POST /api/apply/confirm` with `confirm: true`. There is no Auto-apply: no setting, scheduler path or API call writes without that confirmation, and development and evaluation run in dry-run mode, where Apply sends nothing.

Opening the stage again reads nothing from FPL. At Apply confirmation, the app fetches fresh current prices and reads the signed-in team's Bank and Selling prices. It adds the Selling prices of the remaining transfers to the Bank, then subtracts the current prices of the players still to buy. A negative Bank after stops Apply before any transfer, lineup, or Chip write. The Approval is withdrawn and the owner returns to the saved Plan with its choices, updated prices, red Bank after, over-budget warning, and disabled Approve button. A Plan that still fits, including exactly £0.0m, can Apply at the live transfer prices.

Apply still refuses a squad change outside the approved Plan. The Plan's own transfers made by hand count as settled. Other disqualifying differences, such as unrelated price changes, a change in availability, or a locked Gameweek, are shown and withdraw Approval. If FPL cannot be read, the Approval is neither used nor withdrawn. By hand (including dry run) there is no Apply confirmation. **Check FPL** reads the team back.

A Plan edit, a revisited Strategy or Swipes, or a disqualifying upstream change withdraws the Approval. The new Plan needs fresh Approval and Apply. An FPL team that was already applied is never undone.

Apply is complete only when FPL is read back and matches the approved Plan, whether the changes were written by the app or by hand with the persistent manual checklist and FPL link. Transfers stay on the checklist until FPL's transfer request is verified; the app then writes the lineup, captains and Chip.

A Chip counts as played when FPL's `my-team` shows it `active` or `played` for the Plan's Gameweek (`played_by_entry` holds it); a use in an earlier Gameweek does not count. The Wildcard and Free Hit are transfer chips: FPL plays them with transfers, on its transfers page, so the lineup save never sends them. When the approved Plan has one that FPL does not show yet, the app still saves the lineup if the squad already matches, and the remaining difference reads "Play Wildcard on FPL's transfers page." Bench Boost and Triple Captain are team chips and are sent with every lineup save of a Plan that has them, even when FPL already shows them active, because a save without the chip could cancel it.

The lineup save sends the starting XI grouped goalkeeper, defenders, midfielders, forwards, as FPL keeps it, in the Plan's order within each group, then the bench goalkeeper at 12 and the Plan's outfield bench order. Positions come from the `element_type` of the `my-team` picks; the Plan the owner sees is not reordered. When FPL refuses a save, its own reason, trimmed, is shown in the message and logged; no token or header is.

## 3. Memory and reasoning

**Deterministic code only**, no LLM. `fpl_agent.review.apply` keeps the Approval, the checklist ticks and the latest read-back in the Run's checkpoint, and moves through these phases:

- `approved`: nothing has been sent.
- `before_write`: saved before any write is sent. From here only a read-back resolves the attempt: restarting the app, an error or a timeout starts with a read-back, and no write is repeated blindly. While it stands, new Runs, Plan edits and Strategy or Swipe changes wait.
- `incomplete`: FPL was read back and still differs. The exact remaining differences are shown, and another write needs a fresh confirmation tied to that read-back (`check_id`).
- `verified`: FPL matches the approved Plan. A match found on recovery completes Apply without another write.

If FPL cannot be read back, Apply stays unverified until it can. The isolated `fpl_agent.applier` module reads the team first and writes only what remains: nothing when FPL already matches, never transfers made by hand twice, and nothing when the squad has left the Plan's path. Outcomes are appended to `apply-events.jsonl` for `apply_success_rate`.

```mermaid
flowchart TD
  Approve[Approve Plan revision and Chip] --> Approved[approved: nothing sent]
  Approved --> Confirm{Explicit Apply confirmation}
  Approved --> Manual[Manual checklist and FPL link]
  Confirm --> Budget{Bank after at live prices}
  Budget -->|Below zero| Plan[Return to the repriced Plan]
  Budget -->|Zero or more| Boundary[Checkpoint before_write]
  Boundary --> Write[Applier writes what remains]
  Write --> ReadBack[Read my-team back]
  Manual --> ReadBack
  Restart[Restart or uncertain outcome] --> ReadBack
  ReadBack -->|matches| Verified[verified: Apply complete]
  ReadBack -->|differs| Incomplete[incomplete: show differences]
  ReadBack -->|unavailable| Unverified[stay unverified, no retry]
  Incomplete --> Confirm
  Edit[Plan edit or upstream change] --> Withdrawn[Approval withdrawn]
  Withdrawn --> Approve
```

## 4. Examples

The phases, recovery and write guards are tested through the HTTP API with a fake FPL account in [`backend/tests/review/test_approval_apply.py`](../../backend/tests/review/test_approval_apply.py): approval alone, a stale revision, and a restart during a partial write never send an unconfirmed write. Read-back comparison, the "write only what remains" rules, Chips already active on FPL, the grouped lineup save and FPL's refusal reason are in [`backend/tests/test_applier.py`](../../backend/tests/test_applier.py). An Apply left incomplete only because FPL showed the Wildcard active becomes verified on **Check FPL** after a restart, with no new Approval or write; the request shapes and verification boundary are in [ADR 0003](../adr/0003-fpl-writes-through-private-endpoints-gated-by-spike.md). The browser flow is [`frontend/e2e/approval.spec.ts`](../../frontend/e2e/approval.spec.ts). The applier records an `apply.step` span with only `apply.success`, `apply.sent` and `apply.readback`; never place account identifiers, credentials, or player data in a trace.
