# FPL-Agent: curated transfer cards and a useful Retrospective v0.1

- **Date:** 2026-12-09
- **Status:** Owner-approved design, pending implementation through the issues listed under Tickets.
- **Applies after:** [Gameweek workflow v0.1](gameweek-workflow-v0.1.md) and [round 4](decisions-polish-v0.4.md). Where this file differs from them, this file wins. Terms are in [../GLOSSARY.md](../GLOSSARY.md). The architecture change is [ADR 0011](../adr/0011-llm-curates-cards-from-python-query-results.md).
- **How this was agreed:** after the GW14 Retrospective, the owner asked for expert advice, FPL data and Lessons to feed 5 to 10 curated swipe cards, and for a Retrospective that teaches something. The Product Owner ran four grilling rounds with the owner on 2026-12-09; the owner accepted every recommendation. *Assumption* marks a Product Owner default the owner can overrule.

## Why

| Problem | Evidence (code and saved data on 2026-12-09) |
|---|---|
| Too many cards, picked by a crude rule | `build_shortlist` shows up to 22 cards (3 keepers, 5 per outfield position, 4 bench), ranked by FPL form then total points. Availability does not filter them. |
| GW14 Retrospective shows 257.7 projected against 38 actual | The saved report summed the Plan's 4-Gameweek Horizon. GW14 alone, captain counted, is 63.7. `projected_points` was fixed on 2026-12-08 (#166), but saved reports are never recalculated. |
| The all-player table is noise | GW14's report lists 677 players' projected and actual points. |
| No Lessons | Lessons are per position only and need 3 Gameweeks with a saved Plan. Only GW14 has one. |
| Empty review notes | GW14's narrative is empty: the LLM step failed and nothing replaced it. |

## The Plan flow after this change

1. **Data:** FPL data for every player, owned players included, read once per Run as today.
2. **Projections:** deterministic code, with fixture difficulty inside, adjusted by club and position Lessons.
3. **Expert views:** a research step searches the web for expert advice on the coming Gameweek. Only picks whose reasoning the data supports are kept.
4. **Strategy and Conviction bets:** as today.
5. **Card curation:** an LLM writes read-only queries over the player dataset. Python runs them, the LLM reads only the result rows, and it picks 5 to 10 cards.
6. **Swipes:** the owner accepts, rejects, skips or super-likes each card.
7. **Plan:** code chooses the transfers, buying only players the owner accepted or super-liked, under the Hit policy.
8. **Approval and Apply:** unchanged.
9. **Retrospective:** reviews the team, club and position trends, cards and experts, and writes Lessons that feed step 2.

## Decisions

### Cards (round 1)

| # | Decision |
|---|---|
| C1 | At most 10 cards in total, bench cards included. Show fewer than 5 rather than pad the list. No position is guaranteed a card; keepers appear only when they qualify. |
| C2 | Position detail is FPL's four positions (GK, DEF, MID, FWD) combined with the club, for example "Arsenal DEF". No second data source for centre-back versus full-back. |

### Curation inputs (round 2)

| # | Decision |
|---|---|
| D1 | The LLM chooses and ranks the cards, but only from the candidate pool that code allows (see H1). A card naming anyone outside it is rejected. |
| D2 | The LLM never reads raw FPL tables. Python turns FPL data into the player dataset (see Q1), which is saved with the Run so every card can be audited. |
| D3 | Two LLM steps. **Research** can only search the web and open public pages, and returns structured expert views. **Curation** has no tools and reads the dataset results, the Lessons and the expert views. A web page can never instruct the step that chooses. |
| D4 | Expert sources come from open web search with rules: published within the last 7 days, readable (paywalled pieces are skipped), and a player counts as expert-backed only when at least 2 independent experts name him. Each card names its sources with links. If research fails, cards are built from data and Lessons alone and say "No expert input". |
| D5 | Expert reasons are checked against the dataset. A claim such as "nailed on" or "easy fixtures" counts only when the data agrees. Popularity alone adds nothing. |
| D6 | Lessons act once, through the Projections. The curation step sees each active Lesson as a plain sentence marked "already in the numbers", so it may mention a Lesson but not add it again. |
| D7 | The Plan optimiser stays deterministic code. Expert views and LLM judgement reach the Plan only through the owner's swipes. |

### Rules, queries and swipes (round 3)

| # | Decision |
|---|---|
| R1 | Projections stay deterministic. Retrospectives improve them through club and position Lessons (see L1). The LLM does not project points. |
| R2 | The LLM writes read-only SQL over an in-memory copy of the player dataset. Only `SELECT` is allowed, with a time limit and a row cap. Typical query: defenders under £5.5m from clubs with a clean-sheet rate above 40% and three easy fixtures, ordered by projected gain. |
| R3 | Up to 3 query rounds. Each round the LLM sees at most 30 result rows, and it can tighten or widen. It then picks 5 to 10 cards, each with a reason citing those rows. |
| R4 | If any LLM step fails, code shows the top 8 candidates by projected gain, marked "Picked by code". |
| R5 | An expert pick whose reasoning fails the check is dropped and never shown. Dropped picks are kept in the Run's record so the Retrospective can score them. Valid picks become dataset columns (number of experts, short reason). |
| R6 | The optimiser may buy only players the owner Accepted or super-liked. Code decides who to sell and how many transfers to make, under the Hit policy. If nobody is accepted, the Plan makes no transfers and the free transfer rolls. |

Hard rules (H1) are applied by code before any query runs, and the LLM cannot override them. A player is excluded from the candidate pool when he is:

- unavailable by FPL status (`i`, `s`, `u`, `n`); for doubtful players see A8,
- unaffordable: price above the bank plus the selling price of the owned player he would replace in that position,
- a 4th player from one club, counting the squad after that sale,
- already owned, apart from bench cards,
- banned by a Conviction bet, a Reject earlier in this Gameweek, or the interpreted Strategy.

Locked players never appear as cards: they are already in the Plan.

### Retrospective and Lessons (round 4)

| # | Decision |
|---|---|
| T1 | The Retrospective has five parts. **Headline:** projected points for that Gameweek only (captain counted, chip rules applied) against actual, plus net points against the no-transfer baseline. **Your team:** each player's projected and actual points, captain and bench calls, transfers in against out, and the best affordable player in the same position that could have been bought instead. **Club and position trends:** for the last 5 Gameweeks, actual against projected, with goals, clean sheets and xG, flagging groups the owner holds that are cold and hot groups the owner lacks. **Cards and experts:** how accepted, rejected and skipped cards scored, and how expert picks did, dropped ones included. **Lessons:** new or updated ones in plain words. The table of every player's projection is removed. On a phone each part is a collapsible section. |
| L1 | *(Selection and switches replaced by L2 to L5 below.)* Lessons are learnt from all players, not only the owner's. After each final Gameweek, projected and actual points are compared per club and position. A Lesson exists only when the group beat, or missed, its projection in at least 3 of the last 5 Gameweeks **and** its underlying numbers agree (xG plus xA for MID and FWD; goals conceded against expected for GK and DEF), so luck alone does not make one. Each Lesson moves Projections by at most ±15%, expires 6 Gameweeks after its newest evidence unless renewed, has an on/off switch, and reads like "Bournemouth MID +10%: above projection in 4 of the last 5 Gameweeks, xG agrees". Residuals are measured against the Projection, which already includes form, so form is not counted twice. Lessons start from the GW1 to GW14 history. |
| T2 | When this ships, every saved Retrospective's numbers are recalculated and its notes rewritten. The owner's Done marks are kept. GW1 to GW13 had no Plan, so they show actual points and trends only. |
| T3 | The LLM writes went well, went wrong and to improve, and every line cites a row from parts 1 to 4. If the LLM fails, code writes the 3 largest findings from those parts, so the notes are never empty. |
| T4 | Expert track records are shown in part 4 only. They do not weight experts automatically. Revisit after about 10 Gameweeks of data. |

### Fewer Lessons (2026-12-10, replaces the selection and on/off parts of L1)

The first version saved 52 Lessons, most at the cap with 3 of 5 Gameweeks of evidence. The owner asked for a few essential takeaways that replace each other, and found the on/off switches unintuitive.

| # | Decision |
|---|---|
| L2 | At least 4 of the last 5 Gameweeks, an effect of at least 5% after shrinking by 50 projected points, and at most 8 Lessons, ranked by the uncapped effect. A club's GK and DEF, or MID and FWD, that agree are one Lesson. |
| L3 | Each final Gameweek replaces the whole set. Only the league evidence and the owner's ignored choices are saved. |
| L4 | Cards under Favour and Avoid, the owner's players first. A card states in words whether it is used and has one button, "Ignore this Lesson" or "Use this Lesson". Ignored cards go to a collapsed group with Undo. There are no switches and no group control. The control for all Lessons stays in Settings, in the same words. This also replaces the Lessons on/off line in [decisions-ui-v0.1](decisions-ui-v0.1.md) and the 3-Gameweek minimum in [decisions-v0.2](decisions-v0.2.md). |
| L5 | An ignored Lesson stays ignored through renewal, absence and merging, and keeps its place among the 8. |

Open for the owner: the [accuracy replay](../evals/lessons-gw6-14.md) did not find that Lessons improve Projections.

## The player dataset (Q1)

One row per player, built by Python from the Run's Snapshot, Lessons and expert views. The LLM receives the column list and their meanings, never the rows themselves. Minimum columns:

- identity: player id, name, club, position, price, ownership %, price change this Gameweek
- availability: FPL status, chance of playing, news present (yes or no)
- projection: projected points for each Horizon Gameweek and their total, and projected gain over the owned player he would replace (same position, best gain)
- recent form: points, minutes, starts, xG, xA, and goals conceded or xGC for each of the last 5 Gameweeks, plus their totals
- fixtures: opponent, home or away, and difficulty for each Horizon Gameweek, plus a fixture-run score
- club context: the club's goals for and against and its clean-sheet rate over the last 5 Gameweeks
- Lessons: the Lesson factor applied to this player and its sentence
- experts: number of independent experts backing him, a short summary of their reasons, and the newest source date
- owned (yes or no), and for owned players whether he is in the starting XI

Owned players are in the dataset so queries can compare a candidate with the player he would replace.

## LLM calls per Run

The per-Run call cap stays 12: Strategy interpretation (1), research (1, plus 1 retry), query rounds (up to 3), card selection and reasons (1), Plan explanation (1), leaving room for grounding retries. Hitting the cap uses the R4 fallback.

## Assumptions

- A1. Research runs once per Run and is stored with it. The owner can press **Refresh expert views**, and the scheduled recheck refreshes them; either reruns curation and marks Swipes and later stages stale.
- A2. Bench cards (owned bench players worth starting) count inside the 10.
- A3. Skip now means "not bought this Gameweek", because only Accepted and super-liked players can be bought (R6). The glossary changes to say so.
- A4. With a Wildcard or Free Hit in the Plan, R6 is lifted: the optimiser may buy from the whole candidate pool, and accepted cards keep their small preference. Rebuilding a squad from 10 cards is not possible.
- A5. If an accepted player becomes unavailable or unaffordable at the live refetch before Approval or Apply, he is dropped from the Plan with a notice, and the Plan is rechecked as today.
- A6. "Independent" experts means different publishers or authors. Repeats of one article count once.
- A7. The Strategy text goes to the curation step as well as to the planning rules, so it shapes the queries (for example, a differential Strategy favours low ownership).
- A8. A doubtful player (status `d`) stays in the pool only when FPL gives a chance of playing of at least 75%.
- A9. Each Run logs both the curated cards and the code top 8 to the shadow log (ADR 0004 amendment), so later reports can compare curation with the fallback.

## Tickets

Integration branch: `integration/card-curation`.

| Issue | Ticket | Blocked by |
|---|---|---|
| #193 | Retrospective shows correct Gameweek numbers and recalculates saved reports | none |
| #194 | Club and position Lessons learnt from all players | none |
| #195 | Player dataset, candidate pool and code-picked Shortlist cards | none |
| #196 | Only accepted players can be bought | none |
| #197 | LLM picks the Shortlist cards through queries over the Player dataset | #195 |
| #198 | Expert views from web search, kept only when their reasoning holds | #195 |
| #199 | Retrospective reviews your team and club and position trends | #193 |
| #200 | Retrospective scores the Shortlist cards and the experts | #197, #198, #199 |

Order: #193 to #196 can start at once; then #197, #198 and #199 in parallel; then #200.
