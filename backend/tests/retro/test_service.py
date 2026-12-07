import json
from dataclasses import dataclass

import pytest

from fpl_agent.retro import RetrospectiveService, team_id
from fpl_agent.shortlist.store import save_swipes
from fpl_agent.workflow.store import AgentStore


@dataclass
class FakeSwipe:
    run_id: str = "run-1"
    gameweek: int = 13
    player_id: int = 8
    kind: str = "transfer"
    decision: str = "accept"
    created_at: str = "2026-12-01T12:00:00Z"


class FakeSwipeSource:
    def list_swipes(self, gameweek: int) -> list[FakeSwipe]:
        return [FakeSwipe()] if gameweek == 13 else []


def test_team_id_is_only_an_optional_environment_override(monkeypatch, tmp_path):
    monkeypatch.delenv("FPL_TEAM_ID", raising=False)
    (tmp_path / ".env").write_text("FPL_TEAM_ID=6309720\n")
    with pytest.raises(ValueError, match="make fpl-login"):
        team_id(tmp_path / "data")
    monkeypatch.setenv("FPL_TEAM_ID", "42")
    assert team_id(tmp_path) == 42


def test_only_final_gameweeks_can_run(make_client, routes, tmp_path):
    routes["/api/bootstrap-static/"] = {
        "events": [{"id": 13, "finished": False, "data_checked": False}]
    }
    service = RetrospectiveService(tmp_path, client=make_client(), entry_id=5)
    with pytest.raises(ValueError, match="not final"):
        service.run(13)


def test_the_retrospective_for_the_gameweek_in_play_is_available_when_it_finishes(
    make_client, routes, tmp_path
):
    from fastapi.testclient import TestClient

    from fpl_agent.api import create_app

    routes["/api/bootstrap-static/"] = {
        "events": [{"id": 14, "finished": False, "data_checked": False, "is_current": True}]
    }
    app = create_app(tmp_path, frontend_dist=None)
    app.state.retrospectives = RetrospectiveService(tmp_path, client=make_client(), entry_id=5)

    r = TestClient(app, base_url="http://localhost").post("/api/retrospectives/14")

    assert r.status_code == 409
    assert r.json()["detail"] == {
        "code": "not_finished",
        "gameweek": 14,
        "message": "Available when Gameweek 14 finishes.",
    }


def test_run_fetches_public_final_data_and_persists_comparison(make_client, routes, tmp_path):
    routes["/api/bootstrap-static/"] = {
        "events": [{"id": 13, "finished": True, "data_checked": True}],
        "elements": [],
        "teams": [],
    }
    routes["/api/entry/5/event/13/picks/"] = {"picks": [], "entry_history": {}}
    routes["/api/entry/5/history/"] = {"current": [{"event": 13, "points": 22}]}
    routes["/api/entry/5/transfers/"] = []
    routes["/api/event/13/live/"] = {"elements": []}
    service = RetrospectiveService(
        tmp_path, client=make_client(), entry_id=5, swipe_source=FakeSwipeSource()
    )
    result = service.run_finalized()[0]
    assert result["actual_points"] == 22
    assert result["swipes"][0]["decision"] == "accept"
    assert result["swipe_summary"] == {"accept": 1}
    assert json.loads((tmp_path / "retrospectives.json").read_text())[0]["gameweek"] == 13
    assert service.run_finalized() == []


def test_async_retrospective_reports_progress_through_a_retry(make_client, routes, tmp_path):
    from time import sleep

    from fastapi.testclient import TestClient

    from fpl_agent.api import create_app

    routes["/api/bootstrap-static/"] = {
        "events": [{"id": 13, "finished": True, "data_checked": True}],
        "elements": [],
        "teams": [],
    }
    routes["/api/entry/5/event/13/picks/"] = {"picks": [], "entry_history": {}}
    routes["/api/entry/5/history/"] = {"current": []}
    routes["/api/entry/5/transfers/"] = []
    routes["/api/event/13/live/"] = {"elements": []}
    service = RetrospectiveService(
        tmp_path,
        client=make_client(cache_ttl_s=0),
        entry_id=5,
        swipe_source=FakeSwipeSource(),
    )
    app = create_app(tmp_path, frontend_dist=None)
    app.state.retrospectives = service
    client = TestClient(app, base_url="http://localhost")

    def settled_progress():
        for _ in range(100):
            [progress] = client.get("/api/workflow/progress").json()
            if progress["status"] != "running":
                return progress
            sleep(0.01)
        pytest.fail("Retrospective is still running")

    job_id = client.post("/api/retrospectives/13").json()["job_id"]
    failed = settled_progress()
    assert failed["status"] == "failed"
    assert failed["percent"] is None
    assert failed["completed_tasks"] == ["Fetched final results"]
    routes["/api/entry/5/history/"] = {"current": [{"event": 13, "points": 22}]}
    assert client.post("/api/retrospectives/13").json()["job_id"] == job_id
    progress = settled_progress()
    assert (progress["run_id"], progress["gameweek"], progress["stage"]) == (
        job_id,
        13,
        "Retrospective",
    )
    assert progress["status"] == "succeeded"
    assert progress["percent"] == 100
    assert progress["attempt"] == 2
    assert progress["completed_tasks"] == [
        "Fetched final results",
        "Compared outcomes",
        "Prepared review notes",
        "Saved Retrospective and Lessons",
    ]


def test_default_swipe_source_reads_the_agent_database(make_client, routes, tmp_path):
    routes["/api/bootstrap-static/"] = {
        "events": [{"id": 13, "finished": True, "data_checked": True}],
        "elements": [],
        "teams": [],
    }
    routes["/api/entry/5/event/13/picks/"] = {"picks": [], "entry_history": {}}
    routes["/api/entry/5/history/"] = {"current": [{"event": 13, "points": 22}]}
    routes["/api/entry/5/transfers/"] = []
    routes["/api/event/13/live/"] = {"elements": []}
    db_path = tmp_path / "agent.db"
    AgentStore(db_path)
    save_swipes(
        db_path,
        "run-1",
        13,
        [{"player_id": 8, "category": "transfer"}],
        [{"player_id": 8, "kind": "accept"}],
    )
    service = RetrospectiveService(tmp_path, client=make_client(), entry_id=5)

    result = service.run(13)

    assert result["swipes"][0]["player_id"] == 8
    assert result["swipe_summary"] == {"accept": 1}
