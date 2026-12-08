# Past a Deadline: planning the next Gameweek

When a [Deadline](../GLOSSARY.md#deadline) passes, the owner's team is locked for that Gameweek until it is played. The app does not treat this as a failure. It plans the next Gameweek straight away and proposes the Plan again once the [Gameweek in play](../GLOSSARY.md#gameweek-in-play) has final data.

## 1. Information sources

Everything comes from FPL's public `bootstrap-static` events in the [Snapshot](../GLOSSARY.md#snapshot): `is_current`, `is_next`, `deadline_time`, `finished`, `data_checked` and `can_manage`. Nothing is assumed: the Gameweek after the one in play is the one FPL lists next, and its Deadline is FPL's. Projections use the statistics FPL has published so far (form, points per game, and minutes over finished Gameweeks). The Gameweek in play has no final results yet, and the screen says so. Nothing in the app waits for those results. The current team is the locked squad as FPL reports it (signed-in my-team; only the review page can fall back to `team.json`).

## 2. Strategy

One pure function, `gameweek_window` in [`rules.py`](../../backend/src/fpl_agent/rules.py), reads the events at the application clock and answers three questions: which Gameweek the Plan targets, which Gameweek is in play and locked, and whether FPL is still opening the target. Every time-dependent part uses it:

| Moment | What FPL shows | What the app does |
|---|---|---|
| Before the GW14 Deadline | GW14 is next | Plans GW14 as usual. |
| Deadline passed, FPL still rolling over | GW14 still next, Deadline in the past | Run waits and retries for up to an hour: "FPL has not opened Gameweek 15 yet, retrying." The review page retries every 30 seconds. The scheduler retries on its next tick, with no failure notification. |
| GW14 live | GW14 current, GW15 next with `can_manage` true | Run, review and Plan target GW15. The screen says "Gameweek 14 is in play and locked. This Plan is for Gameweek 15." Approve is possible because FPL accepts changes for GW15. |
| GW14 finished | GW14 `finished` and `data_checked` | The existing stale-Plan check flags a GW15 Plan made during GW14 ("Gameweek 14 has finished; refresh the Plan on its final data"). The scheduler sends one "Gameweek 14 has finished" notification. An owner-edited Plan is never replaced silently: the refresh is offered as a diff. |

An old stored Snapshot or cached Plan whose Deadline has passed is not shown. The review answers `409 snapshot_expired`, and the page starts a refresh Run with the usual progress bar once the scheduler checks that Gameweek. If Compose missed the scheduled Run, the page offers **Start now** instead. A paused Run whose Deadline passed starts again from fresh data on the same Run. Approve follows FPL's own `can_manage` flag on the target Gameweek. When FPL does not accept changes, Approve is disabled and the reason is shown. Dry run and read-back rules are unchanged.

The Retrospective for the Gameweek in play answers "Available when Gameweek 14 finishes." instead of failing.

## 3. Memory and reasoning

**Deterministic code** only: no LLM step decides anything here. The scheduler records the Gameweek in play under the target Gameweek in `data/schedule.json` (`in_play`, `in_play_finished_notified`), so the finished notification is sent once. The review keeps the persisted review state from #81 and discards it only when its Gameweek has been locked.

```mermaid
flowchart LR
  A[Deadline passes] --> B{FPL rolled over?}
  B -->|not yet| C[Retry: FPL has not opened GW15 yet]
  C --> B
  B -->|yes| D[Snapshot for GW15]
  D --> E[Plan for GW15, GW14 locked]
  E --> F{GW14 final data?}
  F -->|yes| G[Flag Plan stale and notify: refresh one click away]
```

## 4. Examples

Worked example GW14 to GW15. These are FPL's real events, read read-only from `bootstrap-static` on 2026-12-05:

- 11:00Z: GW14 Deadline.
- 11:25Z to 11:32Z: GW14 still `is_next` with `can_manage` true. FPL was rolling over (the lag case).
- by 11:35Z: GW14 `is_current` with `can_manage` false, GW15 `is_next` with `can_enter` and `can_manage` true. Changes for GW15 are accepted during the live GW14.

The four phases are fixtures in [`backend/tests/gw_phases.py`](../../backend/tests/gw_phases.py) and [`backend/tests/plan_helpers.py`](../../backend/tests/plan_helpers.py) (`rolled_snapshot`). Tests that use the injected clock are in [`test_gameweek_window.py`](../../backend/tests/test_gameweek_window.py), [`test_snapshot.py`](../../backend/tests/test_snapshot.py), [`workflow/test_workflow.py`](../../backend/tests/workflow/test_workflow.py), [`review/test_review_past_deadline.py`](../../backend/tests/review/test_review_past_deadline.py), [`test_schedule.py`](../../backend/tests/test_schedule.py) and [`retro/test_service.py`](../../backend/tests/retro/test_service.py). The screens are covered by [`frontend/e2e/round3-118.spec.ts`](../../frontend/e2e/round3-118.spec.ts).
