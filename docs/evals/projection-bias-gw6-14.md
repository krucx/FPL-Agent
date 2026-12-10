# Are Projections too high? GW6 to GW14

**Yes, and the cause was one mistake, now fixed.** With "minutes from starts" on, a Projection counted appearance points twice: 4 points for 60 minutes or more and 2 for fewer, where FPL pays 2 and 1. Projections ran 18% above actual points. With the points counted once they run 2% above, and nothing was tuned to get there.

```sh
cd evals
uv run fpl-eval --data-dir /path/to/copied/data projections                      # the owner's live settings
uv run fpl-eval --data-dir /path/to/copied/data projections --no-club-strength
uv run fpl-eval --data-dir /path/to/copied/data projections --prior
uv run fpl-eval --data-dir /path/to/copied/data projections --gameweeks 2-5
uv run fpl-eval --data-dir /path/to/copied/data compare appearance-paid-twice live --team-id N --gameweeks 2-14 [--preset default]
```

## Method

Each Gameweek's Projections are rebuilt from what was known before its Deadline and compared with the final points of every player projected above 0: 9 Gameweeks, 3,408 player-Gameweeks, no LLM calls. The settings are the owner's live ones: minutes from starts on, club strength on at 0.5, and no early-season prior (see "Also found"). "Before" restores the mistake; "after" is the fixed code. Bias % is against actual points.

**The replay itself was corrected first.** It averaged points per game over every club match and form over the last 3. FPL averages points per game over the matches *played* and form over the club's matches of the last 30 days. Those definitions reproduce FPL's own figures for all 464 players in the saved GW14 Snapshot and all 466 in GW15; the old ones matched fewer than a quarter. The old replay therefore understated the bias: 13%, against 18% when corrected. The "8%" in [the Lessons report](lessons-gw6-14.md) was the size of the cut it tried, not the measured bias.

## Is it real?

Yes. It is not caused by the replay guessing who was available.

- **Minutes are right.** Expected minutes total 1.3% below actual minutes. Projected points per expected minute were 20% too high before and are 3% too high after.
- **Real data shows the same.** GW14 is the only finished Gameweek with a saved Snapshot, which has FPL's own injury status. Today's code on it was 16.6% too high before and 0.4% after (406 players, RMSE 2.824 → 2.775). Only 16 players the replay thought might play were really out, worth 2.5% of its projected points.
- **The saved Runs date it.** The two GW14 Runs were made before minutes from starts existed, and were 0.6% and 2.7% too *low*. The bias arrived with that setting (#144).

That is one Gameweek of live evidence. The 23 rows in `shadow-signals.jsonl` and the other saved Runs are for GW15, which has not been played.

| Players | N | Actual | Bias before | Bias after | RMSE | MAE |
|---|---:|---:|---:|---:|---|---|
| **All** | 3408 | 2.32 | +0.42 (+18.2%) | **+0.04 (+1.6%)** | 2.840 → 2.780 | 2.065 → 1.923 |
| Played | 2632 | 3.00 | +0.12 (+4.1%) | -0.31 (-10.4%) | 3.048 → 3.023 | 2.249 → 2.129 |
| Played 60+ | 1809 | 3.83 | -0.24 (-6.4%) | -0.73 (-19.2%) | 3.344 → 3.370 | 2.544 → 2.469 |
| GK | 193 | 3.20 | +0.54 (+16.7%) | -0.01 (-0.4%) | 2.876 → 2.819 | 2.345 → 2.170 |
| DEF | 1163 | 2.29 | +0.52 (+22.7%) | +0.13 (+5.5%) | 2.907 → 2.830 | 2.209 → 2.078 |
| MID | 1668 | 2.19 | +0.38 (+17.2%) | +0.01 (+0.6%) | 2.737 → 2.681 | 1.918 → 1.771 |
| FWD | 384 | 2.51 | +0.26 (+10.4%) | -0.11 (-4.2%) | 3.045 → 3.016 | 2.128 → 1.987 |

"Played" and "Played 60+" should be negative. A Projection includes the chance of not playing, and these rows keep only the players who did. The small bias before for those who played was two errors cancelling.

With club strength off, the bias is +17.7% before and +1.2% after (RMSE 2.836 → 2.776). With the early-season prior on, it is +17.7% and +1.0% (2.804 → 2.747).

## Where it was

Each term at full weight, against the points it stands for:

| Term | Weight | Actual | Before | After |
|---|---:|---:|---:|---:|
| Form | 0.4 | 2.32 | 2.33 | 2.33 |
| Points per game | 0.3 | 2.32 | 2.59 | 2.59 |
| **Appearance** | 0.3 | 1.30 | **2.57** | 1.28 |
| Goals and assists | 0.3 | 0.50 | 0.50 | 0.50 |
| Clean sheets | 0.3 | 0.36 | 0.37 | 0.37 |
| Bonus (no term) | — | 0.17 | — | — |
| Saves, defending, cards, goals conceded (no term) | — | -0.01 | — | — |

Bonus reaches a Projection only through form and points per game. Points per game is a little high because it ignores matches missed; the missing bonus roughly offsets that.

| Split | Group | N | Bias before | Bias after |
|---|---|---:|---:|---:|
| Projected points (before) | under 2 | 1320 | -0.32 | -0.50 |
| | 2 to 3 | 606 | +0.31 | -0.12 |
| | 3 to 4 | 663 | +0.55 | +0.03 |
| | 4 to 5 | 438 | +1.20 | +0.64 |
| | 5 or more | 381 | +2.07 | +1.48 |
| Price | under £5.0m | 1298 | +0.33 | -0.03 |
| | £5.0m to £7.4m | 1972 | +0.44 | +0.04 |
| | £7.5m or more | 138 | +1.06 | +0.55 |
| Expected minutes | under 30 | 1128 | -0.18 | -0.33 |
| | 30 to 59 | 727 | +0.30 | -0.06 |
| | 60 to 79 | 591 | +0.95 | +0.42 |
| | 80 or more | 962 | +0.90 | +0.31 |
| Venue | home | 1707 | +0.45 | +0.04 |
| | away | 1701 | +0.39 | +0.03 |
| Fixture difficulty | 2 | 974 | +0.42 | +0.01 |
| | 3 | 1412 | +0.32 | -0.06 |
| | 4 | 877 | +0.57 | +0.20 |
| | 5 | 145 | +0.51 | +0.17 |

**What remains is spread, not level.** The highest Projections are still too high and the lowest too low, because 70% of a Projection is recent form and points per game, taken at face value. Fixing that means changing how the model weighs a small sample, so it is left for a separate decision.

## Does it hold out of sample?

The fix has no fitted value: the 1 and 2 points come from FPL's scoring. Squared error is lower in all 9 Gameweeks (t -11.3).

| Gameweeks | Bias before | Bias after | RMSE |
|---|---:|---:|---|
| 2 to 5 (outside the Lessons replay) | +14.7% | +1.9% | 3.111 → 3.077 |
| 6 to 9 | +20.0% | +3.3% | 2.813 → 2.748 |
| 10 to 14 | +16.8% | +0.3% | 2.861 → 2.805 |

Fitting the appearance payment with one Gameweek left out at a time gives 0.87 to 0.95 times FPL's points. The old code paid 2 times.

**No flat cut was added.** On the old Projections, 8% off everyone gives the same RMSE as the fix (2.779) but leaves them 8.8% too high. On the fixed ones, a cut chosen on the other Gameweeks (13% to 15%) lowers RMSE by another 1.0%, but leaves them 12.6% too low. It only hides the spread problem above.

## Effect on decisions

Season replay, GW2 to GW14, the owner's squad each Gameweek:

| Preferences | Net points | Transfers | Hits | Captain changed | Transfers changed |
|---|---|---|---|---:|---:|
| The owner's | 663 → 663 | 40 → 40 | 4 → 4 | 1 of 13 | 0 of 13 |
| Product defaults | 610 → 610 | 47 → 47 | 11 → 11 | 1 of 13 | 0 of 13 |
| Aggressive Hits | 521 → 515 | 60 → 60 | 24 → 24 | 1 of 13 | 2 of 13 |

**Decisions barely move.** Two regular starters lose the same 0.6 points a match, so the gap between them stays. Only a starter replacing a substitute or a doubt looks less valuable than before, by about 0.3 to 0.6 points a match. The 6 points under Aggressive Hits are one Gameweek, which is noise.

**The margins still make sense, so none was changed.** Before and after the fix, a higher Hit margin never scored less, and keeping the evidence margin always scored more. After the fix, with product defaults and at most 2 Hits (`replay_from_fpl` with these `Preferences`):

| Hit margin | With evidence margin | Without |
|---:|---|---|
| 0 | 517 points, 23 Hits | 515 points, 25 Hits |
| 1 | 520 points, 22 Hits | 515 points, 24 Hits |
| 3 (default) | 562 points, 14 Hits | 520 points, 22 Hits |
| 6 (the owner's) | 582 points, 8 Hits | 575 points, 10 Hits |

A free transfer value of 1 or 2 gave the same Plans. The margins guard against the high top Projections described above, so do not lower them because the average is now right.

## Effect on what is saved

- **Runs, the GW15 Plan and earlier reports are unchanged.** GW15 is already applied. On its saved Snapshot the old and new code choose the same transfers, XI and captain. The review page recalculates points, so it would show a total about 14 points lower over the two-Gameweek Horizon.
- **Lesson evidence** saved for GW3 to GW13 was measured against the high Projections, so it leans towards Avoid. It is not rewritten. New Gameweeks are measured against the fixed Projections, and the old rows leave the five-Gameweek window after GW18. Rebuilt with the fix, today's four Avoid Lessons become three: Ipswich forwards drops out and Arsenal narrows from goalkeeper and defence to goalkeeper. The owner has Lessons switched off.
- **The Lessons conclusion stands.** Rerun on the fixed replay, the current rule is still no better than no Lessons (RMSE for affected players +1.9%, t 0.65). Avoid Lessons lose much of their apparent value (t -2.45 → -1.21): part of it was this mistake.

## Also found

- **The season replay could not buy anyone** since #204, when Plans became limited to accepted cards: nobody swipes in a replay. It again uses the whole candidate pool, as its documentation says.
- **Live Runs never load the early-season prior**, although its setting is on by default: the app passes its own Snapshot source, and `WorkflowService` then skips the prior. Not changed here.
- **Club strength does nothing by itself this season.** FPL publishes 0 for every attack and defence rating, so the setting only halves the effect of fixture difficulty. Not changed here.

## Limits

Nine Gameweeks of one season, one squad, and one Gameweek of real pre-Deadline data. Availability in the replay is estimated (ADR 0004). Fixture difficulty is today's. Only the next Gameweek's points are scored, not the whole Horizon. The replay may use every candidate, while a live Run buys only accepted cards.
