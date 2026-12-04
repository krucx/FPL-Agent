# Round 3 evals: early results

**Status:** partial run, 2026–27 season; no PR opened. The owner authorized judge runs for GWs 3, 8, and 13 only. The remaining ten LLM runs are on hold.

## Cost and calls

| Gameweek | Calls | Session cap | Cost |
|---:|---:|---:|---|
| 3 | 4 | 40 | subscription CLI, no per-call price |
| 8 | 4 | 40 | subscription CLI, no per-call price |
| 13 | 4 | 40 | subscription CLI, no per-call price |
| **Total** | **12** | — | **subscription CLI, no per-call price** |

The runs used the configured Claude Code backend with Codex as its fallback, `claude-sonnet`, `explain-v1`, and `eval-judge-v1`. The estimate for the remaining ten is **40 calls** if each uses the observed four calls; the cap-based upper bound is **400 calls** (ten sessions, each capped at 40). No per-call price is configured for these subscription CLI backends.

The first GW3 attempt stopped during optimisation because the reconstructed Snapshot omitted a player in the owner's explicit Lock. It stopped before an LLM call; the successful GW3 run followed the harness fix that carries explicit Lock/Ban players into the Snapshot.

The sample was spread over the finished Gameweeks: GW3 is early season, GW8 is near the midpoint, and GW13 is the latest finished week. Each session stayed below its 40-call cap. The detailed outputs are in [partial-llm-results.json](partial-llm-results.json).

## Deterministic history replay

FPL marks GWs 1–13 finished. The no-LLM production graph produced deterministic-fallback Plans for GWs 2–13; GW1 is skipped because the current-season history API has no preceding 15-player squad. All 12 produced Plans passed schema checks, and all selected player IDs existed in their reconstructed Snapshot (zero source membership errors). These are deterministic-fallback Plans: natural-language strategy was not interpreted because no LLM was used.

| GW | Agent points | Owner actual | Alpha vs owner | Keep-team points | Alpha vs keep | Captain | Hits | Chip | Transfers |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 2 | 54 | 70 | -16 | 88 | -34 | 0 | -4 | 0 | -7 |
| 3 | 55 | 75 | -20 | 55 | 0 | 3 | -4 | 0 | 4 |
| 4 | 52 | 65 | -13 | 83 | -31 | 1 | -4 | 0 | -2 |
| 5 | 56 | 55 | 1 | 55 | 1 | 5 | -4 | 0 | 20 |
| 6 | 48 | 69 | -21 | 54 | -6 | 6 | -4 | 0 | 7 |
| 7 | 61 | 71 | -10 | 80 | -19 | 5 | 0 | 0 | -2 |
| 8 | 36 | 52 | -16 | 38 | -2 | 8 | 0 | 0 | 0 |
| 9 | 59 | 44 | 15 | 44 | 15 | 2 | 0 | 0 | 16 |
| 10 | 78 | 49 | 29 | 49 | 29 | 8 | 0 | 0 | 15 |
| 11 | 37 | 35 | 2 | 32 | 5 | 2 | 0 | 0 | 2 |
| 12 | 43 | 56 | -13 | 59 | -16 | 7 | 0 | 0 | -2 |
| 13 | 47 | 48 | -1 | 42 | 5 | 10 | 0 | 0 | -2 |
| **Mean effect / alpha** | — | — | **-5.25** | — | **-4.42** | **4.75** | **-1.67** | **0.00** | **4.08** |

Across 12 weeks, deterministic-fallback alpha versus owner actual was **-5.25 points per GW** with **14.53-point population spread**; alpha versus the keep-team baseline was **-4.42 points per GW** with **17.46-point spread**. The owner-plan alpha was **-6.00 points per GW** with **15.47-point spread**. A historical template-plan source is not present in the suite, so template alpha is unavailable and is explicitly omitted from [deterministic-gw1-13.json](deterministic-gw1-13.json).

The effect totals across the 12 deterministic-fallback Plans were captain **+57**, hits **-20**, chip **0**, and transfers **+49**. These effects are descriptive realised-point contributions, not causal effects.

## Three early findings

1. The deterministic-fallback Plans trail the owner's actual points by **5.25 per GW** (N=12, spread 14.53); the deterministic sample does not show an advantage over keeping the team (**-4.42 per GW**).
2. The three LLM-run Plans also trail the owner: GW3 **-20**, GW8 **-16**, and GW13 **-1**, for a sample mean of **-12.33** and population spread **8.18**. N=3 is too small for a season-level conclusion.
3. Preference adherence was **2/3** in GW3 and GW8 and **1/1** in GW13. The judge returned no numeric score in all three runs, so there is no prompt-rubric result yet.

## Evaluation limits and harness fixes

- The template baseline cannot be calculated until a historical template-plan input is supplied.
- The replay adapter originally expected `selling_price` in FPL picks, but the live endpoint omits it. It now reconstructs the historical sell price from start cost, player history and transfer costs.
- Candidate selection previously ranked players using target-GW points, and Snapshot availability used target-GW minutes. Both leaked target outcomes into pre-deadline Plans. The history source now selects candidates using each player's three latest pre-GW history records, and the Snapshot treats target availability as unavailable to the planner; target minutes remain only a scoring mask. These eval-harness fixes have regression tests.
- The runner does not expose point-effect breakdowns for the LLM-generated Plans. The per-GW effect table above therefore covers only deterministic-fallback Plans; sampled LLM outputs expose captain hit-rate, chip value, hit efficiency and alpha.

## Reproduction

From the repository root, with a signed-in FPL session and a copy of the owner's data directory:

```sh
cd evals && uv run python ../docs/evals/run_deterministic_history.py \
  --team-id 6309720 --data-dir /path/to/copied/data \
  --output ../docs/evals/deterministic-gw1-13.json
```

The sampled paid runs used `fpl-eval replay` with `--call-cap 40 --judge` for GWs 3, 8, and 13. The full command and selected model are documented in `evals/README.md`. The raw history cache stays in the copied data directory and is not committed because it includes private team history.
