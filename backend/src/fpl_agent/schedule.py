"""Deadline-driven runs and owner notifications.

The scheduler has no operating-system side effects. Its clock, FPL data, workflow callbacks,
approval lookup, and notification sink are supplied at the boundary so tests can simulate time.
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event
from typing import Any, cast

from fpl_agent.chips import may_auto_apply
from fpl_agent.rules import gameweek_window
from fpl_agent.snapshot import GameweekNotOpenError, Snapshot
from fpl_agent.workflow.store import RunInProgress

REVIEW_URL = "http://127.0.0.1:8000/review"
MANUAL_FALLBACK = {
    "text": "Review your team and make any changes by hand before the FPL Deadline.",
    "url": "https://fantasy.premierleague.com/transfers",
}


def plan_stale_reasons(
    plan: Mapping[str, Any],
    before: Mapping[int | str, Mapping[str, Any]],
    after: Mapping[int | str, Mapping[str, Any]],
) -> list[str]:
    """Return only the two changes that justify the Deadline −3h re-run."""
    reasons: list[str] = []
    planned_ids = {
        *plan.get("starting_xi", []),
        *plan.get("bench", []),
        *(
            player_id
            for transfer in plan.get("transfers", [])
            for player_id in (transfer.get("in_id"), transfer.get("out_id"))
            if player_id is not None
        ),
    }
    for player_id in sorted(planned_ids):
        old = before.get(player_id) or before.get(str(player_id))
        current = after.get(player_id) or after.get(str(player_id))
        if (
            old is not None
            and current is not None
            and old.get("status", "a") != current.get("status", "a")
        ):
            reasons.append(f"Player {player_id} status changed")
    for transfer in plan.get("transfers", []):
        player_id = transfer["in_id"]
        current = after.get(player_id)
        if current is not None and current.get("now_cost", 0) > transfer["buy_price"]:
            reasons.append(f"target {player_id} rose above its planned price")
    return reasons


class Scheduler:
    """Run once at Deadline −24h, check at −3h, and remind at −2h."""

    def __init__(
        self,
        data_dir: Path,
        *,
        fetch_snapshot: Callable[[], Snapshot],
        start_run: Callable[[], str],
        latest_run: Callable[[], Mapping[str, Any] | None],
        get_run: Callable[[str], Mapping[str, Any] | None] | None = None,
        approved: Callable[[int, Mapping[str, Any] | None], bool],
        notify: Callable[[dict[str, Any]], None],
        review_url: str = REVIEW_URL,
        start_recheck: Callable[[Mapping[str, Any]], str] | None = None,
        recheck: Callable[
            [
                Mapping[str, Any],
                Mapping[int | str, Mapping[str, Any]],
                Mapping[int | str, Mapping[str, Any]],
            ],
            list[str],
        ]
        | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        continue_overdue_swipes: Callable[[datetime], object],
        sleep: Callable[[float], None] | None = None,
        fetch_attempts: int = 3,
        retry_delay_s: float = 10.0,
        auto_apply_enabled: Callable[[], bool] = lambda: False,
        auto_apply: Callable[[int, Mapping[str, Any]], Any] | None = None,
    ) -> None:
        self._path = Path(data_dir) / "schedule.json"
        config_path = Path(data_dir) / "scheduler.json"
        config = json.loads(config_path.read_text()) if config_path.exists() else {}
        lead_hours = config.get("main_lead_hours", 24)
        if (
            isinstance(lead_hours, bool)
            or not isinstance(lead_hours, int | float)
            or not 1 <= lead_hours <= 168
        ):
            raise ValueError("scheduler.json main_lead_hours must be between 1 and 168")
        reminder_minutes = config.get("reminder_minutes", 120)
        if (
            isinstance(reminder_minutes, bool)
            or not isinstance(reminder_minutes, int)
            or not 30 <= reminder_minutes <= 1440
        ):
            raise ValueError("scheduler.json reminder_minutes must be between 30 and 1440")
        if fetch_attempts < 1 or retry_delay_s < 0:
            raise ValueError(
                "scheduler fetch attempts must be positive and retry delay non-negative"
            )
        self._main_lead = timedelta(hours=lead_hours)
        self.reminder_minutes = reminder_minutes
        self._fetch_snapshot = fetch_snapshot
        self._start_run = start_run
        self._start_recheck = start_recheck or (lambda _rules: self._start_run())
        self._latest_run = latest_run
        self._get_run = get_run
        self._approved = approved
        self._notify = notify
        self._review_url = review_url
        self._recheck = recheck or plan_stale_reasons
        self._now = now
        self._started_at = now()
        self.checked_gameweek: int | None = None
        self.stopped = Event()
        self._continue_swipes = continue_overdue_swipes
        self._sleep = sleep or self.stopped.wait
        self._fetch_attempts = fetch_attempts
        self._retry_delay = retry_delay_s
        self._auto_apply_enabled = auto_apply_enabled
        self._auto_apply = auto_apply

    def tick(self) -> None:
        """Process due milestones while the backend is running."""
        if self.stopped.is_set():
            return
        now = self._now()
        try:
            self._continue_swipes(now)
        except Exception as e:
            self._send(
                "failure",
                "A paused Shortlist Run could not continue",
                f"The paused Run could not resume ({type(e).__name__}).",
                urgent=True,
            )
        state = self._load()
        last_error: Exception | None = None
        snap: Snapshot | None = None
        for attempt in range(self._fetch_attempts):
            if attempt:
                self._sleep(self._retry_delay)
            if self.stopped.is_set():
                return
            try:
                snap = self._fetch_snapshot()
                break
            except GameweekNotOpenError:
                # FPL lags a few minutes behind a passed Deadline; the next tick tries again.
                self._save(state)
                return
            except Exception as e:
                last_error = e
        if self.stopped.is_set():
            return
        if snap is None:
            if not state.get("fetch_failure"):
                self._send(
                    "failure",
                    "Could not check the next FPL Deadline",
                    f"FPL data fetch failed after {self._fetch_attempts} tries "
                    f"({type(last_error).__name__}).",
                    urgent=True,
                )
            state["fetch_failure"] = True
            self._save(state)
            return
        state.pop("fetch_failure", None)
        deadline = snap.rules.next_deadline
        if deadline is None:
            if not state.get("deadline_failure"):
                self._send(
                    "failure",
                    "FPL has not published the next Deadline",
                    "Refresh FPL data manually.",
                    urgent=True,
                )
            state["deadline_failure"] = True
            self._save(state)
            return
        state.pop("deadline_failure", None)
        now = self._now()
        self._report_previous_deadlines(state, snap, now)
        key = str(snap.gameweek)
        gw = state.setdefault(key, {})
        gw["deadline"] = deadline.isoformat()
        state["last_seen_gameweek"] = max(
            state.get("last_seen_gameweek", snap.gameweek), snap.gameweek
        )
        due = deadline - self._main_lead
        if due <= now < deadline and not gw.get("main_started"):
            if self._started_at > due:
                gw.setdefault("missed_start_at", due.isoformat())
            if missed_at := gw.get("missed_start_at"):
                run_id = self._run_started_since(snap.gameweek, missed_at)
                if run_id is not None:
                    gw["main_run_id"] = run_id
                    gw["main_started"] = True
            else:
                self._start_main(gw)
        if gw.get("main_started") and not gw.get("plan_notified"):
            gw.setdefault("elements", _element_signatures(snap))
        self._notify_completed_plan(snap.gameweek, gw)
        self._notify_finished_in_play(snap, gw, now)
        if (
            now < deadline
            and now >= deadline - timedelta(hours=3)
            and gw.get("main_started")
            and gw.get("plan_notified")
            and not gw.get("rechecked")
        ):
            reasons = self._recheck(
                gw.get("plan", {}), gw.get("elements", {}), _element_signatures(snap)
            )
            if reasons:
                try:
                    gw["recheck_run_id"] = self._start_recheck(gw.get("rules", {}))
                    gw["rechecked"] = True
                    gw["recheck_started"] = True
                    gw["recheck_reasons"] = reasons
                    gw.pop("recheck_start_failure_notified", None)
                except RunInProgress:
                    pass
                except Exception as e:
                    if not gw.get("recheck_start_failure_notified"):
                        self._send(
                            "failure",
                            "The scheduled Plan re-check could not start",
                            f"The Run could not start ({type(e).__name__}).",
                            urgent=True,
                        )
                        gw["recheck_start_failure_notified"] = True
            else:
                gw["rechecked"] = True
        if (
            now < deadline
            and now >= deadline - timedelta(minutes=self.reminder_minutes)
            and gw.get("plan_notified")
            and not gw.get("reminded")
        ):
            if not self._approved(snap.gameweek, gw.get("plan")):
                remaining = max(0, int((deadline - now).total_seconds() // 3600))
                self._send(
                    "still-unapproved",
                    f"Gameweek {snap.gameweek} Plan still needs approval",
                    f"The Deadline is in about {remaining} hours. Open the review page now.",
                    urgent=True,
                )
            gw["reminded"] = True
        if (
            now < deadline
            and now >= deadline - timedelta(minutes=5)
            and gw.get("plan_notified")
            and not gw.get("auto_apply_attempted")
            and not self._approved(snap.gameweek, gw.get("plan"))
            and self._auto_apply_enabled()
        ):
            gw["auto_apply_attempted"] = True
            plan = gw.get("plan") or {}
            if self._auto_apply is None or not may_auto_apply(
                chip=plan.get("chip"), hit_cost=int(plan.get("hit_cost", 0))
            ):
                self._send(
                    "failure",
                    f"Gameweek {snap.gameweek} Plan was not auto-applied",
                    "Auto-apply requires a fresh Plan with no Hit and no Chip. Review it or use "
                    "the manual checklist.",
                    urgent=True,
                )
            else:
                try:
                    result = self._auto_apply(snap.gameweek, plan)
                    success = bool(getattr(result, "success", result))
                    message = str(getattr(result, "message", ""))
                except Exception as error:
                    success = False
                    message = f"Automatic apply failed ({type(error).__name__})."
                if success:
                    gw["auto_applied"] = True
                    self._send(
                        "apply-success",
                        f"Gameweek {snap.gameweek} Plan applied",
                        message or "FPL read-back matches the Plan.",
                    )
                else:
                    self._send(
                        "failure",
                        f"Gameweek {snap.gameweek} Plan needs manual changes",
                        (message + " " if message else "")
                        + "Open the review page and follow the manual checklist.",
                        urgent=True,
                    )
        if now >= deadline and not gw.get("deadline_reported"):
            gw["deadline_reported"] = True
            self._save(state)
            if not self._approved(snap.gameweek, gw.get("plan")) and not gw.get("auto_applied"):
                title = (
                    f"Gameweek {snap.gameweek} Plan missed its Deadline"
                    if not gw.get("plan_notified")
                    else f"Gameweek {snap.gameweek} was not approved before its Deadline"
                )
                self._send(
                    "failure",
                    title,
                    "The Deadline passed without an Approval. No FPL changes were made.",
                    urgent=True,
                )
        self._save(state)
        self.checked_gameweek = snap.gameweek

    def missed_gameweek(self) -> int | None:
        """Offer an owner-started Run only while the missed Gameweek can still be planned."""
        gameweek = self.checked_gameweek
        if gameweek is None:
            return None
        gw = self._load().get(str(gameweek), {})
        missed_at = gw.get("missed_start_at")
        if (
            missed_at
            and not gw.get("main_started")
            and self._now() < datetime.fromisoformat(gw["deadline"])
            and self._run_started_since(gameweek, missed_at) is None
        ):
            return gameweek
        return None

    def _run_started_since(self, gameweek: int, due_at: str) -> str | None:
        run = self._latest_run()
        if (
            run is not None
            and run.get("gameweek") == gameweek
            and run.get("started_at")
            and datetime.fromisoformat(run["started_at"]) >= datetime.fromisoformat(due_at)
        ):
            return cast(str, run["run_id"])
        return None

    def _start_main(self, gw: dict[str, Any]) -> None:
        try:
            gw["main_run_id"] = self._start_run()
            gw["main_started"] = True
            gw.pop("main_start_failure_notified", None)
        except RunInProgress:
            pass  # A running or paused Run owns the checkpoint. Try again next tick.
        except Exception as e:
            if not gw.get("main_start_failure_notified"):
                self._send(
                    "failure",
                    "The scheduled Plan could not start",
                    f"The Run could not start ({type(e).__name__}).",
                    urgent=True,
                )
                gw["main_start_failure_notified"] = True

    def _notify_finished_in_play(self, snap: Snapshot, gw: dict[str, Any], now: datetime) -> None:
        """Once the Gameweek in play has final data, say a Plan made during it can be refreshed."""
        in_play = gameweek_window(snap.bootstrap, now=now).in_play
        if in_play is not None:
            gw["in_play"] = in_play
            return
        locked = gw.get("in_play")
        if locked is None or gw.get("in_play_finished_notified"):
            return
        gw["in_play_finished_notified"] = True
        run = self._latest_run()
        if run is None or run.get("status") != "done" or run.get("gameweek") != snap.gameweek:
            return
        self._send(
            "plan-refresh",
            f"Gameweek {locked} has finished",
            f"The Gameweek {snap.gameweek} Plan was made before Gameweek {locked}'s final data. "
            "Open the review page: a refreshed Plan is one click away.",
        )

    def _notify_completed_plan(self, gameweek: int, gw: dict[str, Any]) -> None:
        if not gw.get("main_started"):
            return
        expected_id = (
            gw.get("recheck_run_id")
            if gw.get("recheck_started") and not gw.get("recheck_completed")
            else gw.get("main_run_id")
        )
        run = self._get_run(expected_id) if self._get_run and expected_id else self._latest_run()
        if run is None or run.get("status") not in {"done", "failed"}:
            return
        if gw.get("recheck_started") and not gw.get("recheck_completed"):
            if run.get("run_id") != gw.get("recheck_run_id"):
                return
            if run["status"] == "failed":
                self._notify_run_failure(run, f"Gameweek {gameweek} Plan re-check failed")
            elif run.get("gameweek") != gameweek:
                return
            elif run.get("plan") != gw.get("plan"):
                self._send(
                    "plan-changed",
                    f"Gameweek {gameweek} Plan changed",
                    "The updated Plan needs your approval. Open the review page to see the diff.",
                    urgent=True,
                )
                gw["plan"] = run.get("plan")
                gw["rules"] = run.get("rules") or {}
                gw["plan_changed"] = True
                gw["recheck_completed_at"] = self._now().isoformat()
            gw["recheck_completed"] = True
            return
        if run.get("run_id") != gw.get("main_run_id"):
            return
        if gw.get("plan_notified"):
            return
        if run["status"] == "failed":
            self._notify_run_failure(run, f"Gameweek {gameweek} Plan failed")
        elif run.get("gameweek") != gameweek:
            return
        else:
            self._send(
                "plan-ready",
                f"Gameweek {gameweek} Plan ready",
                "Review and approve it before the Deadline.",
            )
            gw["plan"] = run.get("plan") or {}
            gw["rules"] = run.get("rules") or {}
            # The first fresh Snapshot observed after the Run completes anchors the −3h check.
            # Workflow-created Snapshots are retained independently for audit.
        gw["plan_notified"] = True

    def _report_previous_deadlines(
        self, state: dict[str, Any], snap: Snapshot, now: datetime
    ) -> None:
        last_seen = state.get("last_seen_gameweek")
        if not isinstance(last_seen, int) or last_seen >= snap.gameweek:
            return
        events = {event["id"]: event for event in snap.bootstrap.get("events", [])}
        for gameweek in range(last_seen, snap.gameweek):
            gw = state.setdefault(str(gameweek), {})
            event = events.get(gameweek, {})
            raw_deadline = gw.get("deadline") or event.get("deadline_time")
            if not raw_deadline or gw.get("deadline_reported"):
                continue
            deadline = datetime.fromisoformat(str(raw_deadline).replace("Z", "+00:00"))
            gw["deadline"] = deadline.isoformat()
            if deadline > now:
                continue
            gw["deadline_reported"] = True
            self._save(state)
            if not self._approved(gameweek, gw.get("plan")):
                title = (
                    f"Gameweek {gameweek} Plan missed its Deadline"
                    if not gw.get("plan_notified")
                    else f"Gameweek {gameweek} was not approved before its Deadline"
                )
                self._send(
                    "failure",
                    title,
                    "The Deadline passed while the Mac was unavailable. No FPL changes were made.",
                    urgent=True,
                )
        state["last_seen_gameweek"] = snap.gameweek

    def _notify_run_failure(self, run: Mapping[str, Any], title: str) -> None:
        failure = run.get("failure") or {}
        self._send("failure", title, failure.get("message", "See review page."), urgent=True)

    def _send(self, kind: str, title: str, body: str, *, urgent: bool = False) -> None:
        self._notify(
            {
                "kind": kind,
                "title": title,
                "body": body,
                "urgent": urgent,
                "url": self._review_url,
                "manual_fallback": dict(MANUAL_FALLBACK),
            }
        )

    def _load(self) -> dict[str, Any]:
        try:
            return cast(dict[str, Any], json.loads(self._path.read_text()))
        except FileNotFoundError:
            return {}

    def _save(self, state: dict[str, Any]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self._path.parent,
                prefix=f".{self._path.name}.",
                suffix=".tmp",
                delete=False,
            ) as temporary:
                temporary_path = Path(temporary.name)
                json.dump(state, temporary, sort_keys=True)
            os.replace(temporary_path, self._path)
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)


def _element_signatures(snap: Snapshot) -> dict[int | str, Mapping[str, Any]]:
    return {
        player["id"]: {"status": player.get("status", "a"), "now_cost": player["now_cost"]}
        for player in snap.bootstrap["elements"]
    }
