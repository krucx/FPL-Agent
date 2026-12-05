# FPL-Agent: round 4 decisions (improve points from the GW2-13 eval results)

- **Date:** 2026-12-06
- **Applies to:** the product after round 3 ([v0.3](decisions-polish-v0.3.md)). Where this file differs from it, this file wins. Terms are in [../GLOSSARY.md](../GLOSSARY.md).
- **How this was agreed:** the owner asked to improve the prompts and add any sources the workflow needs, after the evals in [round-3-early-results.md](../evals/round-3-early-results.md). The Product Owner read the report and the code and proposed a plan; the owner answered three questions on 2026-12-06 (D1 to D3). *Assumption* marks a Product Owner default the owner can overrule.

## What the evals showed

| Finding | Evidence |
|---|---|
| The LLM does not change points | Paid runs scored the same points as the no-LLM runs (for example GW2 to GW4: 54, 55, 52). The explain prompt only writes the explanation. Projections and the Hit policy decide the points. |
| Early season is the weak spot | Alpha vs owner: GW2 to GW8 mean -13.6, GW9 to GW13 mean +6.4. Form and points per game rest on one to seven matches and there is no prior. |
| Hits lost points | Five Hit weeks (GW2 to GW6), each -4, no gain. The report says four; its table shows five. |
| The sample is small | Mean -5.25 per Gameweek, N=12, standard error about 4.4: not yet distinguishable from zero. Variants must be compared on the same Gameweeks. |
| The replay is blind | Every player is forced to 100% available, and only 5 candidates per position are visible (a live Run sees 25). It cannot test a minutes or availability input. |
| The judge cannot diagnose | One number, no reason, same model as the generator. Only `explain` is judged. |
| Free FPL fields are unused | `ep_next`, team strength, set-piece and penalty order, `starts`, previous-season `history_past`. |

## Owner decisions

| # | Topic | Decision |
|---|---|---|
| D1 | Priority | Points first (projection and Hit policy), prompts second. |
| D2 | Previous seasons | Reverses the earlier "skip previous seasons" decision, for one use only: FPL's own `history_past` as an early-season prior. No new source. Previous-season data is not used to replay old seasons. |
| D3 | Outside sources | None used in Plans yet. Unused FPL fields are used where they can be replayed; live-only signals (`ep_next`, set pieces, betting odds) are logged in shadow and measured first. |

## Assumptions

- A1. The odds source must be free. The worker proposes it (name, limits, key needed) and the owner confirms before it is wired in.
- A2. The shadow log is a small signal log, not Snapshot collection. ADR 0004 gets a short amendment saying so.
- A3. No new Run-time cost: previous-season history is fetched only for the squad and candidates, then cached (past seasons do not change).
- A4. A change stays only if the paired replay shows it helps or is neutral; otherwise it is reported and left off.

## Tickets

Issues: W1 #129, W2 #130, W3 #132, W4 #133, W5 #131, W6 #135, W7 #134, W8 #136. W1 replay stops being blind; W2 judge explains itself; W3 early-season prior (after W1); W4 minutes and team strength (after W1); W5 shadow log of live-only signals; W6 smarter hits (after W1, W3); W7 prompts v2 (after W2); W8 round 4 eval report (after W3, W4, W6, W7). Order: W1, W2, W5; then W3, W4, W7; then W6; then W8. Tickets are on `integration/polish-4`.
