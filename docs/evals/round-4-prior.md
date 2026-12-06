# Round 4: early-season prior vs baseline (#132)

Paired replay, GW2-13, no LLM calls, same Snapshots, `fpl-eval compare baseline prior --team-id 6309720 --gameweeks 2-13`. Raw rows: [round-4-prior-vs-baseline.json](round-4-prior-vs-baseline.json). Baseline: [round-4-baseline.md](round-4-baseline.md) (612 points; reproduced here).

| GW | baseline | prior | difference |
|---:|---:|---:|---:|
| 2 | 54 | 82 | +28 |
| 3 | 55 | 50 | -5 |
| 4 | 52 | 46 | -6 |
| 5 | 56 | 50 | -6 |
| 6 | 46 | 57 | +11 |
| 7 | 66 | 61 | -5 |
| 8 | 36 | 33 | -3 |
| 9 | 59 | 54 | -5 |
| 10 | 73 | 73 | +0 |
| 11 | 31 | 37 | +6 |
| 12 | 37 | 36 | -1 |
| 13 | 47 | 35 | -12 |

- All (N=12): mean difference **+0.17**, standard error **3.07**.
- Early (GW2-8, N=7): mean **+2.00**, standard error 4.90.
- Later (GW9 on, N=5): mean **-2.40**, standard error 2.98.

**Verdict: neutral.** Every interval contains zero; the all-weeks mean is driven by one week (GW2, +28; without it the mean is about -1.0). The prior does not help measurably, and does not hurt. By the A4 rule (helps or is neutral) it stays on, behind the `early_season_prior` setting. Later weeks lean negative, so W6 and the round-4 report should watch it; GW14 is not final and is not included.

Caveats: the replay gives priors to the same players a live Run fetches (squad plus the top 25 per position on the raw projection), using last season's `history_past` as FPL reports it today. Prior strength (5 matches) was not tuned on these Gameweeks.
