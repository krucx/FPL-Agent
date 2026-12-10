"""Integration tests: the Recommendation workflow end to end with a stubbed LLM."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from wf_support import (
    GOOD_EXPLANATION,
    NO_OPINION,
    league_snapshot,
    league_with_targets,
    reply,
    router_factory,
)

from fpl_agent.fpl_client import FplClient
from fpl_agent.llm.backends import BackendError
from fpl_agent.prior import PlayerPrior
from fpl_agent.snapshot import Snapshot, SnapshotStore, StaleSnapshotError, build_snapshot
from fpl_agent.workflow import (
    AgentStore,
    ConvictionBet,
    Preferences,
    RecommendationWorkflow,
    Run,
)
from fpl_agent.workflow.graph import PriorFetch
from fpl_agent.workflow.lessons import LessonEvidence
from fpl_agent.workflow.preferences import to_plan_rules
from plan_helpers import GW, TAKEN, team


def make_workflow(tmp_path: Path, script: list[object], **kw: Any) -> RecommendationWorkflow:
    snap = kw.pop("snap", None) or league_snapshot()
    opts: dict[str, Any] = {
        "store": AgentStore(tmp_path / "agent.db"),
        "snapshots": SnapshotStore(tmp_path),
        "fetch_snapshot": lambda: snap,
        "fetch_team": lambda _snap: team(),
        "router_factory": router_factory(script, **kw.pop("router", {})),
        "now": lambda: TAKEN.replace(hour=12),
    }
    opts.update(kw)
    return RecommendationWorkflow(**opts)


def test_runs_from_fetch_to_an_explained_plan(tmp_path: Path) -> None:
    store = AgentStore(tmp_path / "agent.db")
    store.save_preferences(Preferences(strategy="play it safe"))
    snap = league_snapshot()
    owned_id = team().players[0].player_id
    owned = next(player for player in snap.bootstrap["elements"] if player["id"] == owned_id)
    owned.update(
        {
            "ep_next": "2.5",
            "corners_and_indirect_freekicks_order": 2,
            "direct_freekicks_order": 1,
            "penalties_order": 1,
        }
    )
    wf = make_workflow(
        tmp_path,
        [reply({**NO_OPINION, "risk_aversion": 1.0}), reply(GOOD_EXPLANATION)],
        store=store,
        snap=snap,
    )

    run = wf.run()

    assert run.status == "done"
    assert run.failure is None
    assert run.gameweek == 14
    assert run.plan is not None and run.plan["gameweek"] == 14
    assert run.rules is not None and run.rules["risk_aversion"] == 1.0
    assert run.explanation == {**GOOD_EXPLANATION, "source": "llm"}
    assert run.notices == []
    assert run.llm_calls == 2
    assert store.get_run(run.run_id) == run
    # the run's Snapshot is kept for audit
    assert SnapshotStore(tmp_path).gameweeks() == [14]
    shadow_rows = [
        json.loads(line) for line in (tmp_path / "shadow-signals.jsonl").read_text().splitlines()
    ]
    assert len(shadow_rows) == 15 + len(run.shortlist) - sum(
        int(row["player_id"] in {p.player_id for p in team().players}) for row in run.shortlist
    )
    assert {row["player_id"] for row in shadow_rows} >= {p.player_id for p in team().players}
    owned_row = next(row for row in shadow_rows if row["player_id"] == owned_id)
    assert owned_row["signals"] == {
        "ep_next": 2.5,
        "corners_and_indirect_freekicks_order": 2,
        "direct_freekicks_order": 1,
        "penalties_order": 1,
        "odds": {},
    }


def test_the_completed_run_keeps_its_pre_run_team_after_the_checkpoint_is_replaced(tmp_path):
    original = replace(team(), transfers_made=1, hit_points_per_transfer=4)
    wf = make_workflow(tmp_path, [], fetch_team=lambda _snapshot: original)

    first = wf.run()
    second = wf.run()

    assert first.run_id != second.run_id
    saved = AgentStore(tmp_path / "agent.db").get_run(first.run_id)
    assert saved.pre_run_team == {
        "player_ids": [player.player_id for player in original.players],
        "free_transfers": original.free_transfers,
        "transfers_made": 1,
        "hit_points_per_transfer": 4,
        # What the Retrospective needs to say who was affordable at the Deadline (#199).
        "bank": original.bank,
        "selling_prices": {str(p.player_id): p.selling_price for p in original.players},
    }


def test_successful_run_fetches_recorded_http_responses_and_finishes_without_fallback(
    tmp_path: Path,
) -> None:
    """Exercise fetch through explain using only the recorded-shape HTTP fixture payloads."""
    from plan_helpers import TAKEN

    recorded = league_snapshot()
    payloads = {
        "/bootstrap-static/": recorded.responses["/bootstrap-static/"].body,
        "/fixtures/": recorded.responses["/fixtures/"].body,
    }
    requested: list[str] = []

    def respond(request):
        requested.append(request.url.path)
        return httpx.Response(200, json=payloads[request.url.path])

    client = FplClient(
        base_url="https://fixture.invalid",
        transport=httpx.MockTransport(respond),
        min_interval_s=0,
        wall_clock=lambda: TAKEN,
    )
    workflow = make_workflow(
        tmp_path,
        [reply(NO_OPINION), reply(GOOD_EXPLANATION)],
        fetch_snapshot=lambda: build_snapshot(client),
    )

    run = workflow.run()

    assert requested == ["/bootstrap-static/", "/fixtures/"]
    assert run.status == "done" and run.failure is None
    assert run.plan is not None and run.explanation is not None
    assert run.explanation["source"] == "llm"
    assert run.notices == []


def test_run_persists_trace_link_and_emits_run_node_and_solver_spans(tmp_path: Path) -> None:
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    wf = make_workflow(tmp_path, [reply(GOOD_EXPLANATION)], tracer=provider.get_tracer("test"))

    run = wf.run()

    spans = exporter.get_finished_spans()
    assert run.trace_id is not None and len(run.trace_id) == 32
    assert {span.name for span in spans} >= {
        "recommendation.run",
        "workflow.node.fetch",
        "workflow.node.optimise",
        "solver.run",
    }
    assert all(span.context.trace_id == int(run.trace_id, 16) for span in spans)
    provider.shutdown()


def test_resumed_run_keeps_the_original_trace_id(tmp_path: Path) -> None:
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    tracer = provider.get_tracer("test")
    first = make_workflow(tmp_path, [], interrupt_before=("optimise",), tracer=tracer)
    paused = first.run()
    first.close()
    resumed = make_workflow(tmp_path, [reply(GOOD_EXPLANATION)], tracer=tracer).resume(
        paused.run_id
    )

    assert paused.trace_id is not None
    assert resumed.trace_id == paused.trace_id
    assert all(
        span.context.trace_id == int(paused.trace_id, 16) for span in exporter.get_finished_spans()
    )
    provider.shutdown()


def test_no_strategy_text_means_no_interpretation_call(tmp_path: Path) -> None:
    wf = make_workflow(tmp_path, [reply(GOOD_EXPLANATION)])

    run = wf.run()

    assert run.status == "done"
    assert run.llm_calls == 1


def test_scheduled_recheck_reuses_the_run_rules_without_reinterpreting(tmp_path: Path) -> None:
    wf = make_workflow(tmp_path, [reply(GOOD_EXPLANATION)])
    rules = {
        "horizon": 2,
        "risk_aversion": 0.5,
        "hit_margin": 3.0,
        "max_hits": 1,
        "free_transfer_value": 1.0,
        "formation": {},
        "locks": [],
        "bans": [],
    }

    run = wf.run(rules_override=rules)

    assert run.status == "done"
    assert {key: run.rules[key] for key in rules} == rules
    assert run.rules["accepted"] == []
    assert run.rules["start_preferences"] == []
    assert run.llm_calls == 1  # explanation only; no second preference interpretation


def test_a_run_finishes_well_within_five_minutes(tmp_path: Path) -> None:
    run = make_workflow(tmp_path, [reply(GOOD_EXPLANATION)]).run()

    assert run.elapsed_s is not None and run.elapsed_s < 300


@pytest.mark.parametrize("cap", [0, 1])
def test_call_cap_stops_llm_use_cleanly_and_still_gives_a_plan(tmp_path: Path, cap: int) -> None:
    store = AgentStore(tmp_path / "agent.db")
    store.save_preferences(Preferences(strategy="play it safe"))
    wf = make_workflow(
        tmp_path,
        [reply({**NO_OPINION, "risk_aversion": 1.0}), reply(GOOD_EXPLANATION)],
        store=store,
        router={"call_cap": cap},
    )

    run = wf.run()

    assert run.status == "done"
    assert run.llm_calls == cap
    assert run.plan is not None
    assert run.explanation is not None and run.explanation["source"] == "deterministic"
    assert any("call cap" in n for n in run.notices)


def test_lessons_load_from_the_store_and_apply(tmp_path: Path) -> None:
    store = AgentStore(tmp_path / "agent.db")
    assert store.load_lessons() == []  # empty until there is league evidence
    for gw in range(GW - 5, GW):  # 15 under 100 projected, shrunk by 50: -10%
        store.save_lesson_evidence(gw, [LessonEvidence(1, "Arsenal", 3, 20, 17, -1.0)])
    store.set_setting("lessons_enabled", False)
    baseline = make_workflow(tmp_path, [reply(GOOD_EXPLANATION)], store=store).run()
    store.set_setting("lessons_enabled", True)
    run = make_workflow(tmp_path, [reply(GOOD_EXPLANATION)], store=store).run()

    assert run.status == "done"
    assert run.lessons_applied == ["lesson-1-3-below"]
    assert baseline.projections is not None and run.projections is not None
    projected = baseline.projections["15"]["by_gameweek"]
    assert run.projections["15"]["by_gameweek"] == pytest.approx(
        {gw: points * 0.9 for gw, points in projected.items()}
    )
    assert run.projections["25"] == baseline.projections["25"]
    assert run.projections["13"] == baseline.projections["13"]


def test_a_run_keeps_describing_the_lessons_it_used(tmp_path: Path) -> None:
    store = AgentStore(tmp_path / "agent.db")
    for gw in range(GW - 5, GW):
        store.save_lesson_evidence(gw, [LessonEvidence(1, "Arsenal", 3, 20, 17, -1.0)])
    wf = make_workflow(tmp_path, [reply(GOOD_EXPLANATION)], store=store)
    run = wf.run()
    store.set_lesson_enabled("lesson-1-3-below", False)

    values = wf.graph.get_state({"configurable": {"thread_id": run.run_id}}).values
    data, _ = wf._shortlist_job(values).compute()

    assert data.row(15)["lesson_factor"] == pytest.approx(0.9)


def test_interpretation_failure_still_gives_a_plan_and_tells_the_owner(tmp_path: Path) -> None:
    store = AgentStore(tmp_path / "agent.db")
    store.save_preferences(Preferences(strategy="play it safe", presets=("safe",)))
    wf = make_workflow(tmp_path, [BackendError("down"), reply(GOOD_EXPLANATION)], store=store)

    run = wf.run()

    assert run.status == "done"
    assert run.rules is not None and run.rules["risk_aversion"] == 1.0  # the preset
    assert len(run.notices) == 1 and "could not be interpreted" in run.notices[0]


def test_unusable_fpl_data_retries_then_fails_with_the_manual_fallback(tmp_path: Path) -> None:
    sleeps: list[float] = []

    def down() -> Snapshot:
        raise StaleSnapshotError(["bootstrap-static is malformed"])

    wf = make_workflow(tmp_path, [], fetch_snapshot=down, sleep=sleeps.append, retry_delay_s=5)

    run = wf.run()

    assert run.status == "failed"
    assert run.failure is not None
    assert run.failure["stage"] == "fetch"
    assert "3 tries" in run.failure["message"]
    assert run.failure["manual_fallback"]["url"].startswith("https://fantasy.premierleague.com")
    assert sleeps == [5, 5]
    assert run.plan is None
    assert AgentStore(tmp_path / "agent.db").latest_run() == run


def test_clashing_locks_fail_with_the_clash_named(tmp_path: Path) -> None:
    store = AgentStore(tmp_path / "agent.db")
    # four Locks from one club break the three-per-club rule
    bets = tuple(ConvictionBet(player_id=p, kind="lock") for p in (12, 13, 15, 16))
    store.save_preferences(Preferences(conviction_bets=bets))

    run = make_workflow(tmp_path, [], store=store).run()

    assert run.status == "failed"
    assert run.failure is not None and run.failure["stage"] == "optimise"
    assert "cannot all hold" in run.failure["message"]
    assert "manual_fallback" in run.failure


def test_an_unexpected_error_is_an_owner_visible_failure(tmp_path: Path) -> None:
    def broken(_snap: Snapshot) -> Any:
        raise RuntimeError("team file missing")

    run = make_workflow(tmp_path, [], fetch_team=broken).run()

    assert run.status == "failed"
    assert run.failure is not None and "team file missing" in run.failure["message"]


def test_a_paused_run_survives_a_restart(tmp_path: Path) -> None:
    def fixed_now() -> datetime:
        return TAKEN + timedelta(minutes=30)

    first = make_workflow(tmp_path, [], interrupt_before=("optimise",), now=fixed_now)
    paused = first.run()
    first.close()
    assert paused.status == "running"
    assert AgentStore(tmp_path / "agent.db").unfinished_runs() == [paused.run_id]

    # a new process: fresh workflow object over the same files
    second = make_workflow(tmp_path, [reply(GOOD_EXPLANATION)], now=fixed_now)
    run = second.resume(paused.run_id)

    assert run.status == "done"
    assert run.run_id == paused.run_id
    assert run.plan is not None


def test_swipe_pause_resumes_with_reactions_after_restart(tmp_path: Path) -> None:
    from fpl_agent.shortlist import Reaction

    snap = league_snapshot(league_with_targets())
    first = make_workflow(tmp_path, [], review_swipes=True, snap=snap)
    paused = first.run()
    assert paused.status == "paused" and paused.shortlist
    target = next(c["player_id"] for c in paused.shortlist if c["category"] == "transfer")
    first.close()
    second = make_workflow(tmp_path, [reply(GOOD_EXPLANATION)], snap=snap)
    completed = second.submit_swipes(paused.run_id, [Reaction(target, "reject")])
    assert completed.status == "done"
    assert target in completed.rules["bans"]
    assert completed.plan is not None
    assert target not in completed.plan["starting_xi"] + completed.plan["bench"]
    from fpl_agent.shortlist.store import list_swipes

    assert [(s.kind, s.decision) for s in list_swipes(14, db_path=second.store.path)] == [
        ("transfer", "reject")
    ]


def test_finished_plan_reopens_deterministically_without_an_llm_call(tmp_path: Path) -> None:
    from fpl_agent.shortlist import Reaction

    clock = [TAKEN]
    wf = make_workflow(
        tmp_path,
        [reply(GOOD_EXPLANATION)],
        snap=league_snapshot(league_with_targets()),
        review_swipes=True,
        now=lambda: clock[0],
    )
    paused = wf.run()
    # Accepting 25 lets the Plan buy him, so rejecting him later changes the Plan.
    finished = wf.submit_swipes(paused.run_id, [Reaction(25, "accept")])
    assert finished.status == "done" and finished.plan
    assert any(t["in_id"] == 25 for t in finished.plan["transfers"])
    calls_before = finished.llm_calls

    changed = wf.reopen_swipes(paused.run_id, [Reaction(25, "reject")])
    repeated = wf.reopen_swipes(paused.run_id, [Reaction(25, "reject")])

    assert changed.plan == repeated.plan
    assert changed.rules and 25 in changed.rules["bans"]
    assert changed.explanation and changed.explanation["source"] == "deterministic"
    assert changed.llm_calls == repeated.llm_calls == calls_before
    assert changed.plan is not None


@pytest.mark.parametrize("kind", ["accept", "reject", "skip", "lock"])
def test_every_transfer_swipe_reaches_the_resulting_plan(tmp_path: Path, kind: str) -> None:
    from fpl_agent.shortlist import Reaction

    wf = make_workflow(tmp_path, [reply(GOOD_EXPLANATION)], review_swipes=True)
    paused = wf.run()
    result = wf.submit_swipes(paused.run_id, [Reaction(18, kind)])

    assert result.status == "done" and result.plan is not None, result.failure
    squad = set(result.plan["starting_xi"] + result.plan["bench"])
    if kind == "accept":
        assert 18 in result.rules["accepted"]
    elif kind == "reject":
        assert 18 in result.rules["bans"] and 18 not in squad
    elif kind == "skip":
        assert 18 not in result.rules["accepted"] + result.rules["bans"] + result.rules["locks"]
    else:
        assert 18 in result.rules["locks"] and 18 in squad


def test_overdue_swipe_cutoff_is_three_hours_before_deadline(tmp_path: Path) -> None:
    wf = make_workflow(tmp_path, [], review_swipes=True)
    paused = wf.run()
    assert wf.swipe_cutoff(paused.run_id) == datetime(2026, 12, 5, 7, 0, tzinfo=UTC)


def test_swipe_pause_does_not_consume_the_run_llm_time_budget(tmp_path: Path) -> None:
    start = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
    clock = [start]
    wf = make_workflow(
        tmp_path,
        [reply(GOOD_EXPLANATION), reply(GOOD_EXPLANATION), reply(GOOD_EXPLANATION)],
        review_swipes=True,
        now=lambda: clock[0],
    )
    paused = wf.run()
    assert paused.status == "paused"

    clock[0] = start + timedelta(hours=1)
    result = wf.submit_swipes(paused.run_id, [])

    assert result.status == "done"
    assert result.explanation is not None and result.explanation["source"] == "llm", result.notices


def test_no_llm_call_starts_once_the_time_budget_is_nearly_spent(tmp_path: Path) -> None:
    store = AgentStore(tmp_path / "agent.db")
    store.save_preferences(Preferences(strategy="play it safe"))
    t = [datetime(2026, 12, 4, 12, 0, tzinfo=UTC)]

    def now() -> datetime:
        t[0] += timedelta(minutes=4)  # every look at the clock costs four minutes
        return t[0]

    run = make_workflow(tmp_path, [], store=store, now=now).run()

    assert run.status == "done", run.failure
    assert run.llm_calls == 0
    assert run.explanation is not None and run.explanation["source"] == "deterministic"


def test_a_run_cut_off_before_its_first_checkpoint_fails_cleanly(tmp_path: Path) -> None:
    store = AgentStore(tmp_path / "agent.db")
    store.save_run(Run("lost", "running", "2026-12-04T12:00:00+00:00"))

    run = make_workflow(tmp_path, [], store=store).resume("lost")

    assert run.status == "failed"
    assert run.failure is not None and "manual_fallback" in run.failure
    assert store.unfinished_runs() == []


@pytest.mark.parametrize(
    "interrupt", [{"interrupt_before": ("optimise",)}, {"review_swipes": True}]
)
def test_a_paused_run_past_its_deadline_restarts_for_the_next_gameweek(
    tmp_path: Path, interrupt: dict[str, Any]
) -> None:
    from plan_helpers import LIVE_TAKEN, rolled_snapshot

    first = make_workflow(tmp_path, [], **interrupt)
    paused = first.run()
    first.close()
    assert paused.gameweek == 14

    second = make_workflow(
        tmp_path,
        [reply(GOOD_EXPLANATION)],
        snap=rolled_snapshot(),
        now=lambda: LIVE_TAKEN,
        review_swipes="review_swipes" in interrupt,
    )
    run = second.resume(paused.run_id)

    assert run.failure is None
    assert run.run_id == paused.run_id and run.gameweek == 15
    assert run.status == ("paused" if "review_swipes" in interrupt else "done")
    assert any("Gameweek 14's Deadline passed" in n for n in run.notices)


# ---- past a Deadline (#118) -------------------------------------------------------------------


def test_a_run_waits_for_fpl_to_open_the_next_gameweek_instead_of_failing(tmp_path: Path) -> None:
    from fpl_agent.snapshot import GameweekNotOpenError
    from plan_helpers import LIVE_TAKEN, rolled_snapshot

    lagging = [GameweekNotOpenError(15)] * 4
    seen_progress: list[dict[str, Any]] = []

    def fetch() -> Snapshot:
        if lagging:
            raise lagging.pop()
        return rolled_snapshot()

    wf: RecommendationWorkflow

    def sleep(_s: float) -> None:
        run = wf.store.latest_run()
        assert run is not None
        seen_progress.append(dict(run.progress))

    wf = make_workflow(
        tmp_path,
        [reply(GOOD_EXPLANATION)],
        fetch_snapshot=fetch,
        sleep=sleep,
        now=lambda: LIVE_TAKEN,
    )

    run = wf.run()

    assert run.status == "done" and run.failure is None
    assert run.gameweek == 15 and run.plan is not None and run.plan["gameweek"] == 15
    assert len(seen_progress) == 4
    waiting = "FPL has not opened Gameweek 15 yet, retrying."
    assert all(p["context"] == waiting for p in seen_progress)
    assert all(p["stage"] == "fetch data" and p["state"] == "running" for p in seen_progress)


def test_a_run_still_waiting_after_the_retry_window_says_so_without_the_deadline(
    tmp_path: Path,
) -> None:
    from fpl_agent.snapshot import GameweekNotOpenError

    def lag() -> Snapshot:
        raise GameweekNotOpenError(15)

    wf = make_workflow(tmp_path, [], fetch_snapshot=lag, sleep=lambda _s: None)

    run = wf.run()

    assert run.failure is not None
    assert "FPL has not opened Gameweek 15 yet" in run.failure["message"]
    assert "Deadline" not in run.failure["message"]


def test_failed_odds_fetch_does_not_fail_run(tmp_path: Path) -> None:
    class FailingOdds:
        def fetch(self, _fixtures):
            raise RuntimeError("provider unavailable")

    run = make_workflow(
        tmp_path,
        [reply(GOOD_EXPLANATION)],
        odds_source=FailingOdds(),
    ).run()

    assert run.status == "done"
    assert any("Betting odds unavailable" in notice for notice in run.notices)


# ---- early-season prior (#132) ----------------------------------------------------------------


def _priors_source(seen: list[Any], *, fail: bool = False, unread: int = 0) -> Any:
    def fetch(snap: Snapshot, squad_ids: set[int], progress: Any) -> PriorFetch:
        seen.append((snap.gameweek, set(squad_ids)))
        progress(0, 2)
        if fail:
            raise RuntimeError("FPL down")
        progress(2, 2)
        return PriorFetch({next(iter(squad_ids)): PlayerPrior(3.0, 0.9)}, unread=unread)

    return fetch


def test_priors_are_fetched_for_the_squad_and_kept_on_the_stored_snapshot(tmp_path: Path) -> None:
    seen: list[Any] = []
    wf = make_workflow(
        tmp_path, [reply(NO_OPINION), reply(GOOD_EXPLANATION)], fetch_priors=_priors_source(seen)
    )
    run = wf.run()
    assert run.status == "done"
    assert seen[0][1] == {p.player_id for p in team().players}
    saved = SnapshotStore(tmp_path).latest()
    assert saved is not None and len(saved.priors) == 1


def test_priors_off_means_no_fetch_and_the_old_projection(tmp_path: Path) -> None:
    seen: list[Any] = []
    store = AgentStore(tmp_path / "agent.db")
    store.set_setting("early_season_prior", False)
    wf = make_workflow(
        tmp_path,
        [reply(NO_OPINION), reply(GOOD_EXPLANATION)],
        store=store,
        fetch_priors=_priors_source(seen),
    )
    run = wf.run()
    assert run.status == "done"
    assert seen == []
    assert _priors_row(run) == ("disabled", "Off by setting")
    saved = SnapshotStore(tmp_path).latest()
    assert saved is not None and saved.priors == {}


def test_a_failed_prior_fetch_never_fails_the_run(tmp_path: Path) -> None:
    seen: list[Any] = []
    wf = make_workflow(
        tmp_path,
        [reply(NO_OPINION), reply(GOOD_EXPLANATION)],
        fetch_priors=_priors_source(seen, fail=True),
    )
    assert wf.run().status == "done"
    saved = SnapshotStore(tmp_path).latest()
    assert saved is not None and saved.priors == {}


def _priors_row(run: Any) -> tuple[str, str]:
    row = next(source for source in run.sources if source["id"] == "priors")
    return row["status"], row["detail"]


@pytest.mark.parametrize(
    ("unread", "expected"),
    [
        (0, ("ok", "1 players")),
        (
            3,
            (
                "warning",
                "Last season's history loaded for 1 of 4 players; the rest use this season only.",
            ),
        ),
    ],
)
def test_the_data_stage_says_how_much_of_the_prior_loaded(
    tmp_path: Path, unread: int, expected: tuple[str, str]
) -> None:
    wf = make_workflow(
        tmp_path,
        [reply(NO_OPINION), reply(GOOD_EXPLANATION)],
        fetch_priors=_priors_source([], unread=unread),
    )
    assert _priors_row(wf.run()) == expected


def test_a_prior_with_nothing_read_is_unavailable(tmp_path: Path) -> None:
    wf = make_workflow(
        tmp_path,
        [reply(NO_OPINION), reply(GOOD_EXPLANATION)],
        fetch_priors=lambda _snap, _squad, _progress: PriorFetch({}, unread=100),
    )
    assert _priors_row(wf.run()) == (
        "warning",
        "Last season's history is unavailable; projections use this season only.",
    )


def test_the_evidence_margin_is_in_the_run_rules_and_the_setting_turns_it_off(
    tmp_path: Path,
) -> None:
    on = make_workflow(tmp_path / "on", [reply(NO_OPINION), reply(GOOD_EXPLANATION)])
    result = on.run()
    assert result.status == "done"
    assert to_plan_rules(on.store.latest_run().rules).hit_evidence_margin > 0

    store = AgentStore(tmp_path / "agent.db")
    store.set_setting("hit_evidence_margin", False)
    off = make_workflow(tmp_path / "off", [reply(NO_OPINION), reply(GOOD_EXPLANATION)], store=store)
    assert off.run().status == "done"
    assert to_plan_rules(off.store.latest_run().rules).hit_evidence_margin == 0.0


def test_a_run_buys_only_what_the_owner_accepted(tmp_path: Path) -> None:
    from fpl_agent.shortlist import Reaction

    snap = league_snapshot(league_with_targets())
    wf = make_workflow(tmp_path, [reply(GOOD_EXPLANATION)], snap=snap, review_swipes=True)
    paused = wf.run()
    skipped = wf.submit_swipes(paused.run_id, [Reaction(25, "skip")])
    assert skipped.plan is not None and skipped.plan["transfers"] == []
    assert skipped.plan["banking"] == "roll"

    wf2 = make_workflow(tmp_path / "b", [reply(GOOD_EXPLANATION)], snap=snap, review_swipes=True)
    paused2 = wf2.run()
    accepted = wf2.submit_swipes(paused2.run_id, [Reaction(25, "accept")])
    assert accepted.plan is not None
    assert [t["in_id"] for t in accepted.plan["transfers"]] == [25]
