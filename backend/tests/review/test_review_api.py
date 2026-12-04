"""The review flow through the HTTP API: open, check, edit, approve. No FPL write anywhere."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fpl_agent.api import create_app
from fpl_agent.applier import ApplyOutcome
from fpl_agent.snapshot import SnapshotStore
from plan_helpers import GW, OWNED_IDS, fixtures, owned_players, player, snapshot, universe

STAR = player(99, 3, 4, ppg=9.0)  # a clearly better forward than any owned one


def write_data(tmp_path, players=None, fix=None, *, captain=10):
    players = players if players is not None else owned_players(universe()) + [STAR]
    SnapshotStore(tmp_path).save(snapshot(players, fix))
    by_id = {p["id"]: p for p in players}
    team = {
        "bank": 0,
        "free_transfers": 1,
        "captain": captain,
        "vice_captain": 20,
        "players": [{"id": i, "selling_price": by_id[i]["now_cost"]} for i in OWNED_IDS],
    }
    (tmp_path / "team.json").write_text(json.dumps(team))


@pytest.fixture
def client(tmp_path):
    write_data(tmp_path)
    return TestClient(create_app(tmp_path), base_url="http://localhost")


def open_review(client):
    r = client.get("/api/review")
    assert r.status_code == 200
    return r.json()


def test_review_shows_current_team_on_a_pitch(client):
    body = open_review(client)
    team = body["current_team"]
    assert body["gameweek"] == GW
    assert len(team["xi"]) == 11 and len(team["bench"]) == 4
    assert {p["id"] for p in team["xi"] + team["bench"]} == set(OWNED_IDS)
    first = team["xi"][0]
    for key in ("name", "position", "price", "status", "chance", "projected_points", "club"):
        assert key in first
    assert team["captain"] == 10 and team["vice_captain"] == 20
    assert team["bank"] == 0
    assert body["dry_run"] is True
    assert body["transfers_write_verified"] is False


def test_image_assets_are_fetched_once_then_served_from_the_local_cache(tmp_path, monkeypatch):
    class ImageResponse:
        status_code = 200
        content = (Path(__file__).parents[1] / "fixtures" / "tiny.png").read_bytes()
        headers = {"content-type": "image/png"}

        @staticmethod
        def raise_for_status():
            return None

    requested = []

    def fetch(url, **_kwargs):
        requested.append(url)
        return ImageResponse()

    monkeypatch.setattr("fpl_agent.image_cache.httpx.get", fetch)
    client = TestClient(create_app(tmp_path), base_url="http://localhost")
    first = client.get("/assets/players/123.png")
    second = client.get("/assets/players/123.png")

    assert first.content == second.content == ImageResponse.content
    assert len(requested) == 1
    assert requested[0].startswith("https://resources.premierleague.com/")


def test_availability_flags_come_from_fpl_status(tmp_path):
    players = owned_players(universe())
    for p in players:
        if p["id"] == 11:
            p.update(status="d", chance_of_playing_next_round=50, news="Knock")
    write_data(tmp_path, players)
    body = open_review(TestClient(create_app(tmp_path), base_url="http://localhost"))
    flagged = {p["id"]: p for p in body["current_team"]["xi"] + body["current_team"]["bench"]}[11]
    assert flagged["status"] == "d" and flagged["chance"] == 50 and flagged["news"] == "Knock"


def test_fixture_grid_marks_blank_and_double_gameweeks(tmp_path):
    fix = fixtures(doubles={1: [GW + 1]}, blanks={3: [GW + 2]})
    write_data(tmp_path, fix=fix)
    body = open_review(TestClient(create_app(tmp_path), base_url="http://localhost"))
    grid = body["fixture_grid"]
    assert grid["gameweeks"] == [GW, GW + 1, GW + 2, GW + 3, GW + 4]
    rows = {r["team_id"]: r for r in grid["rows"]}
    assert rows[1]["cells"][1]["kind"] == "double" and len(rows[1]["cells"][1]["fixtures"]) == 2
    assert rows[3]["cells"][2]["kind"] == "blank" and rows[3]["cells"][2]["fixtures"] == []
    one = rows[1]["cells"][0]["fixtures"][0]
    assert {"opponent", "home", "difficulty"} <= one.keys()


def test_plan_diff_has_transfers_prices_bank_hit_and_comparison(client):
    plan = open_review(client)["plan"]
    assert plan["transfers"], "the star forward should be bought"
    t = plan["transfers"][0]
    assert t["in"]["id"] == 99 and {"name", "price"} <= t["in"].keys() and "price" in t["out"]
    assert plan["bank_after"] >= 0
    assert plan["hit_cost"] == 0
    assert plan["captain"] and plan["vice_captain"]
    assert len(plan["xi"]) == 11 and len(plan["bench"]) == 4
    assert plan["projected_points"] > plan["keep_points"]
    assert plan["id"]


def test_edit_can_choose_a_different_starting_xi_vice_captain(client):
    opened = open_review(client)
    plan = opened["plan"]
    vice = next(
        p["id"]
        for p in plan["xi"]
        if p["id"] not in {plan["captain"]["id"], plan["vice_captain"]["id"]}
    )

    response = client.post(f"/api/plans/{plan['id']}/edit", json={"vice_captain": vice})

    assert response.status_code == 200
    assert response.json()["vice_captain"]["id"] == vice


def test_check_is_valid_when_nothing_changed(client):
    plan_id = open_review(client)["plan"]["id"]
    r = client.post(f"/api/plans/{plan_id}/check")
    assert r.status_code == 200 and r.json() == {"valid": True, "reasons": []}


def test_check_fails_when_a_target_price_rises(tmp_path):
    client = TestClient(create_app(tmp_path), base_url="http://localhost")
    write_data(tmp_path)
    plan_id = open_review(client)["plan"]["id"]
    risen = [
        dict(p, now_cost=p["now_cost"] + 5) if p["id"] == 99 else p
        for p in owned_players(universe()) + [STAR]
    ]
    write_data(tmp_path, risen)
    r = client.post(f"/api/plans/{plan_id}/check").json()
    assert r["valid"] is False and any("P99" in x and "price" in x for x in r["reasons"])
    assert r["plan_changed"] is True
    assert r["replacement"]["id"] != plan_id
    assert r["diff"]["before"]["id"] == plan_id
    assert r["diff"]["after"]["id"] == r["replacement"]["id"]
    schedule_state = json.loads((tmp_path / "schedule.json").read_text())[str(GW)]
    assert schedule_state["plan_changed"] is True


def test_check_refetches_data_at_the_boundary(tmp_path):
    write_data(tmp_path)
    current = [snapshot(owned_players(universe()) + [STAR])]
    client = TestClient(
        create_app(tmp_path, fetch_snapshot=lambda: current[0]), base_url="http://localhost"
    )
    plan_id = open_review(client)["plan"]["id"]
    changed = [
        dict(p, now_cost=p["now_cost"] + 5) if p["id"] == 99 else p
        for p in owned_players(universe()) + [STAR]
    ]
    current[0] = snapshot(changed)

    result = client.post(f"/api/plans/{plan_id}/check").json()

    assert result["valid"] is False
    assert result["replacement"]["id"] != plan_id


def test_check_does_not_stale_a_plan_when_availability_improves(tmp_path):
    players = owned_players(universe()) + [dict(STAR, status="d", chance_of_playing_next_round=50)]
    write_data(tmp_path, players)
    client = TestClient(create_app(tmp_path), base_url="http://localhost")
    plan_id = open_review(client)["plan"]["id"]
    improved = [
        dict(p, status="a", chance_of_playing_next_round=100) if p["id"] == 99 else p
        for p in players
    ]
    write_data(tmp_path, improved)

    result = client.post(f"/api/plans/{plan_id}/check").json()

    assert result == {"valid": True, "reasons": []}


def test_check_ignores_chance_only_change_when_status_is_unchanged(tmp_path):
    players = owned_players(universe()) + [dict(STAR, status="d", chance_of_playing_next_round=50)]
    write_data(tmp_path, players)
    client = TestClient(create_app(tmp_path), base_url="http://localhost")
    plan_id = open_review(client)["plan"]["id"]
    changed_chance = [
        dict(p, chance_of_playing_next_round=90) if p["id"] == 99 else p for p in players
    ]
    write_data(tmp_path, changed_chance)

    result = client.post(f"/api/plans/{plan_id}/check").json()

    assert result == {"valid": True, "reasons": []}


def test_check_fails_when_a_player_in_the_plan_is_flagged(tmp_path):
    client = TestClient(create_app(tmp_path), base_url="http://localhost")
    write_data(tmp_path)
    plan_id = open_review(client)["plan"]["id"]
    hurt = [
        dict(p, status="i", chance_of_playing_next_round=0) if p["id"] == 99 else p
        for p in owned_players(universe()) + [STAR]
    ]
    write_data(tmp_path, hurt)
    r = client.post(f"/api/plans/{plan_id}/check").json()
    assert r["valid"] is False and any("P99" in x for x in r["reasons"])


def test_approve_records_approval_and_returns_manual_checklist(client, tmp_path):
    body = open_review(client)
    plan = body["plan"]
    r = client.post(f"/api/plans/{plan['id']}/approve")
    assert r.status_code == 200
    out = r.json()
    assert out["approved"] is True
    steps = out["checklist"]["steps"]
    assert steps[0]["text"].lower().startswith("open")
    assert any("P99" in s["text"] for s in steps)  # the transfer in
    assert any("captain" in s["text"].lower() for s in steps)
    assert out["checklist"]["fpl_url"] == "https://fantasy.premierleague.com/transfers"
    log = [json.loads(line) for line in (tmp_path / "approvals.jsonl").read_text().splitlines()]
    assert log[0]["plan_id"] == plan["id"] and log[0]["gameweek"] == GW


def test_approve_refuses_a_stale_plan_and_records_nothing(tmp_path):
    client = TestClient(create_app(tmp_path), base_url="http://localhost")
    write_data(tmp_path)
    plan_id = open_review(client)["plan"]["id"]
    risen = [
        dict(p, now_cost=p["now_cost"] + 5) if p["id"] == 99 else p
        for p in owned_players(universe()) + [STAR]
    ]
    write_data(tmp_path, risen)
    r = client.post(f"/api/plans/{plan_id}/approve")
    assert r.status_code == 409 and r.json()["detail"]["reasons"]
    assert not (tmp_path / "approvals.jsonl").exists()


def test_approve_unknown_plan_is_404(client):
    assert client.post("/api/plans/nope/approve").status_code == 404


def test_apply_failure_is_returned_with_manual_checklist_and_event(tmp_path):
    class FailingApplier:
        def apply(self, _plan, *, team, chip=None):
            return ApplyOutcome(False, "FPL read-back differs from the approved Plan.")

    write_data(tmp_path)
    client = TestClient(
        create_app(tmp_path, plan_applier=FailingApplier()),
        base_url="http://localhost",  # type: ignore[arg-type]
    )
    plan_id = open_review(client)["plan"]["id"]

    response = client.post(f"/api/plans/{plan_id}/approve")

    assert response.status_code == 200
    body = response.json()
    assert body["apply"]["success"] is False
    assert "read-back" in body["checklist"]["apply"]["message"]
    assert body["checklist"]["fpl_url"] == "https://fantasy.premierleague.com/transfers"
    event = json.loads((tmp_path / "apply-events.jsonl").read_text().splitlines()[0])
    assert event["success"] is False and event["gameweek"] == GW


def test_edit_swap_bans_the_player_out_and_locks_the_player_in(client):
    plan = open_review(client)["plan"]
    squad = {p["id"] for p in plan["xi"] + plan["bench"]}
    out_id = plan["bench"][0]["id"]
    in_id = 31 if 31 not in squad else 32
    r = client.post(f"/api/plans/{plan['id']}/edit", json={"swap": {"out": out_id, "in": in_id}})
    assert r.status_code == 200
    new_squad = {p["id"] for p in r.json()["xi"] + r.json()["bench"]}
    assert in_id in new_squad and out_id not in new_squad
    assert r.json()["id"] != plan["id"]


def test_edit_rejects_a_swap_that_cannot_hold(client):
    plan = open_review(client)["plan"]
    r = client.post(f"/api/plans/{plan['id']}/edit", json={"swap": {"out": 424242, "in": 31}})
    assert r.status_code == 422


def test_edit_captain_changes_captain_and_projection(client):
    plan = open_review(client)["plan"]
    other = next(p for p in plan["xi"] if p["id"] != plan["captain"]["id"])
    r = client.post(f"/api/plans/{plan['id']}/edit", json={"captain": other["id"]})
    assert r.status_code == 200
    new = r.json()
    assert new["captain"]["id"] == other["id"]
    assert new["vice_captain"]["id"] != other["id"]
    assert new["projected_points"] <= plan["projected_points"] + 1e-9


def test_edit_captain_must_be_in_the_xi(client):
    plan = open_review(client)["plan"]
    r = client.post(f"/api/plans/{plan['id']}/edit", json={"captain": plan["bench"][0]["id"]})
    assert r.status_code == 422


def test_warnings_cover_benched_lock_doubtful_and_fallback(tmp_path):
    players = owned_players(universe()) + [STAR]
    for p in players:
        if p["id"] == 99:
            p.update(status="d", chance_of_playing_next_round=75)
    write_data(tmp_path, players)
    app = create_app(tmp_path, fallbacks=["explanation fell back to a plain summary"])
    plan = TestClient(app, base_url="http://localhost").get("/api/review").json()["plan"]
    text = " | ".join(w for w in plan["warnings"])
    assert "fallback" in text.lower() or "plain summary" in text
    assert any("doubtful" in w.lower() and "P99" in w for w in plan["warnings"])


def test_non_local_host_is_refused(tmp_path):
    write_data(tmp_path)
    c = TestClient(create_app(tmp_path), base_url="http://evil.example")
    assert c.get("/api/review").status_code == 400


def test_no_snapshot_gives_a_clear_503(tmp_path):
    c = TestClient(create_app(tmp_path), base_url="http://localhost")
    assert c.get("/api/review").status_code == 503


def test_review_offers_swap_candidates_outside_the_squad(client):
    body = open_review(client)
    cands = body["swap_candidates"]
    assert 0 < len(cands) <= 40
    assert {c["position"] for c in cands} == {"GK", "DEF", "MID", "FWD"}
    assert all("price" in c and "horizon_points" in c for c in cands)


def test_end_to_end_approval_flow(client, tmp_path):
    """Open, edit the captain, check, approve: the approved plan is the edited one."""
    first = open_review(client)["plan"]
    other = next(p for p in first["xi"] if p["id"] != first["captain"]["id"])
    edited = client.post(f"/api/plans/{first['id']}/edit", json={"captain": other["id"]}).json()
    assert client.post(f"/api/plans/{edited['id']}/check").json()["valid"] is True
    out = client.post(f"/api/plans/{edited['id']}/approve").json()
    assert any(other["name"] in s["text"] for s in out["checklist"]["steps"])
    log = json.loads((tmp_path / "approvals.jsonl").read_text().splitlines()[0])
    assert log["captain"] == other["id"]
    # approving twice does not record twice
    client.post(f"/api/plans/{edited['id']}/approve")
    assert len((tmp_path / "approvals.jsonl").read_text().splitlines()) == 1


def test_review_includes_api_lineup_limits_and_player_squad_roles(client):
    body = open_review(client)
    plan = body["plan"]
    assert "lineup_limits" in plan
    assert all(p["squad_role"] in {"xi", "bench"} for p in plan["xi"] + plan["bench"])
    assert all(
        p["squad_role"]
        == (
            "xi"
            if p["id"] in {x["id"] for x in plan["xi"]}
            else "bench"
            if p["id"] in {x["id"] for x in plan["bench"]}
            else "outside"
        )
        for p in body["swap_candidates"]
    )


def test_manual_lineup_edit_swaps_exact_xi_and_bench_without_reoptimising(client):
    plan = open_review(client)["plan"]
    xi_player = next(p for p in plan["xi"] if p["position"] == plan["bench"][1]["position"])
    xi_id, bench_id = xi_player["id"], plan["bench"][1]["id"]
    response = client.post(
        f"/api/plans/{plan['id']}/edit", json={"lineup": {"out": xi_id, "in": bench_id}}
    )
    assert response.status_code == 200
    edited = response.json()
    assert {p["id"] for p in edited["xi"]} == ({p["id"] for p in plan["xi"]} - {xi_id}) | {bench_id}
    assert edited["transfers"] == plan["transfers"]
    assert edited["edited_by_owner"] is True


def test_manual_undo_restores_plan_before_last_edit(client):
    plan = open_review(client)["plan"]
    cap = plan["xi"][0]["id"]
    changed = client.post(f"/api/plans/{plan['id']}/edit", json={"captain": cap}).json()
    undone = client.post(f"/api/plans/{changed['id']}/edit", json={"undo": True})
    assert undone.status_code == 200
    assert undone.json()["id"] == plan["id"]
    assert undone.json()["captain"]["id"] == plan["captain"]["id"]


def test_manual_reset_restores_the_original_proposal(client):
    plan = open_review(client)["plan"]
    cap = next(p["id"] for p in plan["xi"] if p["id"] != plan["captain"]["id"])
    changed = client.post(f"/api/plans/{plan['id']}/edit", json={"captain": cap}).json()
    reset = client.post(f"/api/plans/{changed['id']}/edit", json={"reset": True})
    assert reset.status_code == 200
    assert reset.json()["id"] == plan["id"]
    assert reset.json()["edited_by_owner"] is False


def test_manual_bench_reorder_keeps_the_goalkeeper_first(client):
    plan = open_review(client)["plan"]
    bench = [p["id"] for p in plan["bench"]]
    reordered = [bench[0], *reversed(bench[1:])]
    response = client.post(f"/api/plans/{plan['id']}/edit", json={"bench": reordered})
    assert response.status_code == 200
    assert [p["id"] for p in response.json()["bench"]] == reordered
    invalid = client.post(f"/api/plans/{plan['id']}/edit", json={"bench": list(reversed(bench))})
    assert invalid.status_code == 422
    assert "goalkeeper" in invalid.json()["detail"]


def test_manual_transfer_replaces_the_existing_incoming_without_reoptimising(client):
    plan = open_review(client)["plan"]
    incoming = plan["transfers"][0]["in"]["id"]
    replacement = 78
    response = client.post(
        f"/api/plans/{plan['id']}/edit", json={"transfer": {"out": incoming, "in": replacement}}
    )
    assert response.status_code == 200, response.text
    edited = response.json()
    assert len(edited["transfers"]) == 1
    assert edited["transfers"][0]["in"]["id"] == replacement
    assert {p["id"] for p in edited["xi"]} == ({p["id"] for p in plan["xi"]} - {incoming}) | {
        replacement
    }
    assert edited["bench"] == plan["bench"]


def test_manual_transfer_rejects_unaffordable_move_without_mutating_plan(tmp_path):
    players = [dict(p, now_cost=120) if p["id"] == 78 else p for p in owned_players(universe())]
    write_data(tmp_path, players)
    client = TestClient(create_app(tmp_path), base_url="http://localhost")
    plan = open_review(client)["plan"]
    response = client.post(
        f"/api/plans/{plan['id']}/edit", json={"transfer": {"out": 87, "in": 78}}
    )
    assert response.status_code == 422
    assert "unaffordable" in response.json()["detail"]
    assert client.post(f"/api/plans/{plan['id']}/check").json()["valid"] is True
