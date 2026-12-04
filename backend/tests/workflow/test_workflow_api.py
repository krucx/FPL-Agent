"""HTTP API for Preferences and on-demand Runs."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from wf_support import GOOD_EXPLANATION, NO_OPINION, league_snapshot, reply, router_factory

from fpl_agent.snapshot import SnapshotStore
from fpl_agent.workflow import Run
from fpl_agent.workflow.api import WorkflowService, workflow_router
from plan_helpers import team


def client_for(tmp_path: Path, script: list[object] | None = None) -> TestClient:
    snap = league_snapshot()
    SnapshotStore(tmp_path).save(snap)
    svc = WorkflowService(
        tmp_path,
        fetch_snapshot=lambda: snap,
        fetch_team=lambda _s: team(),
        router_factory=router_factory(script or []),
        background=False,  # run inline so tests see the finished Run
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
    p14 = next(p for p in body["players"] if p["id"] == 14)
    assert (p14["name"], p14["position"]) == ("Kaoson", 3)
    assert isinstance(p14["team"], str) and p14["team"]


def test_a_run_on_demand_returns_the_explained_plan(tmp_path: Path) -> None:
    client = client_for(tmp_path, [reply({**NO_OPINION}), reply(GOOD_EXPLANATION)])
    client.put("/api/preferences", json={"strategy": "balanced"})

    started = client.post("/api/runs")
    run = client.get(f"/api/runs/{started.json()['run_id']}").json()

    assert started.status_code == 202
    assert run["status"] == "done"
    assert run["explanation"]["source"] == "llm"
    assert client.get("/api/runs/latest").json() == run


def test_no_runs_yet_is_a_404(client: TestClient) -> None:
    assert client.get("/api/runs/latest").status_code == 404
    assert client.get("/api/runs/nope").status_code == 404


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

    client = TestClient(create_app(tmp_path, frontend_dist=None))

    assert client.get("/api/preferences").status_code == 200
    assert client.get("/api/runs/latest").status_code == 404
    assert client.get("/api/preferences/options").json()["players"] == []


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
