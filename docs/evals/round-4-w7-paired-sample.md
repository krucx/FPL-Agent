# W7 prompt v1/v2 evaluation sample (quota-limited)

**Sample:** GW3, GW6, GW9 and GW12; four prompts; Claude CLI `sonnet` generator/judge with the local fallback chain.  
**Data:** fresh scratch copy at `/tmp/fpl-r4-w7-paired-data`, with the FPL history response cache copied from the prior scratch run. No live app data was modified.  
**Status:** incomplete. The judge quota/provider failure recurred during the GW9 v1 baseline. Per instruction, calls stopped there; no v2 results were collected.

## Run extent

GW3 v1 is reused from the completed baseline report; it was not called again. GW6 v1 completed. GW9 v1 returned scores for explain, interpret and shortlist reasons, then the retrospective judge failed through both Claude and Codex. GW12 and every v2 run were not started.

| GW | Version | Judge status | Calls | Prompt results |
|---:|---|---|---:|---:|
| 3 | v1 (reused) | scored | 5 (original run) | 4/4 |
| 6 | v1 | scored | 5 | 4/4 |
| 9 | v1 | unavailable | 6 | 3/4; retrospective unavailable |
| 12 | — | not run | 0 | 0/4 |
| 3, 6, 9, 12 | v2 | not run | 0 | 0/16 |

The observed run-level grounding-rejection count was 0 for GW3, GW6 and GW9; all three plans were schema-valid. The GW3 row predates the latest integration merge, as directed by the instruction to reuse that baseline.

## Per-Gameweek mean scores

Scores range from 0 to 1. “—” means the judge returned no score.

| GW | Explain v1 | Interpret v1 | Shortlist reasons v1 | Retrospective v1 | Grounding failures |
|---:|---:|---:|---:|---:|---:|
| 3 | 0.625 | 0.913 | 0.325 | 0.300 | 0 |
| 6 | 0.575 | 0.893 | 0.288 | 0.300 | 0 |
| 9 | 0.563 | 0.913 | 0.375 | — | 0 |
| 12 | — | — | — | — | — |

## Before/after by prompt and dimension

The v1 values summarize only available v1 judge results for each prompt; they are not paired against v2. The v2 rows remain unavailable. “Grounding failures” is the run-level grounding validator rejection total, summed over the Gameweeks shown for that version.

| Prompt | Gameweeks | Version | Mean score | Faithfulness | Clarity | Tone | Strategy | Grounding failures |
|---|---:|---|---:|---:|---:|---:|---:|---:|
| explain | 3 | v1 | 0.588 | 0.567 | 0.683 | 0.783 | 0.317 | 0 |
| explain | 0 | v2 | unavailable | — | — | — | — | — |
| interpret | 3 | v1 | 0.906 | 0.883 | 0.900 | 1.000 | 0.840 | 0 |
| interpret | 0 | v2 | unavailable | — | — | — | — | — |
| shortlist reasons | 3 | v1 | 0.329 | 0.467 | 0.100 | 0.667 | 0.083 | 0 |
| shortlist reasons | 0 | v2 | unavailable | — | — | — | — | — |
| retrospective | 2 | v1 | 0.300 | 0.500 | 0.050 | 0.600 | 0.050 | 0 |
| retrospective | 0 | v2 | unavailable | — | — | — | — | — |

## Three recurring baseline faults

These are the most repeated weaknesses in the available v1 judge reasons; the sample is too small and incomplete to rank them statistically.

1. **The explanation does not connect the Plan to the owner's strategy.** Across the judged weeks it often omits hit policy, transfer-banking intent and other preferences. Example: “It gives no reason for any transfer.”
2. **Shortlist reasons read like templates and sometimes turn form into unsupported start advice.** This appeared in all three available Gameweeks. Example: “form 8.33; a status.”
3. **The retrospective gives no review despite comparison data.** Both scored retrospective outputs were empty. Example: “All lists are empty.”

The explanation judge also found arithmetic inconsistencies in GW3 and GW9. No claim about a v2 improvement can be made from this run.

## Default decision and next step

All four defaults remain v1 because there are no paired v2 scores to satisfy the mean-score and faithfulness promotion gate. The batch stopped at GW9 v1 after 3/4 prompt scores; no scores were inferred for GW9 retrospective, GW12 or any v2 run.
