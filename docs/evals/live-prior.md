# The early-season prior in live Runs (December 11, 2026)

**On top of the [pull to average](projection-spread-gw2-14.md), the prior helps clearly in GW2 to
GW5 and only slightly after. It stays on.** From GW6 the gain is too small to matter, so turning it
off for the rest of this season would lose nothing measurable.

Live Runs never loaded the [early-season prior](../GLOSSARY.md#early-season-prior) although its
setting was on by default: the app passes its own Snapshot source, and `WorkflowService` only
built the prior's fetcher when it was given none. The app now builds it whenever it reads FPL
itself. A caller that passes its own Snapshot still makes no requests.

Everything below is measured on the code with the pull to average, on a private copy of the app
data. Public FPL reads only, no LLM calls.

## The rule

Loading the prior as it was would have made a weakness live. It took any previous season with one
minute played at its full rates, and a player with no minutes this season kept last season's share
of minutes: a backup goalkeeper rose from 0 to 11.3 over the Horizon. Now:

- only **last season** counts (one prior had been 18 points per 90, from 30 minutes in 2014/15);
- its rates have **900 minutes** (ten matches) of the position and price band average added to
  them, so 90 minutes last season are mostly the average and a full season is mostly the player;
- its share of minutes weighs `1 - club matches / 5`, so **from the fifth match only this season
  says who plays**;
- its points count in proportion to the minutes now expected, so no minutes means no points.

A player with no minutes this season therefore projects about 0 from GW6. That includes one back
from a long injury: he stays at 0 until he plays, then gains minutes match by match as the
season's minutes profile picks him up. Before GW1 there is no band average, so only a player with
900 minutes last season has a prior. A player with no history gets the band average, as before.

The season replay and `fpl-eval projections` apply the same function as live Runs.

## Accuracy

`fpl-eval projections` with the owner's live settings, every player projected above 0. "Old" is
the prior as it was; "new" is the rule above. RMSE / MAE / bias:

| Gameweeks | N | No prior | Old prior | New prior |
|---|---:|---|---|---|
| 2 to 5 | 1,440 | 2.794 / 1.942 / -0.00 | 2.805 / 1.949 / +0.01 | **2.756 / 1.884** / -0.14 |
| 6 to 14 | 3,411 | 2.700 / 1.865 / -0.04 | 2.703 / 1.883 / -0.01 | **2.695 / 1.861** / -0.05 |
| 2 to 14 | 4,851 | 2.728 / 1.888 / -0.03 | 2.734 / 1.902 / -0.00 | **2.713 / 1.868** / -0.08 |
| Saved GW14 Snapshot | 406 | 2.730 / 1.838 / -0.11 | 2.742 / 1.881 / -0.05 | **2.723 / 1.830** / -0.11 |

Players under 450 minutes this season:

| Gameweeks | N | No prior | Old prior | New prior |
|---|---:|---|---|---|
| 6 to 14 | 1,828 | 2.369 / 1.434 / -0.25 | 2.370 / 1.453 / -0.20 | 2.366 / 1.433 / -0.25 |
| Saved GW14 Snapshot | 170 | 1.952 / 1.066 / -0.30 | 1.995 / 1.132 / -0.24 | 1.954 / 1.068 / -0.30 |

Against no prior, squared error is lower in 4 of 4 Gameweeks to GW5 (t -2.2), 6 of 9 after
(t -1.8) and 10 of 13 in all (t -2.2). The old prior was better in 5 of 13 (t +0.9). The price of
the new one is a little more under-projection early on.

## Sensitivity

900 minutes and 5 matches are round values, not tuned. RMSE for GW2 to GW14:

| Minutes of band average | 450 | 900 | 1,800 |
|---|---:|---:|---:|
| RMSE | 2.713 | 2.713 | 2.713 |

| Club matches until minutes drop out | 3 | 5 | 8 |
|---|---:|---:|---:|
| RMSE | 2.712 | 2.713 | 2.713 |

Without the band average for a player with no history, RMSE is 2.715. The pull to average already
uses that average, so applying it twice changes almost nothing.

## Season replay

GW2 to GW14, the owner's squad and Preferences, live settings (`live` against
`round-four-combined`):

| | No prior | Old prior | New prior |
|---|---:|---:|---:|
| Net points | 656 | 704 | 706 |
| Transfers | 37 | 36 | 36 |
| Hits | 2 | 0 | 0 |

New against none is +3.8 points a Gameweek (standard error 2.0): +6.4 to GW8 and +0.8 (standard
error 0.8) from GW9. Thirteen Gameweeks do not settle a difference in points.

## Gameweek 15

100 players with a prior. Against no prior, Gameweek 15 Projections change by 0.11 on average
(-0.49 to +0.67) and Horizon totals by 0.57 (-2.31 to +3.24). The ten largest Gameweek 15 moves:

| Player | Minutes 2025/26 | Minutes 2026/27 | GW15 no prior | GW15 with | Horizon no prior | Horizon with |
|---|---:|---:|---:|---:|---:|---:|
| Osula | 805 | 651 | 3.2 | 3.9 | 15.6 | 18.9 |
| Muniz | 987 | 429 | 4.6 | 4.1 | 21.8 | 19.5 |
| Mateta | 2210 | 309 | 3.4 | 2.9 | 15.8 | 13.5 |
| Strand Larsen | 2301 | 712 | 2.8 | 2.4 | 12.9 | 11.2 |
| Gabriel | 2750 | 1260 | 5.1 | 5.4 | 25.0 | 26.4 |
| Emegha | 0 | 230 | 4.2 | 3.9 | 24.9 | 23.3 |
| Belloumi | 0 | 959 | 3.6 | 3.4 | 16.8 | 15.6 |
| B.Fernandes | 3065 | 1170 | 5.0 | 5.2 | 24.4 | 25.6 |
| McBurnie | 0 | 1149 | 4.0 | 3.8 | 18.5 | 17.3 |
| Rudoni | 0 | 1062 | 4.9 | 4.6 | 22.4 | 21.3 |

## Fetch

| | Time | Players with a prior | Unread |
|---|---:|---:|---:|
| Cold (one request a second) | 101.4 s | 102 | 0 |
| Warm (from `data/prior-cache/2026/`) | under 0.1 s | 102 | 0 |

The cold fetch happens in the first Run of a season, inside the Data stage and its progress
card. No page read fetches anything.

## Limits

One season, one squad, and one Gameweek of real pre-Deadline status. Availability in the replay
is estimated (ADR 0004). The band average is of this season so far, so before GW5 it rests on few
matches. A season before last is never used, so a player who missed all of last season starts from
the band average.
