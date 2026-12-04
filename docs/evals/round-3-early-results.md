# Round 3 evaluation report (#89)

**Status:** partial. Deterministic replay covers all 12 replayable finished Gameweeks; paid LLM/judge attempts were made for GWs 2–13. The subscription CLI providers returned errors for GWs 10–13 in this full pass. GWs 2–9 scored; GW1 is not replayable because FPL has no previous-season squad.

## Method and reproducibility

The suite replays the 2026–27 finished Gameweeks in dry-run mode against copied owner data. Deterministic fallback produced plans without LLM calls. Paid runs used `explain-v1`, model `sonnet`, judge `eval-judge-v1`, and a 40-call cap for each session. Cost: **subscription CLI, no per-call price**. Full command:

```sh
cd evals && uv run python ../docs/evals/run_deterministic_history.py \
  --team-id 6309720 --data-dir /path/to/copied/data \
  --output ../docs/evals/deterministic-gw1-13.json
```

Paid command per replay:

```sh
cd evals && uv run fpl-eval --data-dir /path/to/copied/data replay \
  --gameweek GW --prompt-name explain --prompt-version explain-v1 \
  --model sonnet --call-cap 40 --judge
```

The raw normalized paid results and per-provider call records are in [paid-results-gw1-13.json](paid-results-gw1-13.json); deterministic rows are in [deterministic-gw1-13.json](deterministic-gw1-13.json).

## Judge results and call counts

| GW | Judge score (`eval-judge-v1`) | Calls | Status | Cost |
|---:|---:|---:|---|---|
| 1 | — | 0 | skipped | subscription CLI, no per-call price |
| 2 | 0.72 | 2 | scored | subscription CLI, no per-call price |
| 3 | 0.55 | 2 | scored | subscription CLI, no per-call price |
| 4 | 0.6 | 2 | scored | subscription CLI, no per-call price |
| 5 | 0.55 | 2 | scored | subscription CLI, no per-call price |
| 6 | 0.55 | 2 | scored | subscription CLI, no per-call price |
| 7 | 0.45 | 2 | scored | subscription CLI, no per-call price |
| 8 | 0.65 | 2 | scored | subscription CLI, no per-call price |
| 9 | 0.42 | 2 | scored | subscription CLI, no per-call price |
| 10 | — | 4 | unavailable | subscription CLI, no per-call price |
| 11 | — | 4 | unavailable | subscription CLI, no per-call price |
| 12 | — | 4 | unavailable | subscription CLI, no per-call price |
| 13 | — | 4 | unavailable | subscription CLI, no per-call price |

Scored judge outputs: **8/12** in this final pass (mean 0.561 where available). GW1 was skipped. Failed runs GWs10–13 each recorded four provider attempts (Claude and Codex for both generation and judging); no provider returned a result. The earlier supported-model sample had successful scores on GWs3, 8, and 13, but the final reruns for GW13 were unavailable. Do not treat failed provider attempts as scored outcomes.

This pass used **32 calls total**: 2 each for GWs2–9 (16), 4 each for GWs10–13 (16 failed provider attempts), and 0 for GW1. Earlier sampled runs used 4 calls each for GWs3, 8, and 13; successful corrected-model reruns used 2 calls each for GWs3 and 8, while the GW13 corrected-model rerun was unavailable. A future ten-week batch is estimated at **20 calls** using the observed 2 calls per successful replay, with a hard upper bound of **400** at 40 calls per session. Cost remains **subscription CLI, no per-call price**.

The null score diagnosis was an invalid model alias: `claude-sonnet` was passed to CLI providers that accept `sonnet`. The CLI now normalizes the alias and the judge sends/reads a numeric `score` field in the required JSON object schema. A regression test covers model normalization and the judge schema. The later GWs10–13 failures are provider errors despite the corrected model alias; the harness preserves status and provider call records.

## Deterministic results by Gameweek

| GW | Agent | Owner actual | Alpha vs owner | Owner plan | Alpha vs owner plan | Keep team | Alpha vs keep | Captain | Hits | Chip | Transfers | Source misses |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 2 | 54 | 70 | -16 | 70 | -16 | 88 | -34 | 0 | -4 | 0 | -7 | 0 |
| 3 | 55 | 75 | -20 | 84 | -29 | 55 | 0 | 3 | -4 | 0 | 4 | 0 |
| 4 | 52 | 65 | -13 | 65 | -13 | 83 | -31 | 1 | -4 | 0 | -2 | 0 |
| 5 | 56 | 55 | 1 | 55 | 1 | 55 | 1 | 5 | -4 | 0 | 20 | 0 |
| 6 | 48 | 69 | -21 | 69 | -21 | 54 | -6 | 6 | -4 | 0 | 7 | 0 |
| 7 | 61 | 71 | -10 | 71 | -10 | 80 | -19 | 5 | 0 | 0 | -2 | 0 |
| 8 | 36 | 52 | -16 | 52 | -16 | 38 | -2 | 8 | 0 | 0 | 0 | 0 |
| 9 | 59 | 44 | 15 | 44 | 15 | 44 | 15 | 2 | 0 | 0 | 16 | 0 |
| 10 | 78 | 49 | 29 | 49 | 29 | 49 | 29 | 8 | 0 | 0 | 15 | 0 |
| 11 | 37 | 35 | 2 | 35 | 2 | 32 | 5 | 2 | 0 | 0 | 2 | 0 |
| 12 | 43 | 56 | -13 | 56 | -13 | 59 | -16 | 7 | 0 | 0 | -2 | 0 |
| 13 | 47 | 48 | -1 | 48 | -1 | 42 | 5 | 10 | 0 | 0 | -2 | 0 |

Overall alpha vs owner actual: mean **-5.25**, population spread **14.53** (N=12). Alpha vs owner plan: mean **-6.00**, spread **15.47**. Alpha vs keep team: mean **-4.42**, spread **17.46**. No source misses were found (0 total). GW1 skipped: no prior squad in current-season FPL history.

A comparable historical template plan is not exposed by this replay data, so template alpha is **unavailable for every GW and overall**. This is a known acceptance gap; no template score is fabricated. Effects below are deterministic-fallback realized-point contributions, not causal estimates. Across the 12 GWs: captain **+57** (+4.75/GW), hits **−20** (−1.67/GW), chips **0** (0/GW), transfers **+49** (+4.08/GW).

Prompt-version results: all plan generations used `explain-v1`; judges used `eval-judge-v1`. Numeric judge scores are reported by GW above; failed judge attempts have no score.

## Three measured weaknesses

1. **Underperformed owner actual overall:** −5.25 points/GW (N=12; spread 14.53), with seven of twelve GWs below the owner.
2. **High downside weeks:** GW6 was −21 vs owner actual and GW3 was −20; GW2 was −34 vs the keep-team baseline.
3. **Hits reduced realized points:** −20 total across GWs2–13 (−1.67/GW); the four hit-taking GWs each incurred −4.

## Limitations and verification

LLM-generated plans’ point effects are not decomposed into captain, hit, chip, and transfer contributions by the current runner; the table reports those effects for deterministic fallback plans. Template-plan scoring is unavailable. LLM provider errors leave GWs10–13 without final scores in this pass. CI suite: `cd evals && uv run pytest -q` (18 passed). No source misses were detected.
