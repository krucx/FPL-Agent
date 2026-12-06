# Round 4 evaluation (#136)

**Run date:** 2026-12-06

**Status:** partial; the complete paired report is blocked by FPL history availability, the unfinished GW14, and unavailable local LLM providers.

**Season:** 2026–27; comparisons use deterministic, no-LLM plans and approximate historical availability.

## Result

The round 4 changes are **not shown to improve points overall**. On the existing paired GW2–13 replay, the prior plus smarter-Hits variant gained **1.17 points per GW** over baseline (N=12, standard error 2.86); the early split gained 2.00 (N=7, SE 4.90) and the later split was 0.00 (N=5, SE 1.76). These estimates are small relative to their uncertainty. On the only fresh fully paired week, GW13, the four-way combination (prior, minutes from starts, team strength at weight 0.5, and smarter Hits) scored **2 fewer points** than baseline (45 vs 47). Its alpha changed from −1 to −3 vs owner actual, −1 to −3 vs owner Plan, and +5 to +3 vs keep-team. With N=1, no standard error can be estimated.

The existing prior-only comparison was effectively neutral over GW2–13: **+0.17 points/GW (N=12, SE 3.07)**, with +2.00 (N=7, SE 4.90) in GW2–8 and −2.40 (N=5, SE 2.98) in GW9–13. The existing baseline-to-Hits comparison was +2.08 (N=12, SE 2.08), including +3.57 (N=7, SE 3.57) early and 0.00 (N=5, SE 0) later. This supports keeping the prior and Hit margin provisionally on those comparisons, but it does not establish that the full four-way combination helps. The fresh GW13 team-strength-only and minutes-plus-team-strength comparisons were both −2; minutes-from-starts alone was 0. The full-season W4 paired run could not be completed, so team strength should remain off pending a complete paired replay.

## Baseline: GW2–13

The previously completed 12-week baseline is shown below. A fresh baseline replay on this branch reproduced GW13 exactly (47 agent points, −1 vs owner actual, −1 vs owner Plan, +5 vs keep-team). The fresh GW2–14 command completed only GW13; see the run limits below.

| GW | Agent | Owner actual | Alpha vs owner | Owner Plan | Alpha vs Plan | Keep team | Alpha vs keep | Hit points |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 2 | 54 | 70 | −16 | 70 | −16 | 88 | −34 | −4 |
| 3 | 55 | 75 | −20 | 84 | −29 | 55 | 0 | −4 |
| 4 | 52 | 65 | −13 | 65 | −13 | 83 | −31 | −4 |
| 5 | 56 | 55 | +1 | 55 | +1 | 55 | +1 | −4 |
| 6 | 46 | 69 | −23 | 69 | −23 | 54 | −8 | −4 |
| 7 | 66 | 71 | −5 | 71 | −5 | 80 | −14 | 0 |
| 8 | 36 | 52 | −16 | 52 | −16 | 38 | −2 | 0 |
| 9 | 59 | 44 | +15 | 44 | +15 | 44 | +15 | 0 |
| 10 | 73 | 49 | +24 | 49 | +24 | 49 | +24 | 0 |
| 11 | 31 | 35 | −4 | 35 | −4 | 32 | −1 | 0 |
| 12 | 37 | 56 | −19 | 56 | −19 | 59 | −22 | 0 |
| 13 | 47 | 48 | −1 | 48 | −1 | 42 | +5 | 0 |
| **Mean (N=12)** | **51.0** | — | **−6.42 (SE 4.19)** | — | **−7.17 (SE 4.47)** | — | **−5.58 (SE 5.01)** | **−20 total** |

The early baseline (GW2–8, N=7) averaged −13.14 vs owner actual (SE 3.19), −14.43 vs owner Plan (SE 3.84), and −12.57 vs keep-team (SE 5.51). The later baseline (GW9–13, N=5) averaged +3.00 vs owner actual (SE 7.53), +3.00 vs owner Plan (SE 7.53), and +4.20 vs keep-team (SE 7.82). These standard errors use the sample standard deviation divided by √N. A historical template-plan source is unavailable, so alpha vs template is not reported.

## Paired changes

| Paired comparison | GWs | Mean difference | SE | GW2–8 | SE | GW9+ | SE |
|---|---:|---:|---:|---:|---:|---:|---:|
| Prior − baseline | 12 | +0.17 | 3.07 | +2.00 (N=7) | 4.90 | −2.40 (N=5) | 2.98 |
| Hits − baseline | 12 | +2.08 | 2.08 | +3.57 (N=7) | 3.57 | +0.00 (N=5) | 0.00 |
| Prior + Hits − baseline | 12 | +1.17 | 2.86 | +2.00 (N=7) | 4.90 | +0.00 (N=5) | 1.76 |
| Four-way combination − baseline (fresh) | 13 only | −2.00 | n/a | no paired weeks | n/a | −2.00 (N=1) | n/a |
| Minutes from starts − baseline (fresh) | 13 only | +0.00 | n/a | no paired weeks | n/a | +0.00 (N=1) | n/a |
| Team strength − baseline (fresh) | 13 only | −2.00 | n/a | no paired weeks | n/a | −2.00 (N=1) | n/a |
| Minutes + team strength − baseline (fresh) | 13 only | −2.00 | n/a | no paired weeks | n/a | −2.00 (N=1) | n/a |

The full paired per-Gameweek comparison files are [prior vs baseline](round-4-prior-vs-baseline.json) and [Hits variants](round-4-hits.json). The fresh GW13 comparisons are [baseline rerun](round-4-baseline-rerun.json), [four-way combination](round-4-combined-gw13.json), [minutes](round-4-minutes-gw13.json), [team strength](round-4-strength-gw13.json), [minutes + team strength](round-4-minutes-strength-gw13.json), and [prior](round-4-prior-gw13.json). GW13 alone is evidence for that week, not a season estimate.

## Prompt scores and W5 shadow signals

The available v1 rubric scores are incomplete. The latest committed v1 sample reports these means; v2 has no completed judge scores, so no before/after or promotion claim is possible.

| Prompt | v1 scored GWs | v1 mean | Faithfulness | Clarity | Tone | Strategy | v2 |
|---|---:|---:|---:|---:|---:|---:|---|
| Explain | 3 | 0.579 | 0.500 | 0.667 | 0.783 | 0.367 | unavailable |
| Interpret | 3 | 0.915 | 0.900 | 0.910 | 1.000 | 0.850 | unavailable |
| Shortlist reasons | 3 | 0.296 | 0.333 | 0.083 | 0.700 | 0.067 | unavailable |
| Retrospective | 2 | 0.285 | 0.500 | 0.050 | 0.550 | 0.040 | unavailable |

The v1 baseline scores above come from [the W7 prompt report](round-4-w7-prompts.md); its paired v2 run stopped before any v2 calls. A fresh GW13 `explain-v2` probe used six calls and returned no scores: generation and judge attempts through both configured providers all failed with `no provider could answer; continue with no narrative`. The configured model identity was `sonnet`; the call cap was 40 and no cost estimate was supplied. The previous prompt report likewise recorded Claude's usage limit and Codex fallback errors.

No W5 shadow report is available. The signed-in app data directory contained no `shadow-signals.jsonl`, so there were no captured live-only signal rows to join to realized points. The evaluation runner did not infer or fabricate a shadow report.

## Three largest remaining weaknesses

1. **Early-season results remain poor:** baseline alpha vs owner actual averaged −13.14 in GW2–8 (N=7, SE 3.19).
2. **LLM narrative quality is uneven:** the judge's recurring findings were missed owner strategy, templated/unsupported Shortlist reasons, and empty Retrospective sections.
3. **Hit and projection changes are uncertain in combination:** the prior + Hits estimate is only +1.17 points/GW (N=12, SE 2.86), while the one fresh four-way paired week was −2; W4 needs a complete same-week replay.

## Reproduction and limitations

With the owner's copied data directory available, these are the commands used for the fresh run; all FPL writes were disabled and the runs made no LLM calls except the explicitly labeled prompt probe:

```sh
cd evals
uv run fpl-eval --data-dir /path/to/copied/data season --variant baseline \
  --team-id 6309720 --gameweeks 2-14 --output ../docs/evals/round-4-baseline-rerun.json
FPL_TEAM_ID=6309720 uv run fpl-eval --data-dir /path/to/copied/data compare baseline round-four-combined \
  --gameweeks 2-14 --output ../docs/evals/round-4-combined.json
FPL_TEAM_ID=6309720 uv run fpl-eval --data-dir /path/to/copied/data judge-history \
  --from-gameweek 2 --to-gameweek 14 --prompt-version explain-v2 --model sonnet --call-cap 40 \
  --output ../docs/evals/round-4-judge-v2.json
```

The baseline command was attempted across GW2–14. GW14 was not final (`Gameweek history is not final yet`); GW2 timed out, later FPL API requests returned connection errors, and only GW13 completed. Its fresh GW13 results match the stored baseline. The v2 judge probe completed at GW13 with provider errors described above. The tracked historical GW2–13 artifacts provide the independent paired analysis in this report, but the full GW2–latest baseline/final replay, full W4 comparison, v2 judge coverage, and W5 summary remain incomplete. Re-run after GW14 is finalized and FPL and the configured LLM backends are reachable.

Cost and calls: deterministic baseline and paired comparisons made **0 LLM calls**; the fresh v2 probe made **6 failed calls** (call cap 40); the paid cost estimate is unavailable because no per-call rate was supplied. No credentials, prompts, or provider response text are included in the committed replay summaries.
