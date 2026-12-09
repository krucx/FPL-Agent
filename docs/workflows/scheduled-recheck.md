# Scheduled re-check

## 1. Information sources

The backend scheduler reads the next [Deadline](../GLOSSARY.md#deadline) from the latest FPL [Snapshot](../GLOSSARY.md#snapshot), the scheduled Run and its Plan, approval state, and fresh player status and price data. The scheduler runs inside the backend service in Compose. Timing comes from the Snapshot deadline; the lead and reminder timing can be configured in the data directory.

## 2. Strategy

The scheduler starts the main Run at the configured lead time (24 hours by default), notifies when its Plan is ready, checks for changed status among planned players and a target price rising above its planned buy price at Deadline minus three hours, then reminds before Deadline if there is no Approval. After a Deadline passes, the scheduler moves to the next Gameweek's Deadline as FPL lists it. While FPL is still rolling over, it retries quietly. It reports only the existing "missed its Deadline" note for the expired Gameweek (see [Past a Deadline](past-deadline.md)). If Compose starts after the scheduled recommendation time and the Gameweek is still open, the app offers **Start now**. A re-check only runs when those specific changes are detected. For example, a target whose price rose above the Plan's buy price triggers a new Run; an unrelated player's status change does not.

## 3. Memory and reasoning

**Deterministic code** compares the old and current signatures, starts the re-check using the original rules, records milestone state in `data/schedule.json`, and produces schedule events. Urgent events appear in the backend logs. [In-app notifications](gameweek-workflow.md#3-progress-and-recovery) cover Run outcomes and Retrospectives, not these schedule events. The scheduler may continue an overdue Swipe Run. It makes no LLM decisions itself. A re-check starts the normal Gameweek workflow and its prompts, so it searches the web for expert views again (the `research-experts` step, see [Swipe review](swipe-review.md)), reruns card curation on the fresh data, and leaves the Swipes of the new Run waiting for the owner. Every FPL write requires Approval and a separate [Apply](apply.md) confirmation.

```mermaid
flowchart LR
  A[Scheduler tick] --> B[Fetch Snapshot and next Deadline]
  B --> C[data/schedule.json milestone state]
  C --> D{Deadline minus configured lead}
  D -->|due while running| E[Start main Run]
  D -->|missed while stopped| S[Offer Start now]
  S -->|owner clicks| E
  E --> F[Notify when Plan is ready]
  F --> G{Deadline minus 3h: planned status or target price changed?}
  G -->|yes| H[Start re-check Run with original rules; research and curation rerun]
  G -->|no| I[Keep current Plan]
  H --> J{Unapproved at reminder time?}
  I --> J
  J -->|yes| K[Send owner reminder]
  J -->|no| L[No reminder]
```

## 4. Examples

Timing, stale-player, and re-check behavior are tested in [`backend/tests/test_schedule.py`](../../backend/tests/test_schedule.py). Scheduler state is stored in `data/schedule.json`; the tests use temporary directories and simulated deadlines. Watch `fpl_run_total`, `fpl_run_duration_seconds`, and `fpl_workflow_stage_duration_seconds` in **FPL Runs** and **FPL Agent Health**. Re-check Runs have their own History Trace link in Grafana (Tempo).

