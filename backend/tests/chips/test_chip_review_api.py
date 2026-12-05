"""Chips through the review API: shown on the Plan, a separate confirmation to play one."""

import json
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from fpl_agent.api import create_app
from fpl_agent.snapshot import SnapshotStore
from plan_helpers import GW, OWNED_IDS, fixtures, owned_players, snapshot, universe

ALL_DOUBLE = {t: [GW] for t in (1, 3, 5, 7)}


def make_client(tmp_path, *, doubles=None, chips_used=None, chips=None):
    players = owned_players(universe())
    snap = snapshot(players, fixtures(doubles=doubles))
    if chips is not None:
        snap.bootstrap["chips"] = chips
    SnapshotStore(tmp_path).save(snap)
    by_id = {p["id"]: p for p in players}
    doc = {
        "bank": 0,
        "free_transfers": 1,
        "captain": 10,
        "vice_captain": 20,
        "players": [{"id": i, "selling_price": by_id[i]["now_cost"]} for i in OWNED_IDS],
    }
    if chips_used is not None:
        doc["chips_used"] = chips_used
    (tmp_path / "team.json").write_text(json.dumps(doc))
    return TestClient(create_app(tmp_path, now=lambda: TEST_NOW), base_url="http://localhost")


BOOST_ONLY = [{"name": "bboost", "number": 1, "start_event": 1, "stop_event": 38}]
TEST_NOW = datetime(2026, 12, 4, 12, tzinfo=UTC)


@pytest.fixture
def boost_client(tmp_path):
    """A double Gameweek for every club, so Bench Boost is recommended."""
    return make_client(tmp_path, doubles=ALL_DOUBLE, chips=BOOST_ONLY)


def approvals(tmp_path):
    return [json.loads(x) for x in (tmp_path / "approvals.jsonl").read_text().splitlines()]


def test_review_shows_chip_windows_advice_and_the_recommended_chip_on_the_plan(boost_client):
    body = boost_client.get("/api/review").json()
    chips = body["chips"]
    assert [s["name"] for s in chips["slots"]] == ["bboost"]
    assert chips["slots"][0]["status"] == "available"
    assert chips["recommended"]["name"] == "bboost"
    assert chips["verdict"]["action"] == "play now"
    assert any(entry["name"] == "bboost" for entry in chips["schedule"])
    assert body["plan"]["chip"] == "bboost"


def test_used_chips_come_from_the_team_file(tmp_path):
    client = make_client(
        tmp_path, doubles=ALL_DOUBLE, chips=BOOST_ONLY, chips_used=[{"name": "bboost", "event": 3}]
    )
    body = client.get("/api/review").json()
    assert body["chips"]["slots"][0]["status"] == "used"
    assert body["chips"]["slots"][0]["used_event"] == 3
    assert body["chips"]["slots"][0]["icon_key"] == "bboost"
    assert body["plan"]["chip"] is None and body["chips"]["recommended"] is None


def test_an_expiring_chip_warning_is_shown_on_the_plan(tmp_path):
    client = make_client(
        tmp_path, chips=[{"name": "bboost", "number": 1, "start_event": 1, "stop_event": GW + 1}]
    )
    plan = client.get("/api/review").json()["plan"]
    assert any("Bench Boost expires" in w for w in plan["warnings"])


def test_review_degrades_chip_advice_when_chip_window_exceeds_projection_horizon(tmp_path):
    from fpl_agent.workflow.preferences import Preferences
    from fpl_agent.workflow.store import AgentStore

    client = make_client(tmp_path, chips=BOOST_ONLY)
    AgentStore(tmp_path / "agent.db").save_preferences(Preferences(horizon=2))

    response = client.get("/api/review")

    assert response.status_code == 200
    body = response.json()
    assert any("beyond the planning horizon" in a["reason"] for a in body["chips"]["advice"])


def test_approving_without_the_chip_confirmation_does_not_play_the_chip(boost_client, tmp_path):
    plan = boost_client.get("/api/review").json()["plan"]
    r = boost_client.post(f"/api/plans/{plan['id']}/approve")
    assert r.status_code == 200
    assert approvals(tmp_path)[0]["chip"] is None
    assert not any("chip" in s["text"].lower() for s in r.json()["checklist"]["steps"])


def test_the_chip_is_played_only_when_confirmed_separately(boost_client, tmp_path):
    plan = boost_client.get("/api/review").json()["plan"]
    r = boost_client.post(f"/api/plans/{plan['id']}/approve", json={"play_chip": True})
    assert r.status_code == 200
    assert approvals(tmp_path)[0]["chip"] == "bboost"
    assert any("Bench Boost" in s["text"] for s in r.json()["checklist"]["steps"])


def test_confirming_a_chip_that_was_not_recommended_is_refused(tmp_path):
    client = make_client(
        tmp_path, chips=[{"name": "3xc", "number": 1, "start_event": 1, "stop_event": 38}]
    )
    plan = client.get("/api/review").json()["plan"]
    r = client.post(f"/api/plans/{plan['id']}/approve", json={"play_chip": True})
    assert r.status_code == 422
    assert not (tmp_path / "approvals.jsonl").exists()


def test_the_chip_survives_an_edit_of_the_plan(boost_client):
    body = boost_client.get("/api/review").json()
    edited = boost_client.post(
        f"/api/plans/{body['plan']['id']}/edit", json={"captain": body["plan"]["xi"][0]["id"]}
    ).json()
    assert edited["chip"] == "bboost"
