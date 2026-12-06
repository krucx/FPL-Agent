"""Chips through the review API: shown on the Plan, a separate confirmation to play one."""

import json
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from fpl_agent.api import create_app
from fpl_agent.applier import SignedInTeam
from fpl_agent.snapshot import SnapshotStore
from plan_helpers import GW, OWNED_IDS, fixtures, owned_players, snapshot, universe

ALL_DOUBLE = {t: [GW] for t in (1, 3, 5, 7)}


def make_client(tmp_path, *, doubles=None, chips_used=(), chips=None, account_reader=None):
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
    return TestClient(
        create_app(
            tmp_path,
            now=lambda: TEST_NOW,
            account_reader=account_reader,
            fetch_snapshot=lambda: snap,
        ),
        base_url="http://localhost",
    )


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


def test_review_discloses_unavailable_history_and_does_not_recommend_a_chip(tmp_path):
    client = make_client(tmp_path, doubles=ALL_DOUBLE, chips=BOOST_ONLY, chips_used=None)

    body = client.get("/api/review").json()

    assert body["plan"]["chip"] is None
    assert body["chips"]["recommended"] is None
    assert body["chips"]["slots"] == []
    assert body["chips"]["warnings"] == ["Chip history unavailable: sign in to check"]


def test_real_my_team_chip_shape_blocks_used_chip_from_plan_and_confirmation(tmp_path):
    chips = [
        {"name": "wildcard", "number": 1, "start_event": 1, "stop_event": 19},
        {"name": "wildcard", "number": 1, "start_event": 20, "stop_event": 38},
    ]

    class SignedInReader:
        def my_team(self, _team_id_override=None):
            return SignedInTeam(
                789,
                {
                    "picks": [
                        {
                            "element": i,
                            "selling_price": 60,
                            "is_captain": i == 10,
                            "is_vice_captain": i == 20,
                        }
                        for i in OWNED_IDS
                    ],
                    "transfers": {"bank": 0, "limit": 1},
                    "chips": [
                        {"name": "wildcard", "status_for_entry": "played", "played_by_entry": [5]},
                        {
                            "name": "wildcard",
                            "status_for_entry": "available",
                            "played_by_entry": [],
                        },
                    ],
                },
            )

        def manager_history_chips(self, _entry_id):
            return [{"name": "wildcard", "event": 5}]

    client = make_client(
        tmp_path,
        chips=chips,
        account_reader=SignedInReader(),
    )

    body = client.get("/api/review").json()
    slots = body["chips"]["slots"]
    assert [(slot["status"], slot["used_event"]) for slot in slots] == [
        ("used", 5),
        ("upcoming", None),
    ]
    assert body["chips"]["recommended"] is None
    assert body["plan"]["chip"] is None
    assert (
        client.post(
            f"/api/plans/{body['plan']['id']}/approve", json={"play_chip": True}
        ).status_code
        == 422
    )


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


@pytest.mark.parametrize("name", ["wildcard", "freehit", "bboost", "3xc"])
def test_owner_can_choose_each_available_chip_and_clear_it(tmp_path, name):
    chips = [{"name": name, "number": 1, "start_event": 1, "stop_event": 19}]
    client = make_client(tmp_path, chips=chips)
    original = client.get("/api/review").json()["plan"]
    if original["chip"] == name:
        original = client.post(f"/api/plans/{original['id']}/edit", json={"chip": None}).json()

    chosen = client.post(f"/api/plans/{original['id']}/edit", json={"chip": name})
    assert chosen.status_code == 200, chosen.text
    plan = chosen.json()
    assert plan["chip"] == name
    assert plan["chip_comparison"]["projected_difference"] == round(
        plan["projected_points"] - plan["chip_comparison"]["projected_points_without_chip"], 2
    )
    if name in {"wildcard", "freehit"}:
        assert plan["hit_cost"] == 0
        assert plan["hits"] == 0
    else:
        assert plan["hit_cost"] == plan["hits"] * 4
    if name == "3xc":
        projected = {player["id"]: player["projected_points"] for player in plan["xi"]}
        assert plan["captain"]["projected_points"] == max(projected.values())

    cleared = client.post(f"/api/plans/{plan['id']}/edit", json={"chip": None})
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["chip"] is None
    assert cleared.json()["id"] == original["id"]


def test_chip_selection_requires_confirmation_to_discard_manual_edits_and_undo_restores_them(
    tmp_path,
):
    client = make_client(
        tmp_path,
        chips=[
            {"name": "bboost", "number": 1, "start_event": 1, "stop_event": 19},
            {"name": "wildcard", "number": 1, "start_event": 1, "stop_event": 19},
        ],
    )
    original = client.get("/api/review").json()["plan"]
    if original["chip"] == "bboost":
        original = client.post(f"/api/plans/{original['id']}/edit", json={"chip": None}).json()
    boosted_response = client.post(f"/api/plans/{original['id']}/edit", json={"chip": "bboost"})
    assert boosted_response.status_code == 200, boosted_response.text
    boosted = boosted_response.json()
    changed_captain = next(
        player["id"] for player in boosted["xi"] if player["id"] != boosted["captain"]["id"]
    )
    edited = client.post(
        f"/api/plans/{boosted['id']}/edit", json={"captain": changed_captain}
    ).json()

    refused = client.post(f"/api/plans/{edited['id']}/edit", json={"chip": "wildcard"})
    assert refused.status_code == 422
    replaced = client.post(
        f"/api/plans/{edited['id']}/edit", json={"chip": "wildcard", "confirm_discard": True}
    )
    assert replaced.status_code == 200
    assert replaced.json()["chip"] == "wildcard"
    assert replaced.json()["edited_by_owner"] is True
    assert replaced.json()["has_manual_edits"] is False

    undone = client.post(f"/api/plans/{replaced.json()['id']}/edit", json={"undo": True})
    assert undone.status_code == 200
    assert undone.json()["chip"] == "bboost"
    assert undone.json()["captain"]["id"] == changed_captain
    assert undone.json()["has_manual_edits"] is True


def test_chip_choice_and_undo_survive_backend_restart(tmp_path):
    chips = [{"name": "wildcard", "number": 1, "start_event": 1, "stop_event": 19}]
    first = make_client(tmp_path, chips=chips)
    original = first.get("/api/review").json()["plan"]
    selected = first.post(f"/api/plans/{original['id']}/edit", json={"chip": "wildcard"}).json()

    restarted = make_client(tmp_path, chips=chips)
    persisted = restarted.get("/api/review").json()["plan"]
    assert persisted["chip"] == "wildcard"
    undone = restarted.post(f"/api/plans/{persisted['id']}/edit", json={"undo": True})
    assert undone.status_code == 200
    assert undone.json()["chip"] is None
    assert undone.json()["id"] == original["id"]
    assert selected["chip"] == "wildcard"


def test_bench_boost_keeps_an_existing_captain_edit(tmp_path):
    chips = [{"name": "bboost", "number": 1, "start_event": 1, "stop_event": 19}]
    client = make_client(tmp_path, chips=chips)
    plan = client.get("/api/review").json()["plan"]
    if plan["chip"] == "bboost":
        plan = client.post(f"/api/plans/{plan['id']}/edit", json={"chip": None}).json()
    captain = next(player["id"] for player in plan["xi"] if player["id"] != plan["captain"]["id"])
    edited = client.post(f"/api/plans/{plan['id']}/edit", json={"captain": captain}).json()

    chosen = client.post(f"/api/plans/{edited['id']}/edit", json={"chip": "bboost"})
    assert chosen.status_code == 200, chosen.text
    result = chosen.json()
    assert result["captain"]["id"] == captain
    assert {player["id"] for player in result["xi"] + result["bench"]} == {
        player["id"] for player in edited["xi"] + edited["bench"]
    }
    assert result["transfers"] == edited["transfers"]
    assert result["hit_cost"] == edited["hit_cost"]
    assert result["chip"] == "bboost"
    assert result["has_manual_edits"] is True


def test_used_chip_cannot_be_selected(tmp_path):
    client = make_client(
        tmp_path,
        chips=[{"name": "bboost", "number": 1, "start_event": 1, "stop_event": 19}],
        chips_used=[{"name": "bboost", "event": 3}],
    )
    plan = client.get("/api/review").json()["plan"]

    refused = client.post(f"/api/plans/{plan['id']}/edit", json={"chip": "bboost"})

    assert refused.status_code == 422
    assert refused.json()["detail"] == "that Chip is unavailable for this Gameweek"
