# Round 4 evaluation (#136)

**Run date:** 2026-12-06

**Status:** points replay complete through the latest finished week (GW13); prompt judging and W5 signal coverage are incomplete because the configured LLM providers failed and no shadow log exists. GW14 is not final yet.

**Season:** 2026–27; comparisons use deterministic, no-LLM plans and approximate historical availability.

## Result

The four-way combination (early-season prior, minutes from starts, team strength at weight 0.5, and smarter Hits) scored **2.00 more points per Gameweek** than baseline across GW2–13 (N=12, standard error 2.58). The early split gained 3.57 (N=7, SE 4.20); the later split was −0.20 (N=5, SE 2.20). This is a positive observed result, but its uncertainty includes no effect, so round 4 is **not yet distinguishable from neutral**. The variant total was 636 points vs 612 for baseline.

The prior-only comparison was effectively neutral over GW2–13: **+0.17 points/GW (N=12, SE 3.07)**, with +2.00 (N=7, SE 4.90) in GW2–8 and −2.40 (N=5, SE 2.98) in GW9–13. Hits alone gained +2.08 (N=12, SE 2.08); minutes from starts gained +1.67 (N=12, SE 1.67); team strength alone was −0.42 (N=12, SE 0.74); minutes plus team strength gained +1.83 (N=12, SE 1.70). The evidence supports keeping the combined changes provisionally: team strength alone's small negative mean overlaps zero, while its combination with minutes and the complete four-way variant are positive. Results remain noisy, especially the early and late splits.

## Baseline: GW2–13

The fresh baseline replay after rebasing on PR #145 completed all 12 finished Gameweeks, GW2–13, and reproduced the earlier GW13 row exactly (47 agent points, −1 vs owner actual, −1 vs owner Plan, +5 vs keep-team). GW14 was skipped because FPL returned `Gameweek history is not final yet`.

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

## Final variant: GW2–13

| GW | Agent | Alpha vs owner actual | Alpha vs owner Plan | Alpha vs keep-team |
|---:|---:|---:|---:|---:|
| 2 | 75 | +5 | +5 | −13 |
| 3 | 50 | −25 | −34 | −5 |
| 4 | 46 | −19 | −19 | −37 |
| 5 | 46 | −9 | −9 | −9 |
| 6 | 57 | −12 | −12 | +3 |
| 7 | 71 | 0 | 0 | −9 |
| 8 | 45 | −7 | −7 | +7 |
| 9 | 54 | +10 | +10 | +10 |
| 10 | 73 | +24 | +24 | +24 |
| 11 | 39 | +4 | +4 | +7 |
| 12 | 35 | −21 | −21 | −24 |
| 13 | 45 | −3 | −3 | +3 |
| **Mean (N=12)** | **53.0** | **−4.42 (SE 4.08)** | **−5.17 (SE 4.47)** | **−3.58 (SE 4.72)** |

By split, final alpha averaged −9.57 vs owner actual (SE 3.91), −10.86 vs owner Plan (SE 4.86), and −9.00 vs keep-team (SE 5.38) in GW2–8. In GW9–13 it averaged +2.80 vs owner actual (SE 7.43), +2.80 vs owner Plan (SE 7.43), and +4.00 vs keep-team (SE 7.84). Relative to baseline, the final variant improved all three season means by 2.00 points/GW.

## Paired changes

| Paired comparison | GWs | Mean difference | SE | GW2–8 | SE | GW9+ | SE |
|---|---:|---:|---:|---:|---:|---:|---:|
| Prior − baseline | 12 | +0.17 | 3.07 | +2.00 (N=7) | 4.90 | −2.40 (N=5) | 2.98 |
| Hits − baseline | 12 | +2.08 | 2.08 | +3.57 (N=7) | 3.57 | +0.00 (N=5) | 0.00 |
| Prior + Hits − baseline | 12 | +1.17 | 2.86 | +2.00 (N=7) | 4.90 | +0.00 (N=5) | 1.76 |
| Minutes from starts − baseline | 12 | +1.67 | 1.67 | +2.86 (N=7) | 2.86 | +0.00 (N=5) | 0.00 |
| Team strength − baseline | 12 | −0.42 | 0.74 | −1.29 (N=7) | 0.99 | +0.80 (N=5) | 0.97 |
| Minutes + team strength − baseline | 12 | +1.83 | 1.70 | +3.43 (N=7) | 2.82 | −0.40 (N=5) | 0.40 |
| Four-way combination − baseline | 12 | +2.00 | 2.58 | +3.57 (N=7) | 4.20 | −0.20 (N=5) | 2.20 |

The final variant's full per-Gameweek scores, alphas, and paired differences are in [the fresh combined replay](round-4-combined-rerun.json), which also contains the baseline season results. Fresh component comparisons are [prior](round-4-prior-rerun.json), [Hits](round-4-hits-rerun.json), [prior + Hits](round-4-prior-hits-rerun.json), [minutes](round-4-minutes-rerun.json), [team strength](round-4-strength-rerun.json), and [minutes + team strength](round-4-minutes-strength-rerun.json). The earlier one-week GW13 artifacts remain as a direct fallback comparison.

After the coordinator's update, this branch was rebased on integration merge commit `ba1cba36d5604e46f556435c18fb657e11be0935` (PR #145). That change fetches current FPL data for app views; the deterministic history replay passes its reconstructed Snapshot directly to the Recommendation workflow, so the change does not alter the replay inputs. On this updated branch, the baseline replay completed GW2–13 and reported GW14 as unfinished; the full four-way paired replay covered those same 12 weeks.

## Prompt scores and W5 shadow signals

The available v1 rubric scores are incomplete. The latest committed v1 sample reports these means; v2 has no completed judge scores, so no before/after or promotion claim is possible.

| Prompt | v1 scored GWs | v1 mean | Faithfulness | Clarity | Tone | Strategy | v2 |
|---|---:|---:|---:|---:|---:|---:|---|
| Explain | 3 | 0.579 | 0.500 | 0.667 | 0.783 | 0.367 | unavailable |
| Interpret | 3 | 0.915 | 0.900 | 0.910 | 1.000 | 0.850 | unavailable |
| Shortlist reasons | 3 | 0.296 | 0.333 | 0.083 | 0.700 | 0.067 | unavailable |
| Retrospective | 2 | 0.285 | 0.500 | 0.050 | 0.550 | 0.040 | unavailable |

The v1 baseline scores above come from [the W7 prompt report](round-4-w7-prompts.md); its paired v2 run stopped before any v2 calls. A fresh GW13 `explain-v2` probe used six LLM calls and returned no scores. Each call failed:

| Attempt | Node and prompt version | Provider | Result |
|---:|---|---|---|
| 1 | explain generation, `explain-v2` | Claude CLI (`sonnet`) | error |
| 2 | explain generation, `explain-v2` | Codex CLI (`sonnet`) | error |
| 3 | retrospective generation, `retrospective-v1` | Claude CLI (`sonnet`) | error |
| 4 | retrospective generation, `retrospective-v1` | Codex CLI (`sonnet`) | error |
| 5 | explain judge, `eval-judge-explain-v1` | Claude CLI (`sonnet`) | error |
| 6 | explain judge, `eval-judge-explain-v1` | Codex CLI (`sonnet`) | error |

The aggregate error was `no provider could answer; continue with no narrative`; there were zero prompt judge results. The call cap was 40 and no cost estimate was supplied. These failures are separate from the successful deterministic paired runs, which use no LLM calls. The previous prompt report likewise recorded Claude's usage limit and Codex fallback errors.

No W5 shadow report is available. The signed-in app data directory contained no `shadow-signals.jsonl`, so there were no captured live-only signal rows to join to realized points. The evaluation runner did not infer or fabricate a shadow report.

## Three largest remaining weaknesses

1. **Early-season results remain poor:** baseline alpha vs owner actual averaged −13.14 in GW2–8 (N=7, SE 3.19).
2. **LLM narrative quality is uneven:** the judge's recurring findings were missed owner strategy, templated/unsupported Shortlist reasons, and empty Retrospective sections.
3. **The improvements are noisy:** the four-way variant's +2.00 points/GW gain has SE 2.58; GW12 was −21 vs owner actual and −24 vs keep-team.

## Reproduction and limitations

With a private copy of the owner's app data directory, one command reproduces the deterministic baseline and all paired comparisons (all FPL writes disabled):

```sh
FPL_EVAL_DATA_DIR=/path/to/copied/data FPL_TEAM_ID=6309720 ./evals/run_round4_eval.sh
```

The final baseline and paired commands completed 12 common Gameweeks, GW2–13. Live FPL data returned `Gameweek history is not final yet` for GW14, so it is explicitly excluded and is not represented as a GW14 result. To retry the v2 judge separately when a provider is available, run `cd evals && FPL_TEAM_ID=6309720 uv run fpl-eval --data-dir /path/to/copied/data replay --gameweek 13 --prompt-version explain-v2 --model sonnet --call-cap 40 --judge`. The full points replay is complete for the latest finished Gameweek; only GW14, v2 judge coverage, and the W5 shadow summary remain incomplete. Re-run the evaluation script after GW14 is final; rerun the judge when either configured provider is available.

Cost and calls: deterministic baseline and paired comparisons made **0 LLM calls**; the fresh v2 probe made **6 failed calls** (call cap 40); the paid cost estimate is unavailable because no per-call rate was supplied. No credentials, prompts, or provider response text are included in the committed replay summaries.
