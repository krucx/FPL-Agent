# FPL-Agent: decisions from the grilling session

- **Date:** 2026-12-04
- **Applies to:** [fpl-agent-spec.md](fpl-agent-spec.md) (draft v0.1). Where this file differs from the spec, this file wins. It settles section 14.
- Terms are defined in [../GLOSSARY.md](../GLOSSARY.md); the hard-to-reverse choices are in [../adr](../adr).

## Section 14, settled

| # | Question | Decision |
|---|---|---|
| 1 | Horizon | 5 GWs by default, configurable. Only this GW's changes are applied; transfers are scored over the whole horizon. |
| 2 | Mini-league awareness | After v1. v1 optimises the owner's own points. |
| 3 | Hits | The agent may propose a hit only when the projected gain over the horizon beats the hit cost by a margin the owner sets (default net +3 points after the 4-point cost), at most one hit per GW by default. The cost is shown before approval. A hit caused by a Lock counts against the policy too. |
| 4 | Unapproved plan at deadline | Do nothing. An "auto-apply if not approved" setting exists, is off by default, and when on applies only plans with no hit and no chip. |
| 5 | Shortlist and swipes | Up to 5 candidates per position (3 goalkeepers). Tinder model: right Accept, left Reject (banned this GW only), down Skip, super like creates a Lock (in the squad this GW, not forced into the XI; a visible warning if he would be benched). Shortlist cards are transfer targets only. Bench players get optional "should he start?" cards: right is a soft preference to start him, left is no preference, down skips. Locking an owned player ("never sell") is set in Preferences. If Locks make a plan impossible the agent names the clash and asks. |
| 6 | Projection model | Transparent heuristic. A trained model only if evals show the heuristic is the bottleneck. |
| 7 | Google Calendar backup | Not in v1 (moved to deferred). |
| 8 | Run timing | Main run at deadline − 24 h. A re-check at deadline − 3 h re-runs only if a player in the plan changed status in FPL's data or a price moved against a target. |
| 9 | LLM nodes | Four only: interpret preferences, shortlist reasons, Plan explanation, retrospective narrative. Claude default, Codex fallback. Availability comes from FPL's data, not the LLM. |

## Further decisions

- **Auto-apply gate (ADR 0003):** ticket 1 is a spike; the applier is built only if it passes; the manual checklist ships regardless.
- **Evals (ADR 0004):** from FPL history, no earlier seasons, no snapshot collection for evals; per-run snapshots are kept for audit.
- **LLM backends (ADR 0002):** the router also supports an OpenAI-compatible hosted free tier, later and not a priority. Local models are not planned.
- **Stale plan at Apply:** the agent re-fetches and re-checks. If the plan no longer fits (price rise, flagged player) it does not apply; it re-optimises under the same rules, shows the diff and asks for approval again.
- **LLM failure:** preference interpretation falls back to the last good rules plus saved presets; if shortlist reasons or the explanation fail, or the grounding validator rejects twice, the plan goes out with a plain deterministic summary; a fetch failure retries, then notifies with the manual fallback. Every failure notifies.
- **Lessons:** computed by code from Retrospective data (the LLM writes only the narrative). Each adjustment is capped at ±15%, needs at least 3 GWs of evidence, expires, and can be switched off in the UI.
- **Chips:** playing a chip needs its own confirmation on the Approve screen. Auto-apply never plays a chip. Chip rules are read from the API each season.
- **Approve screen shows:** transfers in and out with prices, bank after, hit cost, captain and vice-captain, XI and bench order, any chip, projected points against keeping the current team, warnings (benched Lock, doubtful players, fallback used), and a "plan still valid" check when opened.
- **LLM call caps:** about 8 calls per normal run; cap 12 per run, 3 retries per run, 40 calls per eval session; all configurable. At the cap the run continues with no narrative.
- **v1 is done when** one real GW goes end to end with only the owner's approval click: the scheduled run produces a plan, the notification opens the review page, the owner approves, the applier applies (or the manual checklist covers a failed apply), the read-back matches, and the retrospective runs afterwards. No ungrounded claim appears in shown output.

## Ticket plan

Published as GitHub issues with blocking links.

| # | Ticket | Blocked by |
|---|---|---|
| T1 | Spike: FPL login, read `my-team`, dry-run a transfer | none |
| T2 | Monorepo skeleton, FPL client, per-run snapshot, health scan, OpenTelemetry baseline | none |
| T3 | Projection heuristic and optimiser (hit policy, free-transfer banking, locks, bans) | T2 |
| T4 | Review UI: current team, proposed team with diff, Approve screen, manual-fallback checklist | T3 |
| T5 | LLM router, call caps, grounding validator | T2 |
| T6 | Recommendation workflow (LangGraph, checkpointing) with the interpret and explain nodes | T3, T5 |
| T7 | Shortlist and swipe UI | T4, T6 |
| T8 | Scheduler, macOS notifications, −24 h run, −3 h re-check, stale-plan re-check at Apply | T4, T6 |
| T9 | Chip planner and the separate chip confirmation | T3, T4 |
| T10 | FPL applier with read-back and dry run (only if T1 passes) | T1, T4, T8 |
| T11 | Retrospective workflow, lessons, UI view | T3, T6 |
| T12 | Langfuse, metrics, eval runner on FPL history | T6 |

Parallel: T1 with T2, T5 with T3, T7 with T9, T10 with T11.
