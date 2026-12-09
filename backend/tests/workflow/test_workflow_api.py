"""HTTP API for Preferences and on-demand Runs."""

from __future__ import annotations

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier, Event
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from langgraph.checkpoint.sqlite import SqliteSaver
from wf_support import (
    GOOD_EXPLANATION,
    NO_OPINION,
    league_snapshot,
    league_with_targets,
    reply,
    router_factory,
)

from fpl_agent.retro import RetrospectiveService
from fpl_agent.snapshot import SnapshotStore
from fpl_agent.workflow import AgentStore, Preferences, Run
from fpl_agent.workflow.api import WorkflowService, workflow_router
from fpl_agent.workflow.service import RunInProgress
from plan_helpers import team


def client_for(tmp_path: Path, script: list[object] | None = None) -> TestClient:
    snap = league_snapshot()
    SnapshotStore(tmp_path).save(snap)
    svc = WorkflowService(
        tmp_path,
        review_strategy=False,
        fetch_snapshot=lambda: snap,
        fetch_team=lambda _s: team(),
        router_factory=router_factory(script or []),
        background=False,  # run inline so tests see the finished Run
        review_swipes=False,
    )
    app = FastAPI()
    app.state.workflow = svc
    app.include_router(workflow_router, prefix="/api")
    return TestClient(app)


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    return client_for(tmp_path)


def test_preferences_start_empty_and_list_the_presets(client: TestClient) -> None:
    body = client.get("/api/preferences").json()

    assert body["preferences"]["strategy"] == ""
    assert body["preferences"]["conviction_bets"] == []
    assert "auto_apply_unapproved" not in body["preferences"]
    assert {p["key"] for p in body["presets"]} == {"safe", "bank_transfers", "aggressive_hits"}


def test_preferences_are_saved_and_read_back(client: TestClient) -> None:
    prefs: dict[str, Any] = {
        "strategy": "no hits unless it is a double gameweek",
        "presets": ["safe"],
        "conviction_bets": [{"player_id": 14, "kind": "lock", "until_gw": 16}],
        "formation": [{"position": 4, "min": 1, "max": 2}],
        "hit_policy": {"margin": 4.0, "max_hits": 1},
        "horizon": 5,
    }

    put = client.put("/api/preferences", json=prefs)
    got = client.get("/api/preferences").json()["preferences"]

    assert put.status_code == 200
    assert got == prefs


@pytest.mark.parametrize(
    "bad",
    [
        {"presets": ["yolo"]},
        {"formation": [{"position": 4, "min": 3, "max": 1}]},
        {"conviction_bets": [{"player_id": 9999, "kind": "lock"}]},  # not in the Snapshot
        {"hit_policy": {"margin": -1}},
    ],
)
def test_invalid_preferences_are_refused(client: TestClient, bad: dict[str, Any]) -> None:
    assert client.put("/api/preferences", json=bad).status_code == 422
    assert client.get("/api/preferences").json()["preferences"]["presets"] == []


def test_options_list_positions_and_players_from_the_snapshot(client: TestClient) -> None:
    body = client.get("/api/preferences/options").json()

    assert body["gameweek"] == 14
    assert [p["id"] for p in body["positions"]] == [1, 2, 3, 4]
    assert "players" not in body


def test_player_views_fetch_current_fpl_data_instead_of_loading_a_saved_snapshot(
    tmp_path: Path,
) -> None:
    saved = league_snapshot()
    current = league_snapshot()
    player_id = current.bootstrap["elements"][0]["id"]
    current.bootstrap["elements"][0]["web_name"] = "Fresh Name"
    SnapshotStore(tmp_path).save(saved)
    fetches = 0

    def fetch():
        nonlocal fetches
        fetches += 1
        return current

    svc = WorkflowService(
        tmp_path,
        review_strategy=False,
        fetch_snapshot=fetch,
        fetch_team=lambda _s: team(),
        router_factory=router_factory([]),
        background=False,
        review_swipes=False,
    )
    app = FastAPI()
    app.state.workflow = svc
    app.include_router(workflow_router, prefix="/api")
    with TestClient(app) as client:
        options = client.get("/api/preferences/options").json()
        players = client.get("/api/players").json()

    assert options["gameweek"] == current.gameweek
    assert next(p for p in players["players"] if p["id"] == player_id)["web_name"] == "Fresh Name"
    assert fetches == 2


def test_players_index_has_snapshot_grounded_details_and_image_fallback_paths(
    client: TestClient,
) -> None:
    body = client.get("/api/players").json()

    assert body["gameweek"] == 14
    assert body["snapshot_time"]
    player = next(p for p in body["players"] if p["id"] == 14)
    assert player["web_name"] == "Kaoson"
    assert player["full_name"]
    assert player["club_name"]
    assert player["club_code"]
    assert player["position"] == "Midfielder"
    assert player["price"] > 0
    assert "availability" in player
    assert player["photo_url"] is None or player["photo_url"].startswith("/assets/players/")


def test_a_run_on_demand_returns_the_explained_plan(tmp_path: Path) -> None:
    client = client_for(tmp_path, [reply({**NO_OPINION}), reply(GOOD_EXPLANATION)])
    client.put("/api/preferences", json={"strategy": "balanced"})

    started = client.post("/api/runs")
    run = client.get(f"/api/runs/{started.json()['run_id']}").json()

    assert started.status_code == 202
    assert run["status"] == "done"
    assert run["progress"]["percent"] == 100
    assert run["progress"]["stage"] == "grounding check"
    assert run["progress"]["state"] == "complete"
    assert run["chip_report"] is not None
    assert run["explanation"]["source"] == "llm"
    assert client.get("/api/runs/latest").json() == run


def test_the_runs_player_dataset_is_stored_with_it_for_audit(tmp_path: Path) -> None:
    client = client_for(tmp_path, [reply({**NO_OPINION}), reply(GOOD_EXPLANATION)])
    run_id = client.post("/api/runs").json()["run_id"]

    run = client.get(f"/api/runs/{run_id}").json()
    audit = client.get(f"/api/runs/{run_id}/player-dataset")

    assert audit.status_code == 200
    body = audit.json()
    assert body["run_id"] == run_id and body["gameweek"] == 14
    names = [c["name"] for c in body["columns"]]
    assert {"player_id", "projected_gain", "in_pool", "excluded_reason"} <= set(names)
    assert all(c["description"] for c in body["columns"])
    rows = [dict(zip(names, values, strict=True)) for values in body["rows"]]
    assert len(rows) == len(league_snapshot().bootstrap["elements"])
    assert {c["player_id"] for c in run["shortlist"]} <= {r["player_id"] for r in rows}
    assert all(card["label"] == "Picked by code" for card in run["shortlist"])
    assert "player_dataset" not in run  # the app's Run view stays small
    assert client.get("/api/runs/unknown/player-dataset").status_code == 404


def test_run_history_lists_past_plans_and_links_to_traces(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("FPL_GRAFANA_URL", "http://localhost:3001")
    client = client_for(tmp_path, [reply(GOOD_EXPLANATION)])
    newest_id = client.post("/api/runs").json()["run_id"]
    store: AgentStore = client.app.state.workflow.store  # type: ignore[attr-defined]
    store.save_run(
        Run("older", "done", "2026-12-03T10:00:00+00:00", gameweek=13, trace_id="abc123")
    )

    history = client.get("/api/runs").json()

    assert [run["run_id"] for run in history] == [newest_id, "older"]
    assert history[0]["plan"] is not None
    assert history[1]["trace_url"].startswith("http://localhost:3001/explore?")
    assert "abc123" in history[1]["trace_url"]


def test_run_reads_leave_out_the_player_projections_the_run_keeps(tmp_path: Path) -> None:
    """Every player's Projection stays with the saved Run for the Retrospective; the screens
    never show it, so Run reads do not send it (#182)."""
    client = client_for(tmp_path, [reply(GOOD_EXPLANATION)])
    run_id = client.post("/api/runs").json()["run_id"]
    store: AgentStore = client.app.state.workflow.store  # type: ignore[attr-defined]

    reads = [
        client.get(f"/api/runs/{run_id}").json(),
        client.get("/api/runs/latest").json(),
        *client.get("/api/runs").json(),
    ]

    for run in reads:
        assert "projections" not in run
        assert run["plan"] is not None
    assert store.get_run(run_id).projections  # type: ignore[union-attr]
    assert store.get_run(run_id, projections=False).projections is None  # type: ignore[union-attr]


def test_metrics_api_aggregates_run_and_outcome_metrics(tmp_path: Path) -> None:
    client = client_for(tmp_path, [reply(GOOD_EXPLANATION)])
    client.post("/api/runs")
    store: AgentStore = client.app.state.workflow.store  # type: ignore[attr-defined]
    store.save_run(
        Run(
            "scored",
            "done",
            "2026-12-03T10:00:00+00:00",
            elapsed_s=12.0,
            llm_calls=2,
            metrics={
                "run_duration_s": 12.0,
                "node_failures": 0,
                "llm_calls": 2,
                "llm_latency_s": 1.5,
                "grounding_rejections": 1,
                "projected_points": 62,
            },
        )
    )
    store.save_run_outcome("scored", actual_points=58, owner_override_points=55, apply_success=True)
    (tmp_path / "apply-events.jsonl").write_text('{"gameweek":14,"success":true}\n')

    metrics = client.get("/api/metrics").json()

    assert metrics["apply_success_rate"] == 1.0
    assert metrics["grounding_rejections"] == 1
    assert metrics["projected_against_actual"][0]["difference"] == 4
    assert metrics["agent_points_against_overrides"] == [3]


def test_swipes_pause_can_be_continued_at_injected_cutoff(tmp_path: Path) -> None:
    from datetime import UTC, datetime

    snap = league_snapshot()
    svc = WorkflowService(
        tmp_path,
        review_strategy=False,
        fetch_snapshot=lambda: snap,
        fetch_team=lambda _s: team(),
        router_factory=router_factory([reply(GOOD_EXPLANATION)]),
        background=False,
        now=lambda: datetime(2026, 12, 5, 7, tzinfo=UTC),
    )
    paused = svc.workflow.run()
    assert paused.status == "paused" and paused.shortlist

    assert svc.continue_overdue_swipes() == [paused.run_id]
    assert svc.get_run(paused.run_id)["status"] == "done"  # type: ignore[index]
    assert svc.continue_overdue_swipes() == []


def test_reopened_swipes_withdraw_an_approval_unless_apply_is_unverified(tmp_path: Path) -> None:
    from datetime import UTC, datetime

    from fpl_agent.shortlist import Reaction

    snap = league_snapshot()
    svc = WorkflowService(
        tmp_path,
        review_strategy=False,
        fetch_snapshot=lambda: snap,
        fetch_team=lambda _s: team(),
        router_factory=router_factory([reply(GOOD_EXPLANATION)]),
        background=False,
        review_swipes=True,
        now=lambda: datetime(2026, 12, 4, 12, tzinfo=UTC),
    )
    paused = svc.workflow.run()
    svc.workflow.submit_swipes(paused.run_id, [])
    svc.save_apply_checkpoint(paused.run_id, {"plan_id": "p", "phase": "before_write"})
    with pytest.raises(ValueError, match="read the FPL team back"):
        svc.save_swipes(paused.run_id, [Reaction(18, "reject")])

    svc.save_apply_checkpoint(paused.run_id, {"plan_id": "p", "phase": "incomplete"})
    reopened = svc.save_swipes(paused.run_id, [Reaction(18, "reject")])

    assert reopened["approved"] is False and reopened["apply_outcome"] is None
    assert svc.get_apply_checkpoint(paused.run_id) is None


def test_swipe_router_reopens_without_a_fetch_or_llm_call(tmp_path: Path) -> None:
    from datetime import UTC, datetime

    snap = league_snapshot(league_with_targets())

    def now() -> datetime:
        return datetime(2026, 12, 4, 12, tzinfo=UTC)

    factory = router_factory([reply(GOOD_EXPLANATION)])
    svc = WorkflowService(
        tmp_path,
        review_strategy=False,
        fetch_snapshot=lambda: snap,
        fetch_team=lambda _s: team(),
        router_factory=factory,
        background=False,
        review_swipes=True,
        now=now,
    )
    app = FastAPI()
    app.state.workflow = svc
    app.include_router(workflow_router, prefix="/api")
    client = TestClient(app)
    run_id = client.post("/api/runs").json()["run_id"]
    paused = client.get(f"/api/runs/{run_id}").json()
    assert paused["status"] == "paused"
    # Accepting 25 is what lets the Plan buy him, so rejecting him later changes the Plan.
    client.post(
        f"/api/runs/{run_id}/swipes",
        json={"reactions": [{"player_id": 25, "kind": "accept"}], "acknowledged": True},
    )
    calls_before = len(factory.backend.prompts)

    owned_lock = team().players[0].player_id
    locked = client.put(
        f"/api/runs/{run_id}/swipes",
        json={"reactions": [{"player_id": owned_lock, "kind": "lock"}]},
    ).json()
    assert owned_lock in locked["rules"]["locks"]
    assert svc.store.load_preferences().conviction_bets == ()

    reaction = {"reactions": [{"player_id": 25, "kind": "reject"}]}
    changed = client.put(f"/api/runs/{run_id}/swipes", json=reaction).json()
    repeated = client.put(f"/api/runs/{run_id}/swipes", json=reaction).json()

    assert changed["plan"] == repeated["plan"]
    assert owned_lock not in changed["rules"]["locks"]
    assert changed["explanation"]["source"] == "deterministic"
    assert len(factory.backend.prompts) == calls_before
    svc.save_apply_checkpoint(run_id, {"plan_id": "p", "phase": "before_write"})
    assert client.put(f"/api/runs/{run_id}/swipes", json={"reactions": []}).status_code == 409


def test_no_runs_yet_is_a_404(client: TestClient) -> None:
    assert client.get("/api/runs/latest").status_code == 404
    assert client.get("/api/runs/nope").status_code == 404


def test_workflow_progress_reports_the_same_run_after_failure_and_retry(tmp_path: Path) -> None:
    fetch_started, release_fetch = Event(), Event()
    fail = True

    def fetch_snapshot():
        fetch_started.set()
        assert release_fetch.wait(10)
        if fail:
            raise ValueError("Data unavailable")
        return league_snapshot()

    svc = WorkflowService(
        tmp_path,
        fetch_snapshot=fetch_snapshot,
        fetch_team=lambda _snap: team(),
        router_factory=router_factory([reply(NO_OPINION), reply(GOOD_EXPLANATION)]),
        background=False,
        now=lambda: datetime(2026, 12, 4, 12, tzinfo=UTC),
    )
    app = FastAPI()
    app.state.workflow = svc
    app.include_router(workflow_router, prefix="/api")
    client = TestClient(app)
    path = "/api/workflow/progress"
    assert client.get(path).json() == []
    with ThreadPoolExecutor() as pool:
        first = pool.submit(client.post, "/api/runs")
        try:
            assert fetch_started.wait(10)
            [active] = client.get(path).json()
            assert active["stage"] == "Data"
            assert active["status"] == "running"
            assert active["completed_tasks"] == []
            assert active["percent"] is None
        finally:
            release_fetch.set()
        run_id = first.result(timeout=10).json()["run_id"]
        [failed] = client.get(path).json()
        assert failed["run_id"] == run_id == active["run_id"]
        assert failed["status"] == "failed"
        assert failed["percent"] != 100

        fail = False
        fetch_started.clear()
        release_fetch.clear()
        retry = pool.submit(client.post, f"/api/runs/{run_id}/retry")
        try:
            assert fetch_started.wait(10)
            [retrying] = client.get(path).json()
            assert retrying["run_id"] == run_id
            assert retrying["attempt"] == 2
            assert retrying["status"] == "running"
        finally:
            release_fetch.set()
        assert retry.result(timeout=10).status_code == 202

    [waiting] = client.get(path).json()
    assert waiting["status"] == "waiting"
    assert waiting["stage"] == "Strategy"
    assert waiting["completed_tasks"] == ["Fetched FPL data and team"]
    assert client.post(f"/api/runs/{run_id}/strategy", json={"bypass": True}).status_code == 200
    [waiting] = client.get(path).json()
    assert waiting["status"] == "waiting"
    assert waiting["stage"] == "Swipes"
    assert "Fetched FPL data and team" in waiting["completed_tasks"]
    assert "Prepared Shortlist" in waiting["completed_tasks"]
    assert (
        client.post(f"/api/runs/{run_id}/continue", json={"acknowledged": True}).status_code == 200
    )
    [done] = client.get(path).json()
    assert done["status"] == "succeeded", done["detail"]
    assert done["percent"] == 100
    assert done["attempt"] == 2


def test_manual_and_scheduled_starts_share_the_running_and_paused_guard(tmp_path: Path) -> None:
    ready, release = Event(), Event()
    compete = Barrier(2)

    def fetch_snapshot():
        ready.set()
        assert release.wait(10)
        return league_snapshot()

    def service() -> WorkflowService:
        return WorkflowService(
            tmp_path,
            review_strategy=False,
            fetch_snapshot=fetch_snapshot,
            fetch_team=lambda _snap: team(),
            router_factory=router_factory([reply(GOOD_EXPLANATION)]),
            background=False,
            now=lambda: datetime(2026, 12, 4, 12, tzinfo=UTC),
        )

    manual, scheduled = service(), service()
    app = FastAPI()
    app.state.workflow = manual
    app.include_router(workflow_router, prefix="/api")
    client = TestClient(app)

    def start_manual() -> str | None:
        compete.wait(timeout=10)
        response = client.post("/api/runs")
        assert response.status_code in (202, 409)
        return response.json().get("run_id")

    def start_scheduled() -> str | None:
        compete.wait(timeout=10)
        try:
            return scheduled.start_run()
        except RunInProgress:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        starts = [pool.submit(start) for start in (start_manual, start_scheduled)]
        try:
            assert ready.wait(10)
            assert len(client.get("/api/runs").json()) == 1
        finally:
            release.set()
        accepted = [run_id for start in starts if (run_id := start.result(timeout=10))]

    [run_id] = accepted
    assert client.get(f"/api/runs/{run_id}").json()["status"] == "paused"
    assert client.post("/api/runs").status_code == 409
    with pytest.raises(RunInProgress, match=run_id):
        scheduled.start_run()
    assert (
        client.post(f"/api/runs/{run_id}/continue", json={"acknowledged": True}).json()["status"]
        == "done"
    )
    assert scheduled.start_run() != run_id


def test_startup_restores_swipe_wait_without_repeating_completed_work(tmp_path: Path) -> None:
    fetches = 0

    def fetch_snapshot():
        nonlocal fetches
        fetches += 1
        return league_snapshot()

    def open_app() -> tuple[WorkflowService, TestClient]:
        svc = WorkflowService(
            tmp_path,
            review_strategy=False,
            fetch_snapshot=fetch_snapshot,
            fetch_team=lambda _snap: team(),
            router_factory=router_factory([reply(GOOD_EXPLANATION)]),
            background=False,
            now=lambda: datetime(2026, 12, 4, 12, tzinfo=UTC),
        )
        svc.resume_unfinished()
        app = FastAPI()
        app.state.workflow = svc
        app.include_router(workflow_router, prefix="/api")
        return svc, TestClient(app)

    svc, client = open_app()
    run_id = client.post("/api/runs").json()["run_id"]
    path = f"/api/runs/{run_id}"
    progress_path = "/api/workflow/progress"
    progress_before = client.get(progress_path).json()
    reaction = {"player_id": 18, "kind": "reject"}
    paused = client.put(f"{path}/swipes", json={"reactions": [reaction]}).json()
    assert paused["status"] == "paused"
    # Model a stop after the checkpoint committed but before its summary was written.
    run = svc.store.get_run(run_id)
    assert run is not None
    run.status, run.shortlist, run.swipes = "running", [], []
    svc.store.save_run(run)
    svc.workflow.close()

    svc, client = open_app()
    restored = client.get(path).json()
    assert restored["status"] == "paused"
    assert restored["shortlist"] == paused["shortlist"]
    assert restored["swipes"] == [reaction]
    assert fetches == 1
    assert client.get(progress_path).json() == progress_before
    assert (
        client.post(f"{path}/swipes", json={"reactions": [reaction], "acknowledged": True}).json()[
            "status"
        ]
        == "done"
    )
    assert fetches == 1
    svc.workflow.close()

    _, client = open_app()
    assert client.get(path).json()["status"] == "done"
    assert fetches == 1
    with sqlite3.connect(tmp_path / "agent.db") as db:
        assert db.execute("SELECT thread_id FROM checkpoints").fetchall() == [(run_id,)]


def test_upgrade_retains_the_current_legacy_checkpoint_and_run_history(tmp_path: Path) -> None:
    now = datetime(2026, 12, 4, 12, tzinfo=UTC)

    def service() -> WorkflowService:
        return WorkflowService(
            tmp_path,
            review_strategy=False,
            fetch_snapshot=league_snapshot,
            fetch_team=lambda _snap: team(),
            router_factory=router_factory([reply(GOOD_EXPLANATION)]),
            background=False,
            now=lambda: now,
        )

    legacy = service()
    history = Run("finished", "done", "2026-12-03T12:00:00+00:00", gameweek=13, plan={"id": 13})
    legacy.store.save_run(history)
    history = legacy.store.save_run_outcome("finished", actual_points=58)
    legacy.store.save_run(Run("stale", "paused", "2026-12-04T11:00:00+00:00", gameweek=14))
    legacy.store.save_run(Run("current", "paused", now.isoformat(), gameweek=14))
    retrospective = {"gameweek": 13, "actual_points": 58}
    (tmp_path / "retrospectives.json").write_text(json.dumps([retrospective]))
    # Use the original saver and node-by-node durability to seed the old format.
    with SqliteSaver.from_conn_string(str(legacy.store.path)) as old_saver:
        legacy.workflow.graph.checkpointer = old_saver
        for run_id in ("finished", "current", "stale"):
            legacy.workflow.graph.invoke(
                {"run_id": run_id, "started_at": now.isoformat()},
                {"configurable": {"thread_id": run_id}},
                interrupt_before=["swipe"],
            )
        assert len(list(old_saver.list(None))) > 3
    legacy.store.save_run(history)
    legacy.workflow.close()

    for _ in range(2):
        upgraded = service()
        upgraded.resume_unfinished()
        current = upgraded.store.get_run("current")
        assert current is not None and current.status == "paused" and current.shortlist
        assert upgraded.store.get_run("finished") == history
        assert RetrospectiveService(tmp_path).list() == [retrospective]
        assert len(upgraded.store.list_runs()) == 3
        with sqlite3.connect(upgraded.store.path) as db:
            assert db.execute("SELECT thread_id FROM checkpoints").fetchall() == [("current",)]
        upgraded.workflow.close()

    upgraded = service()
    assert upgraded.continue_swipe("current", acknowledged=True)["status"] == "done"


@pytest.mark.parametrize("snapshot_expires", [False, True])
def test_retry_is_explicit_and_reuses_the_failed_runs_checkpoint(
    tmp_path: Path, snapshot_expires: bool
) -> None:
    now = datetime(2026, 12, 4, 12, tzinfo=UTC)
    fetches, chip_checks = 0, 0
    fetch_started, release_fetch = Event(), Event()

    def fetch_snapshot():
        nonlocal fetches
        fetches += 1
        if fetches == 2 and snapshot_expires:
            fetch_started.set()
            assert release_fetch.wait(10)
        snap = league_snapshot()
        return replace(
            snap,
            taken_at=now,
            responses={
                key: replace(value, fetched_at=now) for key, value in snap.responses.items()
            },
        )

    def fetch_used_chips():
        nonlocal chip_checks
        chip_checks += 1
        if chip_checks == 1:
            raise RuntimeError("chip data unavailable")
        return []

    def service() -> WorkflowService:
        return WorkflowService(
            tmp_path,
            review_strategy=False,
            fetch_snapshot=fetch_snapshot,
            fetch_team=lambda _snap: team(),
            fetch_used_chips=fetch_used_chips,
            router_factory=router_factory([reply(GOOD_EXPLANATION)]),
            background=False,
            review_swipes=False,
            now=lambda: now,
        )

    failed = service()
    run_id = failed.start_run()
    assert failed.get_run(run_id)["failure"]["stage"] == "chips"  # type: ignore[index]
    failed.workflow.close()

    if snapshot_expires:
        now += timedelta(hours=2)
    restarted = service()
    restarted.resume_unfinished()
    assert chip_checks == 1
    app = FastAPI()
    app.state.workflow = restarted
    app.include_router(workflow_router, prefix="/api")
    client = TestClient(app)
    progress_path = "/api/workflow/progress"
    [before_retry] = client.get(progress_path).json()
    assert before_retry["status"] == "failed"
    assert "Optimised the Plan" in before_retry["completed_tasks"]
    with ThreadPoolExecutor() as pool:
        retry = pool.submit(client.post, f"/api/runs/{run_id}/retry")
        try:
            if snapshot_expires:
                assert fetch_started.wait(10)
                [repeating] = client.get(progress_path).json()
                assert (repeating["stage"], repeating["attempt"], repeating["run_id"]) == (
                    "Data",
                    2,
                    run_id,
                )
                assert repeating["completed_tasks"] == []
        finally:
            release_fetch.set()
        assert retry.result(timeout=10).status_code == 202
    assert client.get(f"/api/runs/{run_id}").json()["status"] == "done"
    assert (fetches, chip_checks) == (2 if snapshot_expires else 1, 2)
    assert client.post(f"/api/runs/{run_id}/retry").status_code == 409
    assert restarted.start_run() != run_id
    assert client.post(f"/api/runs/{run_id}/retry").status_code == 409


def test_apply_can_record_before_write_and_verified_outcome_in_the_current_checkpoint(
    tmp_path: Path,
) -> None:
    client = client_for(tmp_path, [reply(GOOD_EXPLANATION)])
    svc: WorkflowService = client.app.state.workflow  # type: ignore[attr-defined]
    run_id = svc.start_run()
    before = {"plan_id": "approved-plan", "phase": "before_write"}
    svc.save_apply_checkpoint(run_id, before)
    svc.workflow.close()

    restarted = WorkflowService(tmp_path, background=False)
    restarted.resume_unfinished()
    assert restarted.get_apply_checkpoint(run_id) == before
    with pytest.raises(RunInProgress, match=run_id):
        restarted.start_run()
    verified = {"plan_id": "approved-plan", "phase": "verified", "outcome": {"success": True}}
    restarted.save_apply_checkpoint(run_id, verified)
    assert restarted.get_apply_checkpoint(run_id) == verified
    assert restarted.store.get_run(run_id).status == "done"  # type: ignore[union-attr]
    with sqlite3.connect(restarted.store.path) as db:
        assert db.execute("SELECT thread_id FROM checkpoints").fetchall() == [(run_id,)]
    restarted.workflow.close()

    client = client_for(tmp_path, [reply(GOOD_EXPLANATION)])
    assert client.post("/api/runs").status_code == 202
    assert client.get(f"/api/runs/{run_id}").json()["apply_outcome"] == {
        "plan_id": "approved-plan",
        "phase": "verified",
        "success": True,
    }


def test_a_failed_run_shows_the_failure_and_manual_fallback(tmp_path: Path) -> None:
    client = client_for(tmp_path)
    bets = [{"player_id": p, "kind": "lock"} for p in (12, 13, 15, 16)]
    client.put("/api/preferences", json={"conviction_bets": bets})

    run_id = client.post("/api/runs").json()["run_id"]
    run = client.get(f"/api/runs/{run_id}").json()

    assert run["status"] == "failed"
    assert run["failure"]["manual_fallback"]["url"].startswith("https://")


def test_the_app_serves_the_workflow_routes(tmp_path: Path) -> None:
    from fpl_agent.api import create_app

    client = TestClient(
        create_app(tmp_path, frontend_dist=None, fetch_snapshot=lambda: league_snapshot())
    )

    assert client.get("/api/preferences").status_code == 200
    assert client.get("/api/runs/latest").status_code == 404
    assert client.get("/api/preferences/options").json()["gameweek"] == 14


def test_the_app_finishes_a_run_cut_off_by_a_restart(tmp_path: Path) -> None:
    svc = WorkflowService(tmp_path, background=False)
    svc.store.save_run(Run("lost", "running", "2026-12-04T12:00:00+00:00"))

    svc.resume_unfinished()

    assert svc.get_run("lost")["status"] == "failed"  # type: ignore[index]


def test_client_routes_such_as_preferences_load_the_page_on_reload(tmp_path: Path) -> None:
    from fpl_agent.api import create_app

    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<div id=root></div>")
    client = TestClient(create_app(tmp_path / "data", frontend_dist=dist))

    page = client.get("/preferences")

    assert page.status_code == 200 and "root" in page.text
    assert client.get("/api/nope").status_code == 404


def test_image_warmup_status_is_available_without_blocking_the_first_paint(tmp_path: Path) -> None:
    from fpl_agent.api import create_app

    client = TestClient(create_app(tmp_path, frontend_dist=None))
    progress = client.get("/api/images/warmup").json()

    assert progress["stage"] == "image warm-up"
    assert progress["percent"] == 0
    assert progress["state"] == "idle"


def test_the_review_plan_follows_the_owners_preferences(tmp_path: Path) -> None:
    client = client_for(tmp_path)
    svc: WorkflowService = client.app.state.workflow  # type: ignore[attr-defined]
    client.put(
        "/api/preferences",
        json={"presets": ["safe"], "hit_policy": {"max_hits": 0}, "horizon": 3},
    )

    rules = svc.current_rules()  # no Run yet: presets and explicit settings

    assert (rules.risk_aversion, rules.max_hits, rules.horizon) == (1.0, 0, 3)

    client.post("/api/runs")  # a finished Run's rules take over
    assert svc.current_rules().max_hits == 0


def review_warnings(data_dir: Path) -> list[str]:
    from fpl_agent.api import create_app

    client = TestClient(
        create_app(
            data_dir,
            frontend_dist=None,
            fetch_snapshot=lambda: SnapshotStore(data_dir).latest() or league_snapshot(),
            now=lambda: datetime(2026, 12, 4, 12, tzinfo=UTC),
        ),
        base_url="http://localhost",
    )
    return client.get("/api/review").json()["plan"]["warnings"]  # type: ignore[no-any-return]


def write_review_data(data_dir: Path) -> None:
    SnapshotStore(data_dir).save(league_snapshot())
    t = team()
    doc = {
        "bank": t.bank,
        "free_transfers": t.free_transfers,
        "players": [{"id": p.player_id, "selling_price": p.selling_price} for p in t.players],
    }
    (data_dir / "team.json").write_text(json.dumps(doc))


def test_the_approve_screen_warns_when_the_run_fell_back(tmp_path: Path) -> None:
    write_review_data(tmp_path)
    store = AgentStore(tmp_path / "agent.db")
    notice = "Your strategy text could not be interpreted (down); this Plan uses your presets."
    store.save_run(Run("r1", "done", "2026-12-04T10:00:00", gameweek=14, notices=[notice]))

    assert f"Fallback used: {notice}" in review_warnings(tmp_path)


def test_the_approve_screen_warns_when_the_latest_run_failed(tmp_path: Path) -> None:
    write_review_data(tmp_path)
    failure = {"stage": "fetch", "message": "FPL down", "manual_fallback": {}}
    AgentStore(tmp_path / "agent.db").save_run(
        Run("r1", "failed", "2026-12-04T10:00:00", failure=failure)
    )

    warnings = review_warnings(tmp_path)

    assert any("latest Run failed at the fetch step" in w for w in warnings)


def test_uninterpreted_strategy_text_is_a_fallback_too(tmp_path: Path) -> None:
    write_review_data(tmp_path)
    AgentStore(tmp_path / "agent.db").save_preferences(Preferences(strategy="no hits"))

    assert any("not been interpreted" in w for w in review_warnings(tmp_path))


def test_a_clean_run_adds_no_fallback_warning(tmp_path: Path) -> None:
    write_review_data(tmp_path)
    AgentStore(tmp_path / "agent.db").save_run(
        Run("r1", "done", "2026-12-04T10:00:00", gameweek=14)
    )

    assert not any(w.startswith("Fallback used") for w in review_warnings(tmp_path))
