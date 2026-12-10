# Do Lessons make Projections more accurate? GW6 to GW14

**No, not on this evidence.** The first Lesson rule made Projections slightly worse. The current rule does much less harm, but it does not beat using no Lessons.

```sh
cd evals && uv run fpl-eval --data-dir /path/to/copied/data lessons
```

## Method

Each Gameweek's Projections are rebuilt by the deterministic history replay from information available before its Deadline. Its Lessons come from earlier Gameweeks only. Both are compared with final points for every player projected above 0. Scoring starts at GW6, the first with a full five-Gameweek window, which leaves 9 Gameweeks and 3,410 player-Gameweeks. No LLM calls.

RMSE is the main measure, because a Projection is an expected value. MAE rewards any cut, since most players score below their average. "t" is the mean change in squared error per Gameweek over its standard error: below 0 is better, and between -2 and 2 is not distinguishable from chance.

## Result

The current rule needs 4 of 5 Gameweeks, shrinks by 50 points, needs a 5% effect and keeps at most 8 Lessons. The rows below the control change one of those values at a time.

| Rule | Groups per GW | Affected players | RMSE none → rule | MAE none → rule | Overall RMSE | Worse GWs | t |
|---|---:|---:|---|---|---|---:|---:|
| First rule | 32.9 | 1467 of 3410 | 2.989 → 3.027 (+1.3%) | 2.102 → 2.089 (-0.6%) | 2.799 → 2.817 (+0.6%) | 6 of 9 | 1.58 |
| First rule, Favour only | 11.2 | 549 of 3410 | 2.886 → 3.046 (+5.5%) | 2.117 → 2.295 (+8.4%) | 2.799 → 2.826 (+1.0%) | 9 of 9 | 3.68 |
| First rule, Avoid only | 21.7 | 918 of 3410 | 3.048 → 3.016 (-1.0%) | 2.093 → 1.966 (-6.1%) | 2.799 → 2.790 (-0.3%) | 3 of 9 | -1.44 |
| **Current rule** | 5.1 | 239 of 3410 | 2.681 → 2.688 (+0.3%) | 1.980 → 1.921 (-3.0%) | 2.799 → 2.800 (+0.0%) | 3 of 9 | 0.14 |
| Current rule, Favour only | 1.2 | 66 of 3410 | 2.751 → 2.970 (+8.0%) | 2.030 → 2.196 (+8.2%) | 2.799 → 2.803 (+0.1%) | 4 of 9 | 1.4 |
| Current rule, Avoid only | 3.9 | 173 of 3410 | 2.653 → 2.572 (-3.1%) | 1.961 → 1.817 (-7.3%) | 2.799 → 2.795 (-0.1%) | 1 of 9 | -2.45 |
| Control: 8% off everyone | 80.0 | 3410 of 3410 | 2.799 → 2.751 (-1.7%) | 2.019 → 1.936 (-4.1%) | 2.799 → 2.751 (-1.7%) | 0 of 9 | -17.02 |
| 3 of 5 Gameweeks | 10.4 | 448 of 3410 | 2.812 → 2.866 (+1.9%) | 1.990 → 1.977 (-0.7%) | 2.799 → 2.806 (+0.3%) | 7 of 9 | 2.73 |
| 4 of 5 Gameweeks | 5.1 | 239 of 3410 | 2.681 → 2.688 (+0.3%) | 1.980 → 1.921 (-3.0%) | 2.799 → 2.800 (+0.0%) | 3 of 9 | 0.14 |
| 5 of 5 Gameweeks | 0.8 | 47 of 3410 | 2.586 → 2.463 (-4.8%) | 1.961 → 1.846 (-5.9%) | 2.799 → 2.798 (-0.0%) | 2 of 9 | -1.4 |
| shrink by 0 points | 5.2 | 243 of 3410 | 2.684 → 2.678 (-0.2%) | 1.988 → 1.916 (-3.6%) | 2.799 → 2.799 (+0.0%) | 3 of 9 | -0.13 |
| shrink by 25 points | 5.1 | 239 of 3410 | 2.681 → 2.684 (+0.1%) | 1.980 → 1.916 (-3.2%) | 2.799 → 2.799 (+0.0%) | 3 of 9 | 0.06 |
| shrink by 100 points | 4.8 | 223 of 3410 | 2.716 → 2.730 (+0.5%) | 2.005 → 1.954 (-2.5%) | 2.799 → 2.800 (+0.0%) | 3 of 9 | 0.27 |
| at least 0% effect | 5.3 | 246 of 3410 | 2.681 → 2.686 (+0.2%) | 1.993 → 1.935 (-2.9%) | 2.799 → 2.799 (+0.0%) | 3 of 9 | 0.11 |
| at least 10% effect | 4.1 | 184 of 3410 | 2.708 → 2.739 (+1.1%) | 1.991 → 1.942 (-2.5%) | 2.799 → 2.801 (+0.1%) | 3 of 9 | 0.55 |
| at most 4 Lessons | 3.8 | 171 of 3410 | 2.650 → 2.681 (+1.2%) | 1.940 → 1.912 (-1.4%) | 2.799 → 2.801 (+0.1%) | 3 of 9 | 0.48 |
| at most 12 Lessons | 5.1 | 239 of 3410 | 2.681 → 2.688 (+0.3%) | 1.980 → 1.921 (-3.0%) | 2.799 → 2.800 (+0.0%) | 3 of 9 | 0.14 |

## What it shows

- **The first rule hurt.** RMSE for affected players rose 1.3%, and 43% of players were affected.
- **The current rule is neutral.** RMSE for affected players is 0.3% higher (t 0.14) and the overall error does not move. MAE is 3.0% lower, which mostly reflects cutting Projections.
- **Favour Lessons hurt under both rules.** Under the first rule they were worse in all 9 Gameweeks. The likely reason is that the Projection already gives recent form a 40% weight, so raising a group in form counts it twice. The current rule's sample is small (66 player-Gameweeks).
- **Avoid Lessons look useful, but be careful.** They lower RMSE by 3.1%. Part of that is a general fault: replayed Projections run about 8% too high for everyone, so any cut helps. The control, which takes 8% off every player and knows nothing about clubs, improves overall error far more than any Lesson rule.

## Thresholds

The values are round and were not tuned to the best row. Going from 3 to 4 supporting Gameweeks removes most of the harm. Requiring all 5 scores better, but on 47 player-Gameweeks and with a Lesson in fewer than one group per Gameweek. The result barely changes with the shrinkage (RMSE -0.2% to +0.5%) or the minimum effect (+0.2% to +1.1%). The limit of 8 was never reached in these Gameweeks.

## Limits

Nine Gameweeks of one season. The Gameweeks overlap in evidence, so they are not independent. Availability is estimated from earlier appearances (ADR 0004). Only the next Gameweek is scored, not a whole Horizon. The Favour and Avoid split was looked at after the fact, so it is a lead to test on later Gameweeks, not a proven rule.
