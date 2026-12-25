# FPL-Agent: prices on Plan cards, over-budget editing and a replacement modal v0.1

- **Date:** 2026-12-25
- **Status:** Owner-approved design, pending implementation through the issues listed under Tickets.
- **Applies after:** [card curation and Retrospective v0.1](card-curation-and-retrospective-v0.1.md), [UI polish v0.2](decisions-ui-polish-v0.2.md) and [UI v0.1](decisions-ui-v0.1.md). Where this file differs from them, this file wins. Terms are in [../GLOSSARY.md](../GLOSSARY.md).
- **How this was agreed:** the owner asked to see each player's price on Plan cards, to try plans that go over budget while editing, and for a clearer way to add a player. The Product Owner ran three grilling rounds with the owner on 2026-12-25; the owner accepted every recommendation and changed one (the club limit, B5). No ADR: allowing a negative Bank while editing is easy to reverse, so the reason is recorded here.

## Why

| Problem | Evidence (code on main, 2026-12-25) |
|---|---|
| No price on Plan cards | A card shows avatar, name and projected points. The price is only in the hover tooltip. |
| Cannot try an over-budget plan | Player search greys out and blocks players the owner cannot afford, and the backend rejects any manual edit that leaves the Bank below £0.0m (kept by PR #221). |
| Approval never checks the Bank | Approval and Apply do not recompute the Bank; Apply only refuses when the FPL team changed. |
| Bank hard to find | "Bank after" sits in a collapsible stat tile. The Plan header shows no Bank. |
| Add player collapses | The Add player slot opens the shared player search as a popover sized to a bench card (about 148px). It closes on any outside click or loss of focus, and its rows show no form or projected points. |
| Replace is only reachable by drag | The card menu with "Replace with another player" from UI polish v0.2 B8 was never built. |

## Decisions

### Prices (round 1)

| # | Decision |
|---|---|
| P1 | Every card on both pitches, bench included, shows its price on the card face under the name, for example "£7.5m". |
| P2 | Owned players show their Selling price. When the current FPL price differs, the card also shows "now £7.7m"; on phones this second price is in the tooltip only. Transfer targets show the current price. |
| P3 | Bank arithmetic is unchanged: a sale credits the Selling price, a purchase costs the current price. |

### Budget while editing (rounds 1 and 2)

| # | Decision |
|---|---|
| B1 | Manual edits may take the Bank after below £0.0m. The agent's Plan (the optimiser) never goes over budget; only the owner's edits can. |
| B2 | An over-budget draft persists across page switches like any other Plan edit. |
| B3 | Each pitch has a Bank line at its top: Current shows "Bank £0.8m" (today's Bank); Proposed shows "Bank after −£1.5m", red when negative. On phones the Proposed/Current toggle shows both figures. The stat tile keeps its Bank after. |
| B4 | While the Bank after is negative, a red banner above the pitches says "£1.5m over budget: replace players to free at least £1.5m", and Approve is disabled with the same reason. Both go away as soon as the Bank after is £0.0m or more. No automatic downgrade suggestions. |
| B5 | The 3-per-club limit stays a hard rule during edits (owner's change to the recommendation). A transfer that would break it is refused, as today. |
| B6 | The only budget rule is **Bank after ≥ £0.0m at Approval** (exactly £0.0m is allowed, as on FPL). There is no cap on the squad's market value. The backend enforces it: Approval of a Plan whose Bank after is negative is refused with the amount over. |
| B7 | Apply re-checks the Bank against live FPL prices before writing. If prices moved and the Plan is now over budget, Apply writes nothing and returns the owner to the Plan with the red warning and the new figures. |

### Replacement modal (rounds 1 and 2)

| # | Decision |
|---|---|
| R1 | A small **⇄ Replace** icon button on every Proposed card, bench included, opens the replacement modal. Tap-a-card-then-another stays the starter/bench swap. The B8 context menu from UI polish v0.2 is dropped in favour of this button. |
| R2 | The Add player slot (drag a player onto it, or tap it) opens the same modal instead of the popover. The modal is the one place to bring in a new player. |
| R3 | The modal stays open until the owner picks a player, closes it, or presses Escape; it does not close on scroll or a click inside it. On phones it opens full screen. |
| R4 | The position is locked to the outgoing player's position. Search by name; filters for club and max price; availability filter as today. |
| R5 | Each row shows: price, form, the agent's projected points for this Gameweek, the next 3 fixtures, ownership %, and an injury or availability flag. Default sort is projected points, with a toggle for form or price. |
| R6 | Each row shows the budget effect of that swap: Bank after = current Bank after + outgoing Selling price − row price. If ≥ £0.0m, a green ✓ and "£0.3m left"; if negative, a red "£1.2m over". Over-budget rows **can be picked** (B1). This replaces the UI v0.1 rule that unaffordable players are greyed out and blocked. |
| R7 | Players who would make it 4 from one club stay in the list, greyed out and not pickable, with the reason, for example "Already 3 from Arsenal". |

## Out of scope

- Suggesting which players to downgrade when over budget.
- Plans across more than one Gameweek (one Plan, one Bank after, as today).
- Changes to the Candidate pool or card curation: swipe cards still offer only affordable players.

## Glossary changes

Adds **Bank**, **Selling price** and **Bank after** to [../GLOSSARY.md](../GLOSSARY.md).

## Tickets

Target branch `integration/plan-budget`. Owner-approved breakdown:

| Issue | Ticket | Blocked by |
|---|---|---|
| #223 | Plan cards show each player's price (P1-P3) | None |
| #224 | Edit the Plan below budget, approve only within it (B1-B6) | None |
| #225 | Replacement modal opened from a ⇄ button on each card and from Add player (R1-R5, R7) | None |
| #226 | Apply re-checks the Bank at live prices (B7) | #224 |
| #227 | Replacement modal shows whether each player fits the Bank (R6) | #224, #225 |
