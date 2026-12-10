# Are high Projections too high? GW2 to GW14

**Yes, and pulling form and points per game towards an average fixes part of it. The change is on.** On Gameweeks it was not chosen on, error fell in 6 of 6 with last season's prior off and 5 of 6 with it on (4 of 6 with [the prior's new rule](#what-depends-on-the-prior)). Replayed Plans need fewer Hits and score about the same or more. Thirteen Gameweeks are enough to show the gain in accuracy, but not a gain in points.

```sh
cd evals
uv run fpl-eval --data-dir /path/to/copied/data spread [--prior]
uv run fpl-eval --data-dir /path/to/copied/data compare form-at-face-value live --team-id N --gameweeks 2-14 [--preset default]
uv run fpl-eval --data-dir /path/to/copied/data compare form-at-face-value-prior round-four-combined --team-id N --gameweeks 2-14 [--preset default]
```

## What changed

Form and points per game are averages of a few matches. Each now has 10 average matches added to the ones behind it:

`(matches × figure + 10 × average) / (matches + 10)`

- **Average** is what players of the same position and price score per 90 minutes this season, times the share of 90 minutes the player is expected to get.
- **Matches** are those played for points per game, and the club's matches of the last 30 days for form.

A player with 8 points per game after 14 matches, where the average is 5, counts as 6.75. After 3 matches he would count as 5.7. Last season's prior is blended in afterwards, as before. The weights of form, points per game and the model are unchanged.

## What was tested

Four candidates with one value each, committed with their values and the pass rule before any result was seen:

| Candidate | Value tried |
|---|---|
| Less form | form's weight 0.3, 0.2, 0.1 or 0, the rest going to points per game |
| More model | the weight of minutes, xG, xA and clean sheets 0.4 to 0.7 |
| **Pull to average** | 2, 5, 10 or 20 average matches |
| Less form, and pull | form's weight 0.2, then the same pull |

The method is that of [the bias report](projection-bias-gw6-14.md), with the owner's live settings, every player projected above 0, and 4,843 player-Gameweeks. "Before" is the code after #217.

## Accuracy out of sample

Values chosen on GW2 to GW8, scored on GW9 to GW14:

| Projection | Prior | RMSE | MAE | Bias | Slope | Slope, likely starters | Gameweeks better |
|---|---|---:|---:|---:|---:|---:|---|
| Before | off | 2.733 | 1.888 | +0.02 | 0.66 | 0.55 | |
| Less form 0.1 | off | 2.720 | 1.913 | +0.10 | 0.70 | 0.58 | 4 of 6 |
| More model 0.7 | off | 2.695 | 1.842 | -0.09 | 0.74 | 0.72 | 6 of 6 |
| Pull 20 | off | 2.686 | 1.851 | -0.06 | 0.74 | 1.01 | 6 of 6 |
| Less form, and pull 20 | off | 2.685 | 1.853 | -0.05 | 0.74 | 0.99 | 6 of 6 |
| **Pull 10 (in the app)** | off | 2.685 | 1.850 | -0.05 | 0.74 | 0.95 | 6 of 6 (t -3.5) |
| Before | on | 2.726 | 1.896 | +0.02 | 0.68 | 0.61 | |
| Less form 0.2 | on | 2.718 | 1.915 | +0.08 | 0.70 | 0.63 | 5 of 6 |
| More model 0.7 | on | 2.691 | 1.841 | -0.10 | 0.77 | 0.78 | 6 of 6 |
| Pull 5 | on | 2.697 | 1.872 | -0.01 | 0.72 | 0.83 | 5 of 6 |
| Less form, and pull 5 | on | 2.695 | 1.878 | +0.01 | 0.73 | 0.82 | 5 of 6 |
| **Pull 10 (in the app)** | on | 2.693 | 1.870 | -0.02 | 0.73 | 0.89 | 5 of 6 (t -2.5) |

Slope is the actual points gained per projected point. 1 is right; below 1 means the spread is too wide. Likely starters are expected to play 60 minutes or more.

Leaving one Gameweek out at a time, the pull is better in 13 of 13 with the prior off (RMSE 2.871 → 2.730) and 12 of 13 with it on (2.790 → 2.739). It always chooses 5, 10 or 20.

The saved GW14 Snapshot, the only finished Gameweek with FPL's own injury status, agrees: RMSE 2.775 → 2.730 for 406 players.

**The value hardly matters.** Over all Gameweeks, RMSE is:

| Average matches | 0 | 2 | 5 | 10 | 20 | 40 | 100 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Prior off | 2.871 | 2.759 | 2.737 | 2.730 | 2.729 | 2.730 | 2.731 |
| Prior on | 2.790 | 2.749 | 2.736 | 2.736 | 2.737 | 2.737 | 2.738 |

40 and 100 were added afterwards, to check the edge. 10 was picked as the middle: the earlier Gameweeks chose 20 with the prior off and 5 with it on, and 10 is within 0.004 of the best pull in every test.

**Why not the others.** "More model" is as accurate with the prior on, but its best value is the last one tried, it leaves Projections low (by 0.08 to 0.14) because the model has no bonus points, and it narrows the spread of likely starters less. "Less form, and pull" adds a second change for 0.002 RMSE. "Less form" does little.

## Where the bias is now

GW9 to GW14. Each Projection is banded by itself, so no player is in a band because of another Projection's luck:

| Players | Prior off: before | After | Prior on: before | After |
|---|---:|---:|---:|---:|
| Projected under 2 | -0.45 (N 1013) | -0.47 (N 978) | -0.43 (N 983) | -0.45 (N 951) |
| 2 to 3 | -0.07 (N 533) | +0.11 (N 478) | -0.03 (N 520) | +0.12 (N 466) |
| 3 to 4 | +0.57 (N 358) | +0.38 (N 521) | +0.56 (N 409) | +0.34 (N 539) |
| 4 to 5 | +0.64 (N 234) | +0.25 (N 227) | +0.64 (N 244) | +0.37 (N 251) |
| **5 or more** | **+1.49** (N 119) | **+0.51** (N 53) | **+1.10** (N 101) | **+1.15** (N 50) |
| GK | -0.02 | -0.06 | +0.04 | -0.00 |
| DEF | +0.13 | +0.08 | +0.08 | +0.07 |
| MID | -0.03 | -0.10 | -0.05 | -0.10 |
| FWD | -0.09 | -0.24 | +0.17 | +0.06 |
| Likely starters, £7.5m or more | +0.58 (N 62) | +0.71 (N 62) | +0.57 (N 62) | +0.81 (N 62) |

Two things are not fixed:

- **Projections under 2 are still about 0.45 too low.** These are mostly substitutes and doubts, where minutes matter more than form.
- **With the prior on, the few Projections of 5 or more are still about 1.1 too high.** Half as many players are there now. About half of what is left is the prior itself: see "What depends on the prior".

## Effect on decisions

Season replay, GW2 to GW14, the owner's squad each Gameweek. Before → after:

| Preferences | Prior | Net points | Difference per Gameweek | GW9 on | Transfers | Hits | Captain's points |
|---|---|---|---:|---|---|---|---|
| The owner's | off | 663 → 656 | -0.5 (SE 1.9) | 277 → 286 | 40 → 37 | 4 → 2 | 60 → 57 |
| The owner's | on | 682 → 704 | +1.7 (SE 2.6) | 277 → 276 | 37 → 36 | 1 → 0 | 65 → 61 |
| Product defaults | off | 610 → 644 | +2.6 (SE 2.3) | 253 → 276 | 47 → 38 | 11 → 2 | 46 → 57 |
| Product defaults | on | 679 → 687 | +0.6 (SE 2.8) | 273 → 281 | 36 → 36 | 0 → 0 | 67 → 62 |

No line is a clear change on its own. Three of the four totals are higher.

- **Rank order among likely starters improves:** 0.217 → 0.240 with the prior off and 0.209 → 0.218 with it on (GW9 on).
- **Captains: no evidence either way.** The captain changes in 7 to 10 of 13 Gameweeks, for -5 to +11 points in all with a standard error of 9 to 18. From GW9 on it is 0 to +2.
- **Good transfers are not blocked.** The Plans still use 35 or 36 of the 36 free transfers. What disappears are Hits. Over the following four Gameweeks, transfers less Hits earned 185 → 168 and 176 → 161 points with the owner's Preferences, and 49 → 147 and 125 → 135 with the defaults.

**The margins still make sense, so none was changed.** Product defaults with at most 2 Hits, after the change:

| Hit margin | Prior off: with evidence margin | Without | Prior on: with | Without |
|---:|---|---|---|---|
| 0 | 615 points, 8 Hits | 581, 14 | 687, 1 | 651, 12 |
| 1 | 630, 6 | 597, 10 | 687, 1 | 654, 10 |
| 3 (default) | 630, 6 | 615, 7 | 687, 0 | 667, 6 |
| 6 (the owner's) | 671, 3 | 630, 6 | 687, 0 | 687, 0 |

A lower margin never scored more. Projected gains are 25% to 60% smaller, so a fixed margin now stops more Hits, and the Hits it stops were losing points. A free transfer value of 0, 1 or 2 changes at most one transfer.

## One change made after seeing results

A price band needs three players. The average of a thinner band was the whole position, so Haaland (£15.7m) was pulled towards an average forward, and likely starters of £10.0m or more became 1.2 too low (0.65 before). A thin band now takes in the nearest prices instead, and they are 0.67 too low. This was done because the old rule is wrong for the likeliest captains, not for points: accuracy is the same within 0.001, and the owner's replay scored 656 with it against 671 without (prior off), and 704 against 699 (prior on). The same average serves as the prior of a player new to the league.

## Effect on what is saved

- **Runs, the applied GW15 Plan and earlier reports are unchanged.**
- **GW15 Projections** have the same order of size but a lower top: 6 players at 5 or more instead of 16 (6 instead of 11 with the prior on), and a highest of 5.6 instead of 6.6. Wirtz goes from 6.6 to 5.5, Verbruggen 5.7 to 4.7, Haaland 6.0 to 5.6 and Raya 3.7 to 4.1.
- **On the GW15 Snapshot the new code would choose a different Plan:** Haaland as captain instead of Wirtz, and De Cuyper for Guéhi instead of Verbruggen for Raya. Rogers to Wirtz stays. GW15 is applied, so nothing follows from this. The Plan page recalculates points, so it would show the approved team about 9 points lower over the two-Gameweek Horizon.
- **Lesson evidence** already saved is not rewritten, and leaves the five-Gameweek window after GW18. New Gameweeks are measured against the new Projections. Rebuilt from GW2, the same three Avoid Lessons come out before and after: Newcastle forwards, Spurs forwards and Arsenal goalkeepers (the last one weaker, -13% → -9%). Lessons are still no better than no Lessons (RMSE for affected players -0.7%, t -0.3). The owner has them switched off.

## What depends on the prior

Every "prior on" figure above uses the prior as it was on 10 December 2026. PR #218 then loaded it
in live Runs and [changed how it counts](live-prior.md): only last season, 900 minutes of the band
average added to its rates, and its minutes gone by the fifth match. The "prior off" figures are
unaffected. The main "prior on" figures with the new rule, before → after the pull:

| Measure | Old prior | New prior |
|---|---|---|
| RMSE, all 13 Gameweeks | 2.790 → 2.736 | 2.762 → 2.715 |
| RMSE, GW9 to GW14 | 2.726 → 2.693 | 2.705 → 2.684 |
| Gameweeks better, GW9 to GW14 | 5 of 6 | 4 of 6 (t -1.8) |
| Gameweeks better, one left out | 12 of 13 | 11 of 13 |
| Slope, likely starters, GW9 to GW14 | 0.61 → 0.89 | 0.66 → 1.00 |
| Bias of 5 or more, GW9 to GW14 | +1.10 → +1.15 | +0.65 → +0.48 |
| Net points, owner's Preferences | 682 → 704 | 683 → 706 |
| Net points, product defaults | 679 → 687 | 660 → 733 |

- **The conclusion holds:** the pull helps with either prior.
- **The two weaknesses found here are mostly gone.** Few minutes last season are no longer taken
  at face value, and the Projections of 5 or more are no longer 1.1 too high with the prior on.
- **A player new to the league is still pulled twice.** It changes almost nothing (RMSE 2.713
  against 2.715 without it).

The rank order, Hit margin and position figures with the prior on were not rerun.

## Limits

Thirteen Gameweeks of one season, one squad, and one Gameweek of real pre-Deadline data. Availability in the replay is estimated (ADR 0004). Fixture difficulty is today's. Accuracy is scored on the next Gameweek only. The replay may use every candidate, while a live Run buys only accepted cards.
