# Round 4 W7 prompt evaluation (partial)

**Run date:** 2026-12-06  
**Scope:** current FPL season, finished GWs 2–13; GW14 was not final.  
**Status:** baseline stopped during GW4 after the local judge backends could not complete the retrospective score. No v2 judging was started because the owner-directed quota stop condition was reached.

## Method and stopping point

The baseline used the current prompt defaults (v1 for explain, interpret, shortlist reasons and retrospective), the FPL history replay, the local `sonnet` backend and the local judge rubric. The owner data directory was copied to `/tmp/fpl-r4-w7-data`; the FPL refresh token was not copied. Each replay used `--call-cap 40` and dry-run mode. The batch stopped as soon as a Gameweek lacked all four judge results.

| GW | Judge status | Calls | Judged prompts | Notes |
|---:|---|---:|---:|---|
| 2 | scored | 5 | 4/4 | Complete baseline row |
| 3 | scored | 5 | 4/4 | Complete baseline row |
| 4 | unavailable | 6 | 3/4 | Explain, interpret and shortlist reasons scored; retrospective judge failed through Claude and Codex |
| 5–13 | not run | 0 | 0/4 | Stopped after GW4 incomplete judge batch |

A separate GW2 connectivity probe also scored all four prompts in 5 calls; it is excluded from the tables below. The baseline batch therefore used 16 calls, plus 5 for that probe. No v2 model calls were made.

## Per-Gameweek mean scores

Scores range from 0 to 1. “—” means no judge score was returned.

| GW | Explain v1 | Interpret v1 | Shortlist reasons v1 | Retrospective v1 | Run grounding failures |
|---:|---:|---:|---:|---:|---:|
| 2 | 0.600 | 0.925 | 0.288 | 0.270 | 0 |
| 3 | 0.625 | 0.913 | 0.325 | 0.300 | 0 |
| 4 | 0.513 | 0.908 | 0.275 | — | 0 |

## Before/after by prompt and dimension

The v1 aggregates below use every available judge result for that prompt. There are no v2 scores, so the required paired comparison cannot be calculated. Grounding failures are run-level validator rejections and were zero in each completed replay.

| Prompt | Gameweeks | Version | Mean score | Faithfulness | Clarity | Tone | Strategy | Grounding failures |
|---|---:|---|---:|---:|---:|---:|---:|---:|
| explain | 3 | v1 | 0.579 | 0.500 | 0.667 | 0.783 | 0.367 | 0 |
| explain | 0 | v2 | unavailable | — | — | — | — | — |
| interpret | 3 | v1 | 0.915 | 0.900 | 0.910 | 1.000 | 0.850 | 0 |
| interpret | 0 | v2 | unavailable | — | — | — | — | — |
| shortlist-reasons | 3 | v1 | 0.296 | 0.333 | 0.083 | 0.700 | 0.067 | 0 |
| shortlist-reasons | 0 | v2 | unavailable | — | — | — | — | — |
| retrospective | 2 | v1 | 0.285 | 0.500 | 0.050 | 0.550 | 0.040 | 0 |
| retrospective | 0 | v2 | unavailable | — | — | — | — | — |

## Default decision

All four defaults remain v1. The v2 files are selectable for evaluation, but v2 was not judged because the GW4 retrospective judge failed with “no provider could answer” after both configured local providers returned errors. The promotion gate requires a higher mean score with faithfulness no lower; without paired v2 results, none can pass that gate. No score is inferred for GW4 retrospective or GWs 5–13, and no before/after improvement is claimed.
