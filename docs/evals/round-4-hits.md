# Round 4: smarter Hits vs baseline and prior (#135)

Paired replay, GW2-13, no LLM calls, the same Snapshots, owner data copy, team 6309720. Raw rows: [round-4-hits.json](round-4-hits.json). Baseline: [round-4-baseline.md](round-4-baseline.md) (612 points). Prior: [round-4-prior.md](round-4-prior.md) (614 points).

```sh
cd evals && uv run fpl-eval --data-dir /path/to/copied/data compare prior prior-hits --team-id 6309720 --gameweeks 2-13
cd evals && uv run fpl-eval --data-dir /path/to/copied/data compare baseline hits --team-id 6309720 --gameweeks 2-13
```

## The rule

A Hit must clear `hit_cost + hit_margin + evidence_margin`, where `evidence_margin = 6.0 × 5 / (5 + finished Gameweeks)`. It uses the same weight as the early-season prior (`prior_weight`), so it is 5.0 after one Gameweek, 3.0 after five, 1.8 after twelve and fades toward 0. The extra points (6.0 at most) are `HIT_EVIDENCE_MARGIN`; nothing is a season constant, the Gameweeks played come from the Snapshot. The Plan's Hit line states it ("margin 3.0 plus 5.0 more because only 1 Gameweek has been played"). Switch: setting `hit_evidence_margin` (default on).

Owners' choices win: `max_hits` is never changed; the owner's explicit margin stays a floor (the extra only adds to it); a preset or strategy that sets its own margin (Aggressive Hits) replaces the extra.

## What the Hit weeks did

The owner's saved Hit policy is margin 6.0, max 1 Hit. "Marginal gain" is the Horizon points the Hit adds over the best Plan with no Hit.

| GW | Baseline Hit? | Marginal gain of the Hit | Bar before | Bar with the rule | Baseline pts | `hits` pts | Difference |
|---:|---|---:|---:|---:|---:|---:|---:|
| 2 | yes | 44.1 | 10.0 | 15.0 | 54 | 54 | +0 |
| 3 | yes | 21.0 | 10.0 | 14.3 | 55 | 55 | +0 |
| 4 | yes | 14.9 | 10.0 | 13.8 | 52 | 52 | +0 |
| 5 | yes | 13.3 | 10.0 | 13.3 | 56 | 56 | +0 |
| 6 | yes | 11.1 | 10.0 | 13.0 | 46 | 71 | **+25** |

With the rule the GW6 Hit is not taken (its projected gain, 11.1, is below the 13.0 bar); GW2-5 Hits still clear it. Hit weeks GW2-6 score 263 before and 288 after. The round-3 report's five Hit weeks lose 20 points to Hits; the rule removes one of them (4 points) and the Plan that replaces it also scores 21 more (a different XI and captain, not caused by the 4 alone).

With the prior on (the current default), the prior had already stopped GW2-6 Hits (none of them clears the owner's bar of 10 under the prior's projections). The one Hit it takes is GW13 (marginal gain 10.3, bar 10.0): with the rule the bar is 11.8 and the Hit is not taken (+12).

## Paired comparison

| Comparison | Mean difference | Standard error | Early GW2-8 (N=7) | Later GW9-13 (N=5) |
|---|---:|---:|---|---|
| `hits` vs `baseline` (no prior) | +2.08 (sum +25) | 2.08 | +3.57, se 3.57 | +0.00, se 0.00 |
| `prior-hits` vs `prior` (current default) | +1.00 (sum +12) | 1.00 | +0.00, se 0.00 | +2.40, se 2.40 |
| `prior-hits` vs `baseline` (612 points) | +1.17 (sum +14) | 2.86 | +2.00, se 4.90 | +0.00, se 1.76 |

Per-Gameweek differences, `prior-hits` minus `prior`: all +0 except GW13 +12. `hits` minus `baseline`: all +0 except GW6 +25. Total agent points: baseline 612, `hits` 637, prior 614, `prior-hits` 626.

Alpha vs keep team: the keep-team score does not depend on the variant, so each Gameweek's alpha-vs-keep difference equals the point difference above (mean and standard error as in the table).

## Verdict

**Helps (not significant; never hurts).** No Gameweek lost points; two gained. The standard errors are as large as the means, so this is one Hit week's worth of evidence, not proof. By A4 (helps or is neutral) the rule stays **on**, behind the `hit_evidence_margin` setting.

Sensitivity of the cap (`HIT_EVIDENCE_MARGIN`, sum of differences over GW2-13): without the prior 2.0 gives +0, 4.0 and 6.0 give +25, 8.0 and 12.0 give +47 (they also drop the GW4-5 Hits); with the prior 2.0 to 12.0 all give +12. 6.0 is a round value in the middle of the plateau; it was not tuned on a finer grid, to avoid fitting five Hit weeks.

Caveats: N=12 and one team; the effect rests on one Gameweek without the prior and one with it. GW14 is not final and is not included. Fixture difficulty, club strength and rescheduled fixtures are today's values in this replay.
