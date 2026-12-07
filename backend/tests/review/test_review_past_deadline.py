"""The review past a Deadline (#118): it plans the next Gameweek, never fails on an expired one.

Every test uses the injected application clock, never the real one.
"""

import json

from fastapi.testclient import TestClient

from fpl_agent.api import create_app
from fpl_agent.snapshot import GameweekNotOpenError, Snapshot
from gw_phases import JUST_AFTER_DEADLINE
from plan_helpers import (
    GW,
    LIVE_TAKEN,
    NEXT_GW,
    OWNED_IDS,
    owned_players,
    rolled_snapshot,
    snapshot,
    universe,
)
from run_support import finish_run

BEFORE = snapshot().taken_at.replace(hour=12)
AFTER_FINISH = LIVE_TAKEN.replace(day=9)


def write_team(tmp_path):
    by_id = {p["id"]: p for p in universe()}
    team = {
        "bank": 0,
        "free_transfers": 1,
        "captain": 10,
        "vice_captain": 20,
        "players": [{"id": i, "selling_price": by_id[i]["now_cost"]} for i in OWNED_IDS],
    }
    (tmp_path / "team.json").write_text(json.dumps(team))


class Source:
    """A live Snapshot source the test moves through the phases."""

    def __init__(self, snap: Snapshot | Exception) -> None:
        self.value = snap

    def __call__(self) -> Snapshot:
        if isinstance(self.value, Exception):
            raise self.value
        return self.value


def app(tmp_path, clock, source=None):
    return TestClient(
        create_app(tmp_path, now=lambda: clock[0], fetch_snapshot=source),
        base_url="http://localhost",
    )


def test_during_the_live_gameweek_the_review_plans_the_next_one_and_labels_the_locked_one(
    tmp_path,
):
    write_team(tmp_path)
    clock = [BEFORE]
    source = Source(snapshot(owned_players(universe())))
    client = app(tmp_path, clock, source)
    before = client.get("/api/review").json()
    assert before["gameweek"] == GW

    clock[0] = LIVE_TAKEN
    source.value = rolled_snapshot(owned_players(universe()))
    finish_run(tmp_path, source.value, lambda: clock[0])  # the Run for the next Gameweek
    during = client.get("/api/review")

    assert during.status_code == 200
    body = during.json()
    assert body["gameweek"] == NEXT_GW and body["plan"]["gameweek"] == NEXT_GW
    assert body["gameweek_in_play"] == GW
    assert body["deadline"].startswith("2026-12-12T13:30")
    assert {p["id"] for p in body["current_team"]["xi"] + body["current_team"]["bench"]} == set(
        OWNED_IDS
    )
    assert body["approval"] == {"allowed": True, "reason": None}
    revalidated = client.post("/api/review/revalidate").json()
    assert revalidated == {"stale": False, "reasons": []}
    approved = client.post(f"/api/plans/{body['plan']['id']}/approve")
    assert approved.status_code == 200 and approved.json()["gameweek"] == NEXT_GW


def test_review_requires_a_current_fpl_source_instead_of_loading_a_saved_snapshot(tmp_path):
    write_team(tmp_path)
    clock = [BEFORE]
    client = app(tmp_path, clock)
    r = client.get("/api/review")

    assert r.status_code == 503
    assert "current FPL data is unavailable" in r.json()["detail"]


def test_while_fpl_lags_the_review_says_it_is_retrying(tmp_path):
    write_team(tmp_path)
    clock = [JUST_AFTER_DEADLINE]
    client = app(tmp_path, clock, Source(GameweekNotOpenError(NEXT_GW)))

    r = client.get("/api/review")

    assert r.status_code == 503
    assert r.json()["detail"] == {
        "code": "gameweek_not_open",
        "gameweek": NEXT_GW,
        "message": "FPL has not opened Gameweek 15 yet, retrying.",
    }


def test_a_plan_open_when_the_deadline_passes_cannot_be_approved_and_says_why(tmp_path):
    write_team(tmp_path)
    clock = [BEFORE]
    source = Source(snapshot(owned_players(universe())))
    client = app(tmp_path, clock, source)
    plan_id = client.get("/api/review").json()["plan"]["id"]

    clock[0] = JUST_AFTER_DEADLINE
    source.value = GameweekNotOpenError(NEXT_GW)
    r = client.post(f"/api/plans/{plan_id}/approve")

    assert r.status_code == 409
    (reason,) = r.json()["detail"]["reasons"]
    assert reason.startswith("FPL has not opened Gameweek 15 yet.")
    assert "Approve becomes possible" in reason
    assert not (tmp_path / "approvals.jsonl").exists()


def test_when_fresh_fpl_data_changes_the_review_rebuilds_its_plan(tmp_path):
    write_team(tmp_path)
    clock = [LIVE_TAKEN]
    source = Source(rolled_snapshot(owned_players(universe())))
    client = app(tmp_path, clock, source)
    plan = client.get("/api/review").json()["plan"]
    new_captain = plan["vice_captain"]["id"]
    edited = client.post(f"/api/plans/{plan['id']}/edit", json={"captain": new_captain})
    assert edited.status_code == 200

    clock[0] = AFTER_FINISH
    source.value = rolled_snapshot(owned_players(universe()), finished=True, taken=AFTER_FINISH)
    revalidated = client.post("/api/review/revalidate").json()

    assert revalidated["stale"] is True
    assert any(
        "Gameweek 14 has finished" in reason and "refresh" in reason
        for reason in revalidated["reasons"]
    )
    kept = client.get("/api/review").json()["plan"]
    assert kept["edited_by_owner"] is False


def test_approve_follows_what_fpl_allows_for_the_target_gameweek(tmp_path):
    write_team(tmp_path)
    clock = [LIVE_TAKEN]
    closed = rolled_snapshot(owned_players(universe()))
    for e in closed.bootstrap["events"]:
        if e["id"] == NEXT_GW:
            e["can_manage"] = False
    client = app(tmp_path, clock, Source(closed))

    body = client.get("/api/review").json()

    assert body["approval"]["allowed"] is False
    assert body["approval"]["reason"].startswith("FPL is not accepting changes for Gameweek 15")
    r = client.post(f"/api/plans/{body['plan']['id']}/approve")
    assert r.status_code == 409
    assert r.json()["detail"]["reasons"] == [body["approval"]["reason"]]
    assert not (tmp_path / "approvals.jsonl").exists()
