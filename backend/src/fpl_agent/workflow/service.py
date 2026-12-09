"""The workflow as the app and the CLI use it: real defaults, one Run at a time.

Defaults: the Snapshot comes from the FPL API; the owner's team (selling prices, bank, free
transfers) comes from signed-in `my-team`, without which a Run pauses at Data; LLM
calls go to Claude Code, then Codex (ADR 0002), unless `llm.json` in the data dir says otherwise.
"""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import IO, Any

from opentelemetry import trace
from opentelemetry.trace import Tracer

from fpl_agent.applier import (
    FplAccountReader,
    configured_team_id_override,
    default_token_store,
)
from fpl_agent.chips import UsedChip
from fpl_agent.llm.backends import Backend, ClaudeCodeBackend, CodexBackend
from fpl_agent.llm.config import config_from_dict
from fpl_agent.llm.router import Router
from fpl_agent.odds_api import OddsApiSource
from fpl_agent.plan import PlanRules, Team
from fpl_agent.plan.cli import load_team
from fpl_agent.retro import RETRO_NODE, RetrospectiveService
from fpl_agent.rules import gameweek_window
from fpl_agent.run_data import Account, RunData, read_signed_account
from fpl_agent.shadow import OddsSource
from fpl_agent.shortlist import Reaction
from fpl_agent.shortlist.curation import NODE as CURATION_NODE
from fpl_agent.shortlist.experts import NODE as RESEARCH_NODE
from fpl_agent.snapshot import Snapshot, SnapshotStore
from fpl_agent.workflow.checkpoint import ApplyCheckpoint
from fpl_agent.workflow.explain import NODE as EXPLAIN_NODE
from fpl_agent.workflow.graph import (
    PriorsFetcher,
    RecommendationWorkflow,
    SnapshotSource,
    TeamSource,
    live_priors,
    live_snapshot,
)
from fpl_agent.workflow.interpret import NODE as INTERPRET_NODE
from fpl_agent.workflow.preferences import (
    HIT_EVIDENCE_DEFAULT_ON,
    HIT_EVIDENCE_SETTING,
    PRESETS,
    Preferences,
    merge_rules,
    to_plan_rules,
    with_hit_evidence,
)
from fpl_agent.workflow.store import AgentStore, Run
from fpl_agent.workflow.store import RunInProgress as RunInProgress

DEFAULT_CHAIN = [{"provider": "claude"}, {"provider": "codex"}]
DEFAULT_LLM_CONFIG: dict[str, Any] = {
    "nodes": {
        INTERPRET_NODE: DEFAULT_CHAIN,
        CURATION_NODE: DEFAULT_CHAIN,
        RESEARCH_NODE: DEFAULT_CHAIN,
        EXPLAIN_NODE: DEFAULT_CHAIN,
        RETRO_NODE: DEFAULT_CHAIN,
    },
    "call_cap": 12,
    "retry_cap": 3,
}


class InvalidPreferences(ValueError):
    pass


def default_router_factory(data_dir: Path, *, tracer: Tracer | None = None) -> Callable[[], Router]:
    path = data_dir / "llm.json"
    backends: dict[str, Backend] = {"claude": ClaudeCodeBackend(), "codex": CodexBackend()}

    def create() -> Router:
        raw = json.loads(path.read_text()) if path.exists() else DEFAULT_LLM_CONFIG
        nodes = raw.setdefault("nodes", {})
        nodes.setdefault(RETRO_NODE, DEFAULT_CHAIN)
        nodes.setdefault(CURATION_NODE, nodes.get("shortlist_reasons", DEFAULT_CHAIN))
        nodes.setdefault(RESEARCH_NODE, DEFAULT_CHAIN)
        raw.pop("backend_order", None)
        return Router(backends, config_from_dict(raw), tracer=tracer)

    return create


def team_file(path: Path) -> TeamSource:
    def fetch(_snap: Snapshot) -> Team:
        if not path.exists():
            raise FileNotFoundError(
                f"no team file at {path}: save your bank, free transfers and players "
                "with selling prices there"
            )
        return load_team(path)

    return fetch


def _signed_team(read_account: Callable[[], Account]) -> TeamSource:
    """The squad of the signed-in account. No saved team stands in for it."""
    return lambda _snap: read_account().team


class WorkflowService:
    def __init__(
        self,
        data_dir: Path,
        *,
        fetch_snapshot: SnapshotSource | None = None,
        fetch_team: TeamSource | None = None,
        account_reader: FplAccountReader | None = None,
        read_account: Callable[[], Account] | None = None,
        fetch_used_chips: Callable[[], list[UsedChip] | None] | None = None,
        fetch_priors: PriorsFetcher | None = None,
        odds_source: OddsSource | None = None,
        router_factory: Callable[[], Router] | None = None,
        tracer: Tracer | None = None,
        background: bool = True,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        swipe_cutoff_hours: float = 4.0,
        review_swipes: bool = True,
        review_strategy: bool = True,
        retrospectives: RetrospectiveService | None = None,
        retry_delay_s: float = 10.0,
    ) -> None:
        self.data_dir = Path(data_dir)
        self._tracer = tracer or trace.get_tracer("fpl_agent.workflow")
        self.store = AgentStore(self.data_dir / "agent.db")
        self.snapshots = SnapshotStore(self.data_dir)
        self._fetch_snapshot = fetch_snapshot or live_snapshot(tracer=self._tracer, now=now)
        self.router_factory = router_factory or default_router_factory(
            self.data_dir, tracer=self._tracer
        )
        if fetch_priors is None and fetch_snapshot is None:  # live data: fetch last season's too
            fetch_priors = live_priors(self.data_dir / "prior-cache")
        if fetch_team is None:  # the signed-in team, which a Run cannot start without
            if read_account is None:
                reader = account_reader or FplAccountReader(default_token_store())
                read_account = partial(read_signed_account, reader, configured_team_id_override())
            fetch_team = _signed_team(read_account)
        else:  # a Run given its own team source needs no FPL sign-in
            read_account = None
        self.workflow = RecommendationWorkflow(
            store=self.store,
            snapshots=self.snapshots,
            fetch_snapshot=self._fetch_snapshot,
            fetch_team=fetch_team,
            read_account=read_account,
            fetch_used_chips=fetch_used_chips,
            fetch_priors=fetch_priors,
            odds_source=odds_source or OddsApiSource(),
            router_factory=self.router_factory,
            tracer=self._tracer,
            review_swipes=review_swipes,
            review_strategy=review_strategy,
            retrospectives=retrospectives,
            retry_delay_s=retry_delay_s,
            swipe_cutoff_hours=swipe_cutoff_hours,
            now=now,
        )
        self._background = background
        self._now = now
        # Set by the app: opens the review of a finished Plan before the owner asks for it.
        self.prepare_review: Callable[[], bool] | None = None
        self.workflow.ahead.schedule(self._prepare_next, background=background)

    # ---- preparing ahead (#181) ---------------------------------------------------------

    def prepare_ahead(self) -> None:
        """The current Run moved or an input changed: prepare its next stage again."""
        self.workflow.ahead.poke()

    def _prepare_next(self) -> tuple[str, list[str]] | None:
        run = self.store.latest_run()
        if run is None:
            return None
        if run.status == "paused":
            return run.run_id, self.workflow.prepare(run.run_id)
        if run.status == "done" and self.prepare_review is not None and self.prepare_review():
            return run.run_id, ["review"]
        return None

    # ---- Preferences --------------------------------------------------------------------

    def preferences(self) -> dict[str, Any]:
        return {
            "preferences": self.store.load_preferences().model_dump(mode="json"),
            "presets": [p.model_dump() for p in PRESETS.values()],
        }

    def save_preferences(self, prefs: Preferences) -> dict[str, Any]:
        snap = self.current_snapshot()
        known = {p["id"] for p in snap.bootstrap["elements"]}
        positions = {t["id"] for t in snap.bootstrap["element_types"]}
        unknown = [b.player_id for b in prefs.conviction_bets if b.player_id not in known]
        if unknown:
            raise InvalidPreferences(f"players not in the latest FPL data: {unknown}")
        bad = [f.position for f in prefs.formation if f.position not in positions]
        if bad:
            raise InvalidPreferences(f"unknown positions: {bad}")
        self.store.save_preferences(prefs)
        self.prepare_ahead()
        return self.preferences()

    def options(self) -> dict[str, Any]:
        """Position rules and Gameweek; player details live in the shared players index."""
        snap = self.current_snapshot()
        boot = snap.bootstrap
        return {
            "gameweek": snap.gameweek,
            "positions": [
                {
                    "id": t["id"],
                    "name": t["singular_name"],
                    "short": t["singular_name_short"],
                    "min_play": t["squad_min_play"],
                    "max_play": t["squad_max_play"],
                }
                for t in sorted(boot["element_types"], key=lambda t: t["id"])
            ],
        }

    def players_index(self) -> dict[str, Any]:
        """Player facts and image codes from one Snapshot, labelled with its time."""
        snap = self.current_snapshot()
        boot = snap.bootstrap
        teams = {t["id"]: t for t in boot["teams"]}
        positions = {p["id"]: p["singular_name"] for p in boot["element_types"]}
        players = []
        for p in boot["elements"]:
            club = teams.get(p["team"], {})
            photo = str(p.get("photo") or "").rsplit(".", 1)[0]
            code = str(club.get("code") or "")
            status = p.get("status", "a")
            state_label = {
                "d": "Doubtful",
                "i": "Injured",
                "s": "Suspended",
                "u": "Unavailable",
                "n": "Not playing",
            }.get(status, "Unavailable")
            news = str(p.get("news") or "").strip()
            availability = "Available"
            if status != "a":
                availability = f"{state_label} · {news}" if news else state_label
            players.append(
                {
                    "id": p["id"],
                    "web_name": p["web_name"],
                    "full_name": " ".join(
                        x for x in (p.get("first_name"), p.get("second_name")) if x
                    )
                    or p["web_name"],
                    "club_name": club.get("name", ""),
                    "club_code": club.get("short_name", ""),
                    "position": positions.get(p["element_type"], ""),
                    "price": p["now_cost"] / 10,
                    "availability": availability,
                    "photo_url": f"/assets/players/{photo}.png"
                    if re.fullmatch(r"[A-Za-z0-9]+", photo)
                    else None,
                    "badge_url": f"/assets/clubs/{code}.png" if code.isdigit() else None,
                    "image_code": photo or None,
                    "club_image_code": code or None,
                    "projected_points": float(p["ep_next"])
                    if p.get("ep_next") not in (None, "")
                    else None,
                }
            )
        return {
            "gameweek": snap.gameweek,
            "snapshot_time": snap.taken_at.isoformat(),
            "players": players,
        }

    def current_rules(self) -> PlanRules:
        """The solver rules for current FPL data's Gameweek, for the review's Plan: those of
        the latest finished Run for that Gameweek, else the saved Preferences without the
        strategy text (presets and explicit settings only)."""
        snap = self.current_snapshot()
        run = self.store.latest_run(projections=False)
        gw = snap.gameweek
        if run is not None and run.status == "done" and run.rules and run.gameweek == gw:
            return to_plan_rules(run.rules)
        merged = merge_rules(self.store.load_preferences(), {}, gw)
        on = bool(self.store.get_setting(HIT_EVIDENCE_SETTING, HIT_EVIDENCE_DEFAULT_ON))
        return to_plan_rules(with_hit_evidence(merged, on))

    def fallbacks_used(self) -> list[str]:
        """What the review's Plan had to fall back on, for the Approve screen's warnings: the
        latest Run's notices, or why its rules could not be used."""
        snap = self.current_snapshot()
        run = self.store.latest_run(projections=False)
        if run is None or run.gameweek not in (None, snap.gameweek):
            if self.store.load_preferences().strategy.strip():
                return [
                    "your strategy text has not been interpreted for this Gameweek yet; this "
                    "Plan uses your presets and settings only"
                ]
            return []
        if run.status == "failed" and run.failure:
            return [
                f"the latest Run failed at the {run.failure['stage']} step "
                f"({run.failure['message']}); this Plan uses your presets and settings only"
            ]
        return (
            [notice for notice in run.notices if not notice.startswith("Betting odds")]
            if run.status == "done"
            else []
        )

    def current_snapshot(self) -> Snapshot:
        """The FPL data app views show: the current Run's Snapshot while its Gameweek is open,
        otherwise a validated live fetch."""
        run = self.current_run_data()
        return self._fetch_snapshot() if run is None else run.snapshot

    def current_run_data(self) -> RunData | None:
        """What the latest Run read from FPL, until its Gameweek's Deadline passes."""
        run = self.store.latest_run(projections=False)
        data = None if run is None else self.workflow.run_data(run.run_id)
        if data is None or gameweek_window(data.snapshot.bootstrap, now=self._now()).opening:
            return None
        return data

    # ---- Runs ---------------------------------------------------------------------------

    def start_run(self, *, rules_override: dict[str, Any] | None = None) -> str:
        lease = self.store.acquire_execution()
        try:
            run_id = self.workflow.start(rules_override=rules_override)
            self._dispatch(lease, lambda: self.workflow.run_started(run_id))
            return run_id
        except BaseException:
            lease.close()
            raise

    def retry_run(self, run_id: str) -> None:
        lease = self.store.acquire_execution()
        try:
            self.workflow.prepare_retry(run_id)
            self._dispatch(lease, lambda: self.workflow.resume(run_id))
        except BaseException:
            lease.close()
            raise

    def get_apply_checkpoint(self, run_id: str) -> ApplyCheckpoint | None:
        return self.workflow.get_apply_checkpoint(run_id)

    def save_apply_checkpoint(self, run_id: str, checkpoint: ApplyCheckpoint) -> None:
        with self.store.acquire_execution():
            self.workflow.save_apply_checkpoint(run_id, checkpoint)

    def latest_run_record(self) -> Run | None:
        return self.store.latest_run()

    def clear_apply_checkpoint(self, run_id: str) -> None:
        with self.store.acquire_execution():
            self.workflow.clear_apply_checkpoint(run_id)

    def _dispatch(self, lease: IO[bytes], work: Callable[[], Run]) -> None:
        def execute() -> None:
            with lease:
                work()
            self.prepare_ahead()

        if self._background:
            threading.Thread(target=execute, daemon=True).start()
        else:
            execute()

    def choose_strategy(
        self, run_id: str, override: dict[str, Any] | None, *, bypass: bool = False
    ) -> dict[str, Any]:
        """Answer the Strategy wait, or revisit Strategy and recompute Swipes and the Plan."""
        lease = self.store.acquire_execution()
        try:
            waiting = self.workflow.choose_strategy(run_id, override, bypass=bypass)
            work = self.workflow.resume if waiting else self.workflow.run_started
            self._dispatch(lease, lambda: work(run_id))
        except BaseException:
            lease.close()
            raise
        return self.store.get_run(run_id).to_view()  # type: ignore[union-attr]

    def refresh_expert_views(self, run_id: str) -> dict[str, Any]:
        """Search for expert advice again, then rebuild the Shortlist; Swipes and the Plan are
        stale until recomputed."""
        lease = self.store.acquire_execution()
        try:
            self.workflow.refresh_expert_views(run_id)
            self._dispatch(lease, lambda: self.workflow.run_started(run_id))
        except BaseException:
            lease.close()
            raise
        return self.store.get_run(run_id).to_view()  # type: ignore[union-attr]

    def resolve_prior_retrospective(self, run_id: str, *, bypass: bool) -> dict[str, Any]:
        lease = self.store.acquire_execution()
        try:
            self.workflow.resolve_prior_retrospective(run_id, bypass=bypass)
            self._dispatch(lease, lambda: self.workflow.resume(run_id))
        except BaseException:
            lease.close()
            raise
        return self.store.get_run(run_id).to_view()  # type: ignore[union-attr]

    def submit_swipes(
        self, run_id: str, reactions: list[Reaction], *, acknowledged: bool = False
    ) -> dict[str, Any]:
        """Continue to the Plan. Leaving cards unreviewed needs the owner's acknowledgement;
        the Plan then uses the agent's Shortlist for them."""
        with self.store.acquire_execution():
            if not acknowledged:
                self.workflow.save_swipes(run_id, reactions)
                left = self.workflow.unreviewed_cards(run_id)
                if left:
                    raise ValueError(
                        f"{left} Shortlist cards are not reviewed; acknowledge continuing "
                        "without them"
                    )
            run = self.workflow.submit_swipes(run_id, reactions)
        self.prepare_ahead()
        return run.to_view()

    def save_swipes(self, run_id: str, reactions: list[Reaction]) -> dict[str, Any]:
        with self.store.acquire_execution():
            existing = self.store.get_run(run_id)
            if existing is None:
                raise ValueError("unknown Run")
            unverified = (existing.apply_outcome or {}).get("phase") == "before_write"
            if existing.plan and (existing.status == "done" or unverified):
                run = self.workflow.reopen_swipes(run_id, reactions)
            else:
                run = self.workflow.save_swipes(run_id, reactions)
            self.store.save_run(run)
        self.prepare_ahead()
        return run.to_view()

    def continue_swipe(self, run_id: str, *, acknowledged: bool = False) -> dict[str, Any]:
        """Continue a paused Run: run Data again, or use the reactions saved so far."""
        if self.workflow.waiting_at_data(run_id):
            return self._continue_data(run_id)
        run = self.store.get_run(run_id)
        saved = [Reaction(**r) for r in (run.swipes if run else [])]
        return self.submit_swipes(run_id, saved, acknowledged=acknowledged)

    def _continue_data(self, run_id: str) -> dict[str, Any]:
        lease = self.store.acquire_execution()
        try:
            self.workflow.confirm_data(run_id)
            self._dispatch(lease, lambda: self.workflow.resume(run_id))
        except BaseException:
            lease.close()
            raise
        return self.store.get_run(run_id).to_view()  # type: ignore[union-attr]

    def continue_overdue_swipes(self, now: datetime | None = None) -> list[str]:
        """Resume Swipe Runs past their Snapshot-based cutoff; safe to call repeatedly."""
        now = now or self._now()
        if now.tzinfo is None:
            raise ValueError("now must include a timezone")
        try:
            with self.store.acquire_execution():
                pending = self.store.unfinished_runs()
                if not pending:
                    return []
                run_id = pending[0]
                cutoff = self.workflow.swipe_cutoff(run_id)
                if cutoff is not None and cutoff <= now:
                    self.workflow.resume(run_id)
                    self.prepare_ahead()
                    return [run_id]
        except RunInProgress:
            pass
        return []

    def resume_unfinished(self) -> None:
        """Restore the current Run's wait or resume work interrupted by shutdown."""
        try:
            lease = self.store.acquire_execution()
        except RunInProgress:
            return
        try:
            pending = self.store.unfinished_runs()
            if pending and not self.workflow.restore_wait(pending[0]):
                run_id = pending[0]
                self._dispatch(lease, lambda: self.workflow.resume(run_id))
                return
        except BaseException:
            lease.close()
            raise
        lease.close()
        self.prepare_ahead()

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        run = self.store.get_run(run_id, projections=False)
        return None if run is None else self.workflow.with_live_stages(run).to_view()

    def latest_run(self) -> dict[str, Any] | None:
        run: Run | None = self.store.latest_run(projections=False)
        return None if run is None else self.workflow.with_live_stages(run).to_view()

    def metrics_summary(self) -> dict[str, Any]:
        runs = self.store.list_runs()
        durations = [r.elapsed_s for r in runs if r.elapsed_s is not None]
        apply_events_path = self.data_dir / "apply-events.jsonl"
        apply_events = (
            [
                json.loads(line)
                for line in apply_events_path.read_text().splitlines()
                if line.strip()
            ]
            if apply_events_path.exists()
            else []
        )
        comparisons = [
            {
                "run_id": r.run_id,
                "projected_points": r.metrics["projected_points"],
                "actual_points": r.metrics["actual_points"],
                "difference": r.metrics["projected_points"] - r.metrics["actual_points"],
            }
            for r in runs
            if r.metrics.get("projected_points") is not None
            and r.metrics.get("actual_points") is not None
        ]
        overrides = [
            r.metrics["agent_points_against_override"]
            for r in runs
            if r.metrics.get("agent_points_against_override") is not None
        ]
        return {
            "run_count": len(runs),
            "run_duration_s_mean": sum(durations) / len(durations) if durations else None,
            "node_failures": sum(int(r.metrics.get("node_failures", 0)) for r in runs),
            "llm_calls": sum(int(r.metrics.get("llm_calls", r.llm_calls)) for r in runs),
            "llm_latency_s": sum(float(r.metrics.get("llm_latency_s", 0)) for r in runs),
            "grounding_rejections": sum(
                int(r.metrics.get("grounding_rejections", 0)) for r in runs
            ),
            "apply_success_rate": sum(bool(event["success"]) for event in apply_events)
            / len(apply_events)
            if apply_events
            else None,
            "projected_against_actual": comparisons,
            "agent_points_against_overrides": overrides,
        }
