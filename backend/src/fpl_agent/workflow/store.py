"""SQLite state for the agent: Preferences, the last good interpretation, Lessons and Runs.

Values are stored as JSON documents. Each call opens its own connection, so the API's worker
threads and a running workflow can share one file.
"""

from __future__ import annotations

import fcntl
import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import IO, Any, Literal, NotRequired, TypedDict

from fpl_agent.telemetry import trace_url
from fpl_agent.workflow.interpret import LastGood
from fpl_agent.workflow.lessons import Lesson, LessonEvidence, derive_lessons
from fpl_agent.workflow.pause import Pause
from fpl_agent.workflow.preferences import Preferences

RunStatus = Literal["running", "paused", "done", "failed"]
NotificationKind = Literal["run_succeeded", "run_failed", "run_paused", "retrospective_ready"]


class WorkflowNotification(TypedDict):
    id: str
    kind: NotificationKind
    gameweek: int | None
    run_id: str | None
    occurred_at: str
    # A paused Run only: where it waits and the same words the progress card shows.
    stage: NotRequired[str]
    detail: NotRequired[str]
    pause: NotRequired[Pause]


class RunInProgress(Exception):
    pass


@dataclass
class Run:
    """What the owner sees of one Run: its Plan and explanation, or a failure state."""

    run_id: str
    status: RunStatus
    started_at: str
    gameweek: int | None = None
    plan: dict[str, Any] | None = None
    projections: dict[str, Any] | None = None
    rules: dict[str, Any] | None = None
    explanation: dict[str, Any] | None = None
    notices: list[str] = field(default_factory=list)
    lessons_applied: list[str] = field(default_factory=list)
    shortlist: list[dict[str, Any]] = field(default_factory=list)
    # Why no card has expert input, in words for the owner (shortlist.experts).
    expert_notice: str | None = None
    swipes: list[dict[str, Any]] = field(default_factory=list)
    approved: bool = False
    failure: dict[str, Any] | None = None
    llm_calls: int = 0
    trace_id: str | None = None
    trace_span_id: str | None = None
    trace_url: str | None = None
    metrics: dict[str, Any] = field(default_factory=dict)
    outcome: dict[str, Any] | None = None
    apply_outcome: dict[str, Any] | None = None
    finished_at: str | None = None
    elapsed_s: float | None = None
    progress: dict[str, Any] = field(default_factory=dict)
    chip_report: dict[str, Any] | None = None
    # The Gameweek workflow stage needing attention and each stage's status (workflow.stages).
    stage: str | None = None
    stages: dict[str, str] = field(default_factory=dict)
    # Data stage: each configured source's status and freshness.
    sources: list[dict[str, Any]] = field(default_factory=list)
    # A Gameweek-only Strategy override; None means the saved default applies.
    strategy_override: dict[str, Any] | None = None
    # The squad and transfer state the Run started from, for the no-transfer baseline.
    pre_run_team: dict[str, Any] | None = None
    prior_retrospective_gameweek: int | None = None

    def to_dict(self) -> dict[str, Any]:
        doc = asdict(self)
        doc["trace_url"] = self.trace_url or trace_url(self.trace_id)
        return doc

    def to_view(self) -> dict[str, Any]:
        """What the app reads: the saved Run without every player's Projection, which only
        the Retrospective uses (it reads the saved Run)."""
        doc = self.to_dict()
        del doc["projections"]
        return doc


_SCHEMA = """
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS runs (
  run_id TEXT PRIMARY KEY, started_at TEXT NOT NULL, status TEXT NOT NULL, doc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS run_notifications (
  run_id TEXT NOT NULL, kind TEXT NOT NULL, gameweek INTEGER, occurred_at TEXT NOT NULL,
  PRIMARY KEY(run_id, kind)
);
CREATE INDEX IF NOT EXISTS runs_by_start ON runs(started_at);
CREATE TABLE IF NOT EXISTS ignored_lessons (
  team INTEGER NOT NULL, position INTEGER NOT NULL, direction INTEGER NOT NULL,
  PRIMARY KEY(team, position, direction)
);
CREATE TABLE IF NOT EXISTS run_player_datasets (run_id TEXT PRIMARY KEY, doc TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS lesson_evidence (gameweek INTEGER PRIMARY KEY, doc TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS swipes (
  run_id TEXT NOT NULL,
  gameweek INTEGER NOT NULL,
  player_id INTEGER NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN ('transfer', 'start')),
  decision TEXT NOT NULL CHECK(decision IN (
    'accept', 'reject', 'skip', 'superlike', 'start_pref', 'no_pref'
  )),
  created_at TEXT NOT NULL,
  PRIMARY KEY(run_id, player_id)
);
"""


def _choices(lesson: Lesson) -> list[tuple[int, int, int]]:
    """The club, position and direction rows an owner's choice about this Lesson covers."""
    return [(lesson.team, position, lesson.direction) for position in lesson.positions]


def _doc(projections: bool) -> str:
    return "doc" if projections else "json_remove(doc, '$.projections')"


class AgentStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.executescript(_SCHEMA)
            self._drop_saved_lessons(db)

    @staticmethod
    def _drop_saved_lessons(db: sqlite3.Connection) -> None:
        """Earlier versions saved each Lesson, so they piled up. Keep only what was switched off.

        The active set is now derived from the league evidence, which the upgrade leaves alone.
        """
        saved = "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'lessons'"
        if db.execute(saved).fetchone() is None:
            return
        db.execute("BEGIN IMMEDIATE")
        if db.execute(saved).fetchone() is None:  # another process upgraded it meanwhile
            return
        db.execute(
            """INSERT OR IGNORE INTO ignored_lessons
            SELECT doc ->> '$.team', doc ->> '$.position',
                CASE WHEN doc ->> '$.factor' > 0 THEN 1 ELSE -1 END
            FROM lessons WHERE doc ->> '$.enabled' = 0 AND doc ->> '$.team' IS NOT NULL"""
        )
        db.execute("DROP TABLE lessons")

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=30)
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _get(self, key: str) -> Any:
        with self._db() as db:
            row = db.execute("SELECT value FROM kv WHERE key = ?", (key,)).fetchone()
        return None if row is None else json.loads(row[0])

    def _put(self, key: str, value: Any) -> None:
        with self._db() as db:
            db.execute("INSERT OR REPLACE INTO kv VALUES (?, ?)", (key, json.dumps(value)))

    def get_setting(self, key: str, default: Any = None) -> Any:
        return self._get(f"setting:{key}") if self._get(f"setting:{key}") is not None else default

    def set_setting(self, key: str, value: Any) -> None:
        self._put(f"setting:{key}", value)

    # ---- Preferences --------------------------------------------------------------------

    def load_preferences(self) -> Preferences:
        raw = self._get("preferences")
        if raw is None:
            return Preferences()
        # Auto-apply was removed (#153): a stored legacy value has no effect and is dropped.
        raw.pop("auto_apply_unapproved", None)
        return Preferences.model_validate(raw)

    def save_preferences(self, prefs: Preferences) -> None:
        self._put("preferences", prefs.model_dump(mode="json"))

    def load_last_good(self) -> LastGood | None:
        raw = self._get("last_good_interpretation")
        return None if raw is None else LastGood(**raw)

    def save_last_good(self, last: LastGood) -> None:
        self._put("last_good_interpretation", asdict(last))

    # ---- Lessons (derived from the league evidence) --------------------------------------

    def load_lessons(self, *, before: int | None = None) -> list[Lesson]:
        """The active set, or the one that stood `before` a Gameweek's results.

        A Lesson is ignored when the owner ignored any position in it, in the same direction:
        a merge never brings back advice the owner turned down.
        """
        history = self.load_lesson_evidence()
        if before is not None:
            history = {gw: rows for gw, rows in history.items() if gw < before}
        with self._db() as db:
            ignored = set(db.execute("SELECT team, position, direction FROM ignored_lessons"))
        return [
            replace(lesson, enabled=ignored.isdisjoint(_choices(lesson)))
            for lesson in derive_lessons(history)
        ]

    def set_lesson_enabled(self, lesson_id: str, enabled: bool) -> Lesson | None:
        lesson = next((le for le in self.load_lessons() if le.id == lesson_id), None)
        if lesson is None:
            return None
        statement = (
            "DELETE FROM ignored_lessons WHERE team = ? AND position = ? AND direction = ?"
            if enabled
            else "INSERT OR IGNORE INTO ignored_lessons VALUES (?, ?, ?)"
        )
        with self._db() as db:
            db.executemany(statement, _choices(lesson))
        return replace(lesson, enabled=enabled)

    def load_lesson_evidence(self) -> dict[int, list[LessonEvidence]]:
        with self._db() as db:
            rows = db.execute("SELECT gameweek, doc FROM lesson_evidence").fetchall()
        return {gw: [LessonEvidence(**row) for row in json.loads(doc)] for gw, doc in rows}

    def start_lesson_season(self, season: str) -> None:
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            prior = db.execute("SELECT value FROM kv WHERE key = 'lesson_season'").fetchone()
            if prior is not None and json.loads(prior[0]) == season:
                return
            if prior is not None:
                db.execute("DELETE FROM ignored_lessons")
                db.execute("DELETE FROM lesson_evidence")
            db.execute(
                "INSERT OR REPLACE INTO kv VALUES ('lesson_season', ?)", (json.dumps(season),)
            )

    def save_lesson_evidence(self, gameweek: int, evidence: list[LessonEvidence]) -> None:
        with self._db() as db:
            db.execute(
                "INSERT OR IGNORE INTO lesson_evidence VALUES (?, ?)",
                (gameweek, json.dumps([asdict(row) for row in evidence])),
            )

    def projections_for_lesson(self, gameweek: int) -> dict[int, float]:
        """Read the newest saved Run with actual Projection values for this Gameweek."""
        with self._db() as db:
            rows = db.execute(
                """SELECT json_extract(doc, '$.projections') FROM runs
                WHERE json_extract(doc, '$.gameweek') = ?
                AND json_type(doc, '$.projections') = 'object' ORDER BY started_at DESC""",
                (gameweek,),
            ).fetchall()
        for (raw,) in rows:
            points = {
                int(pid): float(value)
                for pid, projection in json.loads(raw).items()
                if (value := projection.get("by_gameweek", {}).get(str(gameweek))) is not None
            }
            if points:
                return points
        return {}

    def save_swipes(
        self,
        run_id: str,
        gameweek: int,
        cards: list[dict[str, object]],
        reactions: list[dict[str, object]],
        *,
        now: datetime | None = None,
    ) -> None:
        from fpl_agent.shortlist.store import save_swipes

        save_swipes(self.path, run_id, gameweek, cards, reactions, now=now)

    # ---- Player datasets (one per Run, kept apart from the Run so its views stay small) --

    def save_player_dataset(self, run_id: str, doc: dict[str, Any]) -> None:
        with self._db() as db:
            db.execute(
                "INSERT OR REPLACE INTO run_player_datasets VALUES (?, ?)",
                (run_id, json.dumps(doc)),
            )

    def load_player_dataset(self, run_id: str) -> dict[str, Any] | None:
        with self._db() as db:
            row = db.execute(
                "SELECT doc FROM run_player_datasets WHERE run_id = ?", (run_id,)
            ).fetchone()
        return None if row is None else dict(json.loads(row[0]))

    # ---- Runs ---------------------------------------------------------------------------

    def acquire_execution(self) -> IO[bytes]:
        """Hold the lease while mutating the current Run, including across app processes."""
        lease = self.path.with_suffix(".run.lock").open("ab")
        try:
            fcntl.flock(lease.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as e:
            lease.close()
            current = self.latest_run()
            raise RunInProgress(current.run_id if current else "starting") from e
        except BaseException:
            lease.close()
            raise
        return lease

    def save_run(self, run: Run) -> None:
        with self._db() as db:
            self.write_run(db, run)

    @staticmethod
    def write_run(db: sqlite3.Connection, run: Run) -> None:
        db.execute(
            "INSERT INTO runs VALUES (?, ?, ?, ?) ON CONFLICT(run_id) DO UPDATE SET "
            "started_at = excluded.started_at, status = excluded.status, doc = excluded.doc",
            (run.run_id, run.started_at, run.status, json.dumps(run.to_dict())),
        )
        # The outcome and its notification commit together. A retry can change the
        # summary, but saving or resuming the same outcome keeps the original notice.
        if run.finished_at is not None and run.status in ("done", "failed"):
            kind = "run_succeeded" if run.status == "done" else "run_failed"
            db.execute(
                "INSERT INTO run_notifications VALUES (?, ?, ?, ?) "
                "ON CONFLICT(run_id, kind) DO NOTHING",
                (run.run_id, kind, run.gameweek, run.finished_at),
            )

    def run_notifications(self, *, limit: int) -> list[WorkflowNotification]:
        with self._db() as db:
            rows = db.execute(
                "SELECT run_id, kind, gameweek, occurred_at FROM run_notifications "
                "ORDER BY occurred_at DESC, rowid DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            {
                "id": f"{kind}:{run_id}",
                "kind": kind,
                "gameweek": gameweek,
                "run_id": run_id,
                "occurred_at": occurred_at,
            }
            for run_id, kind, gameweek, occurred_at in rows
        ]

    # Reads with `projections=False` leave every player's Projection out in SQLite, before it
    # is decoded (#182). Such a Run is for reading only: saving it would drop them.

    def get_run(self, run_id: str, *, projections: bool = True) -> Run | None:
        with self._db() as db:
            row = db.execute(
                f"SELECT {_doc(projections)} FROM runs WHERE run_id = ?",  # noqa: S608
                (run_id,),
            ).fetchone()
        return None if row is None else Run(**json.loads(row[0]))

    def latest_run(self, *, projections: bool = True) -> Run | None:
        with self._db() as db:
            row = db.execute(
                f"SELECT {_doc(projections)} FROM runs "  # noqa: S608
                "ORDER BY started_at DESC, rowid DESC LIMIT 1"
            ).fetchone()
        return None if row is None else Run(**json.loads(row[0]))

    def list_runs(self, *, limit: int = 100, projections: bool = True) -> list[Run]:
        """Newest first."""
        if limit < 1:
            raise ValueError("run history limit must be positive")
        with self._db() as db:
            rows = db.execute(
                f"SELECT {_doc(projections)} FROM runs "  # noqa: S608
                "ORDER BY started_at DESC, rowid DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [Run(**json.loads(row[0])) for row in rows]

    def save_run_outcome(
        self,
        run_id: str,
        *,
        actual_points: int,
        owner_override_points: int | None = None,
        apply_success: bool | None = None,
    ) -> Run:
        """Attach a Retrospective outcome so history and metrics can compare the Plan."""
        run = self.get_run(run_id)
        if run is None:
            raise KeyError(f"unknown Run: {run_id}")
        run.outcome = {
            "actual_points": actual_points,
            "owner_override_points": owner_override_points,
            "apply_success": apply_success,
        }
        run.metrics.update(
            {
                "actual_points": actual_points,
                "agent_points_against_override": (
                    None if owner_override_points is None else actual_points - owner_override_points
                ),
                "apply_success": apply_success,
            }
        )
        self.save_run(run)
        return run

    def unfinished_runs(self) -> list[str]:
        with self._db() as db:
            rows = db.execute(
                "SELECT run_id FROM runs WHERE status IN ('running', 'paused') ORDER BY started_at"
            ).fetchall()
        return [r[0] for r in rows]
