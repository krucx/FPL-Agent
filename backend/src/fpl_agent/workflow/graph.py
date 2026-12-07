"""The Recommendation workflow (LangGraph): fetch the Snapshot, interpret the owner's
Preferences, project, load Lessons, optimise, explain.

SQLite holds the current Run's resume state. Workflow failures include a manual fallback.
LLM failures use deterministic output and add a notice. No FPL write happens here.
"""

from __future__ import annotations

import json
import logging
import operator
import os
import sqlite3
import threading
import time
import uuid
from collections.abc import Callable, Mapping
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any, TypedDict, cast

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from opentelemetry import metrics, trace
from opentelemetry.trace import Tracer

from fpl_agent.chips import ChipRules, UsedChip, load_used_chips
from fpl_agent.chips import advise as advise_chips
from fpl_agent.fpl_client import FplApiError, FplClient
from fpl_agent.llm.backends import redact
from fpl_agent.llm.router import Router
from fpl_agent.odds_api import MissingOddsApiKey
from fpl_agent.plan import LocksClashError, OwnedPlayer, Plan, Projection, Team, Transfer
from fpl_agent.plan.optimiser import make_plan
from fpl_agent.plan.projections import (
    AWAY_FACTOR,
    CLEAN_SHEET_POINTS,
    DIFFICULTY_STEP,
    HOME_FACTOR,
    W_MODEL,
    project,
)
from fpl_agent.prior import PRIOR_DEFAULT_ON, PRIOR_SETTING, PlayerPrior, build_priors
from fpl_agent.prior_source import PriorSource, select_prior_targets
from fpl_agent.progress import RUN_STAGE_BY_NODE, completed_percent, run_progress
from fpl_agent.rules import gameweek_window
from fpl_agent.shadow import DisabledOddsSource, OddsSource, ShadowLog, make_run_records
from fpl_agent.shortlist import Reaction, apply_reactions, build_shortlist, reason_cards
from fpl_agent.snapshot import (
    GameweekNotOpenError,
    Snapshot,
    SnapshotStore,
    StaleSnapshotError,
    build_snapshot,
    check_open,
    not_open_message,
    validate,
)
from fpl_agent.telemetry import trace_url
from fpl_agent.workflow.checkpoint import ApplyCheckpoint, CurrentCheckpoint, start_config
from fpl_agent.workflow.explain import deterministic_explanation, explain_plan
from fpl_agent.workflow.interpret import LastGood, interpret_preferences
from fpl_agent.workflow.lessons import apply_lessons
from fpl_agent.workflow.preferences import (
    HIT_EVIDENCE_DEFAULT_ON,
    HIT_EVIDENCE_SETTING,
    to_plan_rules,
    with_hit_evidence,
)
from fpl_agent.workflow.store import AgentStore, Run

FPL_TRANSFERS_URL = "https://fantasy.premierleague.com/transfers"
MANUAL_FALLBACK = {
    "text": (
        "Nothing was changed on your FPL team. You can still make this Gameweek's transfers, "
        "captain and bench order by hand on the FPL site before the Deadline."
    ),
    "url": FPL_TRANSFERS_URL,
}
TIME_BUDGET_S = 300.0  # target: a Run finishes within 5 minutes
LLM_RESERVE_S = 120.0  # no LLM call starts later than this before the budget ends
NODES = (
    "fetch",
    "interpret",
    "project",
    "lessons",
    "shortlist",
    "swipe",
    "optimise",
    "chips",
    "explain",
)
# Pause between long tasks so exiting each segment commits its completed work.
# Projection and Lessons are deterministic steps within the same segment.
RESUME_BEFORE = ("interpret", "project", "swipe", "chips", "explain")


class State(TypedDict, total=False):
    run_id: str
    started_at: str
    budget_started_at: str
    budget_elapsed_s: float
    paused_at: str
    snapshot_path: str
    gameweek: int
    team: dict[str, Any]
    rules: dict[str, Any]
    base_rules: dict[str, Any]
    rules_override: dict[str, Any]
    projections: dict[str, Any]
    lessons_applied: list[str]
    shortlist: list[dict[str, Any]]
    reactions: list[dict[str, Any]]
    waiting_for_swipes: bool
    plan: dict[str, Any]
    explanation: dict[str, Any]
    notices: Annotated[list[str], operator.add]
    llm_calls: Annotated[int, operator.add]
    llm_latency_s: Annotated[float, operator.add]
    grounding_rejections: Annotated[int, operator.add]
    failure: dict[str, Any] | None
    chip_report: dict[str, Any]
    apply_checkpoint: ApplyCheckpoint


SnapshotSource = Callable[[], Snapshot]
TeamSource = Callable[[Snapshot], Team]
# (snapshot, squad ids, progress(done, total)) -> priors for the squad and candidates
PriorsFetcher = Callable[[Snapshot, set[int], Callable[[int, int], None]], dict[int, PlayerPrior]]


def live_priors(cache_dir: Path, client: FplClient | None = None) -> PriorsFetcher:
    """Previous-season history for the squad and top candidates, cached for good in `cache_dir`."""

    def fetch(
        snap: Snapshot, squad_ids: set[int], progress: Callable[[int, int], None]
    ) -> dict[int, PlayerPrior]:
        source = PriorSource(client or FplClient(), cache_dir)
        history = source.history_past(select_prior_targets(snap, squad_ids), progress=progress)
        finished = sum(1 for e in snap.bootstrap["events"] if e.get("finished"))
        return build_priors(snap.bootstrap["elements"], history, finished=finished)

    return fetch


def live_snapshot(
    client: FplClient | None = None,
    *,
    tracer: Tracer | None = None,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    include_recent_minutes: Callable[[], bool] = lambda: False,
) -> SnapshotSource:
    """Fetch the next-GW Snapshot from the FPL API and refuse a stale or inconsistent one.

    Raises GameweekNotOpenError (a StaleSnapshotError) while FPL lags behind a passed Deadline.
    """

    def fetch() -> Snapshot:
        api = client or FplClient()
        if tracer is not None:
            api.set_tracer(tracer)
        snap = build_snapshot(api, include_recent_minutes=include_recent_minutes())
        check_open(snap, now=now())
        problems = validate(snap, now=now())
        if problems:
            raise StaleSnapshotError(problems)
        return snap

    return fetch


class RecommendationWorkflow:
    def __init__(
        self,
        *,
        store: AgentStore,
        snapshots: SnapshotStore,
        fetch_snapshot: SnapshotSource,
        fetch_team: TeamSource,
        router_factory: Callable[[], Router],
        fetch_used_chips: Callable[[], list[UsedChip] | None] | None = None,
        fetch_priors: PriorsFetcher | None = None,
        odds_source: OddsSource | None = None,
        fetch_attempts: int = 3,
        retry_delay_s: float = 10.0,
        open_wait_attempts: int = 120,  # an hour: FPL took 33 minutes after the GW14 Deadline
        open_retry_delay_s: float = 30.0,
        time_budget_s: float = TIME_BUDGET_S,
        llm_reserve_s: float = LLM_RESERVE_S,
        sleep: Callable[[float], None] = time.sleep,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        interrupt_before: tuple[str, ...] = (),
        tracer: Tracer | None = None,
        prompt_version: str | None = None,
        prompt_versions: Mapping[str, str] | None = None,
        review_swipes: bool = False,
        swipe_cutoff_hours: float = 4.0,
    ) -> None:
        self.store, self.snapshots = store, snapshots
        self._fetch_snapshot, self._fetch_team = fetch_snapshot, fetch_team
        self._fetch_priors = fetch_priors
        self._odds_source = odds_source or DisabledOddsSource()
        self._fetch_used_chips = fetch_used_chips or (
            lambda: load_used_chips(self.store.path.parent / "team.json")
        )
        self._router_factory = router_factory
        self._attempts, self._delay, self._sleep = fetch_attempts, retry_delay_s, sleep
        self._open_attempts, self._open_delay = open_wait_attempts, open_retry_delay_s
        self._budget, self._reserve, self._now = time_budget_s, llm_reserve_s, now
        self._tracer = tracer or trace.get_tracer("fpl_agent.workflow")
        self._prompt_version = prompt_version
        self._prompt_versions = dict(prompt_versions) if prompt_versions is not None else None
        self._swipe_cutoff_hours = swipe_cutoff_hours
        self._review_swipes = review_swipes
        self._routers: dict[str, Router] = {}
        self._snaps: dict[str, Snapshot] = {}
        self._progress_done: dict[str, set[str]] = {}
        self._progress_lock = threading.Lock()
        self._conn = sqlite3.connect(store.path, check_same_thread=False)
        self._checkpoint = CurrentCheckpoint(self._conn)
        self._checkpoint.migrate(
            failure_state("resume", "A newer Run replaced this Run's checkpoint.")
        )
        self._user_waits = (*interrupt_before, *(("swipe",) if review_swipes else ()))
        self.graph = self._build()

    def close(self) -> None:
        self._conn.close()

    # ---- running ------------------------------------------------------------------------

    def run(
        self, run_id: str | None = None, *, rules_override: dict[str, Any] | None = None
    ) -> Run:
        return self.run_started(self.start(run_id, rules_override=rules_override))

    def start(
        self, run_id: str | None = None, *, rules_override: dict[str, Any] | None = None
    ) -> str:
        run_id = run_id or new_run_id()
        started = self._now().isoformat()
        inp: State = {
            "run_id": run_id,
            "started_at": started,
            "budget_started_at": started,
            "budget_elapsed_s": 0.0,
        }
        if rules_override is not None:
            inp["rules_override"] = rules_override
        run = Run(run_id, "running", started, progress=run_progress("fetch data", 0))
        self.graph.update_state(start_config(run), inp, as_node=START)
        return run_id

    def run_started(self, run_id: str) -> Run:
        with self._tracer.start_as_current_span("recommendation.run") as span:
            span.set_attribute("run.id", run_id)
            result = self._drive(run_id)
            context = span.get_span_context()
            if span.is_recording() and context.is_valid:
                result.trace_id = f"{context.trace_id:032x}"
                result.trace_span_id = f"{context.span_id:016x}"
                result.trace_url = trace_url(result.trace_id)
            span.set_attribute("run.status", result.status)
            span.set_attribute("run.llm_calls", result.llm_calls)
            if result.elapsed_s is not None:
                span.set_attribute("run.duration_s", result.elapsed_s)
                if os.getenv("FPL_METRICS_ENABLED") == "1":
                    meter = metrics.get_meter("fpl_agent.runs")
                    meter.create_histogram("fpl_run_duration_seconds").record(result.elapsed_s)
                    meter.create_counter("fpl_run_total").add(1, {"status": result.status})
                    meter.create_counter("fpl_run_llm_calls_total").add(result.llm_calls)
                    meter.create_counter("fpl_grounding_failures_total").add(
                        int((result.metrics or {}).get("grounding_rejections", 0))
                    )
            self.store.save_run(result)
            return result

    def resume(self, run_id: str) -> Run:
        """Continue a Run from its last checkpoint (after a pause or a restart), provided the
        FPL data it was working from is still current."""
        known = self.store.get_run(run_id)
        if known is not None and known.status in ("done", "failed"):
            return known
        parent_context = None
        if known and known.trace_id and known.trace_span_id:
            persisted_parent = trace.SpanContext(
                trace_id=int(known.trace_id, 16),
                span_id=int(known.trace_span_id, 16),
                is_remote=True,
                trace_flags=trace.TraceFlags(trace.TraceFlags.SAMPLED),
            )
            parent_context = trace.set_span_in_context(trace.NonRecordingSpan(persisted_parent))
        with self._tracer.start_as_current_span(
            "recommendation.run.resume", context=parent_context
        ) as span:
            cfg: Any = {"configurable": {"thread_id": run_id}}
            state = self.graph.get_state(cfg)
            values = state.values
            problems = []
            expired = None
            if state.next and values.get("snapshot_path") and not values.get("failure"):
                snap = self._snap(values)
                if gameweek_window(snap.bootstrap, now=self._now()).opening:
                    expired = values.get("gameweek", snap.gameweek)
                elif values.get("waiting_for_swipes"):
                    deadline = snap.rules.next_deadline
                    if deadline is not None and deadline <= self._now():
                        problems = [f"Deadline for Gameweek {values['gameweek']} has passed"]
                else:
                    problems = validate(snap, now=self._now())
            if expired is not None:
                run = self._restart(run_id, values, expired)
            elif problems:
                run = self._failed(
                    run_id,
                    values["started_at"],
                    "resume",
                    "The paused Run's FPL data is no longer current ("
                    + "; ".join(problems)
                    + "); start a new Run.",
                )
            else:
                if values.get("waiting_for_swipes"):
                    now = self._now()
                    paused_at = datetime.fromisoformat(values.get("paused_at", now.isoformat()))
                    segment_start = datetime.fromisoformat(
                        values.get("budget_started_at", values["started_at"])
                    )
                    if known is not None:
                        known.status = "running"
                        cfg["configurable"]["update_run"] = known.to_dict()
                    self.graph.update_state(
                        cfg,
                        {
                            "budget_elapsed_s": values.get("budget_elapsed_s", 0.0)
                            + (paused_at - segment_start).total_seconds(),
                            "budget_started_at": now.isoformat(),
                            "waiting_for_swipes": False,
                        },
                    )
                run = self._drive(run_id)
            context = span.get_span_context()
            if span.is_recording() and context.is_valid:
                run.trace_id = f"{context.trace_id:032x}"
                run.trace_span_id = f"{context.span_id:016x}"
                run.trace_url = trace_url(run.trace_id)
            span.set_attribute("run.id", run_id)
            span.set_attribute("run.status", run.status)
            span.set_attribute("run.llm_calls", run.llm_calls)
            self.store.save_run(run)
            return run

    def prepare_retry(self, run_id: str) -> None:
        cfg: Any = {"configurable": {"thread_id": run_id}}
        state = self.graph.get_state(cfg)
        run = self.store.get_run(run_id)
        if run is None or run.status != "failed" or not state.values:
            raise ValueError("only the current failed Run can be retried")
        if state.values.get("apply_checkpoint") is not None:
            raise ValueError("Apply recovery requires reading the FPL team first")

        stage = str((state.values.get("failure") or {}).get("stage", "resume"))
        updates: State = {"failure": None, "budget_started_at": self._now().isoformat()}
        if state.values.get("snapshot_path") and validate(
            self._snap(state.values), now=self._now()
        ):
            stage = "fetch"
            updates.update({"waiting_for_swipes": False, "reactions": [], "shortlist": []})
        # Route from the node immediately before the failure, preserving earlier outputs.
        index = NODES.index(stage) if stage in NODES else None
        predecessor = None if index is None else (NODES[index - 1] if index else START)
        run.status, run.failure = "running", None
        run.finished_at, run.elapsed_s = None, None
        run.progress = run_progress(RUN_STAGE_BY_NODE.get(stage, "fetch data"), 0)
        run.progress["context"] = f"Retrying. {run.progress['context']}"
        cfg["configurable"]["update_run"] = run.to_dict()
        self.graph.update_state(cfg, updates, as_node=predecessor)

    def _restart(self, run_id: str, values: Mapping[str, Any], gameweek: int) -> Run:
        """Start a paused Run again from fresh FPL data once its Gameweek's Deadline has passed:
        the team is locked for that Gameweek, so the Run now plans the next one."""
        now = self._now().isoformat()
        self._progress_done[run_id] = set()
        known = self.store.get_run(run_id)
        if known is not None:
            known.progress = run_progress("fetch data", 0)
            self.store.save_run(known)
        inp: State = {
            "run_id": run_id,
            "started_at": values["started_at"],
            "budget_started_at": now,
            "budget_elapsed_s": 0.0,
            "reactions": [],
            "shortlist": [],
            "waiting_for_swipes": False,
            "notices": [
                f"Gameweek {gameweek}'s Deadline passed while this Run was paused, so it started "
                "again on fresh FPL data."
            ],
        }
        if "rules_override" in values:
            inp["rules_override"] = values["rules_override"]
        self.graph.update_state({"configurable": {"thread_id": run_id}}, inp, as_node=START)
        return self._drive(run_id)

    def submit_swipes(self, run_id: str, reactions: list[Reaction]) -> Run:
        self.save_swipes(run_id, reactions)
        return self.resume(run_id)

    def save_swipes(self, run_id: str, reactions: list[Reaction]) -> Run:
        cfg: Any = {"configurable": {"thread_id": run_id}}
        state = self.graph.get_state(cfg)
        if state.next != ("swipe",) or not state.values.get("waiting_for_swipes"):
            raise ValueError("this Run is not waiting for Swipe review")
        snap = self._snap(state.values)
        team = _team_from(state.values["team"])
        apply_reactions(snap, team, reactions, self.store.load_preferences())
        # The client sends the complete current review state so Undo and edits can
        # remove or replace a prior reaction in this checkpoint.
        current = [{"player_id": r.player_id, "kind": r.kind} for r in reactions]
        self.graph.update_state(cfg, {"reactions": current})
        values = self.graph.get_state(cfg).values
        self.store.save_swipes(
            run_id,
            values["gameweek"],
            values.get("shortlist", []),
            values.get("reactions", []),
        )
        return self._to_run(values, finished=False)

    def reopen_swipes(self, run_id: str, reactions: list[Reaction]) -> Run:
        cfg: Any = {"configurable": {"thread_id": run_id}}
        values = dict(self.graph.get_state(cfg).values)
        if not values.get("plan") or not values.get("snapshot_path"):
            raise ValueError("this Run has no finished Plan to reopen")
        snap = self._snap(values)
        problems = validate(snap, now=self._now())
        if problems:
            raise ValueError("the stored Snapshot is no longer valid: " + "; ".join(problems))
        base: dict[str, Any] = values.get("base_rules") or values["rules"]
        reaction_rules, _prefs = apply_reactions(
            snap, _team_from(values["team"]), reactions, self.store.load_preferences()
        )
        merged = dict(base)
        for key in ("accepted", "locks", "bans", "start_preferences"):
            merged[key] = sorted(set(base.get(key, [])) | set(reaction_rules.get(key, [])))
        plan = make_plan(
            snap,
            _team_from(values["team"]),
            to_plan_rules(merged),
            projections=_proj_from(values["projections"]),
        )
        current: list[dict[str, object]] = [
            {"player_id": r.player_id, "kind": r.kind} for r in reactions
        ]
        updates = {
            "rules": merged,
            "reactions": current,
            "plan": plan_doc(plan),
            "explanation": deterministic_explanation(plan),
            "notices": ["Plan explanation refreshed after Shortlist changes."],
        }
        self.graph.update_state(cfg, updates)
        values = dict(self.graph.get_state(cfg).values)
        self.store.save_swipes(run_id, values["gameweek"], values.get("shortlist", []), current)
        run = self._to_run(values, finished=True)
        self.store.save_run(run)
        return run

    def swipe_cutoff(self, run_id: str) -> datetime | None:
        cfg: Any = {"configurable": {"thread_id": run_id}}
        state = self.graph.get_state(cfg)
        if state.next != ("swipe",) or not state.values.get("waiting_for_swipes"):
            return None
        deadline = self._snap(state.values).rules.next_deadline
        return None if deadline is None else deadline - timedelta(hours=self._swipe_cutoff_hours)

    def restore_wait(self, run_id: str) -> bool:
        """Recover the displayed wait even if the process stopped before saving its summary."""
        state = self.graph.get_state({"configurable": {"thread_id": run_id}})
        apply = state.values.get("apply_checkpoint")
        if apply is not None and apply["phase"] == "before_write":
            return True
        if state.next != ("swipe",) or not state.values.get("waiting_for_swipes"):
            return False
        self.store.save_run(self._to_run(state.values, finished=False))
        return True

    def get_apply_checkpoint(self, run_id: str) -> ApplyCheckpoint | None:
        values = self.graph.get_state({"configurable": {"thread_id": run_id}}).values
        return cast(ApplyCheckpoint | None, values.get("apply_checkpoint"))

    def save_apply_checkpoint(self, run_id: str, checkpoint: ApplyCheckpoint) -> None:
        """Record the write boundary before calling FPL and the outcome after read-back."""
        cfg: Any = {"configurable": {"thread_id": run_id}}
        state = self.graph.get_state(cfg)
        run = self.store.get_run(run_id)
        if run is None or not run.plan or not state.values.get("plan") or state.next:
            raise ValueError("Apply needs the current completed Plan")
        pending = state.values.get("apply_checkpoint")
        if checkpoint["phase"] == "verified":
            if (
                not pending
                or pending["plan_id"] != checkpoint["plan_id"]
                or "outcome" not in checkpoint
            ):
                raise ValueError("a verified outcome needs its before-write checkpoint")
            run.status = "done"
            run.apply_outcome = checkpoint["outcome"]
        elif (
            pending
            and pending["phase"] == "verified"
            and pending["plan_id"] == checkpoint["plan_id"]
        ):
            raise ValueError("this Plan already has a verified Apply outcome")
        elif run.status != "done" and (not pending or pending["plan_id"] != checkpoint["plan_id"]):
            raise ValueError("Apply needs the current completed Plan")
        else:
            run.status = "paused"
        cfg["configurable"]["update_run"] = run.to_dict()
        self.graph.update_state(cfg, {"apply_checkpoint": checkpoint}, as_node="explain")

    def _drive(self, run_id: str) -> Run:
        cfg: Any = {"configurable": {"thread_id": run_id}}
        snapshot = self.graph.get_state(cfg)
        if snapshot.next:
            try:
                boundaries = list(dict.fromkeys((*RESUME_BEFORE, *self._user_waits)))
                while snapshot.next:
                    self.graph.invoke(None, cfg, interrupt_before=boundaries, durability="exit")
                    snapshot = self.graph.get_state(cfg)
                    if any(node in self._user_waits for node in snapshot.next):
                        break
            except Exception as e:  # outside any step (e.g. the checkpointer): still owner-visible
                known = self.store.get_run(run_id)
                started = known.started_at if known else self._now().isoformat()
                message = f"The Run stopped unexpectedly: {type(e).__name__}: {redact(str(e))}"
                return self._failed(run_id, started, "run", message)
            finally:
                self._routers.pop(run_id, None)
        if not snapshot.values:  # cut off before the first checkpoint: nothing to resume
            run = self._lost(run_id)
        else:
            run = self._to_run(snapshot.values, finished=not snapshot.next)
        return run

    def _lost(self, run_id: str) -> Run:
        known = self.store.get_run(run_id)
        started = known.started_at if known else self._now().isoformat()
        return self._failed(
            run_id,
            started,
            "start",
            "The Run stopped before its first step finished; start a new Run.",
        )

    def _failed(self, run_id: str, started: str, stage: str, message: str) -> Run:
        state = {"run_id": run_id, "started_at": started, "failure": failure_state(stage, message)}
        return self._to_run(state, finished=True)

    def _to_run(self, s: dict[str, Any], *, finished: bool) -> Run:
        failure = s.get("failure")
        previous = self.store.get_run(s["run_id"])
        progress = (
            run_progress("grounding check", 100, state="complete")
            if finished and not failure
            else previous.progress
            if previous
            else run_progress("fetch data", 0)
        )
        run = Run(
            run_id=s["run_id"],
            status=(
                "failed"
                if failure
                else "paused"
                if s.get("waiting_for_swipes")
                else "done"
                if finished
                else "running"
            ),
            started_at=s["started_at"],
            gameweek=s.get("gameweek"),
            plan=s.get("plan"),
            projections=s.get("projections"),
            rules=s.get("rules"),
            explanation=s.get("explanation"),
            notices=list(s.get("notices", [])),
            lessons_applied=list(s.get("lessons_applied", [])),
            shortlist=list(s.get("shortlist", [])),
            swipes=list(s.get("reactions", [])),
            approved=previous.approved if previous else False,
            failure=failure,
            llm_calls=s.get("llm_calls", 0),
            trace_id=previous.trace_id if previous else None,
            trace_span_id=previous.trace_span_id if previous else None,
            trace_url=previous.trace_url if previous else None,
            outcome=previous.outcome if previous else None,
            apply_outcome=previous.apply_outcome if previous else None,
            progress=progress,
            chip_report=s.get("chip_report"),
        )
        if run.status in ("done", "failed"):
            end = self._now()
            run.finished_at = end.isoformat()
            run.elapsed_s = (end - datetime.fromisoformat(run.started_at)).total_seconds()
        run.metrics = {
            "run_duration_s": run.elapsed_s,
            "node_failures": int(run.status == "failed"),
            "llm_calls": run.llm_calls,
            "llm_latency_s": s.get("llm_latency_s", 0.0),
            "grounding_rejections": s.get("grounding_rejections", 0),
            "apply_success": (run.outcome or {}).get("apply_success"),
            "projected_points": (run.plan or {}).get("projected_points"),
            "actual_points": (run.outcome or {}).get("actual_points"),
            "agent_points_against_override": (
                previous.metrics.get("agent_points_against_override") if previous else None
            ),
        }
        return run

    # ---- the graph ----------------------------------------------------------------------

    def _build(self) -> CompiledStateGraph[Any, Any, Any, Any]:
        g = StateGraph(State)
        steps: dict[str, Callable[[State], State]] = {
            "fetch": self._fetch,
            "interpret": self._interpret,
            "project": self._project,
            "lessons": self._lessons,
            "shortlist": self._shortlist,
            "swipe": self._swipe,
            "optimise": self._optimise,
            "chips": self._chips,
            "explain": self._explain,
        }
        for name, fn in steps.items():
            g.add_node(
                name,
                _guarded(name, fn, self._tracer, self._record_progress),
            )  # type: ignore[call-overload]  # stub overloads
        g.add_edge(START, NODES[0])
        for a, b in zip(NODES, (*NODES[1:], END), strict=True):
            g.add_conditional_edges(a, _next_unless_failed(b), [b, END] if b != END else [END])
        return g.compile(checkpointer=self._checkpoint)

    def _record_progress(self, node: str, state: State, outcome: str) -> None:
        run_id = state.get("run_id")
        stage = RUN_STAGE_BY_NODE.get(node)
        if not run_id or not stage:
            return
        with self._progress_lock:
            completed = self._progress_done.setdefault(run_id, set())
            if outcome == "complete":
                # The projection stage includes interpretation, projection, lessons and
                # Shortlist preparation, so it completes at its real graph boundary.
                boundary = {
                    "fetch": "fetch data",
                    "shortlist": "project",
                    "optimise": "optimise",
                    "chips": "chips",
                    "explain": "explain",
                }.get(node)
                if boundary:
                    completed.add(boundary)
                if node == "explain":
                    completed.add("grounding check")
            percent = completed_percent(completed)
            display_stage = (
                "grounding check" if node == "explain" and outcome == "complete" else stage
            )
            progress = run_progress(display_stage, percent, state=outcome)
            current = self.store.get_run(run_id)
            if current is not None:
                prior_percent = int(current.progress.get("percent", 0))
                progress["percent"] = max(prior_percent, percent)
                current.progress = progress
                self.store.save_run(current)

    def _show_waiting(self, state: State, context: str) -> None:
        run_id = state.get("run_id")
        current = self.store.get_run(run_id) if run_id else None
        if current is not None:
            with self._progress_lock:
                current.progress = {**run_progress("fetch data", 0), "context": context}
                self.store.save_run(current)

    def _record_grounding_start(self, state: State) -> None:
        run_id = state.get("run_id")
        if not run_id:
            return
        with self._progress_lock:
            completed = self._progress_done.setdefault(run_id, set())
            completed.add("explain")
            current = self.store.get_run(run_id)
            if current is not None:
                current.progress = run_progress(
                    "grounding check", completed_percent(completed), state="running"
                )
                self.store.save_run(current)

    def _fetch(self, s: State) -> State:
        last: Exception | None = None
        failures = waits = 0
        while True:
            try:
                snap = self._fetch_snapshot()
                break
            except GameweekNotOpenError as e:
                # FPL lags a few minutes behind a passed Deadline; wait for it, not a failure.
                if waits >= self._open_attempts:
                    raise _Failure(
                        f"{not_open_message(e.gameweek)} after waiting "
                        f"{round(waits * self._open_delay / 60)} minutes. Start the Run again "
                        "in a few minutes."
                    ) from e
                waits += 1
                self._show_waiting(s, f"{not_open_message(e.gameweek)}, retrying.")
                self._sleep(self._open_delay)
            except (FplApiError, StaleSnapshotError) as e:
                last = e
                failures += 1
                if failures >= self._attempts:
                    raise _Failure(
                        f"Could not get current FPL data after {self._attempts} tries: "
                        f"{redact(str(last))}"
                    ) from e
                self._sleep(self._delay)
        team = self._fetch_team(snap)
        snap = self._with_priors(s, snap, team)
        path = self.snapshots.save(snap)
        self._snaps[str(path)] = snap
        return {"snapshot_path": str(path), "gameweek": snap.gameweek, "team": _team_doc(team)}

    def _with_priors(self, s: State, snap: Snapshot, team: Team) -> Snapshot:
        """Add the early-season prior; any failure leaves the Snapshot as it was."""
        if self._fetch_priors is None or not self.store.get_setting(
            PRIOR_SETTING, PRIOR_DEFAULT_ON
        ):
            return snap

        def progress(done: int, total: int) -> None:
            self._show_waiting(
                s,
                f"First run this season: getting last season's history for {total} players "
                f"({done} of {total}). Later runs reuse it.",
            )

        try:
            squad = {o.player_id for o in team.players}
            return snap.with_priors(self._fetch_priors(snap, squad, progress))
        except Exception:  # noqa: BLE001 - the prior is an improvement, never a reason to fail
            logging.getLogger(__name__).warning("early-season prior unavailable", exc_info=True)
            return snap

    def _interpret(self, s: State) -> State:
        if "rules_override" in s:
            return {"rules": s["rules_override"], "notices": [], "llm_calls": 0}
        snap = self._snap(s)
        router = self._router(s)
        before = _calls(router)
        record_before = len(router.records) if router else 0
        prefs = self.store.load_preferences()
        result = interpret_preferences(
            prefs,
            snap,
            router,
            last_good=self.store.load_last_good(),
            **(
                {"prompt_version": self._prompt_version_for("interpret")}
                if self._prompt_version_for("interpret")
                else {}
            ),
        )
        if result.output is not None:
            last = LastGood(result.output, prefs.strategy, s["started_at"], snap.gameweek)
            self.store.save_last_good(last)
        calls = _calls(router) - before
        latency, rejections = _router_metrics(router, record_before)
        evidence_on = self.store.get_setting(HIT_EVIDENCE_SETTING, HIT_EVIDENCE_DEFAULT_ON)
        return {
            "rules": with_hit_evidence(result.rules, bool(evidence_on)),
            "notices": result.notices,
            "llm_calls": calls,
            "llm_latency_s": latency,
            "grounding_rejections": rejections,
        }

    def _project(self, s: State) -> State:
        rules = to_plan_rules(s["rules"])
        proj = project(
            self._snap(s),
            rules.horizon,
            rules.risk_aversion,
            minutes_from_starts=bool(
                self.store.get_setting("projection_minutes_from_starts", True)
            ),
            team_strength=bool(self.store.get_setting("projection_team_strength", False)),
            strength_blend_weight=float(
                self.store.get_setting("projection_strength_blend_weight", 0.5)
            ),
        )
        return {"projections": _proj_doc(proj)}

    def _lessons(self, s: State) -> State:
        proj, used = apply_lessons(
            _proj_from(s["projections"]),
            self.store.load_lessons() if self.store.get_setting("lessons_enabled", True) else [],
            self._snap(s),
        )
        return {"projections": _proj_doc(proj), "lessons_applied": used}

    def _optimise(self, s: State) -> State:
        try:
            with self._tracer.start_as_current_span("solver.run") as span:
                plan = make_plan(
                    self._snap(s),
                    _team_from(s["team"]),
                    to_plan_rules(s["rules"]),
                    projections=_proj_from(s["projections"]),
                )
                span.set_attribute("solver.completed", True)
        except LocksClashError as e:
            raise _Failure(
                "These Locks and Bans cannot all hold: "
                + "; ".join(e.clashing)
                + ". Which Lock or Ban would you like to change in Preferences?"
            ) from e
        return {"plan": plan_doc(plan)}

    def _chips(self, s: State) -> State:
        snap = self._snap(s)
        rules = to_plan_rules(s["rules"])
        report = advise_chips(
            snap,
            _team_from(s["team"]),
            self._fetch_used_chips(),
            ChipRules(horizon=rules.horizon),
            proj=_proj_from(s["projections"]),
        )
        return {"chip_report": json.loads(json.dumps(asdict(report)))}

    def _shortlist(self, s: State) -> State:
        router = self._router(s)
        before = _calls(router)
        snap = self._snap(s)
        projections = _proj_from(s["projections"])
        cards = build_shortlist(
            snap,
            _team_from(s["team"]),
            projected_points={
                pid: p.by_gameweek.get(snap.gameweek, 0.0) for pid, p in projections.items()
            },
        )
        notice = None
        if self._review_swipes:
            cards, notice = reason_cards(
                cards,
                self._snap(s),
                router,
                prompt_version=self._prompt_version_for("shortlist-reasons"),
            )
        run_notices = (
            [
                "Shortlist reasons use deterministic facts because the LLM could not be used "
                f"({notice})."
            ]
            if notice
            else []
        )
        try:
            team = _team_from(s["team"])
            projections = _proj_from(s["projections"])
            horizon = to_plan_rules(s["rules"]).horizon
            fixtures = [
                {
                    **fixture,
                    "team_h_name": next(
                        (
                            str(t["name"])
                            for t in snap.bootstrap["teams"]
                            if t["id"] == fixture["team_h"]
                        ),
                        "",
                    ),
                    "team_a_name": next(
                        (
                            str(t["name"])
                            for t in snap.bootstrap["teams"]
                            if t["id"] == fixture["team_a"]
                        ),
                        "",
                    ),
                }
                for fixture in snap.fixtures
                if fixture.get("event") == snap.gameweek
            ]
            odds_usage: dict[str, int | None] = {}
            clean_sheet_terms = _clean_sheet_terms(
                snap, projections, fixtures, to_plan_rules(s["rules"]).risk_aversion
            )
            try:
                fetched = self._odds_source.fetch(fixtures)
                fixture_odds = getattr(fetched, "fixture_odds", fetched)
                if getattr(fetched, "credits_used", None) is not None:
                    odds_usage = {
                        "credits_used": getattr(fetched, "credits_used", None),
                        "credits_remaining": getattr(fetched, "credits_remaining", None),
                    }
            except MissingOddsApiKey:
                fixture_odds = {}
                run_notices.append(
                    "Betting odds disabled: add the The Odds API key to "
                    "~/.config/fpl-agent/odds-api-key to enable the shadow signal."
                )
            except Exception as error:
                fixture_odds = {}
                run_notices.append(
                    f"Betting odds unavailable; the Run continued ({type(error).__name__})."
                )
            ShadowLog(self.store.path.parent).append(
                make_run_records(
                    run_id=s["run_id"],
                    gameweek=snap.gameweek,
                    started_at=s["started_at"],
                    horizon=horizon,
                    team_ids={player.player_id for player in team.players},
                    candidate_ids={int(str(card["player_id"])) for card in cards},
                    elements=snap.bootstrap["elements"],
                    projections={
                        player_id: projection.by_gameweek
                        for player_id, projection in projections.items()
                    },
                    fixtures=fixtures,
                    fixture_odds=fixture_odds,
                    odds_usage=odds_usage,
                    clean_sheet_projection_terms=clean_sheet_terms,
                )
            )
        except OSError as error:
            run_notices.append(f"shadow signal log could not be written ({type(error).__name__})")
        return {
            "shortlist": cards,
            "waiting_for_swipes": self._review_swipes,
            "paused_at": self._now().isoformat(),
            "notices": run_notices,
            "llm_calls": _calls(router) - before,
        }

    def _swipe(self, s: State) -> State:
        rules, _prefs = apply_reactions(
            self._snap(s),
            _team_from(s["team"]),
            [Reaction(**r) for r in s.get("reactions", [])],
            self.store.load_preferences(),
        )
        merged = dict(s["rules"])
        merged["accepted"] = sorted(set(merged.get("accepted", [])) | set(rules["accepted"]))
        merged["locks"] = sorted(set(merged["locks"]) | set(rules["locks"]))
        merged["bans"] = sorted(set(merged["bans"]) | set(rules["bans"]))
        merged["start_preferences"] = sorted(
            set(merged.get("start_preferences", [])) | set(rules["start_preferences"])
        )
        return {"base_rules": dict(s["rules"]), "rules": merged, "waiting_for_swipes": False}

    def _explain(self, s: State) -> State:
        plan = plan_from_doc(s["plan"])
        router = self._router(s)
        before = _calls(router)
        record_before = len(router.records) if router else 0
        explanation, notice = explain_plan(
            plan,
            self._snap(s),
            router,
            prompt_version=self._prompt_version_for("explain"),
            on_grounding_check=lambda: self._record_grounding_start(s),
        )
        latency, rejections = _router_metrics(router, record_before)
        return {
            "explanation": explanation,
            "notices": [notice] if notice else [],
            "llm_calls": _calls(router) - before,
            "llm_latency_s": latency,
            "grounding_rejections": rejections,
        }

    # ---- helpers ------------------------------------------------------------------------

    def _snap(self, s: State | dict[str, Any]) -> Snapshot:
        path = s["snapshot_path"]
        if path not in self._snaps:
            self._snaps[path] = SnapshotStore.load(Path(path))
        return self._snaps[path]

    def _router(self, s: State) -> Router | None:
        """The Run's router, or None when too little of the time budget is left for the LLM."""
        elapsed = (
            s.get("budget_elapsed_s", 0.0)
            + (
                self._now() - datetime.fromisoformat(s.get("budget_started_at", s["started_at"]))
            ).total_seconds()
        )
        if elapsed > self._budget - self._reserve:
            return None
        run_id = s["run_id"]
        if run_id not in self._routers:
            self._routers[run_id] = self._router_factory()
        return self._routers[run_id]

    def _prompt_version_for(self, name: str) -> str | None:
        if self._prompt_versions is not None:
            return self._prompt_versions.get(name)
        if (
            self._prompt_version
            and "-" in self._prompt_version
            and not self._prompt_version.startswith(f"{name}-")
        ):
            return None
        return self._prompt_version


def _calls(router: Router | None) -> int:
    return len(router.records) if router else 0


def _router_metrics(router: Router | None, start: int) -> tuple[float, int]:
    records = router.records[start:] if router else []
    return (
        sum(record.latency_s for record in records),
        sum(record.outcome == "ungrounded" for record in records),
    )


def failure_state(stage: str, message: str) -> dict[str, Any]:
    return {"stage": stage, "message": message, "manual_fallback": MANUAL_FALLBACK}


def new_run_id() -> str:
    return uuid.uuid4().hex[:12]


class _Failure(Exception):
    """A failure with a message already fit for the owner."""


def _guarded(
    stage: str,
    fn: Callable[[State], State],
    tracer: Tracer,
    progress: Callable[[str, State, str], None] | None = None,
) -> Callable[[State], State]:
    def node(state: State) -> State:
        with tracer.start_as_current_span(f"workflow.node.{stage}") as span:
            span.set_attribute("run.id", state.get("run_id", ""))
            if progress:
                progress(stage, state, "running")
            stage_started = time.monotonic()
            try:
                result = fn(state)
                span.set_attribute("node.status", "ok")
                if os.getenv("FPL_METRICS_ENABLED") == "1":
                    metrics.get_meter("fpl_agent.workflow").create_histogram(
                        "fpl_workflow_stage_duration_seconds"
                    ).record(time.monotonic() - stage_started, {"stage": stage})
                if progress:
                    progress(stage, state, "complete")
                return result
            except _Failure as e:
                message, failure_type = str(e), type(e).__name__
            except Exception as e:  # every failure becomes an owner-visible state
                message = f"The {stage} step failed: {type(e).__name__}: {redact(str(e))}"
                failure_type = type(e).__name__
            span.set_attribute("node.status", "failed")
            span.set_attribute("node.failure", failure_type)
            if progress:
                progress(stage, state, "failed")
            if os.getenv("FPL_METRICS_ENABLED") == "1":
                metrics.get_meter("fpl_agent.workflow").create_histogram(
                    "fpl_workflow_stage_duration_seconds"
                ).record(time.monotonic() - stage_started, {"stage": stage})
                metrics.get_meter("fpl_agent.workflow").create_counter(
                    "fpl_workflow_stage_failures_total"
                ).add(1, {"stage": stage})
            return {"failure": failure_state(stage, message)}

    return node


def _next_unless_failed(nxt: str) -> Callable[[State], str]:
    def route(s: State) -> str:
        return END if s.get("failure") else nxt

    return route


# ---- JSON-able forms for the checkpoint and the run record ------------------------------


def plan_doc(plan: Plan) -> dict[str, Any]:
    doc: dict[str, Any] = json.loads(json.dumps(asdict(plan)))
    return doc


def plan_from_doc(doc: dict[str, Any]) -> Plan:
    return Plan(
        **{
            **doc,
            "transfers": tuple(Transfer(**t) for t in doc["transfers"]),
            "starting_xi": tuple(doc["starting_xi"]),
            "bench": tuple(doc["bench"]),
            "warnings": tuple(doc["warnings"]),
            "names": {int(k): v for k, v in doc["names"].items()},
        }
    )


def _team_doc(team: Team) -> dict[str, Any]:
    return {
        "bank": team.bank,
        "free_transfers": team.free_transfers,
        "players": [{"id": p.player_id, "selling_price": p.selling_price} for p in team.players],
    }


def _team_from(doc: dict[str, Any]) -> Team:
    players = tuple(OwnedPlayer(p["id"], p["selling_price"]) for p in doc["players"])
    return Team(players, doc["bank"], doc["free_transfers"])


def _proj_doc(proj: dict[int, Projection]) -> dict[str, Any]:
    return {
        str(pid): {"by_gameweek": {str(g): v for g, v in p.by_gameweek.items()}, "chance": p.chance}
        for pid, p in proj.items()
    }


def _proj_from(doc: dict[str, Any]) -> dict[int, Projection]:
    return {
        int(pid): Projection(
            int(pid), {int(g): v for g, v in p["by_gameweek"].items()}, p["chance"]
        )
        for pid, p in doc.items()
    }


def _clean_sheet_terms(
    snap: Snapshot,
    projections: dict[int, Projection],
    fixtures: list[dict[str, Any]],
    risk_aversion: float,
) -> dict[int, float]:
    """Extract the clean-sheet contribution from the same terms used by project()."""
    finished = sum(bool(event.get("finished")) for event in snap.bootstrap["events"])
    players = {int(player["id"]): player for player in snap.bootstrap["elements"]}
    terms: dict[int, float] = {}
    for player_id, projection in projections.items():
        player = players[player_id]
        minutes = float(player.get("minutes") or 0)
        games90 = max(minutes / 90, 1.0)
        share = min(1.0, minutes / (90 * finished)) if finished else 1.0
        clean_sheet_rate = float(player.get("clean_sheets") or 0) / games90
        position_points = CLEAN_SHEET_POINTS[int(player["element_type"])]
        availability = projection.chance ** (1.0 + risk_aversion)
        fixture_factor = 0.0
        for fixture in fixtures:
            if fixture.get("event") != snap.gameweek:
                continue
            if int(player["team"]) == int(fixture["team_h"]):
                fixture_factor += (
                    1 + DIFFICULTY_STEP * (3 - fixture["team_h_difficulty"])
                ) * HOME_FACTOR
            elif int(player["team"]) == int(fixture["team_a"]):
                fixture_factor += (
                    1 + DIFFICULTY_STEP * (3 - fixture["team_a_difficulty"])
                ) * AWAY_FACTOR
        terms[player_id] = round(
            W_MODEL * clean_sheet_rate * position_points * share * availability * fixture_factor,
            6,
        )
    return terms
