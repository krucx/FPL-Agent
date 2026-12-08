# Apply

## 1. Information sources

Apply consumes the [Approval](../GLOSSARY.md#approval) of one exact [Plan](../GLOSSARY.md#plan) revision and its Chip choice, recorded in the current Run's durable checkpoint; the owner's signed-in FPL team (`my-team`), read before and after every write; and current FPL data, to confirm the approved revision still stands. Compose credentials come from the external secret file described in [ADR 0007](../adr/0007-credential-file-is-the-only-token-store.md).

## 2. Strategy

Approval and [Apply](../GLOSSARY.md#apply) are separate actions. `POST /api/plans/{plan_id}/approve` records the Plan revision and Chip choice and never writes to FPL. The Apply stage then shows the exact changes (transfers, starting XI, bench order, captain, vice-captain, confirmed Chip, Hit cost, bank) and asks for its own explicit confirmation, `POST /api/apply/confirm` with `confirm: true`. There is no Auto-apply: no setting, scheduler path or API call writes without that confirmation, and development and evaluation run in dry-run mode, where Apply sends nothing.

Opening the stage again reads nothing from FPL. The Apply confirmation reads FPL live once, never from a cached response, and compares prices, availability and the squad with the data approved. The Plan's own transfers made by hand are not differences; any other squad change is. A difference is shown, the Approval is withdrawn and nothing is written; Approval then opens on the data just read, listing what changed. By hand (including dry run) there is no Apply confirmation: the comparison is the one made at Approval, and **Check FPL** reads the team back. If FPL cannot be read, the Approval is neither used nor withdrawn.

A Plan edit, a revisited Strategy or Swipes, or an upstream change (new FPL data, a price or availability change, a locked Gameweek) withdraws the Approval. The new Plan needs fresh Approval and Apply. An FPL team that was already applied is never undone.

Apply is complete only when FPL is read back and matches the approved Plan, whether the changes were written by the app or by hand with the persistent manual checklist and FPL link. Transfers stay on the checklist until FPL's transfer request is verified; the app then writes the lineup, captains and Chip.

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
  Confirm --> Boundary[Checkpoint before_write]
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

The phases, recovery and write guards are tested through the HTTP API with a fake FPL account in [`backend/tests/review/test_approval_apply.py`](../../backend/tests/review/test_approval_apply.py): approval alone, a stale revision, and a restart during a partial write never send an unconfirmed write. Read-back comparison and the "write only what remains" rules are in [`backend/tests/test_applier.py`](../../backend/tests/test_applier.py); the request shapes and verification boundary are in [ADR 0003](../adr/0003-fpl-writes-through-private-endpoints-gated-by-spike.md). The browser flow is [`frontend/e2e/approval.spec.ts`](../../frontend/e2e/approval.spec.ts). The applier records an `apply.step` span with only `apply.success`, `apply.sent` and `apply.readback`; never place account identifiers, credentials, or player data in a trace.
