# FPL-Agent: UI polish round 1 decisions

- **Date:** 2026-12-04
- **Applies to:** the screens built by the UI overhaul ([decisions-ui-v0.1.md](decisions-ui-v0.1.md)). Where this file differs from that one, this file wins for the screens it names. Terms are in [../GLOSSARY.md](../GLOSSARY.md).
- **Why:** the owner used the finished overhaul and found rough edges: a search dropdown that cannot be closed, a leftover developer link, raw-text Plan output, no player faces or names in the Plan summary, a busy This Gameweek screen, and player photos that appear at random.
- **How this was agreed:** the owner wrote the list below and said to skip further questions and go straight to spec and tickets. Items marked *assumption* are the Product Owner's defaults; the owner can overrule any of them.

## Confirmed requirements (from the owner)

| # | Topic | Requirement |
|---|---|---|
| 1 | Player search | When the dropdown is open it can always be closed: click or tap outside, Escape, choosing a player, and moving focus away all close it, and a visible Close control exists. |
| 2 | Leftover section | The "UI components" link at the bottom of every screen goes away. |
| 3 | Fixtures | The fixture grid prints a club badge beside each short club name, and is collapsible. |
| 4 | Plan output | Raw text for the proposed Plan (transfers, the "Current Plan summary", the facts list) is replaced by designed components. |
| 5 | Plan summary | The Plan summary shows each player with photo, name and club (and the usual price and projected points), as cards. |
| 6 | Pitch | The team sits on a football-pitch background. |
| 7 | Compare | The proposed team is shown next to the current team so changes are visible. |
| 8 | Bench | The bench is part of the team component, not repeated as a separate block on both sides; the two benches are compressed into one compact space. |
| 9 | Collapsible | Sections are collapsible so the screen does not overload the reader. |
| 10 | Photos | Pull every player photo (about 700) into the local image cache so none are missing; faces do not change. |
| 11 | Settings | Stays as it is. |
| 12 | History | Run history stays a read-only log for now (see Deferred). |
| 13 | Shortlist card status | The reaction stamp (Accept, Reject, Skip, Lock) overlays the price corner of the card and the price shifts down slightly so the label never hides it. *Assumption:* the same stamp also shows on a card that already has a saved reaction, not only while dragging. |

## Decisions and assumptions

| # | Topic | Decision |
|---|---|---|
| A1 | Photos: cause | Today a photo is fetched from the Premier League only the first time a browser asks for it (8 s timeout, no retry, failures are not remembered), so a screen that shows many players at once gets a random mix. Photos are not guaranteed to exist for every player (new signings), so the final state is "every player that has a photo upstream is cached; the rest show initials". |
| A2 | Photos: how | Warm the whole cache in the background: on backend start and after each new Snapshot, download every missing player photo and club badge (bounded concurrency, retries, polite rate), plus a CLI command to run it by hand. Players that have no upstream photo are remembered as such and retried only occasionally, not on every request. Extends decision 3 of the overhaul: still cached under `data/`, still served from localhost, the browser still never reaches the Premier League. |
| A3 | Collapsing: defaults | *Assumption.* Open by default: Proposed Plan changes and the team comparison. Collapsed by default: Fixtures, Chip advice, and the Run panel detail. A reader's open/closed choice is remembered in the browser per section. |
| A4 | Collapsing: scope | *Assumption.* "Everything" means every section on This Gameweek, plus the long sections of History's Retrospective. Settings is excluded (decision 11). One shared collapsible section component is used everywhere: keyboard operable, announces its state to screen readers, and does not hide content from a print or from tests unless collapsed. |
| A5 | Compare layout | *Assumption.* Desktop: current team on the left, proposed team on the right, each on a pitch background. Players who are out, in, captain or vice-captain are marked on both sides. One bench strip sits under both pitches with two compact rows (Current, Proposed); a changed bench slot is highlighted. At phone width the two pitches stack. |
| A6 | Plan summary cards | *Assumption.* Each transfer is one card: out player on the left, in player on the right, each with photo, name, club badge, position, price; between them the projected points gain over the Horizon. Captain and vice-captain are two player cards. Bank after, hit cost and projected points vs keeping the current team become stat tiles. |
| A7 | Fixtures scope | The grid keeps the Gameweeks it shows today; it only gains badges and collapsing. |
| A8 | Branching | Tickets target `integration/ui-polish`, created from `main` by the Tech Lead. The owner views the result once and merges one PR to `main`. Same definition of done as decision 16 of the overhaul (screenshots light and dark at 1280 px and 390 px, axe with no serious or critical issues, WCAG 2.2 AA, keyboard use, tests updated). |

## Deferred

- **History: clickable Run history.** Today it is a log; opening a past Run (its Plan, Swipes, outcome) is a feature of its own, to be grilled when the owner has used History for a few Gameweeks.

## Ticket plan

| # | Ticket | Blocked by |
|---|---|---|
| P1 | Search dropdown can be closed; remove the "UI components" link | none |
| P2 | Cache every player photo and club badge | none |
| P3 | Shared collapsible section; This Gameweek and Retrospective sections use it | none |
| P4 | Team comparison: pitch background, current vs proposed, merged bench | P3 |
| P5 | Plan summary as player cards and stat tiles | P3 |
| P6 | Fixtures: club badges and collapsible | P3 |
| P7 | Shortlist card: stamp overlays the price | none |

P1, P2, P3 and P7 run in parallel. P4, P5 and P6 follow P3 and touch the same page, so they merge one at a time. P2 is not a blocker (images fall back to initials) but gives the best screenshots.
