# The early-season prior in live Runs (December 10, 2026)

Live Runs never loaded the [early-season prior](../GLOSSARY.md#early-season-prior) although its
setting was on by default: the app passes its own Snapshot source, and `WorkflowService` only
built the prior's fetcher when it was given none. The app now builds it whenever it reads FPL
itself. A caller that passes its own Snapshot still makes no requests.

Measured with that fix on a private copy of the app data, at the Gameweek 15 Snapshot (14
Gameweeks finished). Public FPL reads only, no LLM calls.

## Fetch

| | Time | Players with a prior | Unread |
|---|---:|---:|---:|
| Cold (one request a second) | 101.6 s | 102 | 0 |
| Warm (from `data/prior-cache/2026/`) | under 0.1 s | 102 | 0 |

The cold fetch happens in the first Run of a season, inside the Data stage and its progress
card. No page read fetches anything.

## How far Projections move (the 102 players)

| | Mean change | Mean size of change | Largest up | Largest down | Moved over 0.5 |
|---|---:|---:|---:|---:|---:|
| Gameweek 15 | +0.11 | 0.39 | +2.6 | -0.85 | 24 |
| Whole Horizon | +0.52 | 1.96 | +11.35 | -3.96 | 82 |

## Accuracy

`fpl-eval projections` against the same command with `--prior`, Gameweeks 6 to 14, 3,408
player-Gameweeks, current code:

| | Bias | RMSE | MAE |
|---|---:|---:|---:|
| Without | +1.6% | 2.780 | 1.923 |
| With | +1.0% | 2.747 | 1.913 |

RMSE of players projected 5 or more falls from 3.901 to 3.842 (that group differs between the
two). Players who played 60 minutes or more are under-projected slightly more (-19.2% to
-20.3%).

The replay estimates availability from who played, so the prior was also applied to the saved
Gameweek 14 Snapshot, which has FPL's own pre-Deadline status, and compared with that
Gameweek's points:

| Players | N | Bias | RMSE | MAE |
|---|---:|---|---|---|
| All | 407 | -0.06 → -0.03 | 2.789 → 2.773 | 1.901 → 1.917 |
| With a prior | 100 | +0.48 → +0.62 | 3.307 → 3.250 | 2.591 → 2.656 |
| With a prior, under 450 minutes this season | 13 | -0.49 → +0.55 | 3.384 → 3.227 | 1.749 → 2.247 |

## Weakness: priors from very few minutes

The prior takes any previous season with a minute played at its full rates, and a player's
weight on it falls with their own minutes this season, not with matches played. So:

- a high rate from a few hundred minutes or less is kept almost whole. One player with 90
  minutes last season goes from 5.2 to 14.5 over the Horizon, another from 11.4 to 19.2;
- a player with no minutes this season keeps last season's share of minutes. A backup
  goalkeeper goes from 0 to 2.6 in Gameweek 15 and 11.3 over the Horizon.

This is not changed here; it is how the prior has been defined since #132. A minimum number of
previous-season minutes, and weighting by the club's matches played, are the things to test.
