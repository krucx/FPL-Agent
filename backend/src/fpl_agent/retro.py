"""Deterministic retrospective comparisons and bounded Lesson derivation."""

from __future__ import annotations

import json
import os
import re
import threading
import uuid
from collections import defaultdict
from collections.abc import Callable
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any, Protocol, cast

from fpl_agent.applier import LOGIN_HINT, InvalidGrant
from fpl_agent.fpl_client import FplClient, FplResponse
from fpl_agent.llm.grounding import check_grounding
from fpl_agent.llm.prompts import load_prompt
from fpl_agent.progress import RETROSPECTIVE_STAGES, progress_for
from fpl_agent.rules import is_final
from fpl_agent.shortlist.store import list_swipes
from fpl_agent.snapshot import Snapshot
from fpl_agent.workflow.lessons import Lesson

RETRO_NODE = "retrospective"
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
    projections: dict[str, Any] | None = None,
    positions: dict[int, int] | None = None,
    transfers: list[dict[str, Any]] | None = None,
    swipes: list[Swipe] | None = None,
    player_names: dict[int, str] | None = None,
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
    active_chip = hist.get("active_chip")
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
    actual_players = sum(points.get(p["element"], 0) * p.get("multiplier", 1) for p in starters)
    swipe_docs = [_swipe_doc(swipe) for swipe in swipes or []]
    return {
        "gameweek": gameweek,
        "actual_points": final_points,
        "actual_player_points": actual_players,
        "projected_points": projected,
        "projection_delta": None if projected is None else final_points - projected,
        "captain": {"chosen": captain_id, "best": best, "points_lost": captain_loss},
        "bench_points": bench_points,
        "hit": {"cost": hit_cost, "gain": 0},
        "chip": (
            {
                "name": active_chip,
                "points": chip_points,
                "team_points": final_points,
                "vs_projection": None if projected is None else final_points - projected,
            }
            if active_chip
            else None
        ),
        "recommended": recommended,
        "actual_picks": [p["element"] for p in selected],
        "actual_transfers": transfers or [],
        "swipes": swipe_docs,
        "swipe_summary": _swipe_summary(swipe_docs),
        "players": _player_comparisons(
            projections, points, positions or {}, player_names or {}, gameweek
        ),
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
        "signals": _projection_signals(projections, points, positions or {}, gameweek),
        "narrative": {"went_well": [], "went_wrong": [], "improve": [], "source": "deterministic"},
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


def _player_comparisons(
    projections: dict[str, Any] | None,
    points: dict[int, int],
    positions: dict[int, int],
    names: dict[int, str],
    gameweek: int,
) -> list[dict[str, Any]]:
    if projections is None:
        return []
    rows = []
    for raw_id, projection in projections.items():
        player_id = int(raw_id)
        expected = projection.get("by_gameweek", {}).get(str(gameweek))
        if expected is None:
            continue
        actual = points.get(player_id, 0)
        rows.append(
            {
                "player_id": player_id,
                "name": names.get(player_id, f"Player {player_id}"),
                "position": positions.get(player_id),
                "projected_points": expected,
                "actual_points": actual,
                "delta": actual - expected,
            }
        )
    return sorted(rows, key=lambda row: (row["delta"], row["name"]))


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


def _projection_signals(
    projections: dict[str, Any] | None,
    points: dict[int, int],
    positions: dict[int, int],
    gameweek: int,
) -> list[dict[str, Any]]:
    """Compare player outcomes with saved per-Gameweek projections by position."""
    if projections is None:
        return []
    totals: dict[int, list[float]] = defaultdict(lambda: [0.0, 0.0])
    for raw_id, projection in projections.items():
        pid = int(raw_id)
        expected = projection.get("by_gameweek", {}).get(str(gameweek))
        position = positions.get(pid)
        if expected is None or not position or expected <= 0:
            continue
        totals[position][0] += points.get(pid, 0)
        totals[position][1] += float(expected)
    return [
        {"scope": "position", "target": position, "factor": (actual - expected) / expected}
        for position, (actual, expected) in sorted(totals.items())
    ]


def derive_lessons(
    evidence: list[dict[str, Any]], *, current_gw: int, lifetime_gws: int = 6
) -> list[Lesson]:
    """Aggregate repeated code-produced signals, requiring three distinct GWs and capping ±15%."""
    grouped: dict[tuple[str, int], dict[int, list[float]]] = defaultdict(lambda: defaultdict(list))
    for item in evidence:
        gw = int(item["gameweek"])
        for signal in item.get("signals", []):
            grouped[(signal["scope"], int(signal["target"]))][gw].append(float(signal["factor"]))
    lessons: list[Lesson] = []
    for (scope, target), by_gw in sorted(grouped.items()):
        if len(by_gw) < 3:
            continue
        factor = sum(sum(values) / len(values) for values in by_gw.values()) / len(by_gw)
        factor = max(-0.15, min(0.15, factor))
        from typing import cast

        lessons.append(
            Lesson(
                id=f"retro-{scope}-{target}",
                scope=cast(Any, scope),
                target=target,
                factor=factor,
                evidence_gws=len(by_gw),
                expires_gw=current_gw + lifetime_gws,
                note=f"Code-derived from {len(by_gw)} Gameweeks of evidence",
            )
        )
    return lessons


class GameweekNotFinishedError(ValueError):
    """The Gameweek is still in play: its results do not exist yet. Not a failure."""

    def __init__(self, gameweek: int) -> None:
        self.gameweek = gameweek
        self.message = f"Available when Gameweek {gameweek} finishes."
        super().__init__(f"Gameweek points are not final. {self.message}")


class RetrospectiveService:
    """Public FPL data source and persistent retrospective view model."""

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
    ):
        self.data_dir = Path(data_dir)
        self.client = client or FplClient()
        self.entry_id = entry_id
        self.entry_id_provider = entry_id_provider
        self.router_factory = router_factory
        if prompt_version is not None:
            load_prompt("retrospective", prompt_version)
        self.prompt_version = prompt_version
        self.swipe_source = swipe_source or ShortlistSwipeSource(self.data_dir / "agent.db")
        self._auto_stop = threading.Event()
        self._auto_thread: threading.Thread | None = None
        self._jobs: dict[str, dict[str, Any]] = {}
        self._jobs_lock = threading.Lock()

    def start_run(self, gameweek: int) -> str:
        self._require_final(gameweek, self.client.get("/bootstrap-static/").body)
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
        """Run any newly final Gameweeks; safe for a scheduler to call repeatedly."""
        events = self.client.get("/bootstrap-static/").body.get("events", [])
        completed = {int(item["gameweek"]) for item in self.list()}
        results = []
        for event in events:
            gw = int(event["id"])
            if event.get("finished") and event.get("data_checked") and gw not in completed:
                job_id, created = self._open_job(gw)
                if created:
                    result = self._run_job(job_id, gw, raise_on_failure=True)
                    assert result is not None
                    results.append(result)
        return results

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
        def stage(name: str) -> None:
            if on_stage:
                on_stage(name)

        def complete(name: str) -> None:
            if on_stage_complete:
                on_stage_complete(name)

        stage("fetch results")
        boot = self.client.get("/bootstrap-static/").body
        self._require_final(gameweek, boot)
        eid = self.entry_id or (
            self.entry_id_provider()
            if self.entry_id_provider is not None
            else team_id(self.data_dir)
        )
        picks = self.client.get(f"/entry/{eid}/event/{gameweek}/picks/").body
        history = self.client.get(f"/entry/{eid}/history/").body
        transfers = self.client.get(f"/entry/{eid}/transfers/").body
        live = self.client.get(f"/event/{gameweek}/live/").body
        points = {p["id"]: p["stats"]["total_points"] for p in live.get("elements", [])}
        complete("fetch results")
        stage("compare")
        score = next(
            (x["points"] for x in history.get("current", []) if x["event"] == gameweek), None
        )
        if score is None:
            raise ValueError("FPL history has no score for this Gameweek")
        gw_transfers = [t for t in transfers if int(t.get("event", -1)) == gameweek]
        transfer_gain = sum(
            points.get(int(t["element_in"]), 0) - points.get(int(t["element_out"]), 0)
            for t in gw_transfers
        )
        run = self._run_for_gw(gameweek)
        plan = run.get("plan") if run else None
        positions = {int(p["id"]): int(p["element_type"]) for p in boot.get("elements", [])}
        player_names = {int(p["id"]): str(p["web_name"]) for p in boot.get("elements", [])}
        approvals = self._approvals(gameweek)
        doc = compare_gameweek(
            gameweek=gameweek,
            live=live,
            picks=picks,
            plan=plan,
            recommended=approvals or plan,
            final_points=score,
            projections=run.get("projections") if run else None,
            positions=positions,
            transfers=gw_transfers,
            swipes=self.swipe_source.list_swipes(gameweek),
            player_names=player_names,
        )
        doc["hit"]["gain"] = transfer_gain
        complete("compare")
        stage("explain")
        if self.router_factory is not None:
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
                allowed = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", json.dumps(doc))]
                prompt = load_prompt("retrospective", self.prompt_version)
                user_prompt, system_prompt = prompt.render({"comparison_json": json.dumps(doc)})
                narrative = (
                    self.router_factory()
                    .call(
                        RETRO_NODE,
                        user_prompt,
                        prompt_version=f"{prompt.name}-{prompt.version}",
                        prompt_name=prompt.name,
                        grounding_retry_template=prompt.grounding_retry_template,
                        system=system_prompt,
                        schema=RETRO_SCHEMA,
                        validator=lambda out: check_grounding(out, snap, allowed_numbers=allowed),
                    )
                    .data
                )
                doc["narrative"] = {**narrative, "source": "llm"}
            except Exception:
                pass  # deterministic comparison remains available without a narrative
        complete("explain")
        stage("save lessons")
        path = self.data_dir / "retrospectives.json"
        prior = json.loads(path.read_text()) if path.exists() else []
        prior = [x for x in prior if x["gameweek"] != gameweek] + [doc]
        prior = sorted(prior, key=lambda x: x["gameweek"])
        path.write_text(json.dumps(prior))
        if (self.data_dir / "agent.db").exists():
            from fpl_agent.workflow.store import AgentStore

            store = AgentStore(self.data_dir / "agent.db")
            for lesson in derive_lessons(prior, current_gw=gameweek):
                store.save_lesson(lesson)
        complete("save lessons")
        return doc

    @staticmethod
    def _require_final(gameweek: int, boot: dict[str, Any]) -> None:
        event = next((e for e in boot.get("events", []) if e["id"] == gameweek), None)
        if not event or not is_final(event):
            raise GameweekNotFinishedError(gameweek)

    def list(self) -> list[dict[str, Any]]:
        path = self.data_dir / "retrospectives.json"
        from typing import cast

        return cast(list[dict[str, Any]], json.loads(path.read_text())) if path.exists() else []

    def auto_error(self) -> str | None:
        path = self.data_dir / "retrospective-status.json"
        if not path.exists():
            return None
        return cast(dict[str, str], json.loads(path.read_text())).get("error")

    def _run_for_gw(self, gw: int) -> dict[str, Any] | None:
        path = self.data_dir / "agent.db"
        if not path.exists():
            return None
        import sqlite3

        with sqlite3.connect(path) as db:
            rows = db.execute("SELECT doc FROM runs ORDER BY started_at DESC").fetchall()
        for (raw,) in rows:
            run = cast(dict[str, Any], json.loads(raw))
            if run.get("gameweek") == gw and run.get("plan"):
                return run
        return None

    def _approvals(self, gw: int) -> dict[str, Any] | None:
        path = self.data_dir / "approvals.jsonl"
        if not path.exists():
            return None
        rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
        return next((r for r in reversed(rows) if r.get("gameweek") == gw), None)
