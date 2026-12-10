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
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, TypedDict, cast

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from opentelemetry import metrics, trace
from opentelemetry.trace import Tracer

from fpl_agent.applier import SIGN_IN_ERRORS, ApplyError
from fpl_agent.chips import ChipRules, UsedChip, load_used_chips
from fpl_agent.chips import advise as advise_chips
from fpl_agent.fpl_client import FplApiError, FplClient, FplRateLimited
from fpl_agent.llm.backends import redact
from fpl_agent.llm.router import TIME_BUDGET_NOTICE, WEB_SEARCH_NODE, Answers, Router
from fpl_agent.odds_api import MissingOddsApiKey
from fpl_agent.plan import (
    LocksClashError,
    OwnedPlayer,
    Plan,
    PlanRules,
    Projection,
    Team,
    Transfer,
)
from fpl_agent.plan.optimiser import make_plan
from fpl_agent.plan.projections import (
    AWAY_FACTOR,
    CLEAN_SHEET_POINTS,
    DIFFICULTY_STEP,
    HOME_FACTOR,
    W_MODEL,
    project,
)
from fpl_agent.prior import (
    PRIOR_DEFAULT_ON,
    PRIOR_SETTING,
    PlayerPrior,
    build_priors,
    previous_season,
)
from fpl_agent.prior_source import PriorSource, select_prior_targets
from fpl_agent.progress import RUN_STAGE_BY_NODE, completed_percent, run_progress
from fpl_agent.rules import gameweek_window
from fpl_agent.run_data import Account, RunData
from fpl_agent.shadow import DisabledOddsSource, OddsSource, ShadowLog, make_run_records
from fpl_agent.shortlist import Reaction, apply_reactions, build_shortlist
from fpl_agent.shortlist.curation import PROMPT as CURATION_PROMPT
from fpl_agent.shortlist.curation import Curation, curate_shortlist
from fpl_agent.shortlist.dataset import PlayerDataset, build_player_dataset
from fpl_agent.shortlist.experts import PROMPT as RESEARCH_PROMPT
from fpl_agent.shortlist.experts import ExpertViews, research_experts
from fpl_agent.shortlist.store import list_swipes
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
from fpl_agent.workflow.ahead import Ahead, Job
from fpl_agent.workflow.checkpoint import (
    UNVERIFIED_APPLY,
    ApplyCheckpoint,
    CurrentCheckpoint,
    start_config,
)
from fpl_agent.workflow.explain import explain_plan
from fpl_agent.workflow.interpret import LastGood, interpret_preferences
from fpl_agent.workflow.lessons import Lesson, apply_lessons
from fpl_agent.workflow.preferences import (
    HIT_EVIDENCE_DEFAULT_ON,
    HIT_EVIDENCE_SETTING,
    Preferences,
    merge_rules,
    to_plan_rules,
    with_hit_evidence,
    with_strategy,
)
from fpl_agent.workflow.stages import PASSED, Review, StageId, stage_view
from fpl_agent.workflow.store import AgentStore, Run

if TYPE_CHECKING:
    from fpl_agent.retro import RetrospectiveService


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
MAX_RATE_LIMIT_WAIT_S = 60.0  # FPL's Retry-After is honoured up to this before pausing
OPTIMISE_DURATIONS = "workflow:optimise_durations"
NODES = (
    "fetch",
    "prior_retrospective",
    "strategy_review",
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
RESUME_BEFORE = (
    "prior_retrospective",
    "strategy_review",
    "interpret",
    "project",
    "swipe",
    "chips",
    "explain",
)


class State(TypedDict, total=False):
    run_id: str
    started_at: str
    budget_started_at: str
    budget_elapsed_s: float
    paused_at: str
    snapshot_path: str
    gameweek: int
    team: dict[str, Any]
    # Captains and used Chips from the Run's one signed-in team read (run_data.Account).
    account: dict[str, Any] | None
    rules: dict[str, Any]
    base_rules: dict[str, Any]
    rules_override: dict[str, Any]
    projections: dict[str, Any]
    lessons_applied: list[str]
    # Those Lessons as they were, so later stages describe what the Projections really contain.
    lessons_used: list[dict[str, Any]]
    shortlist: list[dict[str, Any]]
    # The checked expert views researched for this Run (shortlist.experts), kept until refreshed.
    expert_views: dict[str, Any]
    # Set by "Refresh expert views": the Shortlist stage searches again instead of reusing them.
    refresh_experts: bool
    reactions: list[dict[str, Any]]
    waiting_for_swipes: bool
    waiting_for_strategy: bool
    waiting_for_llm_setup: bool
    # Data could not sign in to FPL; only the owner's Continue tries again.
    waiting_for_sign_in: bool
    # Data could not read FPL ("unavailable" or "rate_limited"); also left by Continue.
    waiting_for_fpl: str
    prior_retrospective_review: Review
    exclude_prior_retrospective: bool
    # How the owner left each review stage: waiting, done or bypassed (workflow.stages).
    strategy_review: Review
    swipes_review: Review
    strategy_override: dict[str, Any] | None
    # Later stages whose outputs predate a changed earlier input, until recomputed.
    stale: list[StageId]
    sources: list[dict[str, Any]]
    odds: dict[str, Any]
    plan: dict[str, Any] | None
    explanation: dict[str, Any] | None
    notices: list[str]
    llm_calls: Annotated[int, operator.add]
    llm_latency_s: Annotated[float, operator.add]
    grounding_rejections: Annotated[int, operator.add]
    # Every accepted LLM answer this Run has had, so a revisit never asks twice (llm.router).
    llm_answers: Answers
    failure: dict[str, Any] | None
    chip_report: dict[str, Any]
    apply_checkpoint: ApplyCheckpoint


SnapshotSource = Callable[[], Snapshot]
TeamSource = Callable[[Snapshot], Team]
PRIOR_REQUEST_TIMEOUT_S = 5.0


@dataclass(frozen=True)
class PriorFetch:
    priors: dict[int, PlayerPrior]
    unread: int = 0  # players asked for whose history could not be read


# (snapshot, squad ids, progress(done, total)) -> priors for the squad and candidates
PriorsFetcher = Callable[[Snapshot, set[int], Callable[[int, int], None]], PriorFetch]


def live_priors(cache_dir: Path, client: FplClient | None = None) -> PriorsFetcher:
    """Previous-season history for the squad and top candidates, cached for good in `cache_dir`."""

    def fetch(
        snap: Snapshot, squad_ids: set[int], progress: Callable[[int, int], None]
    ) -> PriorFetch:
        # FPL gives players new ids each season, so each season has its own cache.
        season = str(snap.bootstrap["events"][0].get("deadline_time", ""))[:4]
        api = client or FplClient(timeout_s=PRIOR_REQUEST_TIMEOUT_S)
        source = PriorSource(api, cache_dir / season)
        targets = select_prior_targets(snap, squad_ids)
        history = source.history_past(targets, progress=progress)
        finished = sum(1 for e in snap.bootstrap["events"] if e.get("finished"))
        events = snap.bootstrap["events"]
        priors = build_priors(
            snap.bootstrap["elements"],
            history,
            finished=finished,
            season=previous_season(events),
        )
        return PriorFetch(priors, unread=len(targets) - len(history))

    return fetch


class FplSnapshots:
    """The next-GW Snapshot from the FPL API, refusing a stale or inconsistent one.

    Calling it may use the client's short response cache, so reads made seconds apart share one
    download. `live` always reads FPL again: the checks before Approval and Apply use it. Both
    raise GameweekNotOpenError (a StaleSnapshotError) while FPL lags behind a passed Deadline.
    """

    def __init__(
        self,
        client: FplClient,
        *,
        now: Callable[[], datetime],
        include_recent_minutes: Callable[[], bool],
    ) -> None:
        self._client, self._now = client, now
        self._include_recent_minutes = include_recent_minutes

    def __call__(self) -> Snapshot:
        return self._read(fresh=False)

    def live(self) -> Snapshot:
        return self._read(fresh=True)

    def _read(self, *, fresh: bool) -> Snapshot:
        snap = build_snapshot(
            self._client, include_recent_minutes=self._include_recent_minutes(), fresh=fresh
        )
        check_open(snap, now=self._now())
        problems = validate(snap, now=self._now())
        if problems:
            raise StaleSnapshotError(problems)
        return snap


def live_snapshot(
    client: FplClient | None = None,
    *,
    tracer: Tracer | None = None,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    include_recent_minutes: Callable[[], bool] = lambda: False,
) -> FplSnapshots:
    """One source over one FPL client for the life of the app."""
    api = client or FplClient()
    if tracer is not None:
        api.set_tracer(tracer)
    return FplSnapshots(api, now=now, include_recent_minutes=include_recent_minutes)


class RecommendationWorkflow:
    def __init__(
        self,
        *,
        store: AgentStore,
        snapshots: SnapshotStore,
        fetch_snapshot: SnapshotSource,
        fetch_team: TeamSource,
        # The signed-in team, read once per Data stage. It raises SIGN_IN_ERRORS when the owner
        # must sign in again. Without it the squad comes from `fetch_team`.
        read_account: Callable[[], Account] | None = None,
        router_factory: Callable[[], Router | None],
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
        review_strategy: bool = False,
        retrospectives: RetrospectiveService | None = None,
        swipe_cutoff_hours: float = 4.0,
    ) -> None:
        self.store, self.snapshots = store, snapshots
        self._fetch_snapshot, self._fetch_team = fetch_snapshot, fetch_team
        self._read_account = read_account
        self._confirmed: dict[str, Account] = {}  # read by Continue, used by the Data it starts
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
        # Deterministic results of the next stage, prepared while the owner is on this one.
        self.ahead = Ahead(self._tracer)
        self._reused_optimise: set[str] = set()
        self._prompt_version = prompt_version
        self._prompt_versions = dict(prompt_versions) if prompt_versions is not None else None
        self._swipe_cutoff_hours = swipe_cutoff_hours
        self._review_swipes = review_swipes
        self._review_strategy = review_strategy
        self._retrospectives = retrospectives
        self._routers: dict[str, Router | None] = {}
        self._snaps: dict[str, Snapshot] = {}
        self._progress_done: dict[str, set[str]] = {}
        self._progress_lock = threading.Lock()
        self._conn = sqlite3.connect(store.path, check_same_thread=False)
        self._checkpoint = CurrentCheckpoint(self._conn)
        self._checkpoint.migrate(
            failure_state("resume", "A newer Run replaced this Run's checkpoint.")
        )
        self._user_waits = tuple(interrupt_before)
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
            leaving_prior_review = "strategy_review" in state.next and values.get(
                "prior_retrospective_review"
            ) in ("done", "bypassed")
            waited = owner_wait(values) or leaving_prior_review
            broken = None
            if (
                state.next
                and "fetch" not in state.next  # A retry at Data replaces the previous Snapshot.
                and values.get("snapshot_path")
                and not values.get("failure")
            ):
                try:
                    snap = self._snap(values)
                    if gameweek_window(snap.bootstrap, now=self._now()).opening:
                        expired = values.get("gameweek", snap.gameweek)
                    elif waited:
                        deadline = snap.rules.next_deadline
                        if deadline is not None and deadline <= self._now():
                            problems = [f"Deadline for Gameweek {values['gameweek']} has passed"]
                    else:
                        problems = validate(snap, now=self._now())
                except Exception as e:  # raised outside any step, it would leave the Run running
                    broken = f"{type(e).__name__}: {redact(str(e))}"
            if broken is not None:
                run = self._failed(
                    run_id,
                    values["started_at"],
                    "resume",
                    f"The Run could not continue ({broken}); start a new Run.",
                )
            elif expired is not None:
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
                if waited:
                    now = self._now()
                    paused_at = datetime.fromisoformat(values.get("paused_at", now.isoformat()))
                    segment_start = datetime.fromisoformat(
                        values.get("budget_started_at", values["started_at"])
                    )
                    if known is not None:
                        known.status = "running"
                        cfg["configurable"]["update_run"] = known.to_dict()
                    review_node = None
                    if leaving_prior_review:
                        review_node = "prior_retrospective"
                    elif values.get("waiting_for_strategy"):
                        review_node = "strategy_review"
                    self.graph.update_state(
                        cfg,
                        {
                            "budget_elapsed_s": values.get("budget_elapsed_s", 0.0)
                            + (paused_at - segment_start).total_seconds(),
                            "budget_started_at": now.isoformat(),
                            "waiting_for_swipes": False,
                            "waiting_for_strategy": False,
                            # Left without owner input (the Swipe cutoff): continue as bypassed.
                            **(
                                {"swipes_review": "bypassed"}
                                if values.get("swipes_review") == "waiting"
                                else {}
                            ),
                        },
                        as_node=review_node,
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
            updates.update(
                {
                    "waiting_for_strategy": False,
                    "waiting_for_swipes": False,
                    "reactions": [],
                    "shortlist": [],
                }
            )
            self._progress_done[run_id] = set()
        # Route from the node immediately before the failure, preserving earlier outputs.
        index = NODES.index(stage) if stage in NODES else None
        predecessor = None if index is None else (NODES[index - 1] if index else START)
        run.status, run.failure = "running", None
        run.finished_at, run.elapsed_s = None, None
        attempt = run.progress.get("attempt", 1)
        run.progress = run_progress(RUN_STAGE_BY_NODE.get(stage, "fetch data"), 0)
        run.progress["context"] = f"Retrying. {run.progress['context']}"
        run.progress.update(node=stage, attempt=int(attempt) + 1)
        cfg["configurable"]["update_run"] = run.to_dict()
        self.graph.update_state(cfg, updates, as_node=predecessor)

    def _restart(self, run_id: str, values: Mapping[str, Any], gameweek: int) -> Run:
        """Start a paused Run again from fresh FPL data once its Gameweek's Deadline has passed:
        the team is locked for that Gameweek, so the Run now plans the next one."""
        now = self._now().isoformat()
        self._progress_done[run_id] = set()
        known = self.store.get_run(run_id)
        if known is not None:
            attempt = int(known.progress.get("attempt", 1)) + 1
            known.progress = {**run_progress("fetch data", 0), "node": "fetch", "attempt": attempt}
            self.store.save_run(known)
        inp: State = {
            "run_id": run_id,
            "started_at": values["started_at"],
            "budget_started_at": now,
            "budget_elapsed_s": 0.0,
            "reactions": [],
            "shortlist": [],
            "waiting_for_swipes": False,
            "waiting_for_strategy": False,
            "waiting_for_llm_setup": False,
            # A Strategy override is for one Gameweek; the new Gameweek starts from the default.
            "strategy_override": None,
            "stale": [],
            "notices": [
                f"Gameweek {gameweek}'s Deadline passed while this Run was paused, so it started "
                "again on fresh FPL data."
            ],
        }
        if "rules_override" in values:
            inp["rules_override"] = values["rules_override"]
        self.graph.update_state({"configurable": {"thread_id": run_id}}, inp, as_node=START)
        return self._drive(run_id)

    def choose_strategy(
        self, run_id: str, override: dict[str, Any] | None, *, bypass: bool = False
    ) -> bool:
        """Record this Gameweek's Strategy; the caller then drives the Run on.

        At the Strategy wait this answers it (True: continue with `resume`). Revisiting it
        later reruns the Run from Strategy on the same Snapshot, and marks Swipes and any Plan
        stale until they are recomputed (False: continue with `run_started`).
        """
        cfg: Any = {"configurable": {"thread_id": run_id}}
        values = self.graph.get_state(cfg).values
        run = self.store.get_run(run_id)
        if run is None or not values or values.get("failure"):
            raise ValueError("this Run has no Strategy to change")
        _refuse_unverified_apply(values)
        review = "bypassed" if bypass else "done"
        run.status = "running"
        cfg["configurable"]["update_run"] = run.to_dict()
        if values.get("waiting_for_strategy"):
            self.graph.update_state(
                cfg,
                {
                    "strategy_override": override,
                    "strategy_review": review,
                    "waiting_for_llm_setup": False,
                },
                as_node="strategy_review",
            )
            return True
        if stage_view(values, finished=False)[1]["strategy"] not in PASSED or not (
            values.get("waiting_for_swipes") or values.get("plan")
        ):
            raise ValueError("this Run is still working; change the Strategy when it pauses")
        deadline = self._snap(values).rules.next_deadline
        if deadline is not None and deadline <= self._now():
            raise ValueError(f"Gameweek {values['gameweek']}'s Deadline has passed")
        self._progress_done[run_id] = {"fetch data"}
        # A changed input withdraws the Approval: the new Plan needs its own Approval and Apply.
        run.approved, run.apply_outcome = False, None
        cfg["configurable"]["update_run"] = run.to_dict()
        self.graph.update_state(
            cfg,
            {
                "apply_checkpoint": None,
                "strategy_override": override,
                "strategy_review": review,
                "rules_override": None,
                "waiting_for_swipes": False,
                "stale": ["swipes", *(["plan"] if values.get("plan") else [])],
                "budget_started_at": self._now().isoformat(),
                "budget_elapsed_s": 0.0,
            },
            as_node="strategy_review",
        )
        return False

    def refresh_expert_views(self, run_id: str) -> None:
        """Search for expert advice again (spec A1). Research and curation rerun on the Run's
        Snapshot and Projections; Swipes and any Plan are stale until they are recomputed. The
        caller then drives the Run on with `run_started`."""
        cfg: Any = {"configurable": {"thread_id": run_id}}
        values = self.graph.get_state(cfg).values
        run = self.store.get_run(run_id)
        if run is None or not values or values.get("failure") or not values.get("projections"):
            raise ValueError("this Run has no expert views to refresh")
        _refuse_unverified_apply(values)
        if not (values.get("waiting_for_swipes") or values.get("plan")):
            raise ValueError("this Run is still working; refresh expert views when it pauses")
        deadline = self._snap(values).rules.next_deadline
        if deadline is not None and deadline <= self._now():
            raise ValueError(f"Gameweek {values['gameweek']}'s Deadline has passed")
        self._progress_done[run_id] = {"fetch data"}
        # A changed input withdraws the Approval: the new Plan needs its own Approval and Apply.
        run.status, run.approved, run.apply_outcome = "running", False, None
        cfg["configurable"]["update_run"] = run.to_dict()
        # Stored research answers would be served again for the same question: forget them.
        answers = {
            slot: answer
            for slot, answer in (values.get("llm_answers") or {}).items()
            if answer.get("node") != WEB_SEARCH_NODE
        }
        self._routers.pop(run_id, None)
        self.graph.update_state(
            cfg,
            {
                "apply_checkpoint": None,
                "refresh_experts": True,
                "llm_answers": answers,
                "waiting_for_swipes": False,
                "stale": ["swipes", *(["plan"] if values.get("plan") else [])],
                "budget_started_at": self._now().isoformat(),
                "budget_elapsed_s": 0.0,
            },
            as_node="lessons",
        )

    def resolve_prior_retrospective(self, run_id: str, *, bypass: bool) -> None:
        cfg: Any = {"configurable": {"thread_id": run_id}}
        values = self.graph.get_state(cfg).values
        run = self.store.get_run(run_id)
        if (
            run is None
            or values.get("prior_retrospective_review") != "waiting"
            or self._retrospectives is None
        ):
            raise ValueError("this Run is not waiting for a prior Retrospective")
        if not bypass and not self._retrospectives.is_reviewed(values["gameweek"] - 1):
            raise ValueError("select Done in the Retrospective before continuing")
        run.status = "running"
        cfg["configurable"]["update_run"] = run.to_dict()
        # The decision and the next graph step survive a restart together.
        self.graph.update_state(
            cfg,
            {
                "prior_retrospective_review": "bypassed" if bypass else "done",
                # Bypass keeps this Run off its Lessons, also after a later Done or a revisit.
                "exclude_prior_retrospective": bypass,
            },
            as_node="prior_retrospective",
        )

    def submit_swipes(self, run_id: str, reactions: list[Reaction]) -> Run:
        """Continue to the Plan; unreviewed Shortlist cards make it a bypass."""
        self.save_swipes(run_id, reactions)
        review = "bypassed" if self.unreviewed_cards(run_id) else "done"
        self.graph.update_state({"configurable": {"thread_id": run_id}}, {"swipes_review": review})
        return self.resume(run_id)

    def unreviewed_cards(self, run_id: str) -> int:
        values = self.graph.get_state({"configurable": {"thread_id": run_id}}).values
        reviewed = {r["player_id"] for r in values.get("reactions", [])}
        return sum(int(str(c["player_id"])) not in reviewed for c in values.get("shortlist", []))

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
        _refuse_unverified_apply(values)
        # The Run's Snapshot serves until the Deadline, as for a Strategy change.
        snap = self._snap(values)
        deadline = snap.rules.next_deadline
        if deadline is not None and deadline <= self._now():
            raise ValueError(f"Gameweek {values['gameweek']}'s Deadline has passed")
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
            # Never a new call here: the Run's stored explanation of this Plan, else plain.
            "explanation": explain_plan(
                plan_from_doc(plan_doc(plan)),
                snap,
                self._stored_router(values),
                prompt_version=self._prompt_version_for("explain"),
            )[0],
            "notices": _replace_notices(values, "The Plan explanation", []),
            # A changed input withdraws the Approval: the new Plan needs its own Approval and Apply.
            "apply_checkpoint": None,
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
        # Only Swipes continue on their own; Strategy review is bypassed only by the owner.
        if not state.values.get("waiting_for_swipes"):
            return None
        deadline = self._snap(state.values).rules.next_deadline
        return None if deadline is None else deadline - timedelta(hours=self._swipe_cutoff_hours)

    def waiting_at_data(self, run_id: str) -> bool:
        values = self.graph.get_state({"configurable": {"thread_id": run_id}}).values
        return bool(values.get("waiting_for_sign_in") or values.get("waiting_for_fpl"))

    def confirm_data(self, run_id: str) -> None:
        """The owner's Continue at a Data wait. At a sign-in wait Data runs only once FPL
        accepts a read, and that read is the one the Run keeps."""
        cfg: Any = {"configurable": {"thread_id": run_id}}
        values = self.graph.get_state(cfg).values
        run = self.store.get_run(run_id)
        if run is None or not self.waiting_at_data(run_id):
            raise ValueError("this Run is not waiting at Data")
        if values.get("waiting_for_sign_in") and self._read_account is not None:
            try:
                self._confirmed[run_id] = self._read_account()
            except Exception as e:
                raise ValueError(
                    f"FPL sign-in could not be confirmed ({redact(str(e))}). The Run stays paused."
                ) from e
        now = self._now().isoformat()
        self._progress_done[run_id] = set()
        run.status = "running"
        run.progress = {**run_progress("fetch data", 0), "attempt": run.progress.get("attempt", 1)}
        cfg["configurable"]["update_run"] = run.to_dict()
        self.graph.update_state(
            cfg,
            {
                "waiting_for_sign_in": False,
                "waiting_for_fpl": "",
                "budget_started_at": now,
                "budget_elapsed_s": 0.0,
            },
            as_node=START,
        )

    def with_live_stages(self, run: Run) -> Run:
        """A running Run's stage map read from its checkpoint. The saved Run is written when
        the Run pauses or ends, so between those its saved stage still names the last pause:
        once Swipes are done, the Plan is current while it is being generated."""
        if run.status != "running":
            return run
        state = self.graph.get_state({"configurable": {"thread_id": run.run_id}})
        if not state.values:
            return run  # History can outlive the active checkpoint.
        run.stage, stages = stage_view(state.values, finished=not state.next)
        run.stages = {str(k): str(v) for k, v in stages.items()}
        return run

    def run_data(self, run_id: str) -> RunData | None:
        """The Snapshot and account this Run's Data stage kept; None before it finished."""
        values = self.graph.get_state({"configurable": {"thread_id": run_id}}).values
        if not values.get("snapshot_path") or not values.get("team"):
            return None
        try:
            snap = self._snap(values)
        except (OSError, ValueError, KeyError):  # pruned or unreadable: read FPL instead
            return None
        team = _team_from(values["team"])
        account = values.get("account")
        return RunData(snap, team, None if account is None else Account.from_doc(team, account))

    def restore_wait(self, run_id: str) -> bool:
        """Recover the displayed wait even if the process stopped before saving its summary."""
        state = self.graph.get_state({"configurable": {"thread_id": run_id}})
        apply = state.values.get("apply_checkpoint")
        if apply is not None and apply["phase"] == "before_write":
            return True
        # An answered wait that never moved on (the app stopped in between) resumes instead.
        if not owner_wait(state.values) or _answered(state.values):
            return False
        self.store.save_run(self._to_run(state.values, finished=False))
        return True

    def paused_since(self, run: Run) -> str:
        values = self.graph.get_state({"configurable": {"thread_id": run.run_id}}).values
        apply = values.get("apply_checkpoint")
        if apply is not None:
            checked = (apply.get("outcome") or {}).get("checked_at")
            return str(checked or run.finished_at or run.started_at)
        return str(values.get("paused_at", run.started_at))

    def get_apply_checkpoint(self, run_id: str) -> ApplyCheckpoint | None:
        values = self.graph.get_state({"configurable": {"thread_id": run_id}}).values
        return cast(ApplyCheckpoint | None, values.get("apply_checkpoint"))

    def save_apply_checkpoint(self, run_id: str, checkpoint: ApplyCheckpoint) -> None:
        """Record Approval and Apply in the current Run's checkpoint.

        `before_write` is saved before any FPL write is sent; while it stands the Run waits
        (status paused), nothing else may replace it, and only a read-back can resolve it.
        """
        cfg: Any = {"configurable": {"thread_id": run_id}}
        state = self.graph.get_state(cfg)
        run = self.store.get_run(run_id)
        if run is None or not run.plan or not state.values.get("plan") or state.next:
            raise ValueError("Apply needs the current completed Plan")
        pending = state.values.get("apply_checkpoint")
        if (
            pending
            and pending["phase"] == "before_write"
            and pending["plan_id"] != checkpoint["plan_id"]
        ):
            raise ValueError(UNVERIFIED_APPLY)
        if checkpoint["phase"] == "verified" and "outcome" not in checkpoint:
            raise ValueError("a verified outcome needs its read-back")
        if checkpoint["phase"] == "verified" and (
            not pending or pending["plan_id"] != checkpoint["plan_id"]
        ):
            raise ValueError("a verified outcome needs its approved Plan")
        run.status = "paused" if checkpoint["phase"] == "before_write" else "done"
        run.approved = True
        run.apply_outcome = _apply_summary(checkpoint)
        cfg["configurable"]["update_run"] = run.to_dict()
        self.graph.update_state(cfg, {"apply_checkpoint": checkpoint}, as_node="explain")

    def clear_apply_checkpoint(self, run_id: str) -> None:
        """Withdraw the Approval after a Plan edit or an upstream change.

        An already-applied FPL team is left as it is; only a new Approval and Apply change it.
        """
        cfg: Any = {"configurable": {"thread_id": run_id}}
        state = self.graph.get_state(cfg)
        pending = state.values.get("apply_checkpoint")
        if pending is None:
            return
        if pending["phase"] == "before_write":
            raise ValueError(UNVERIFIED_APPLY)
        run = self.store.get_run(run_id)
        if run is None:
            raise ValueError("unknown Run")
        run.approved = False
        run.apply_outcome = None
        cfg["configurable"]["update_run"] = run.to_dict()
        self.graph.update_state(cfg, {"apply_checkpoint": None}, as_node="explain")

    def _drive(self, run_id: str) -> Run:
        cfg: Any = {"configurable": {"thread_id": run_id}}
        snapshot = self.graph.get_state(cfg)
        if snapshot.next:
            try:
                boundaries = list(dict.fromkeys((*RESUME_BEFORE, *self._user_waits)))
                while snapshot.next:
                    self.graph.invoke(None, cfg, interrupt_before=boundaries, durability="exit")
                    snapshot = self.graph.get_state(cfg)
                    if owner_wait(snapshot.values) or any(
                        node in self._user_waits for node in snapshot.next
                    ):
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
            if finished and not failure and not owner_wait(s)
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
                if owner_wait(s)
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
            notices=list(dict.fromkeys(s.get("notices", []))),
            lessons_applied=list(s.get("lessons_applied", [])),
            shortlist=list(s.get("shortlist", [])),
            expert_notice=ExpertViews.from_doc(s.get("expert_views")).owner_notice(),
            swipes=list(s.get("reactions", [])),
            approved=s.get("apply_checkpoint") is not None,
            failure=failure,
            llm_calls=s.get("llm_calls", 0),
            trace_id=previous.trace_id if previous else None,
            trace_span_id=previous.trace_span_id if previous else None,
            trace_url=previous.trace_url if previous else None,
            outcome=previous.outcome if previous else None,
            apply_outcome=_apply_summary(s.get("apply_checkpoint")),
            progress={
                **progress,
                "attempt": previous.progress.get("attempt", 1) if previous else 1,
            },
            chip_report=s.get("chip_report"),
            sources=list(s.get("sources", [])),
            prior_retrospective_gameweek=(
                s["gameweek"] - 1 if s.get("prior_retrospective_review") else None
            ),
            strategy_override=s.get("strategy_override"),
            pre_run_team=_pre_run_team(s.get("team")),
        )
        run.stage, stages = stage_view(s, finished=finished)
        run.stages = {str(k): str(v) for k, v in stages.items()}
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
            "prior_retrospective": self._prior_retrospective,
            "strategy_review": self._strategy_review,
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
            g.add_conditional_edges(a, _next_unless_stopped(b), [b, END] if b != END else [END])
        return g.compile(checkpointer=self._checkpoint)

    def _record_progress(
        self, node: str, state: State, outcome: str, duration_s: float | None = None
    ) -> None:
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
                progress.update(
                    percent=max(prior_percent, percent),
                    node=node,
                    attempt=current.progress.get("attempt", 1),
                )
                # Estimate only local optimisation. FPL and provider latency vary too much.
                if node == "optimise":
                    samples: list[float] = self.store.get_setting(OPTIMISE_DURATIONS, [])
                    prepared = run_id in self._reused_optimise
                    if outcome == "complete" and duration_s is not None and not prepared:
                        self.store.set_setting(OPTIMISE_DURATIONS, [*samples[-2:], duration_s])
                    if (
                        outcome == "running"
                        and len(samples) >= 2
                        and max(samples) <= 2 * min(samples)
                    ):
                        progress.update(
                            task_started_at=datetime.now(UTC).isoformat(),
                            estimated_duration_s=sum(samples) / len(samples),
                        )
                current.progress = progress
                self.store.save_run(current)

    def _show_waiting(self, state: State, context: str) -> None:
        run_id = state.get("run_id")
        current = self.store.get_run(run_id) if run_id else None
        if current is not None:
            with self._progress_lock:
                current.progress = {**current.progress, "context": context}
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
                current.progress = {
                    **current.progress,
                    **run_progress(
                        "grounding check", completed_percent(completed), state="running"
                    ),
                }
                self.store.save_run(current)

    def _fetch(self, s: State) -> State:
        """Data: FPL sign-in comes first, and without it nothing else is read or reused."""
        account = self._confirmed.pop(s["run_id"], None)
        try:
            if account is None and self._read_account is not None:
                try:
                    account = self._read_account()
                except SIGN_IN_ERRORS:
                    raise
                except Exception:  # not a sign-in problem: the retries below report it
                    pass
            return {
                **self._fetch_data(s, account),
                "waiting_for_sign_in": False,
                "waiting_for_fpl": "",
            }
        except SIGN_IN_ERRORS as e:
            return self._data_wait(
                [_source("team", "failed", redact(str(e))), *_unreached("fpl")],
                waiting_for_sign_in=True,
                waiting_for_fpl="",
            )
        except _FplWait as e:
            return self._data_wait(
                e.sources,
                waiting_for_sign_in=False,
                waiting_for_fpl=e.kind,
                **({} if e.gameweek is None else {"gameweek": e.gameweek}),
            )

    def _data_wait(self, sources: list[dict[str, Any]], **flags: Any) -> State:
        """Pause at Data until the owner's Continue; nothing earlier is reused."""
        return cast(
            State,
            {
                "sources": sources,
                "snapshot_path": "",
                "account": None,
                "plan": None,
                "explanation": None,
                "shortlist": [],
                "reactions": [],
                "prior_retrospective_review": "",
                "strategy_review": "",
                "waiting_for_strategy": False,
                "waiting_for_llm_setup": False,
                "swipes_review": "",
                "waiting_for_swipes": False,
                "stale": [],
                "paused_at": self._iso(),
                **flags,
            },
        )

    def _fetch_data(self, s: State, account: Account | None) -> State:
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
                        "in a few minutes.",
                        {"gameweek": e.gameweek} if e.gameweek is not None else None,
                    ) from e
                waits += 1
                self._show_waiting(s, f"{not_open_message(e.gameweek)}, retrying.")
                self._sleep(self._open_delay)
            except (FplApiError, StaleSnapshotError) as e:
                failures += 1
                if failures >= self._attempts:
                    message = (
                        f"Could not get current FPL data after {self._attempts} tries: "
                        f"{redact(str(e))}"
                    )
                    sources = [_source("fpl", "failed", message), *_unreached("team")]
                    if isinstance(e, FplApiError):
                        kind = "rate_limited" if isinstance(e, FplRateLimited) else "unavailable"
                        raise _FplWait(kind, sources) from e
                    raise _Failure(message, {"sources": sources}) from e
                self._sleep(self._retry_delay(e))
        fpl_time = min(r.fetched_at for r in snap.responses.values()).isoformat()
        fpl = _source("fpl", "ok", f"Gameweek {snap.gameweek}", fpl_time)
        if account is None:
            account, team = self._fetch_team_with_retries(snap, fpl)
        else:
            team = account.team
        sources = [fpl, _source("team", "ok", f"{len(team.players)} players", self._iso())]
        snap, priors = self._with_priors(s, snap, team)
        path = self.snapshots.save(snap)
        self._snaps[str(path)] = snap
        self.ahead.discard()
        odds, odds_source, notices = self._fetch_odds(snap)
        return {
            "snapshot_path": str(path),
            "gameweek": snap.gameweek,
            "team": _team_doc(team),
            "account": None if account is None else account.to_doc(),
            "sources": [*sources, priors, odds_source],
            "odds": odds,
            "notices": _replace_notices(s, "Betting odds", notices),
            "prior_retrospective_review": "",
            "exclude_prior_retrospective": False,
            "strategy_review": "",
            "waiting_for_strategy": False,
            "swipes_review": "",
            "stale": [],
            "paused_at": self._now().isoformat(),
        }

    def _retry_delay(self, error: Exception) -> float:
        asked = error.retry_after_s if isinstance(error, FplRateLimited) else None
        return max(self._delay, min(asked or 0.0, MAX_RATE_LIMIT_WAIT_S))

    def _prior_retrospective(self, s: State) -> State:
        if self._retrospectives is None or s["gameweek"] == 1:
            return {}
        prior = self._retrospectives.start_prior_review(self._snap(s))
        # A re-check reuses earlier rules and waits for no review.
        waits = prior == "pending" and not s.get("rules_override")
        return {
            "prior_retrospective_review": "waiting" if waits else "",
            "exclude_prior_retrospective": prior != "done",
            "paused_at": self._iso(),
        }

    def _strategy_review(self, s: State) -> State:
        review: Review = (
            "waiting" if self._review_strategy and not s.get("rules_override") else "done"
        )
        return {
            "strategy_review": review,
            "waiting_for_strategy": review == "waiting",
            "paused_at": self._iso(),
        }

    def _iso(self) -> str:
        return self._now().isoformat()

    def _fetch_team_with_retries(
        self, snap: Snapshot, fpl: dict[str, Any]
    ) -> tuple[Account | None, Team]:
        """The owner's squad is required: retry it like FPL data, then block the Plan."""
        failures = 0
        while True:
            try:
                if self._read_account is None:
                    return None, self._fetch_team(snap)
                account = self._read_account()
                return account, account.team
            except SIGN_IN_ERRORS:
                raise
            except Exception as e:  # noqa: BLE001 - every cause leaves the squad unavailable
                failures += 1
                if failures >= self._attempts:
                    message = (
                        f"Could not get your FPL team after {self._attempts} tries: "
                        f"{redact(str(e))}"
                    )
                    sources = [fpl, _source("team", "failed", message)]
                    if isinstance(e, ApplyError):  # FPL's read failed, not our setup
                        raise _FplWait("unavailable", sources, snap.gameweek) from e
                    raise _Failure(message, {"gameweek": snap.gameweek, "sources": sources}) from e
                self._sleep(self._delay)

    def _fetch_odds(self, snap: Snapshot) -> tuple[dict[str, Any], dict[str, Any], list[str]]:
        """Optional betting odds for the shadow signal: a failure is a warning, never a block."""
        try:
            fetched = self._odds_source.fetch(_gameweek_fixtures(snap))
        except MissingOddsApiKey:
            return (
                {},
                _source("odds", "disabled", "No The Odds API key saved."),
                [
                    "Betting odds disabled: add the The Odds API key to "
                    "~/.config/fpl-agent/odds-api-key to enable the shadow signal."
                ],
            )
        except Exception as error:  # noqa: BLE001 - optional source
            message = f"Betting odds unavailable; the Run continued ({type(error).__name__})."
            return {}, _source("odds", "warning", message), [message]
        fixture_odds = getattr(fetched, "fixture_odds", fetched)
        usage: dict[str, int | None] = {}
        if getattr(fetched, "credits_used", None) is not None:
            usage = {
                "credits_used": getattr(fetched, "credits_used", None),
                "credits_remaining": getattr(fetched, "credits_remaining", None),
            }
        detail = f"{len(fixture_odds)} fixtures" if fixture_odds else "No odds for this Gameweek"
        return (
            {"fixture_odds": {str(k): dict(v) for k, v in fixture_odds.items()}, "usage": usage},
            _source("odds", "ok", detail, self._iso()),
            [],
        )

    def _with_priors(self, s: State, snap: Snapshot, team: Team) -> tuple[Snapshot, dict[str, Any]]:
        """Add the early-season prior; any failure leaves the Snapshot as it was."""
        if not self.store.get_setting(PRIOR_SETTING, PRIOR_DEFAULT_ON):
            return snap, _source("priors", "disabled", "Off by setting")
        if self._fetch_priors is None:
            return snap, _source("priors", "disabled", "Off")

        def progress(done: int, total: int) -> None:
            self._show_waiting(
                s,
                f"Getting last season's history for {total} players ({done} of {total}). "
                "It is saved, so later runs reuse it.",
            )

        unavailable = "Last season's history is unavailable; projections use this season only."
        try:
            squad = {o.player_id for o in team.players}
            fetched = self._fetch_priors(snap, squad, progress)
        except Exception:  # noqa: BLE001 - the prior is an improvement, never a reason to fail
            logging.getLogger(__name__).warning("early-season prior unavailable", exc_info=True)
            return snap, _source("priors", "warning", unavailable)
        count = len(fetched.priors)
        if not fetched.unread:
            row = _source("priors", "ok", f"{count} players", self._iso())
        elif count:
            detail = (
                f"Last season's history loaded for {count} of {count + fetched.unread} players; "
                "the rest use this season only."
            )
            row = _source("priors", "warning", detail, self._iso())
        else:
            row = _source("priors", "warning", unavailable)
        return snap.with_priors(fetched.priors), row

    def _interpret(self, s: State) -> State:
        if s.get("rules_override") is not None:
            return {
                "rules": s["rules_override"],
                "notices": _replace_notices(s, "Your strategy text", []),
                "llm_calls": 0,
            }
        snap = self._snap(s)
        router = self._router(s)
        before = _calls(router)
        record_before = len(router.records) if router else 0
        prefs = with_strategy(self.store.load_preferences(), s.get("strategy_override"))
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
        if (
            result.setup_required
            and self._review_strategy
            and s.get("strategy_review") != "bypassed"
        ):
            return {
                "waiting_for_strategy": True,
                "waiting_for_llm_setup": True,
                "strategy_review": "waiting",
                "paused_at": self._iso(),
                "llm_calls": calls,
                "llm_latency_s": latency,
                "grounding_rejections": rejections,
            }
        evidence_on = self.store.get_setting(HIT_EVIDENCE_SETTING, HIT_EVIDENCE_DEFAULT_ON)
        return {
            "rules": with_hit_evidence(result.rules, bool(evidence_on)),
            "notices": _replace_notices(s, "Your strategy text", result.notices),
            "llm_calls": calls,
            "llm_latency_s": latency,
            "grounding_rejections": rejections,
            **_kept_answers(router),
        }

    def _project(self, s: State) -> State:
        proj, _ = self.ahead.take(self._projection_job(s, to_plan_rules(s["rules"])))
        return {"projections": _proj_doc(proj)}

    def _lesson_list(self, s: State) -> list[Lesson]:
        if not self.store.get_setting("lessons_enabled", True):
            return []
        if self._retrospectives is not None and s.get("exclude_prior_retrospective"):
            return list(self._retrospectives.lessons_excluding(self.store, s["gameweek"] - 1))
        return self.store.load_lessons()

    def _lessons(self, s: State) -> State:
        lessons = self._lesson_list(s)
        proj, used = apply_lessons(_proj_from(s["projections"]), lessons, self._snap(s))
        return {
            "projections": _proj_doc(proj),
            "lessons_applied": used,
            "lessons_used": [asdict(le) for le in lessons if le.id in used],
        }

    def _optimise(self, s: State) -> State:
        self._reused_optimise.discard(s["run_id"])
        try:
            plan, reused = self.ahead.take(self._plan_job(s, s["rules"]))
        except LocksClashError as e:
            raise _Failure(
                "These Locks and Bans cannot all hold: "
                + "; ".join(e.clashing)
                + ". Which Lock or Ban would you like to change in Preferences?"
            ) from e
        if reused:
            self._reused_optimise.add(s["run_id"])
        return {"plan": plan_doc(plan)}

    def _chips(self, s: State) -> State:
        account = s.get("account")
        used = (
            self._fetch_used_chips()
            if account is None
            else Account.from_doc(_team_from(s["team"]), account).used_chips
        )
        report, _ = self.ahead.take(self._chips_job(s, s["rules"], used))
        return {"chip_report": json.loads(json.dumps(asdict(report)))}

    # ---- deterministic jobs, run by their step and ahead of it --------------------------

    def _projection_job(self, s: State, rules: PlanRules) -> Job:
        snap = self._snap(s)
        minutes_from_starts = bool(self.store.get_setting("projection_minutes_from_starts", True))
        team_strength = bool(self.store.get_setting("projection_team_strength", False))
        blend = float(self.store.get_setting("projection_strength_blend_weight", 0.5))
        horizon, risk = rules.horizon, rules.risk_aversion
        return Job(
            "projections",
            (s["snapshot_path"], horizon, risk, minutes_from_starts, team_strength, blend),
            lambda: project(
                snap,
                horizon,
                risk,
                minutes_from_starts=minutes_from_starts,
                team_strength=team_strength,
                strength_blend_weight=blend,
            ),
        )

    def _shortlist_job(self, s: State, experts: ExpertViews | None = None) -> Job:
        """The Player dataset and code's Shortlist cards picked from it."""
        snap = self._snap(s)
        team = _team_from(s["team"])
        projections = s["projections"]
        rules = s.get("rules") or {}
        lessons = _lessons_used(s)
        rejected = sorted(
            {
                swipe.player_id
                for swipe in list_swipes(snap.gameweek, db_path=self.store.path)
                if swipe.decision == "reject" and swipe.run_id != s["run_id"]
            }
        )
        bans, locks = sorted(rules.get("bans", [])), sorted(rules.get("locks", []))
        backing = experts.backing() if experts else None

        def compute() -> tuple[PlayerDataset, list[dict[str, object]]]:
            data = build_player_dataset(
                snap,
                team,
                _proj_from(projections),
                bans=bans,
                rejected=rejected,
                locks=locks,
                lessons=lessons,
                experts=backing,
            )
            return data, build_shortlist(snap, data)

        return Job(
            "shortlist",
            (
                s["snapshot_path"],
                s["team"],
                projections,
                bans,
                rejected,
                locks,
                [asdict(le) for le in lessons],
                None if experts is None else experts.to_doc(),
            ),
            compute,
        )

    def _plan_job(self, s: State, rules: dict[str, Any]) -> Job:
        snap = self._snap(s)
        team = _team_from(s["team"])
        projections = s["projections"]

        def compute() -> Plan:
            with self._tracer.start_as_current_span("solver.run") as span:
                plan = make_plan(
                    snap, team, to_plan_rules(rules), projections=_proj_from(projections)
                )
                span.set_attribute("solver.completed", True)
                return plan

        return Job("plan", (s["snapshot_path"], s["team"], rules, projections), compute)

    def _chips_job(self, s: State, rules: dict[str, Any], used: list[UsedChip] | None) -> Job:
        snap = self._snap(s)
        team = _team_from(s["team"])
        horizon = to_plan_rules(rules).horizon
        projections = s["projections"]
        return Job(
            "chips",
            (
                s["snapshot_path"],
                s["team"],
                horizon,
                None if used is None else [asdict(chip) for chip in used],
                projections,
            ),
            lambda: advise_chips(
                snap, team, used, ChipRules(horizon=horizon), proj=_proj_from(projections)
            ),
        )

    def prepare(self, run_id: str) -> list[str]:
        """Do the next stage's deterministic work for a Run waiting on the owner.

        It reads the checkpoint and what Data already fetched; it changes no Run state, reads
        nothing from FPL and calls no LLM. Returns what is now ready.
        """
        values = cast(State, self.graph.get_state({"configurable": {"thread_id": run_id}}).values)
        if values.get("failure") or not values.get("snapshot_path"):
            return []
        if values.get("waiting_for_swipes"):
            rules = _with_reactions(self._snap(values), values, self.store.load_preferences())
            self.ahead.prepare(self._plan_job(values, rules))
            account = values.get("account")
            if account is not None:  # otherwise the used Chips would need another read
                used = Account.from_doc(_team_from(values["team"]), account).used_chips
                self.ahead.prepare(self._chips_job(values, rules, used))
            return ["plan"]
        if values.get("waiting_for_strategy") or values.get("prior_retrospective_review") == (
            "waiting"
        ):
            # For the saved default: an override or an interpreted risk is computed when chosen.
            prefs = with_strategy(self.store.load_preferences(), values.get("strategy_override"))
            rules = merge_rules(prefs, {}, values["gameweek"])
            proj = self.ahead.prepare(self._projection_job(values, to_plan_rules(rules)))
            adjusted: State = {**values, "projections": _proj_doc(proj), "rules": rules}
            adjusted.update(self._lessons(adjusted))
            self.ahead.prepare(self._shortlist_job(adjusted))
            return ["shortlist"]
        return []

    def _shortlist(self, s: State) -> State:
        router = self._router(s)
        before = _calls(router)
        snap = self._snap(s)
        (dataset, prepared), _ = self.ahead.take(self._shortlist_job(s))
        curation = Curation()
        experts = ExpertViews.from_doc(s.get("expert_views"))
        if self._review_swipes:
            # Research once per Run (spec A1); only "Refresh expert views" searches again.
            if s.get("refresh_experts") or not experts.researched:
                experts = research_experts(
                    dataset,
                    router,
                    today=self._now().date(),
                    prompt_version=self._prompt_version_for(RESEARCH_PROMPT),
                )
            if experts.backing():
                (dataset, prepared), _ = self.ahead.take(self._shortlist_job(s, experts))
            curation = curate_shortlist(
                snap,
                dataset,
                router,
                preferences=with_strategy(
                    self.store.load_preferences(), s.get("strategy_override")
                ),
                lessons=_lessons_used(s),
                bans=s["rules"].get("bans", []),
                prompt_version=self._prompt_version_for(CURATION_PROMPT),
            )
        cards = _with_sources(prepared if curation.cards is None else curation.cards, experts)
        self.store.save_player_dataset(
            s["run_id"],
            {
                **dataset.to_doc(),
                "curation": {
                    "queries": curation.queries,
                    "cards": cards,
                    "rejected": curation.rejected,
                },
                "experts": experts.to_doc(),
            },
        )
        latency, rejections = _router_metrics(router, before)
        run_notices = [f"Shortlist picked by code. {curation.notice}"] if curation.notice else []
        try:
            team = _team_from(s["team"])
            projections = _proj_from(s["projections"])
            horizon = to_plan_rules(s["rules"]).horizon
            fixtures = _gameweek_fixtures(snap)
            # Fetched in the Data stage, so the owner sees the optional source's status there.
            odds = s.get("odds") or {}
            fixture_odds = {int(k): v for k, v in (odds.get("fixture_odds") or {}).items()}
            odds_usage: dict[str, int | None] = dict(odds.get("usage") or {})
            clean_sheet_terms = _clean_sheet_terms(
                snap, projections, fixtures, to_plan_rules(s["rules"]).risk_aversion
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
                    curated_ids=[int(str(card["player_id"])) for card in (curation.cards or [])],
                    code_ids=[
                        int(str(card["player_id"]))
                        for card in prepared
                        if card["category"] == "transfer"
                    ],
                )
            )
        except OSError as error:
            run_notices.append(f"shadow signal log could not be written ({type(error).__name__})")
        shortlisted = {int(str(card["player_id"])) for card in cards}
        return {
            "shortlist": cards,
            "expert_views": experts.to_doc(),
            "refresh_experts": False,
            # After a Strategy change, keep the reactions to players still on the Shortlist.
            "reactions": [r for r in s.get("reactions", []) if r["player_id"] in shortlisted],
            "waiting_for_swipes": self._review_swipes,
            "swipes_review": "waiting" if self._review_swipes else "done",
            "stale": [stage for stage in s.get("stale", []) if stage != "swipes"],
            "paused_at": self._now().isoformat(),
            "notices": _replace_notices(s, "Shortlist ", run_notices),
            "llm_calls": _calls(router) - before,
            "llm_latency_s": latency,
            "grounding_rejections": rejections,
            **_kept_answers(router),
        }

    def _swipe(self, s: State) -> State:
        merged = _with_reactions(self._snap(s), s, self.store.load_preferences())
        return {"base_rules": dict(s["rules"]), "rules": merged, "waiting_for_swipes": False}

    def _explain(self, s: State) -> State:
        assert s["plan"] is not None  # optimise ran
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
            "stale": [stage for stage in s.get("stale", []) if stage != "plan"],
            "explanation": explanation,
            "notices": _replace_notices(s, "The Plan explanation", [notice] if notice else []),
            "llm_calls": _calls(router) - before,
            "llm_latency_s": latency,
            "grounding_rejections": rejections,
            **_kept_answers(router),
        }

    # ---- helpers ------------------------------------------------------------------------

    def _snap(self, s: State | dict[str, Any]) -> Snapshot:
        path = s["snapshot_path"]
        if path not in self._snaps:
            self._snaps[path] = SnapshotStore.load(Path(path))
        return self._snaps[path]

    def _router(self, s: State) -> Router | None:
        """The Run's router. With too little of the time budget left for the LLM it makes no
        new call and only serves the Run's stored answers."""
        elapsed = (
            s.get("budget_elapsed_s", 0.0)
            + (
                self._now() - datetime.fromisoformat(s.get("budget_started_at", s["started_at"]))
            ).total_seconds()
        )
        out_of_time = elapsed > self._budget - self._reserve
        run_id = s["run_id"]
        if run_id not in self._routers:
            if out_of_time and not s.get("llm_answers"):
                return None
            router = self._router_factory()
            if router is not None:
                router.restore_call_count(s.get("llm_calls", 0))
                router.answers = dict(s.get("llm_answers") or {})
            self._routers[run_id] = router
        router = self._routers[run_id]
        if router is not None:
            router.stored_only = TIME_BUDGET_NOTICE if out_of_time else None
        return router

    def _stored_router(self, values: Mapping[str, Any]) -> Router | None:
        """A router that serves the Run's stored answers and never calls."""
        answers = values.get("llm_answers")
        router = self._router_factory() if answers else None
        if router is not None:
            router.answers = dict(answers or {})
            router.stored_only = "No new LLM call is made for a Swipe change."
        return router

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


def _gameweek_fixtures(snap: Snapshot) -> list[dict[str, Any]]:
    names = {t["id"]: str(t["name"]) for t in snap.bootstrap["teams"]}
    return [
        {
            **fixture,
            "team_h_name": names.get(fixture["team_h"], ""),
            "team_a_name": names.get(fixture["team_a"], ""),
        }
        for fixture in snap.fixtures
        if fixture.get("event") == snap.gameweek
    ]


def owner_wait(values: Mapping[str, Any]) -> bool:
    return bool(
        values.get("waiting_for_sign_in")
        or values.get("waiting_for_fpl")
        or values.get("prior_retrospective_review") == "waiting"
        or values.get("waiting_for_strategy")
        or values.get("waiting_for_swipes")
    )


def _answered(values: Mapping[str, Any]) -> bool:
    """The owner's answer is saved while the wait it answers is still flagged."""
    return any(
        values.get(flag) and values.get(review) in PASSED
        for flag, review in (
            ("waiting_for_strategy", "strategy_review"),
            ("waiting_for_swipes", "swipes_review"),
        )
    )


def _with_reactions(snap: Snapshot, s: State, prefs: Preferences) -> dict[str, Any]:
    """The Run's rules with the owner's Swipes so far."""
    rules, _prefs = apply_reactions(
        snap, _team_from(s["team"]), [Reaction(**r) for r in s.get("reactions", [])], prefs
    )
    merged = dict(s["rules"])
    for key in ("accepted", "locks", "bans", "start_preferences"):
        merged[key] = sorted(set(merged.get(key, [])) | set(rules[key]))
    return merged


def _replace_notices(state: Mapping[str, Any], prefix: str, notices: list[str]) -> list[str]:
    # Older checkpoints keep their notices as a flat list. Replace only this stage's copy.
    return [
        *(notice for notice in state.get("notices", []) if not notice.startswith(prefix)),
        *notices,
    ]


def _with_sources(cards: list[dict[str, Any]], experts: ExpertViews) -> list[dict[str, Any]]:
    """Each card carries the named, linked sources behind his expert backing, if any."""
    return [{**card, "experts": experts.sources(int(str(card["player_id"])))} for card in cards]


def _kept_answers(router: Router | None) -> State:
    return {} if router is None or router.answers is None else {"llm_answers": dict(router.answers)}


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


class _FplWait(Exception):
    """FPL could not be read at Data: the Run pauses there for the owner's Continue."""

    def __init__(
        self, kind: str, sources: list[dict[str, Any]], gameweek: int | None = None
    ) -> None:
        super().__init__(kind)
        self.kind, self.sources, self.gameweek = kind, sources, gameweek


class _Failure(Exception):
    """A failure with a message already fit for the owner, and any state worth keeping."""

    def __init__(self, message: str, state: State | None = None) -> None:
        super().__init__(message)
        self.state: State = state or {}


SOURCES: dict[str, tuple[str, bool]] = {
    "fpl": ("FPL data (players, prices, fixtures)", True),
    "team": ("Your FPL team", True),
    "priors": ("Last season's history", False),
    "odds": ("Betting odds", False),
}


def _source(
    source_id: str, status: str, detail: str, fetched_at: str | None = None
) -> dict[str, Any]:
    """One Data-stage row: ok, warning, failed, disabled or pending, with its freshness."""
    label, required = SOURCES[source_id]
    return {
        "id": source_id,
        "label": label,
        "required": required,
        "status": status,
        "detail": detail,
        "fetched_at": fetched_at,
    }


def _unreached(*ids: str) -> list[dict[str, Any]]:
    return [_source(i, "pending", "Not reached") for i in ids]


def _guarded(
    stage: str,
    fn: Callable[[State], State],
    tracer: Tracer,
    progress: Callable[[str, State, str, float | None], None] | None = None,
) -> Callable[[State], State]:
    def node(state: State) -> State:
        with tracer.start_as_current_span(f"workflow.node.{stage}") as span:
            span.set_attribute("run.id", state.get("run_id", ""))
            if progress:
                progress(stage, state, "running", None)
            stage_started = time.monotonic()
            try:
                result = fn(state)
                duration_s = time.monotonic() - stage_started
                span.set_attribute("node.status", "ok")
                if os.getenv("FPL_METRICS_ENABLED") == "1":
                    metrics.get_meter("fpl_agent.workflow").create_histogram(
                        "fpl_workflow_stage_duration_seconds"
                    ).record(duration_s, {"stage": stage})
                if progress:
                    progress(stage, state, "complete", duration_s)
                return result
            except _Failure as e:
                message, failure_type = str(e), type(e).__name__
                kept = e.state
            except Exception as e:  # every failure becomes an owner-visible state
                message = f"The {stage} step failed: {type(e).__name__}: {redact(str(e))}"
                failure_type = type(e).__name__
                kept = {}
            span.set_attribute("node.status", "failed")
            span.set_attribute("node.failure", failure_type)
            if progress:
                progress(stage, state, "failed", None)
            if os.getenv("FPL_METRICS_ENABLED") == "1":
                metrics.get_meter("fpl_agent.workflow").create_histogram(
                    "fpl_workflow_stage_duration_seconds"
                ).record(time.monotonic() - stage_started, {"stage": stage})
                metrics.get_meter("fpl_agent.workflow").create_counter(
                    "fpl_workflow_stage_failures_total"
                ).add(1, {"stage": stage})
            return {**kept, "failure": failure_state(stage, message)}

    return node


def _next_unless_stopped(nxt: str) -> Callable[[State], str]:
    def route(s: State) -> str:
        # Continue starts the paused Data step again.
        stopped = (
            "failure",
            "waiting_for_sign_in",
            "waiting_for_fpl",
            "waiting_for_llm_setup",
        )
        return END if any(s.get(flag) for flag in stopped) else nxt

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
        "transfers_made": team.transfers_made,
        "hit_points_per_transfer": team.hit_points_per_transfer,
        "players": [{"id": p.player_id, "selling_price": p.selling_price} for p in team.players],
    }


def _pre_run_team(doc: dict[str, Any] | None) -> dict[str, Any] | None:
    """The squad and transfer state the no-transfer baseline starts from (#158)."""
    if not doc or doc.get("transfers_made") is None or doc.get("hit_points_per_transfer") is None:
        return None
    return {
        "player_ids": [player["id"] for player in doc["players"]],
        "free_transfers": doc["free_transfers"],
        "transfers_made": doc["transfers_made"],
        "hit_points_per_transfer": doc["hit_points_per_transfer"],
        "bank": doc["bank"],
        "selling_prices": {str(player["id"]): player["selling_price"] for player in doc["players"]},
    }


def _team_from(doc: dict[str, Any]) -> Team:
    players = tuple(OwnedPlayer(p["id"], p["selling_price"]) for p in doc["players"])
    return Team(players, doc["bank"], doc["free_transfers"])


def _proj_doc(proj: dict[int, Projection]) -> dict[str, Any]:
    return {
        str(pid): {"by_gameweek": {str(g): v for g, v in p.by_gameweek.items()}, "chance": p.chance}
        for pid, p in proj.items()
    }


def _lessons_used(s: State) -> list[Lesson]:
    """The Lessons already in this Run's Projections, whatever the active set is by now."""
    return [Lesson(**doc) for doc in s.get("lessons_used", [])]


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


def _refuse_unverified_apply(values: Mapping[str, Any]) -> None:
    apply = values.get("apply_checkpoint")
    if apply is not None and apply["phase"] == "before_write":
        raise ValueError(UNVERIFIED_APPLY)


def _apply_summary(checkpoint: ApplyCheckpoint | None) -> dict[str, Any] | None:
    """What a Run summary shows of its Approval and Apply."""
    if checkpoint is None:
        return None
    return {
        "plan_id": checkpoint["plan_id"],
        "phase": checkpoint["phase"],
        **(checkpoint.get("outcome") or {}),
    }
