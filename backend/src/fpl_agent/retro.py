"""Deterministic retrospective comparisons and bounded Lesson derivation."""

from __future__ import annotations

import builtins
import contextlib
import json
import os
import re
import sqlite3
import threading
import uuid
from collections import defaultdict
from collections.abc import Callable
from dataclasses import asdict, is_dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Protocol, cast

from fpl_agent.applier import LOGIN_HINT, InvalidGrant
from fpl_agent.fpl_client import FplApiError, FplClient, FplResponse
from fpl_agent.llm.grounding import capitalised_words, check_grounding, saved_problems
from fpl_agent.llm.prompts import load_prompt
from fpl_agent.llm.router import (
    AllProvidersFailed,
    CallCapReached,
    GroundingRejected,
    LlmUnavailable,
    RetryCapReached,
)
from fpl_agent.progress import RETROSPECTIVE_STAGES, progress_for
from fpl_agent.retro_baseline import baseline_report
from fpl_agent.retro_cards import (
    card_outcomes,
    curation_comparison,
    expert_picks,
    expert_records,
)
from fpl_agent.retro_choices import (
    actual_choices,
    approved_choices,
    compare_choices,
    projected_points,
    recommended_choices,
)
from fpl_agent.retro_lesson_history import LessonHistory
from fpl_agent.retro_review import (
    DEFAULT_TEAM_LIMIT,
    NOTE_KINDS,
    check_notes,
    club_position_trends,
    code_notes,
    review_rows,
    team_review,
)
from fpl_agent.rules import is_final
from fpl_agent.shadow import ShadowLog
from fpl_agent.shortlist.store import list_swipes
from fpl_agent.snapshot import Snapshot, SnapshotStore
from fpl_agent.workflow.lessons import (
    EVIDENCE_WINDOW,
    LIFETIME_GWS,
    Lesson,
    LessonEvidence,
    derive_lessons,
)

if TYPE_CHECKING:
    from fpl_agent.workflow.store import AgentStore

RETRO_NODE = "retrospective"
# Notes that cite a row of the review (spec T3). The evaluated default (v1) predates citations
# and stays what the offline evals compare, so the Retrospective names v3 itself.
NOTES_PROMPT_VERSION = "v3"
# Notes that code wrote because no model answered are retried later (spec T3). A provider that
# cannot answer is probed at most once per interval, by one call, and the pass then stops. Notes
# the model answered but failed validation get MAX_NOTE_ATTEMPTS tries in all, an interval apart.
NOTES_RETRY_INTERVAL = timedelta(hours=1)
MAX_NOTE_ATTEMPTS = 3
REPORT_VERSION = 3  # 2: team, trends and cited notes (#199); 3: cards and experts (#200)
RETRO_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "went_well": {"type": "array", "items": {"type": "string"}, "maxItems": 3},
        "went_wrong": {"type": "array", "items": {"type": "string"}, "maxItems": 3},
        "improve": {"type": "array", "items": {"type": "string"}, "maxItems": 3},
    },
    "required": ["went_well", "went_wrong", "improve"],
    "additionalProperties": False,
}
_NOTE: dict[str, Any] = {
    "type": "object",
    "properties": {"text": {"type": "string"}, "cite": {"type": "string"}},
    "required": ["text", "cite"],
    "additionalProperties": False,
}
# The Retrospective's own notes: each cites a row of the review (spec T3).
NOTES_SCHEMA: dict[str, Any] = {
    **RETRO_SCHEMA,
    "properties": {kind: {"type": "array", "items": _NOTE, "maxItems": 3} for kind in NOTE_KINDS},
}


class Swipe(Protocol):
    run_id: str
    gameweek: int
    player_id: int
    kind: str
    decision: str
    created_at: str


class SwipeSource(Protocol):
    def list_swipes(self, gameweek: int) -> list[Swipe]: ...


class ShortlistSwipeSource:
    """Reads the #9 Swipe history from this Retrospective's agent database."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path

    def list_swipes(self, gameweek: int) -> list[Swipe]:
        return cast(list[Swipe], list_swipes(gameweek, db_path=self.db_path))


def team_id(data_dir: Path | None = None) -> int:
    """Use the optional team id override when no signed-in identity provider is configured."""
    value = os.environ.get("FPL_TEAM_ID")
    if not value or not value.isdigit():
        raise ValueError("Sign in with `make fpl-login` or set FPL_TEAM_ID as an override")
    return int(value)


def compare_gameweek(
    *,
    gameweek: int,
    live: dict[str, Any],
    picks: dict[str, Any],
    plan: dict[str, Any] | None,
    recommended: dict[str, Any] | None,
    final_points: int,
    transfers: list[dict[str, Any]] | None = None,
    swipes: list[Swipe] | None = None,
) -> dict[str, Any]:
    """Compare final FPL results to deterministic plan/pick facts; no model supplies numbers."""
    points = {p["id"]: p["stats"]["total_points"] for p in live.get("elements", [])}
    selected = picks.get("picks", [])
    captain = next((p for p in selected if p.get("is_captain")), None)
    starters = [p for p in selected if p.get("position", 16) <= 11]
    best = max((p["element"] for p in starters), key=lambda pid: points.get(pid, 0), default=None)
    captain_id = captain.get("element") if captain else None
    captain_loss = None
    if captain_id is not None and best is not None:
        captain_loss = max(0, points.get(best, 0) - points.get(captain_id, 0))
    bench_ids = {p["element"] for p in selected if p.get("position", 0) > 11}
    bench_points = sum(points.get(pid, 0) for pid in bench_ids)
    hist = picks.get("entry_history", {})
    hit_cost = int(hist.get("event_transfers_cost", 0))
    active_chip = picks.get("active_chip") or hist.get("active_chip")
    chip_points: int | None = (
        sum(
            points.get(p["element"], 0) * p.get("multiplier", 1)
            for p in selected
            if p.get("position", 16) > 11
        )
        if active_chip == "bboost"
        else points.get(captain_id, 0)
        if active_chip == "3xc"
        else None
    )
    projected = None if plan is None else plan.get("projected_points")
    projection_delta = None if projected is None else round(final_points - projected, 1)
    actual_players = sum(points.get(p["element"], 0) * p.get("multiplier", 1) for p in starters)
    swipe_docs = [_swipe_doc(swipe) for swipe in swipes or []]
    return {
        "gameweek": gameweek,
        "actual_points": final_points,
        "actual_player_points": actual_players,
        "projected_points": projected,
        "projection_delta": projection_delta,
        "captain": {"chosen": captain_id, "best": best, "points_lost": captain_loss},
        "bench_points": bench_points,
        "hit": {"cost": hit_cost, "gain": 0},
        "chip": (
            {
                "name": active_chip,
                "points": chip_points,
                "team_points": final_points,
                "vs_projection": projection_delta,
            }
            if active_chip
            else None
        ),
        "recommended": recommended,
        "actual_picks": [p["element"] for p in selected],
        "actual_transfers": transfers or [],
        "swipes": swipe_docs,
        "swipe_summary": _swipe_summary(swipe_docs),
        "decision_comparison": _decision_comparison(
            recommended or plan, captain_id, transfers or []
        ),
        "attribution": _attribution(
            plan,
            selected,
            final_points,
            projected,
            {p["id"]: p["stats"].get("minutes", 0) for p in live.get("elements", [])},
            recommended,
            captain_id,
            transfers or [],
        ),
        "narrative": {"went_well": [], "went_wrong": [], "improve": [], "source": "code"},
    }


def _swipe_doc(swipe: Swipe) -> dict[str, Any]:
    if is_dataclass(swipe):
        return asdict(swipe)
    return {
        key: getattr(swipe, key)
        for key in ("run_id", "gameweek", "player_id", "kind", "decision", "created_at")
    }


def _swipe_summary(swipes: list[dict[str, Any]]) -> dict[str, int]:
    summary: dict[str, int] = defaultdict(int)
    for swipe in swipes:
        summary[swipe["decision"]] += 1
    return dict(summary)


def _attribution(
    plan: dict[str, Any] | None,
    selected: list[dict[str, Any]],
    actual: int,
    projected: Any,
    minutes: dict[int, int],
    recommended: dict[str, Any] | None,
    actual_captain: int | None,
    actual_transfers: list[dict[str, Any]],
) -> list[str]:
    reasons: list[str] = []
    if projected is not None and actual != projected:
        reasons.append("projection_error")
    if plan:
        planned = set(plan.get("starting_xi", [])) | set(plan.get("bench", []))
        owned = {p["element"] for p in selected}
        if planned and planned != owned:
            reasons.append("owner_override")
    if plan and any(minutes.get(pid, 0) == 0 for pid in plan.get("starting_xi", [])):
        reasons.append("availability_surprise")
    comparison = _decision_comparison(recommended or plan, actual_captain, actual_transfers)
    if comparison["changed"]:
        reasons.append("owner_override")
    if not reasons:
        reasons.append("variance")
    return reasons


def _decision_comparison(
    recommended: dict[str, Any] | None,
    actual_captain: int | None,
    actual_transfers: list[dict[str, Any]],
) -> dict[str, Any]:
    if not recommended:
        return {"captain": None, "transfers": {"recommended": [], "actual": []}, "changed": False}
    captain = recommended.get("captain")
    if isinstance(captain, dict):
        captain = captain.get("id")
    expected_transfers = recommended.get("transfers", [])
    expected_pairs = sorted(
        (int(t[0]), int(t[1]))
        if isinstance(t, list)
        else (
            int(t.get("out_id", t.get("element_out", 0))),
            int(t.get("in_id", t.get("element_in", 0))),
        )
        for t in expected_transfers
    )
    actual_pairs = sorted(
        (int(t.get("element_out", 0)), int(t.get("element_in", 0))) for t in actual_transfers
    )
    captain_changed = captain is not None and actual_captain != captain
    transfers_changed = expected_pairs != actual_pairs
    return {
        "captain": {"recommended": captain, "actual": actual_captain, "changed": captain_changed},
        "transfers": {
            "recommended": expected_pairs,
            "actual": actual_pairs,
            "changed": transfers_changed,
        },
        "changed": captain_changed or transfers_changed,
    }


class GameweekNotFinishedError(ValueError):
    """The Gameweek is still in play: its results do not exist yet. Not a failure."""

    def __init__(self, gameweek: int) -> None:
        self.gameweek = gameweek
        self.message = f"Available when Gameweek {gameweek} finishes."
        super().__init__(f"Gameweek points are not final. {self.message}")


class NoChoicesError(ValueError):
    """Neither the owner nor the agent recorded a choice for the Gameweek."""

    def __init__(self, gameweek: int) -> None:
        self.message = f"There are no choices to review for Gameweek {gameweek}."
        super().__init__(self.message)


class RetrospectiveService:
    """One Retrospective per eligible Gameweek, with a separately recorded review."""

    def __init__(
        self,
        data_dir: Path,
        *,
        client: FplClient | None = None,
        entry_id: int | None = None,
        entry_id_provider: Any = None,
        router_factory: Any = None,
        swipe_source: SwipeSource | None = None,
        prompt_version: str | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ):
        self._now = now
        # Generation is serial, so a Gameweek is never generated twice; the saved reports have
        # their own lock so Done never waits for a generation.
        self._generation_lock = threading.Lock()
        self._file_lock = threading.Lock()
        self.data_dir = Path(data_dir)
        self.client = client or FplClient()
        self.lesson_history = LessonHistory(self.data_dir, self.client)
        self.entry_id = entry_id
        self.entry_id_provider = entry_id_provider
        self.router_factory = router_factory
        self.prompt_version = prompt_version or NOTES_PROMPT_VERSION
        load_prompt("retrospective", self.prompt_version)
        self.swipe_source = swipe_source or ShortlistSwipeSource(self.data_dir / "agent.db")
        self._auto_stop = threading.Event()
        self._auto_thread: threading.Thread | None = None
        self._jobs: dict[str, dict[str, Any]] = {}
        self._jobs_lock = threading.Lock()
        self._providers_down_until: datetime | None = None

    def status(self, gameweek: int) -> dict[str, Any]:
        """Where this Gameweek's Retrospective stands. Reading it changes nothing."""
        job_id = None
        saved = self._saved(gameweek)
        if saved is not None:
            state = "done" if saved.get("reviewed_at") else "review"
        else:
            with self._jobs_lock:
                job_id = self._running_job(gameweek)
            if job_id is not None:
                state = "generating"
            else:
                try:
                    self._require_eligible(gameweek, self.client.get("/bootstrap-static/").body)
                    state = "ready"
                except GameweekNotFinishedError:
                    state = "not_final"
                except NoChoicesError:
                    state = "not_eligible"
        return {"gameweek": gameweek, "state": state, "job_id": job_id}

    def mark_done(self, gameweek: int) -> dict[str, Any]:
        """The owner's explicit Done: the only thing that records a review."""
        with self._file_lock:
            docs = self.list()
            doc = next((item for item in docs if item["gameweek"] == gameweek), None)
            if doc is None:
                raise KeyError(f"Gameweek {gameweek} has no Retrospective yet")
            if not doc.get("reviewed_at"):
                doc["reviewed_at"] = self._now().isoformat()
                self._write(docs)
            return doc

    def is_reviewed(self, gameweek: int) -> bool:
        return bool((self._saved(gameweek) or {}).get("reviewed_at"))

    def season_actuals(self) -> builtins.list[dict[str, int]]:
        """Final FPL scores, including Gameweeks with no recorded choices or saved report."""
        boot = self.client.get("/bootstrap-static/").body
        final = {event["id"] for event in boot.get("events", []) if is_final(event)}
        if not final:
            return []
        scores = self._history_scores(self._entry())
        return [
            {"gameweek": gw, "actual_points": scores[gw]} for gw in sorted(final & scores.keys())
        ]

    def start_run(self, gameweek: int) -> str:
        if self._saved(gameweek) is None:
            self._require_eligible(gameweek, self.client.get("/bootstrap-static/").body)
        return self._start_job(gameweek)

    def start_prior_review(self, snapshot: Snapshot) -> Literal["unavailable", "pending", "done"]:
        """Open the previous Gameweek's pending review using the planning Run's finality data."""
        gameweek = snapshot.gameweek - 1
        if gameweek < 1:
            return "unavailable"
        try:
            self._require_final(gameweek, snapshot.bootstrap)
        except GameweekNotFinishedError:
            return "unavailable"
        saved = self._saved(gameweek)
        if saved is not None:
            return "done" if saved.get("reviewed_at") else "pending"
        if not self._has_choices(gameweek):
            return "unavailable"
        self._start_job(gameweek)
        return "pending"

    def lessons_excluding(self, store: AgentStore, gameweek: int) -> builtins.list[Lesson]:
        """Use the Lessons that existed before the prior Gameweek being bypassed."""
        history = store.load_lesson_evidence()
        if gameweek not in history:
            return store.load_lessons()
        return self._lessons_through(
            {gw: rows for gw, rows in history.items() if gw < gameweek}, store.load_lessons()
        )

    @staticmethod
    def _lessons_through(
        history: dict[int, builtins.list[LessonEvidence]], stored: builtins.list[Lesson]
    ) -> builtins.list[Lesson]:
        enabled = {lesson.id: lesson.enabled for lesson in stored}
        return [
            replace(lesson, enabled=enabled.get(lesson.id, True))
            for lesson in derive_lessons(history)
        ]

    def reports_with_lessons(self, store: AgentStore) -> builtins.list[dict[str, Any]]:
        history = store.load_lesson_evidence()
        stored = store.load_lessons()
        return [
            {
                **report,
                "lessons": [
                    asdict(lesson)
                    for lesson in self._lessons_through(
                        {gw: rows for gw, rows in history.items() if gw <= report["gameweek"]},
                        stored,
                    )
                    if lesson.expires_gw == report["gameweek"] + LIFETIME_GWS
                ],
            }
            for report in self.list()
        ]

    def _start_job(self, gameweek: int) -> str:
        job_id, created = self._open_job(gameweek)
        if created:
            threading.Thread(target=self._run_job, args=(job_id, gameweek), daemon=True).start()
        return job_id

    def _open_job(self, gameweek: int) -> tuple[str, bool]:
        with self._jobs_lock:
            prior = next(
                (job for job in reversed(self._jobs.values()) if job["gameweek"] == gameweek),
                None,
            )
            if prior and prior["status"] == "running":
                return prior["job_id"], False
            attempt = 1
            if prior is not None and prior["status"] == "failed":
                # Scheduled retries may repeat for a while. Reuse the Run ID and put the
                # refreshed entry at the end so the shared view selects it as the latest.
                job_id = prior["job_id"]
                attempt = prior["attempt"] + 1
                del self._jobs[job_id]
            else:
                job_id = uuid.uuid4().hex[:12]
            self._jobs[job_id] = {
                "job_id": job_id,
                "gameweek": gameweek,
                "attempt": attempt,
                "status": "running",
                "progress": progress_for(RETROSPECTIVE_STAGES, "fetch results", 0),
            }
        return job_id, True

    def _running_job(self, gameweek: int) -> str | None:
        return next(
            (
                job_id
                for job_id, job in self._jobs.items()
                if job["gameweek"] == gameweek and job["status"] == "running"
            ),
            None,
        )

    def job_status(self, job_id: str) -> dict[str, Any] | None:
        with self._jobs_lock:
            job = self._jobs.get(job_id)
            return None if job is None else dict(job)

    def progress_runs(self) -> list[dict[str, Any]]:
        with self._jobs_lock:
            # Keep active work visible and retain the latest result for the viewed Gameweek.
            latest: dict[int, dict[str, Any]] = {}
            for job in reversed(self._jobs.values()):
                latest.setdefault(job["gameweek"], dict(job))
            return list(latest.values())

    def _run_job(
        self, job_id: str, gameweek: int, *, raise_on_failure: bool = False
    ) -> dict[str, Any] | None:
        completed = 0

        def report(stage: str) -> None:
            nonlocal completed
            progress = progress_for(RETROSPECTIVE_STAGES, stage, min(99, completed))
            with self._jobs_lock:
                self._jobs[job_id]["progress"] = progress

        def finish_stage(stage: str) -> None:
            nonlocal completed
            completed += next(item.weight for item in RETROSPECTIVE_STAGES if item.name == stage)
            report(stage)

        try:
            result = self.run(gameweek, on_stage=report, on_stage_complete=finish_stage)
            with self._jobs_lock:
                self._jobs[job_id].update(
                    status="done",
                    progress={
                        "stage": "complete",
                        "context": "Retrospective saved.",
                        "percent": 100,
                        "state": "complete",
                    },
                )
            return result
        except Exception as error:
            with self._jobs_lock:
                job = self._jobs[job_id]
                job.update(status="failed", error=f"Retrospective failed ({type(error).__name__}).")
                job["progress"] = {**job["progress"], "state": "failed"}
            if raise_on_failure:
                raise
            return None

    def run_finalized(self) -> list[dict[str, Any]]:
        """Generate missing reports and recalculate reports from older versions.

        Reads saved Runs only: it starts no Run and never touches the current checkpoint.
        One Gameweek that cannot be generated does not hold back the others.
        """
        boot = self.client.get("/bootstrap-static/").body
        results = []
        failure: Exception | None = None
        saved_reports = {doc["gameweek"]: doc for doc in self.list()}
        for event in boot.get("events", []):
            gw = int(event["id"])
            if not is_final(event):
                continue
            saved = saved_reports.get(gw)
            if saved is not None and saved.get("report_version", 0) >= REPORT_VERSION:
                continue
            if saved is None and not self._has_choices(gw):
                continue
            job_id, created = self._open_job(gw)
            if not created:
                continue
            try:
                result = self._run_job(job_id, gw, raise_on_failure=True)
                assert result is not None
                results.append(result)
            except Exception as error:
                failure = failure or error
        try:
            self.lesson_history.update(boot)
        except Exception as error:
            failure = failure or error
        try:
            self.retry_notes()
        except Exception as error:
            failure = failure or error
        if failure is not None:
            raise failure
        return results

    def retry_notes(self) -> builtins.list[int]:
        """Ask again for the notes code wrote because no model answered; newest Gameweek first.

        Only the notes of a saved report change. A provider found unavailable ends the pass, and is
        not asked again until the interval passes, so nothing is spent while providers are down.
        Returns the Gameweeks whose notes the model now wrote.
        """
        if self.router_factory is None:
            return []
        upgraded: builtins.list[int] = []
        for doc in sorted(self.list(), key=lambda item: item["gameweek"], reverse=True):
            if not self._notes_due(doc):
                continue
            narrative = self._retry_notes_for(doc["gameweek"])
            if narrative is None:
                continue
            if narrative["source"] == "llm":
                upgraded.append(doc["gameweek"])
            elif narrative["retry"]["reason"] == "providers":
                break
        return upgraded

    def _notes_due(self, doc: dict[str, Any]) -> bool:
        narrative = doc.get("narrative") or {}
        if narrative.get("source") != "code" or doc.get("report_version", 0) < REPORT_VERSION:
            return False
        retry = narrative.get("retry")
        if retry is None:  # saved before the reason was recorded: one try finds out
            return True
        if retry.get("reason") == "providers":
            return not self._providers_are_down()
        if retry.get("attempts", 0) >= MAX_NOTE_ATTEMPTS:
            return False
        last = retry.get("last_at")
        return last is None or self._now() >= datetime.fromisoformat(last) + NOTES_RETRY_INTERVAL

    def _providers_are_down(self) -> bool:
        return self._providers_down_until is not None and self._now() < self._providers_down_until

    def _retry_notes_for(self, gameweek: int) -> dict[str, Any] | None:
        with self._generation_lock:
            saved = self._saved(gameweek)
            if saved is None or not self._notes_due(saved):
                return None
            boot = self.client.get("/bootstrap-static/").body
            body = {key: value for key, value in saved.items() if key != "narrative"}
            attempts = (saved["narrative"].get("retry") or {}).get("attempts", 0)
            narrative = self._notes(gameweek, boot, body, review_rows(saved), attempts)
            with self._file_lock:  # Done or another write may have happened meanwhile
                docs = self.list()
                current = next((item for item in docs if item["gameweek"] == gameweek), None)
                if current is None:
                    return None
                current["narrative"] = narrative
                self._write(docs)
            return narrative

    def start_auto(self, *, interval_s: float = 900) -> None:
        """Poll FPL finality in a daemon thread for the local service."""
        if self._auto_thread is not None and self._auto_thread.is_alive():
            return
        self._auto_stop.clear()

        def poll() -> None:
            while not self._auto_stop.is_set():
                try:
                    self.run_finalized()
                    status_path = self.data_dir / "retrospective-status.json"
                    status_path.unlink(missing_ok=True)
                except Exception as e:
                    self.data_dir.mkdir(parents=True, exist_ok=True)
                    message = (
                        f"Automatic Retrospective needs a fresh FPL sign-in; {LOGIN_HINT}."
                        if isinstance(e, InvalidGrant)
                        else f"Automatic Retrospective failed ({type(e).__name__})."
                    )
                    (self.data_dir / "retrospective-status.json").write_text(
                        json.dumps({"error": message})
                    )
                self._auto_stop.wait(interval_s)

        self._auto_thread = threading.Thread(target=poll, name="fpl-retrospective", daemon=True)
        self._auto_thread.start()

    def stop_auto(self) -> None:
        self._auto_stop.set()
        if self._auto_thread is not None:
            self._auto_thread.join(timeout=2)
            self._auto_thread = None

    def run(
        self,
        gameweek: int,
        *,
        on_stage: Callable[[str], None] | None = None,
        on_stage_complete: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        """Generate or recalculate the Retrospective, or return the current saved report."""
        with self._generation_lock:
            saved = self._saved(gameweek)
            if saved is not None and saved.get("report_version", 0) >= REPORT_VERSION:
                return saved
            return self._generate(gameweek, saved is not None, on_stage, on_stage_complete)

    def _generate(
        self,
        gameweek: int,
        recalculate: bool,
        on_stage: Callable[[str], None] | None,
        on_stage_complete: Callable[[str], None] | None,
    ) -> dict[str, Any]:
        def stage(name: str) -> None:
            if on_stage:
                on_stage(name)

        def complete(name: str) -> None:
            if on_stage_complete:
                on_stage_complete(name)

        stage("fetch results")
        boot = self.client.get("/bootstrap-static/").body
        if recalculate:
            self._require_final(gameweek, boot)
        else:
            self._require_eligible(gameweek, boot)
        eid = self._entry()
        picks = self.client.get(f"/entry/{eid}/event/{gameweek}/picks/").body
        score = self._history_scores(eid).get(gameweek)
        transfers = self.client.get(f"/entry/{eid}/transfers/").body
        live = self.client.get(f"/event/{gameweek}/live/").body
        points = {p["id"]: p["stats"]["total_points"] for p in live.get("elements", [])}
        complete("fetch results")
        stage("compare")
        if score is None:
            raise ValueError("FPL history has no score for this Gameweek")
        gw_transfers = [t for t in transfers if int(t.get("event", -1)) == gameweek]
        transfer_gain = sum(
            points.get(int(t["element_in"]), 0) - points.get(int(t["element_out"]), 0)
            for t in gw_transfers
        )
        run = next((r for r in self._runs(gameweek) if r.get("plan")), None)
        projected = projected_points(run, gameweek)
        plan = {**run["plan"], "projected_points": projected} if run else None
        player_names = {int(p["id"]): str(p["web_name"]) for p in boot.get("elements", [])}
        approval = self._approval(gameweek)
        doc = compare_gameweek(
            gameweek=gameweek,
            live=live,
            picks=picks,
            plan=plan,
            recommended=plan,
            final_points=score,
            transfers=gw_transfers,
            swipes=self.swipe_source.list_swipes(gameweek),
        )
        for key in ("chosen", "best"):
            doc["captain"][f"{key}_name"] = player_names.get(doc["captain"][key])
        doc["decisions"] = compare_choices(
            recommended=recommended_choices(run),
            approved=approved_choices(approval),
            actual=actual_choices(picks, gw_transfers),
            applied=approval is not None and self._applied(approval.get("plan_id")),
            names=player_names,
        )
        doc["hit"]["gain"] = transfer_gain
        doc["actual_net_points"] = score - doc["hit"]["cost"]
        doc["baseline_comparison"] = baseline_report(
            bootstrap=boot,
            live=live,
            run=run,
            approval=approval,
            # The FPL result is the Plan's only when FPL was read back and still matches it.
            fpl_result=(doc["actual_net_points"], doc["hit"]["cost"])
            if doc["decisions"]["plan_status"] == "applied"
            and not doc["decisions"]["changed"]["actual"]
            else None,
        )
        doc["team"], doc["trends"] = self._parts(gameweek, boot, picks, live, gw_transfers, run)
        doc["cards"], doc["experts"] = self._cards_and_experts(gameweek, points, player_names)
        complete("compare")
        stage("explain")
        rows = review_rows(doc)
        doc["narrative"] = self._notes(gameweek, boot, doc, rows)
        complete("explain")
        stage("save lessons")
        with contextlib.suppress(FplApiError):
            self.lesson_history.update(boot, incremental=True)
        doc["report_version"] = REPORT_VERSION
        with self._file_lock:
            # Read Done under the file lock in case the owner reviewed during recalculation.
            existing = {item["gameweek"]: item for item in self.list()}
            previous = existing.get(gameweek, {})
            doc["generated_at"] = previous.get("generated_at") or self._now().isoformat()
            doc["reviewed_at"] = previous.get("reviewed_at")
            existing[gameweek] = doc
            docs = [existing[gw] for gw in sorted(existing)]
            self._write(docs)
        complete("save lessons")
        return cast("dict[str, Any]", json.loads(json.dumps(doc)))  # exactly as saved

    def _parts(
        self,
        gameweek: int,
        boot: dict[str, Any],
        picks: dict[str, Any],
        live: dict[str, Any],
        gw_transfers: builtins.list[dict[str, Any]],
        run: dict[str, Any] | None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """ "Your team" and "Club and position trends" (spec T1), from final data and saved Runs."""
        from fpl_agent.workflow.store import AgentStore

        stats = {int(p["id"]): p["stats"] for p in live.get("elements", [])}
        projections = {
            int(pid): float(value["by_gameweek"][str(gameweek)])
            for pid, value in ((run or {}).get("projections") or {}).items()
            if str(gameweek) in value.get("by_gameweek", {})
        }
        paths = SnapshotStore(self.data_dir).paths(gameweek)
        deadline = SnapshotStore.load(paths[-1]).bootstrap if paths else None
        limit = (boot.get("game_settings") or {}).get("squad_team_limit", DEFAULT_TEAM_LIMIT)
        team = team_review(
            gameweek=gameweek,
            bootstrap=boot,
            deadline_bootstrap=deadline,
            picks=picks,
            live={
                pid: {**row, "total_points": row.get("total_points", 0)}
                for pid, row in stats.items()
            },
            transfers=gw_transfers,
            projections=projections,
            pre_run_team=(run or {}).get("pre_run_team"),
            team_limit=int(limit),
        )
        # The trends need this Gameweek's evidence, which the history normally records last.
        with contextlib.suppress(FplApiError):
            self.lesson_history.update(boot, incremental=True)
        evidence = AgentStore(self.data_dir / "agent.db").load_lesson_evidence()
        window = sorted(gw for gw in evidence if gw <= gameweek)[-EVIDENCE_WINDOW:]
        final_stats = {gameweek: stats}
        for gw in window:
            if gw not in final_stats:
                with contextlib.suppress(FplApiError):
                    body = self.client.get(f"/event/{gw}/live/").body
                    final_stats[gw] = {int(p["id"]): p["stats"] for p in body.get("elements", [])}
        kinds = {int(p["id"]): (int(p["team"]), int(p["element_type"])) for p in boot["elements"]}
        owned = {
            kinds[int(p["element"])] for p in picks.get("picks", []) if int(p["element"]) in kinds
        }
        trends = club_position_trends(
            gameweek=gameweek, evidence=evidence, stats=final_stats, bootstrap=boot, owned=owned
        )
        return team, trends

    def _cards_and_experts(
        self, gameweek: int, points: dict[int, int], names: dict[int, str]
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """ "Cards and experts" (spec T1, T4): the Run that showed the cards is the one scored."""
        from fpl_agent.workflow.store import AgentStore

        runs = self._runs(gameweek)
        run = next((r for r in runs if r.get("plan") and r.get("shortlist")), None) or next(
            (r for r in runs if r.get("shortlist")), None
        )
        run_id = (run or {}).get("run_id")
        cards = list((run or {}).get("shortlist") or [])
        projections = {
            int(pid): float(value["by_gameweek"][str(gameweek)])
            for pid, value in ((run or {}).get("projections") or {}).items()
            if str(gameweek) in value.get("by_gameweek", {})
        }
        swipes = [
            _swipe_doc(swipe)
            for swipe in self.swipe_source.list_swipes(gameweek)
            if swipe.run_id == run_id
        ]
        outcome = card_outcomes(cards=cards, swipes=swipes, points=points, projections=projections)
        shadow = [
            row
            for row in ShadowLog(self.data_dir).read()
            if run_id is not None and row.get("run_id") == run_id
        ]
        outcome["comparison"] = curation_comparison(
            shadow_rows=shadow,
            bench_ids={int(str(c["player_id"])) for c in cards if c.get("category") == "bench"},
            points=points,
            names=names,
        )
        saved = None
        if run_id is not None and (self.data_dir / "agent.db").exists():
            saved = AgentStore(self.data_dir / "agent.db").load_player_dataset(run_id)
        views = (saved or {}).get("experts")
        picks = expert_picks(gameweek=gameweek, experts=views, points=points)
        earlier = [
            pick
            for doc in self.list()
            if doc["gameweek"] < gameweek
            for pick in (doc.get("experts") or {}).get("picks", [])
        ]
        experts = {
            "picks": picks,
            "records": expert_records([*earlier, *picks]),
            "notice": (views or {}).get("notice"),
        }
        return outcome, experts

    def _notes(
        self,
        gameweek: int,
        boot: dict[str, Any],
        doc: dict[str, Any],
        rows: builtins.list[dict[str, Any]],
        attempts: int = 0,
    ) -> dict[str, Any]:
        """The LLM's cited notes, or code's three largest findings when it fails (spec T3).

        A fallback says why in `retry`, so the notes are asked for again later: `providers` when no
        provider could answer (not signed in, usage limit, outage), `invalid` when a model answered
        but its notes failed the checks. `attempts` counts the answers that failed, and `rejected`
        holds the problems of each reply refused in this try.
        """
        if self.router_factory is None:
            return code_notes(rows)

        rejected: builtins.list[builtins.list[str]] = []

        def fallback(reason: str, failed: int) -> dict[str, Any]:
            retry = {"reason": reason, "attempts": failed, "last_at": self._now().isoformat()}
            if rejected:
                retry["rejected"] = rejected
            return {**code_notes(rows), "retry": retry}

        if self._providers_are_down():
            return fallback("providers", attempts)
        try:
            fixtures = self.client.get("/fixtures/").body
            stamp = self.client.get("/bootstrap-static/").fetched_at
            snap = Snapshot(
                gameweek,
                stamp,
                {
                    "/bootstrap-static/": FplResponse("/bootstrap-static/", stamp, boot),
                    "/fixtures/": FplResponse("/fixtures/", stamp, fixtures),
                },
            )
            shown = json.dumps(rows)
            allowed = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", shown + json.dumps(doc))]
            # Code wrote the rows, so a note may repeat their labels ("Not swiped", "starting XI").
            terms = capitalised_words("\n".join(row["text"] for row in rows))
            prompt = load_prompt("retrospective", self.prompt_version)
            user_prompt, system_prompt = prompt.render({"comparison_json": shown})
            version = f"{prompt.name}-{prompt.version}"

            def validate(out: dict[str, Any]) -> builtins.list[str]:
                # A citation is an id, not a claim: ground the sentences and check ids apart.
                sentences = {
                    kind: [i.get("text") for i in out.get(kind, []) if isinstance(i, dict)]
                    for kind in NOTE_KINDS
                }
                problems = check_notes(out, rows) + check_grounding(
                    sentences, snap, allowed_numbers=allowed, allowed_names=terms
                )
                if problems:
                    rejected.append(saved_problems(problems))
                return problems

            result = self.router_factory().call(
                RETRO_NODE,
                user_prompt,
                prompt_version=version,
                prompt_name=prompt.name,
                grounding_retry_template=prompt.grounding_retry_template,
                system=system_prompt,
                schema=NOTES_SCHEMA,
                validator=validate,
            )
            self._providers_down_until = None
            return {
                **result.data,
                "source": "llm",
                "prompt_version": version,
                "inputs_hash": result.inputs_hash,
            }
        except (GroundingRejected, RetryCapReached, CallCapReached):
            return fallback("invalid", attempts + 1)
        except (AllProvidersFailed, LlmUnavailable):
            self._providers_down_until = self._now() + NOTES_RETRY_INTERVAL
            return fallback("providers", attempts)
        except Exception:
            return fallback("invalid", attempts + 1)

    def _entry(self) -> int:
        if self.entry_id is not None:
            return self.entry_id
        if self.entry_id_provider is not None:
            return cast(int, self.entry_id_provider())
        return team_id(self.data_dir)

    def _history_scores(self, entry: int) -> dict[int, int]:
        history = self.client.get(f"/entry/{entry}/history/").body
        return {row["event"]: row["points"] for row in history.get("current", [])}

    def _require_eligible(self, gameweek: int, boot: dict[str, Any]) -> None:
        """Final results, and a choice by the owner or the agent to review."""
        self._require_final(gameweek, boot)
        if not self._has_choices(gameweek):
            raise NoChoicesError(gameweek)

    def _has_choices(self, gameweek: int) -> bool:
        return (
            any(r.get("plan") or r.get("strategy_override") for r in self._runs(gameweek))
            or self._approval(gameweek) is not None
            or bool(self.swipe_source.list_swipes(gameweek))
        )

    @staticmethod
    def _require_final(gameweek: int, boot: dict[str, Any]) -> None:
        event = next((e for e in boot.get("events", []) if e["id"] == gameweek), None)
        if not event or not is_final(event):
            raise GameweekNotFinishedError(gameweek)

    def list(self) -> list[dict[str, Any]]:
        path = self.data_dir / "retrospectives.json"
        if not path.exists():
            return []
        docs = cast("builtins.list[dict[str, Any]]", json.loads(path.read_text()))
        for doc in docs:
            doc.pop("players", None)  # Omit legacy rows even before the next successful poll.
            doc.pop("signals", None)
            doc.pop("lessons", None)  # Legacy position adjustments were stored in report documents.
        return docs

    def _saved(self, gameweek: int) -> dict[str, Any] | None:
        return next((x for x in self.list() if x["gameweek"] == gameweek), None)

    def _write(self, docs: builtins.list[dict[str, Any]]) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        path = self.data_dir / "retrospectives.json"
        partial = path.with_suffix(".json.tmp")
        partial.write_text(json.dumps(docs))
        partial.replace(path)

    def auto_error(self) -> str | None:
        path = self.data_dir / "retrospective-status.json"
        if not path.exists():
            return None
        return cast(dict[str, str], json.loads(path.read_text())).get("error")

    def _runs(self, gameweek: int) -> builtins.list[dict[str, Any]]:
        """This Gameweek's saved Runs, newest first."""
        path = self.data_dir / "agent.db"
        if not path.exists():
            return []
        with contextlib.closing(sqlite3.connect(path)) as db:
            rows = db.execute("SELECT doc FROM runs ORDER BY started_at DESC").fetchall()
        runs = (cast("dict[str, Any]", json.loads(raw)) for (raw,) in rows)
        return [run for run in runs if run.get("gameweek") == gameweek]

    def _approval(self, gameweek: int) -> dict[str, Any] | None:
        rows = self._log("approvals.jsonl")
        return next((r for r in reversed(rows) if r.get("gameweek") == gameweek), None)

    def _applied(self, plan_id: Any) -> bool:
        """FPL was read back and matched this approved Plan."""
        events = self._log("apply-events.jsonl")
        return any(e.get("plan_id") == plan_id and e.get("success") for e in events)

    def _log(self, name: str) -> builtins.list[dict[str, Any]]:
        path = self.data_dir / name
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
