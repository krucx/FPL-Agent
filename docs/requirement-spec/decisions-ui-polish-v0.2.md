# FPL-Agent: UI polish round 2 decisions (editing the Plan directly)

- **Date:** 2026-12-04
- **Applies to:** the This Gameweek screen after round 1 ([decisions-ui-polish-v0.1.md](decisions-ui-polish-v0.1.md)). Where this file differs from it or from [decisions-ui-v0.1.md](decisions-ui-v0.1.md) decision 12 (the four search places), this file wins.
- Terms are in [../GLOSSARY.md](../GLOSSARY.md).
- **Why:** the owner used round 1 and wants to shape the Plan the way the FPL app lets them: directly on the pitch, not in a separate "Edit this Plan" form.
- **How this was agreed:** the owner wrote the list and said to go straight to spec and tickets. *Assumption* marks the Product Owner's defaults; the owner can overrule any.

## Confirmed requirements (from the owner)

| # | Topic | Requirement |
|---|---|---|
| 1 | No "changed" labels | The "Captain changed" and "Vice-captain changed" labels go. A moved captain or vice-captain badge already says it. |
| 2 | Edit on the pitch | The "Edit this Plan" section and its form go. The owner edits the proposed team on the pitch itself. |
| 3 | Moves | Drag and drop, and a right-click menu, to: swap a player with a bench player, swap places within a position, reorder the bench, and replace a player with any other player found by search. |
| 4 | Captain and vice-captain | Set from a small control on the card itself, with a way to pull in a new player for that spot from the same control. |
| 5 | Compact cards | Cards are compact and handle small screens gracefully (no overflow). |
| 6 | Label colours | **In** is green and **Out** is red. Captain has its own colour and vice-captain another, distinct from each other and from in and out. |
| 7 | Chips | The Chip advice section shows only small chip icons, as in FPL, not narration. Each chip is green when available, red when used, grey when upcoming. A used chip is shown as used, never as something to add. Needs backend work. |
| 8 | Button hierarchy | Secondary actions such as "Back to Shortlist" get a secondary colour so they read as clickable, distinct from the primary "Approve". |
| 9 | Everything else | Stays as it is. |

## Decisions and assumptions

| # | Topic | Decision |
|---|---|---|
| B1 | Exact edits, not re-optimising | Today "swap" locks the new player, bans the old one and re-runs the optimiser, which can change other transfers and the XI. A manual edit must do exactly what the owner did and nothing else. The backend applies each edit to the current proposed Plan and recomputes only the derived numbers (bank, hit cost, free transfers left, projected points, net gain). Grounding still holds: every number comes from the Snapshot and deterministic code. |
| B2 | What a move means | Four kinds of edit. **Lineup:** swap an XI player with a bench player. **Bench order:** reorder bench slots (the goalkeeper slot stays the goalkeeper). **Transfer:** replace a squad player with a player outside the squad, same position, which adds or changes a transfer. **Roles:** captain and vice-captain, from the XI. The backend rejects an illegal edit with a plain reason; it never half-applies. |
| B3 | Legality comes from the API | Formation limits (the XI needs one goalkeeper and the position minimums and maximums), squad size, the three-per-club limit and the budget come from the FPL data in the Snapshot, never hard-coded (AGENTS.md). The review payload carries the lineup limits so the screen can highlight legal drop targets instantly; the backend stays the authority and its reason is shown when a drop is refused. |
| B4 | Row order | *Assumption.* Swapping two XI players of the same position changes nothing in FPL scoring, so it is a visual preference, not part of the Plan. Same-position swaps that matter (XI with bench) are supported. Reordering inside a pitch row is not saved. If the owner wants it remembered, that is a follow-up. |
| B5 | Locks and bans | *Assumption.* The owner's own manual edit wins for this Gameweek. If it removes a Locked player or adds a Banned one, the edit is allowed and the screen says which Conviction bet or Swipe it overrides. The bet itself is not changed. |
| B6 | Undo and reset | Every edit shows an undo toast (about 5 seconds, as for Swipes), and a "Reset to the agent's Plan" action restores the first proposal. The edited Plan is marked "Edited by you". |
| B7 | Explanation | *Assumption.* The agent's explanation describes the agent's Plan, so after a manual edit it is hidden or marked "describes the agent's version", and no new LLM call is made. |
| B8 | One menu, three ways in | One card menu offers every action: Make captain, Make vice-captain, Swap with a bench player, Replace with another player (opens the shared `PlayerSearch`, restricted to eligible players, unaffordable ones greyed with the reason), Move to bench or Start. It opens from a small button on the card (touch, keyboard), from right-click, and from the keyboard. Drag and drop is the pointer shortcut for the same actions. |
| B9 | Chips: data | Each chip window from the API becomes one icon with a status: available (green), used (red, with the Gameweek it was played), upcoming (grey). A window that ended unused is *assumption:* grey with an "Expired" label. A chip window appears once per window the API lists (a chip with two windows shows two icons). Statuses are computed from the API windows and the used-chip record, as today; the backend adds the Gameweek a chip was played and a stable icon key. |
| B10 | Chips: look | *Assumption.* Icons are drawn for this app (not copied from FPL). The agent's recommended chip carries a small mark; its reason, and the other chips' hold reasons, move into a tooltip or popover on the icon. Expiry warnings stay visible as short alerts. Status is also stated in words for screen readers, never colour alone. |
| B11 | Label colours | In green, Out red, Captain and Vice-captain two further distinct colours (the Product Owner suggests gold and blue). All pass WCAG 2.2 AA in both themes and every label also carries its text or letter, never colour alone. |
| B12 | Buttons | Three levels: primary (Approve, and the one main action per screen), secondary (filled tone, for actions like "Back to Shortlist"), and quiet (text with a visible hover and focus state). Every clickable thing that looks like plain text today is moved to one of them. |
| B13 | Branching and done | Tickets target `integration/ui-polish-2`, created from `main` by the Tech Lead; the owner merges one PR to `main`. Done means the same as before: screenshots in light and dark at 1280 px and 390 px, axe with no serious or critical issues, WCAG 2.2 AA, keyboard use, tests updated. |

## Ticket plan

| # | Ticket | Blocked by |
|---|---|---|
| Q1 | Backend: exact manual Plan edits (lineup, bench order, transfer, roles, reset, undo) with legality and recomputed numbers | none |
| Q2 | Compact, responsive player cards and coloured In, Out, Captain and Vice-captain labels | none |
| Q3 | Card menu on the pitch (right-click and button): captain, vice-captain, swap, replace by search; remove "Edit this Plan" and the "changed" labels | Q1, Q2 |
| Q4 | Drag and drop on the pitch and bench, with legal-drop highlighting | Q3 |
| Q5 | Chip icons with available, used and upcoming states, with the backend changes | none |
| Q6 | Button hierarchy: secondary style and clickable affordance | none |

Q1, Q2, Q5 and Q6 run in parallel. Q3 and Q4 follow, Q4 last. Q2, Q3 and Q4 touch the same team component, so they merge one at a time.
