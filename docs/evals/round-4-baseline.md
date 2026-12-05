# Round 4 replay baseline (#129)

The reference for every round-4 change: the current code, replayed with no LLM calls on the point-in-time replay. A change stays only if `fpl-eval compare baseline <variant>` shows it helps or is neutral on the same Gameweeks.

## How it was run

```sh
cd evals && uv run fpl-eval --data-dir /path/to/copied/data compare baseline blind \
  --team-id 6309720 --output ../docs/evals/round-4-baseline-vs-blind.json
```

Run on 2026-12-06 against a copy of the owner's data. Raw rows: [round-4-baseline.json](round-4-baseline.json) (baseline) and [round-4-baseline-vs-blind.json](round-4-baseline-vs-blind.json) (both variants and the paired comparison).

What changed from the round-3 replay ([deterministic-gw1-13.json](deterministic-gw1-13.json)): availability and minutes are estimated from earlier Gameweeks only, Gameweeks from the replayed one on are no longer marked finished, and the replay offers every player (the optimiser keeps its top 25 per position, as in a live Run) instead of 4 per position. See [the evals README](../../evals/README.md#season-replay-and-paired-comparison-no-llm-calls).

Gameweeks replayed: 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13. Skipped: GW1 (ValueError: Gameweek 1 has no prior squad in current-season FPL history). **GW14 is pending:** FPL had not marked it finished on 2026-12-06; the same command includes it once it is final.

## Results by Gameweek

| GW | Agent | Round-3 replay | Owner actual | Alpha vs owner | Keep team | Alpha vs keep | Captain | Hits | Transfers |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 2 | 54 | 54 | 70 | -16 | 88 | -34 | 0 | -4 | -7 |
| 3 | 55 | 55 | 75 | -20 | 55 | +0 | 3 | -4 | +4 |
| 4 | 52 | 52 | 65 | -13 | 83 | -31 | 1 | -4 | -2 |
| 5 | 56 | 56 | 55 | +1 | 55 | +1 | 5 | -4 | +20 |
| 6 | 46 | 48 | 69 | -23 | 54 | -8 | 6 | -4 | +5 |
| 7 | 66 | 61 | 71 | -5 | 80 | -14 | 5 | 0 | +3 |
| 8 | 36 | 36 | 52 | -16 | 38 | -2 | 8 | 0 | +0 |
| 9 | 59 | 59 | 44 | +15 | 44 | +15 | 2 | 0 | +16 |
| 10 | 73 | 78 | 49 | +24 | 49 | +24 | 8 | 0 | +13 |
| 11 | 31 | 37 | 35 | -4 | 32 | -1 | 2 | 0 | -5 |
| 12 | 37 | 43 | 56 | -19 | 59 | -22 | 2 | 0 | -7 |
| 13 | 47 | 47 | 48 | -1 | 42 | +5 | 10 | 0 | -2 |

## Summary

- Agent points: **612** over 12 Gameweeks (round-3 replay: 626).
- Alpha vs owner actual: mean **-6.42**, standard error 4.19 (N=12). Early (GW2-8): mean -13.14, standard error 3.19. Later (GW9-13): mean +3.00, standard error 7.53.
- Alpha vs owner plan: mean -7.17, standard error 4.47. Alpha vs keep team: mean -5.58, standard error 5.01.
- Hit weeks: **5** (GW2, GW3, GW4, GW5, GW6), -20 points in total. Counted from the rows; the round-3 report's text said four.
- Source errors: 0. LLM calls: 0.
- Paired check, `blind` (everyone fully available, the round-3 assumption) minus `baseline`: mean difference +0.00, standard error 0.00, N=12. The availability estimate changes projections but no decision (the same XI, captain and transfers every Gameweek): the players it marks doubtful are mostly ones who were not getting minutes, whom the projection already scores near zero. It matters once a variant uses minutes or availability more strongly (W4).

Alpha is realised points, not a causal estimate. Fixture difficulty ratings, club strength ratings and rescheduled fixtures are today's values, and FPL's injury news cannot be replayed.
