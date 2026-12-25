"""The review flow through the HTTP API: open, check, edit, approve. No FPL write anywhere."""

import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fpl_agent.api import create_app as app_factory
from fpl_agent.chips import ChipAdvice, ChipReport
from fpl_agent.plan import PlanRules
from fpl_agent.snapshot import SnapshotStore
from fpl_agent.workflow.preferences import ConvictionBet, Preferences
from fpl_agent.workflow.store import AgentStore, Run
from plan_helpers import GW, OWNED_IDS, fixtures, owned_players, player, snapshot, universe
from run_support import finish_run

STAR = player(99, 3, 4, ppg=9.0)  # a clearly better forward than any owned one
TEST_NOW = datetime(2026, 12, 4, 12, tzinfo=UTC)


def create_app(data_dir: Path, **kwargs):
    kwargs.setdefault("now", lambda: TEST_NOW)
    kwargs.setdefault("fetch_snapshot", lambda: SnapshotStore(data_dir).latest())
    return app_factory(data_dir, **kwargs)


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
    finish_run(tmp_path, SnapshotStore(tmp_path).latest(), lambda: TEST_NOW)
    return TestClient(create_app(tmp_path), base_url="http://localhost")


def open_review(client):
    r = client.get("/api/review")
    assert r.status_code == 200
    return r.json()


def recommend_chip(monkeypatch, name):
    advice = ChipAdvice(
        name=name,
        label=name.title(),
        action="play",
        gameweek=GW,
        reason="test recommendation",
        value=1.0,
        window_start=GW,
        window_stop=GW,
    )
    report = ChipReport((), (advice,), advice, ())
    monkeypatch.setattr("fpl_agent.review.service.advise", lambda *_args, **_kwargs: report)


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


def test_image_assets_serve_cached_files_without_network_access(tmp_path, monkeypatch):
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
    from fpl_agent.image_cache import ImageCache

    ImageCache._atomic_write(tmp_path / "images/players/123.png", ImageResponse.content)
    client = TestClient(create_app(tmp_path), base_url="http://localhost")
    first = client.get("/assets/players/123.png")
    second = client.get("/assets/players/123.png")

    assert first.content == second.content == ImageResponse.content
    assert requested == []


def test_uncached_image_returns_immediately_without_network_access(tmp_path, monkeypatch):
    requested = []
    monkeypatch.setattr("fpl_agent.image_cache.httpx.get", lambda *a, **k: requested.append(a))
    response = TestClient(create_app(tmp_path), base_url="http://localhost").get(
        "/assets/players/123.png"
    )
    assert response.status_code == 404
    assert requested == []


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


@pytest.mark.usefixtures("accepted_target")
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


def test_pitch_prices_distinguish_owned_players_and_transfer_targets(tmp_path):
    players = [
        dict(p, now_cost={10: 48, 67: 68}.get(p["id"], p["now_cost"]))
        for p in owned_players(universe()) + [STAR]
    ]
    write_data(tmp_path, players)
    team_path = tmp_path / "team.json"
    team = json.loads(team_path.read_text())
    for p in team["players"]:
        p["selling_price"] = {10: 45, 67: 65}.get(p["id"], p["selling_price"])
    team_path.write_text(json.dumps(team))
    client = TestClient(create_app(tmp_path), base_url="http://localhost")
    original = open_review(client)["plan"]

    edit = client.post(
        f"/api/plans/{original['id']}/edit", json={"transfer": {"out": 67, "in": 99}}
    )

    assert edit.status_code == 200, edit.text
    review = open_review(client)
    current = {p["id"]: p for p in review["current_team"]["xi"] + review["current_team"]["bench"]}
    proposed = {p["id"]: p for p in edit.json()["xi"] + edit.json()["bench"]}
    assert (current[67]["price"], current[67]["current_price"]) == (65, 68)
    assert 67 not in proposed
    for pitch in (current, proposed):
        assert (pitch[10]["price"], pitch[10]["current_price"]) == (45, 48)
    assert (proposed[99]["price"], proposed[99]["current_price"]) == (65, 65)
    assert 99 not in current
    assert edit.json()["bank_after"] == 0


def test_an_older_edited_approved_review_gets_current_prices_from_its_snapshot(tmp_path):
    players = [
        dict(p, now_cost={10: 48, 67: 68}.get(p["id"], p["now_cost"]))
        for p in owned_players(universe()) + [STAR]
    ]
    write_data(tmp_path, players)
    team_path = tmp_path / "team.json"
    team = json.loads(team_path.read_text())
    for p in team["players"]:
        p["selling_price"] = {10: 45, 67: 65}.get(p["id"], p["selling_price"])
    team_path.write_text(json.dumps(team))
    finish_run(tmp_path, SnapshotStore(tmp_path).latest(), lambda: TEST_NOW)
    client = TestClient(create_app(tmp_path), base_url="http://localhost")
    original = open_review(client)["plan"]
    edited = client.post(
        f"/api/plans/{original['id']}/edit", json={"transfer": {"out": 67, "in": 99}}
    ).json()
    approved = client.post(f"/api/plans/{edited['id']}/approve")
    assert approved.status_code == 200, approved.text
    complete = open_review(client)
    state_path = tmp_path / "review-state.json"
    state = json.loads(state_path.read_text())

    def strip(node):
        if isinstance(node, dict):
            node.pop("current_price", None)
            for value in node.values():
                strip(value)
        elif isinstance(node, list):
            for value in node:
                strip(value)

    for name in ("current_team", "plan"):
        strip(state["review"][name])
    state_path.write_text(json.dumps(state))

    restarted_client = TestClient(create_app(tmp_path), base_url="http://localhost")
    restarted = open_review(restarted_client)

    assert restarted["current_team"] == complete["current_team"]
    assert restarted["plan"] == complete["plan"]
    assert restarted["plan"]["id"] == edited["id"]
    assert restarted["plan"]["edited_by_owner"] is True
    cards = restarted["current_team"]["xi"] + restarted["current_team"]["bench"]
    assert {p["id"]: (p["price"], p["current_price"]) for p in cards}[67] == (65, 68)
    plan_cards = restarted["plan"]["xi"] + restarted["plan"]["bench"]
    assert {p["id"]: p["current_price"] for p in plan_cards}[99] == 65
    assert (
        restarted_client.post(f"/api/plans/{edited['id']}/edit", json={"undo": True}).status_code
        == 200
    )
    assert restarted_client.post(f"/api/plans/{original['id']}/approve").status_code == 200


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


def test_approval_goes_ahead_when_nothing_changed(client):
    plan_id = open_review(client)["plan"]["id"]
    assert client.post(f"/api/plans/{plan_id}/approve").status_code == 200


def refused_approval(client, plan_id):
    """Approval compares live FPL first; a difference refuses it and returns the recheck."""
    response = client.post(f"/api/plans/{plan_id}/approve")
    assert response.status_code == 409
    return response.json()["detail"]


@pytest.mark.usefixtures("accepted_target")
def test_approval_is_refused_when_a_target_price_rises(tmp_path):
    client = TestClient(create_app(tmp_path), base_url="http://localhost")
    write_data(tmp_path)
    plan_id = open_review(client)["plan"]["id"]
    risen = [
        dict(p, now_cost=p["now_cost"] + 5) if p["id"] == 99 else p
        for p in owned_players(universe()) + [STAR]
    ]
    write_data(tmp_path, risen)
    r = refused_approval(client, plan_id)

    assert r["valid"] is False and any("P99" in x and "price" in x for x in r["reasons"])
    assert r["plan_changed"] is True
    assert r["replacement"]["id"] != plan_id
    assert r["diff"]["before"]["id"] == plan_id
    assert r["diff"]["after"]["id"] == r["replacement"]["id"]
    schedule_state = json.loads((tmp_path / "schedule.json").read_text())[str(GW)]
    assert schedule_state["plan_changed"] is True


@pytest.mark.usefixtures("accepted_target")
def test_approval_refetches_data_at_the_boundary(tmp_path):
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

    result = refused_approval(client, plan_id)

    assert result["valid"] is False
    assert result["replacement"]["id"] != plan_id


@pytest.mark.parametrize(
    "change",
    [
        {"status": "a", "chance_of_playing_next_round": 100},  # an improvement
        {"chance_of_playing_next_round": 90},  # the chance alone
    ],
)
@pytest.mark.usefixtures("accepted_target")
def test_approval_shows_any_availability_change(tmp_path, change):
    players = owned_players(universe()) + [dict(STAR, status="d", chance_of_playing_next_round=50)]
    write_data(tmp_path, players)
    client = TestClient(create_app(tmp_path), base_url="http://localhost")
    plan_id = open_review(client)["plan"]["id"]
    write_data(tmp_path, [dict(p, **change) if p["id"] == 99 else p for p in players])

    result = refused_approval(client, plan_id)

    assert any("P99's availability changed" in reason for reason in result["reasons"])


@pytest.mark.usefixtures("accepted_target")
def test_approval_is_refused_when_a_player_in_the_plan_is_flagged(tmp_path):
    client = TestClient(create_app(tmp_path), base_url="http://localhost")
    write_data(tmp_path)
    plan_id = open_review(client)["plan"]["id"]
    hurt = [
        dict(p, status="i", chance_of_playing_next_round=0) if p["id"] == 99 else p
        for p in owned_players(universe()) + [STAR]
    ]
    write_data(tmp_path, hurt)
    r = refused_approval(client, plan_id)

    assert r["valid"] is False and any("P99" in x for x in r["reasons"])


@pytest.mark.usefixtures("accepted_target")
def test_approve_records_approval_and_returns_manual_checklist(client, tmp_path):
    body = open_review(client)
    plan = body["plan"]
    r = client.post(f"/api/plans/{plan['id']}/approve")
    assert r.status_code == 200
    out = r.json()
    assert out["phase"] == "approved" and out["plan_id"] == plan["id"]
    steps = out["checklist"]["steps"]
    assert steps[0]["text"].lower().startswith("open")
    assert any("P99" in s["text"] for s in steps)  # the transfer in
    assert any("captain" in s["text"].lower() for s in steps)
    assert out["checklist"]["fpl_url"] == "https://fantasy.premierleague.com/transfers"
    log = [json.loads(line) for line in (tmp_path / "approvals.jsonl").read_text().splitlines()]
    assert log[0]["plan_id"] == plan["id"] and log[0]["gameweek"] == GW


@pytest.mark.usefixtures("accepted_target")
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


@pytest.mark.usefixtures("accepted_target")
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
    assert new["projected_points"] == pytest.approx(
        plan["projected_points"] + other["projected_points"] - plan["captain"]["projected_points"],
        abs=0.03,
    )


def test_edit_captain_must_be_in_the_xi(client):
    plan = open_review(client)["plan"]
    r = client.post(f"/api/plans/{plan['id']}/edit", json={"captain": plan["bench"][0]["id"]})
    assert r.status_code == 422


@pytest.mark.usefixtures("accepted_target")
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


def test_review_offers_replacement_insights_for_every_player(client):
    body = open_review(client)
    insights = body["replacement_insights"]
    squad = body["plan"]["xi"][0]
    entry = insights[str(squad["id"])]
    assert set(entry) == {"projected_points", "form", "ownership", "fixtures"}
    assert entry["projected_points"] == squad["projected_points"]
    assert isinstance(entry["form"], float) and isinstance(entry["ownership"], float)
    assert len(entry["fixtures"]) <= 3
    assert all(set(f) == {"gameweek", "opponent", "home", "difficulty"} for f in entry["fixtures"])
    gameweeks = [f["gameweek"] for f in entry["fixtures"]]
    assert gameweeks == sorted(gameweeks)


def test_end_to_end_approval_flow(client, tmp_path):
    """Open, edit the captain, approve: the approved plan is the edited one."""
    first = open_review(client)["plan"]
    other = next(p for p in first["xi"] if p["id"] != first["captain"]["id"])
    edited = client.post(f"/api/plans/{first['id']}/edit", json={"captain": other["id"]}).json()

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


def test_manual_lineup_edit_swaps_exact_xi_and_bench_without_reoptimising(client, monkeypatch):
    def no_llm_call(*_args, **_kwargs):
        pytest.fail("manual edits must not invoke the explanation LLM")

    monkeypatch.setattr("fpl_agent.workflow.graph.explain_plan", no_llm_call)
    plan = open_review(client)["plan"]
    xi_player = next(
        p
        for p in plan["xi"]
        if p["position"] == plan["bench"][1]["position"] and p["id"] != plan["captain"]["id"]
    )
    xi_id, bench_id = xi_player["id"], plan["bench"][1]["id"]

    def no_optimiser(*_args, **_kwargs):
        pytest.fail("manual edits must not rerun the optimiser")

    monkeypatch.setattr("fpl_agent.review.service.make_plan", no_optimiser)
    response = client.post(
        f"/api/plans/{plan['id']}/edit", json={"lineup": {"out": xi_id, "in": bench_id}}
    )
    assert response.status_code == 200
    edited = response.json()
    assert {p["id"] for p in edited["xi"]} == ({p["id"] for p in plan["xi"]} - {xi_id}) | {bench_id}
    assert edited["transfers"] == plan["transfers"]
    assert edited["edited_by_owner"] is True
    assert edited["explanation_scope"] == "describes_agent_plan"
    assert edited["grounding_valid"] is True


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


@pytest.mark.usefixtures("accepted_target")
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


@pytest.mark.usefixtures("accepted_target")
def test_manual_transfer_putting_the_original_player_back_cancels_the_transfer(client):
    plan = open_review(client)["plan"]
    outgoing = plan["transfers"][0]["out"]["id"]
    incoming = plan["transfers"][0]["in"]["id"]
    response = client.post(
        f"/api/plans/{plan['id']}/edit", json={"transfer": {"out": incoming, "in": outgoing}}
    )
    assert response.status_code == 200, response.text
    assert response.json()["transfers"] == []
    assert response.json()["bank_after"] == 0


@pytest.mark.usefixtures("accepted_target")
def test_manual_transfer_can_cancel_a_sale_above_the_starting_budget(tmp_path):
    players = [
        dict(p, now_cost=245) if p["id"] == 10 else p for p in owned_players(universe()) + [STAR]
    ]
    write_data(tmp_path, players)
    team_path = tmp_path / "team.json"
    team = json.loads(team_path.read_text())
    next(p for p in team["players"] if p["id"] == 10)["selling_price"] = 230
    team_path.write_text(json.dumps(team))
    finish_run(tmp_path, SnapshotStore(tmp_path).latest(), lambda: TEST_NOW)
    client = TestClient(create_app(tmp_path), base_url="http://localhost")
    plan = open_review(client)["plan"]
    (transfer,) = plan["transfers"]

    response = client.post(
        f"/api/plans/{plan['id']}/edit",
        json={"transfer": {"out": transfer["in"]["id"], "in": transfer["out"]["id"]}},
    )

    assert response.status_code == 200, response.text
    assert response.json()["transfers"] == []
    assert response.json()["bank_after"] == 0


def test_manual_transfer_saves_a_plan_with_negative_bank_after(tmp_path):
    players = [dict(p, now_cost=120) if p["id"] == 78 else p for p in owned_players(universe())]
    write_data(tmp_path, players)
    finish_run(tmp_path, SnapshotStore(tmp_path).latest(), lambda: TEST_NOW)
    client = TestClient(create_app(tmp_path), base_url="http://localhost")
    plan = open_review(client)["plan"]
    response = client.post(
        f"/api/plans/{plan['id']}/edit", json={"transfer": {"out": 87, "in": 78}}
    )
    assert response.status_code == 200, response.text
    edited = response.json()
    assert edited["bank_after"] == -55
    assert edited["grounding_valid"] is True
    assert edited["transfers"][0]["in"]["id"] == 78
    assert open_review(client)["plan"] == edited
    reopened = TestClient(create_app(tmp_path), base_url="http://localhost")
    assert open_review(reopened)["plan"] == edited


@pytest.mark.parametrize(
    "price, bank_after, status", [(120, -55, 422), (65, 0, 200)], ids=["negative-bank", "zero-bank"]
)
def test_approval_checks_the_bank_after_a_manual_transfer(tmp_path, price, bank_after, status):
    players = [dict(p, now_cost=price) if p["id"] == 78 else p for p in owned_players(universe())]
    write_data(tmp_path, players)
    finish_run(tmp_path, SnapshotStore(tmp_path).latest(), lambda: TEST_NOW)
    client = TestClient(create_app(tmp_path), base_url="http://localhost")
    plan = open_review(client)["plan"]
    edit = client.post(f"/api/plans/{plan['id']}/edit", json={"transfer": {"out": 87, "in": 78}})
    assert edit.status_code == 200, edit.text
    edited = edit.json()
    assert edited["bank_after"] == bank_after

    approval = client.post(f"/api/plans/{edited['id']}/approve")

    assert approval.status_code == status, approval.text
    if bank_after < 0:
        detail = "£5.5m over budget: replace players to free at least £5.5m"
        assert approval.json()["detail"] == detail
        assert client.get("/api/apply").status_code == 404
        assert open_review(client)["plan"] == edited
    else:
        assert approval.json()["plan_id"] == edited["id"]
        assert client.get("/api/apply").json()["plan_id"] == edited["id"]


@pytest.mark.usefixtures("accepted_target")
def test_manual_transfer_rejects_four_from_one_club_without_mutating_plan(client):
    plan = open_review(client)["plan"]
    response = client.post(
        f"/api/plans/{plan['id']}/edit", json={"transfer": {"out": 77, "in": 38}}
    )
    assert response.status_code == 422
    assert "no more than 3 players" in response.json()["detail"]
    assert open_review(client)["plan"]["id"] == plan["id"]


def test_squad_size_validation_rejects_a_squad_with_a_missing_player(client):
    plan = open_review(client)["plan"]
    service = client.app.state.review
    record = service._record(plan["id"])
    squad = {*record.plan.starting_xi, *record.plan.bench}
    with pytest.raises(ValueError, match="squad must contain"):
        service._validate_squad(record, squad - {record.plan.bench[-1]})


@pytest.mark.usefixtures("accepted_target")
@pytest.mark.parametrize("bound", ["minimum", "maximum"])
def test_lineup_position_minimum_and_maximum_are_snapshot_checked(client, bound):
    service = client.app.state.review
    rules = PlanRules(accepted=frozenset({99}), buy_only_accepted=True)
    service._rules = lambda: rules
    service.invalidate()
    plan = open_review(client)["plan"]
    mid_count = sum(p["position"] == "MID" for p in plan["xi"])
    if bound == "minimum":
        service._rules = lambda: PlanRules(
            formation={3: (mid_count, mid_count)}, accepted=frozenset({99}), buy_only_accepted=True
        )
        service.invalidate()
        plan = open_review(client)["plan"]
        outgoing = next(p for p in plan["xi"] if p["position"] == "MID")
        incoming = next(p for p in plan["bench"] if p["position"] == "DEF")
    else:
        service._rules = lambda: PlanRules(
            formation={3: (mid_count, mid_count)}, accepted=frozenset({99}), buy_only_accepted=True
        )
        service.invalidate()
        plan = open_review(client)["plan"]
        outgoing = next(p for p in plan["xi"] if p["position"] == "DEF")
        incoming = next(p for p in plan["bench"] if p["position"] == "MID")
    response = client.post(
        f"/api/plans/{plan['id']}/edit",
        json={"lineup": {"out": outgoing["id"], "in": incoming["id"]}},
    )
    assert response.status_code == 422
    assert "position 3" in response.json()["detail"]
    assert open_review(client)["plan"]["id"] == plan["id"]


def test_lineup_validation_rejects_a_swap_that_removes_the_goalkeeper(client):
    plan = open_review(client)["plan"]
    goalkeeper = next(p for p in plan["xi"] if p["position"] == "GK")
    forward = next(p for p in plan["bench"] if p["position"] == "FWD")
    response = client.post(
        f"/api/plans/{plan['id']}/edit",
        json={"lineup": {"out": goalkeeper["id"], "in": forward["id"]}},
    )
    assert response.status_code == 422
    assert "exactly one goalkeeper" in response.json()["detail"]
    assert open_review(client)["plan"]["id"] == plan["id"]


@pytest.mark.parametrize("chip_name", ["wildcard", "freehit"])
def test_wildcard_and_free_hit_remove_transfer_hits_and_preserve_free_transfers(
    tmp_path, monkeypatch, chip_name
):
    write_data(tmp_path)
    team = json.loads((tmp_path / "team.json").read_text())
    team["free_transfers"] = 2
    (tmp_path / "team.json").write_text(json.dumps(team))
    recommend_chip(monkeypatch, chip_name)
    client = TestClient(create_app(tmp_path), base_url="http://localhost")
    plan = open_review(client)["plan"]
    outgoing = plan["transfers"][0]["in"]["id"]
    edited = client.post(
        f"/api/plans/{plan['id']}/edit", json={"transfer": {"out": outgoing, "in": 78}}
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["hits"] == 0
    assert edited.json()["hit_cost"] == 0
    assert edited.json()["free_transfers_used"] == 0
    assert edited.json()["free_transfers_next"] == 3


@pytest.mark.usefixtures("accepted_target")
def test_transfer_without_a_chip_charges_hit_cost_and_updates_net_gain(tmp_path, monkeypatch):
    write_data(tmp_path)
    team = json.loads((tmp_path / "team.json").read_text())
    team["free_transfers"] = 0
    (tmp_path / "team.json").write_text(json.dumps(team))
    monkeypatch.setattr(
        "fpl_agent.review.service.advise", lambda *_args, **_kwargs: ChipReport((), (), None, ())
    )
    client = TestClient(create_app(tmp_path), base_url="http://localhost")
    plan = open_review(client)["plan"]
    outgoing = plan["transfers"][0]["in"]["id"]
    edited = client.post(
        f"/api/plans/{plan['id']}/edit", json={"transfer": {"out": outgoing, "in": 78}}
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["hits"] == 1
    assert edited.json()["hit_cost"] == 4
    assert edited.json()["free_transfers_next"] == 1
    assert edited.json()["net_gain"] == pytest.approx(
        edited.json()["projected_points"] - edited.json()["keep_points"] - 4
    )


def test_bench_boost_projection_counts_every_bench_player_after_a_lineup_edit(client, monkeypatch):
    recommend_chip(monkeypatch, "bboost")
    plan = open_review(client)["plan"]
    assert plan["chip"] == "bboost"
    xi_player = next(
        p
        for p in plan["xi"]
        if p["position"] == plan["bench"][1]["position"] and p["id"] != plan["captain"]["id"]
    )
    edited = client.post(
        f"/api/plans/{plan['id']}/edit",
        json={"lineup": {"out": xi_player["id"], "in": plan["bench"][1]["id"]}},
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["projected_points"] == pytest.approx(plan["projected_points"], abs=0.03)


def test_manual_transfer_overriding_conviction_lock_names_it_without_changing_bet(tmp_path):
    write_data(tmp_path)
    store = AgentStore(tmp_path / "agent.db")
    prefs = Preferences(conviction_bets=(ConvictionBet(player_id=10, kind="lock"),))
    store.save_preferences(prefs)
    client = TestClient(create_app(tmp_path), base_url="http://localhost")
    plan = open_review(client)["plan"]

    response = client.post(
        f"/api/plans/{plan['id']}/edit", json={"transfer": {"out": 10, "in": 80}}
    )

    assert response.status_code == 200, response.text
    assert any(
        "Conviction bet Lock" in warning and "P10" in warning
        for warning in response.json()["warnings"]
    )
    assert store.load_preferences() == prefs


@pytest.mark.usefixtures("accepted_target")
def test_manual_transfer_overriding_swipe_ban_names_it_without_changing_swipe(tmp_path):
    write_data(tmp_path)
    store = AgentStore(tmp_path / "agent.db")
    run = Run(
        run_id="swipe-source",
        status="done",
        started_at="2026-12-04T00:00:00+00:00",
        gameweek=GW,
        rules={
            "locks": [],
            "bans": [78],
            "formation": {},
            "horizon": 5,
            "risk_aversion": 0,
            "hit_margin": 3,
            "max_hits": 1,
            "free_transfer_value": 1,
        },
        swipes=[{"player_id": 78, "kind": "reject"}],
    )
    store.save_run(run)
    client = TestClient(create_app(tmp_path), base_url="http://localhost")
    plan = open_review(client)["plan"]
    outgoing = plan["transfers"][0]["in"]["id"]

    response = client.post(
        f"/api/plans/{plan['id']}/edit", json={"transfer": {"out": outgoing, "in": 78}}
    )

    assert response.status_code == 200, response.text
    assert any(
        "Swipe Reject (Ban)" in warning and "P78" in warning
        for warning in response.json()["warnings"]
    )
    assert store.latest_run().swipes == [{"player_id": 78, "kind": "reject"}]


def test_manual_plan_edits_survive_backend_restart(tmp_path):
    write_data(tmp_path)
    first_app = TestClient(create_app(tmp_path), base_url="http://localhost")
    original = open_review(first_app)["plan"]
    incoming = original["xi"][0]["id"]

    edited = first_app.post(f"/api/plans/{original['id']}/edit", json={"captain": incoming}).json()

    restarted = TestClient(create_app(tmp_path), base_url="http://localhost")
    restored = open_review(restarted)["plan"]

    assert restored["captain"]["id"] == incoming
    assert restored["edited_by_owner"] is True
    undone = restarted.post(f"/api/plans/{edited['id']}/edit", json={"undo": True})
    assert undone.status_code == 200
    assert undone.json()["captain"]["id"] == original["captain"]["id"]


@pytest.mark.usefixtures("accepted_target")
def test_app_load_rebuilds_the_review_from_new_current_fpl_data(tmp_path):
    write_data(tmp_path)
    client = TestClient(create_app(tmp_path), base_url="http://localhost")
    original = open_review(client)["plan"]
    incoming = original["xi"][0]["id"]
    edited = client.post(f"/api/plans/{original['id']}/edit", json={"captain": incoming}).json()

    newer = snapshot(owned_players(universe()) + [STAR], fixtures())
    newer = type(newer)(newer.gameweek, newer.taken_at + timedelta(seconds=1), newer.responses)
    SnapshotStore(tmp_path).save(newer)
    result = client.post("/api/review/revalidate").json()

    assert result["stale"] is True
    assert any("Snapshot has changed" in reason for reason in result["reasons"])
    refreshed = open_review(client)["plan"]
    assert refreshed["id"] != edited["id"]
    assert refreshed["edited_by_owner"] is False


def test_a_new_run_replaces_the_persisted_review_plan(tmp_path):
    write_data(tmp_path)
    client = TestClient(create_app(tmp_path), base_url="http://localhost")
    first = open_review(client)["plan"]
    service = client.app.state.review
    service._rules = lambda: PlanRules(horizon=2)
    client.app.state.workflow.store.save_run(
        Run(run_id="new-run", status="done", started_at="2026-12-05T12:00:00+00:00")
    )

    refreshed = open_review(client)["plan"]

    assert refreshed["horizon"] == 2
    assert refreshed["id"] != first["id"]


def test_concurrent_review_state_saves_do_not_race_on_a_shared_temp_file(tmp_path, monkeypatch):
    write_data(tmp_path)
    client = TestClient(create_app(tmp_path), base_url="http://localhost")
    open_review(client)
    service = client.app.state.review

    original_write_text = Path.write_text

    def overlapping_write(path, *args, **kwargs):
        result = original_write_text(path, *args, **kwargs)
        if path == tmp_path / "review-state.tmp":
            time.sleep(0.02)
        return result

    monkeypatch.setattr(Path, "write_text", overlapping_write)
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(service._save_state) for _ in range(8)]
        for future in futures:
            future.result()

    assert json.loads((tmp_path / "review-state.json").read_text())["review"]


def test_a_cold_review_is_saved_once_and_reopens_from_the_saved_state(client, monkeypatch):
    """The saved review carries its Snapshot; writing it twice per cold open was most of the
    cold Review time on real data (#182)."""
    import fpl_agent.review.service as service

    writes: list[str] = []
    replace = service.os.replace

    def counting_replace(source, target):
        writes.append(Path(target).name)
        return replace(source, target)

    monkeypatch.setattr(service.os, "replace", counting_replace)
    body = open_review(client)

    assert writes == ["review-state.json"]
    reopened = TestClient(create_app(client.app.state.data_dir), base_url="http://localhost")
    monkeypatch.setattr("fpl_agent.review.service.make_plan", _no_recompute)
    assert open_review(reopened) == body


def test_a_review_saved_without_derived_fields_is_filled_once_from_its_own_snapshot(
    client, tmp_path, monkeypatch
):
    """A state written by an older version lacks newer view fields; they are added from the
    record's own Snapshot, keeping the owner's edits and Approval, and stored (not per read)."""
    plan = open_review(client)["plan"]
    incoming = plan["xi"][0]["id"]
    edited = client.post(f"/api/plans/{plan['id']}/edit", json={"captain": incoming}).json()
    assert client.post(f"/api/plans/{edited['id']}/approve").status_code == 200
    complete = open_review(client)
    path = tmp_path / "review-state.json"
    doc = json.loads(path.read_text())
    del doc["review"]["replacement_insights"]
    path.write_text(json.dumps(doc))

    monkeypatch.setattr("fpl_agent.review.service.make_plan", _no_recompute)
    reopened = TestClient(create_app(tmp_path), base_url="http://localhost")
    body = open_review(reopened)

    assert body["replacement_insights"] == complete["replacement_insights"]
    assert body["replacement_insights"][str(incoming)]["fixtures"]
    assert body["plan"] == complete["plan"]
    assert body["plan"]["id"] == edited["id"] and body["plan"]["edited_by_owner"] is True
    assert body["plan"]["captain"]["id"] == incoming
    assert reopened.post(f"/api/plans/{edited['id']}/edit", json={"undo": True}).status_code == 200
    assert "replacement_insights" in json.loads(path.read_text())["review"]
    # Stored: later opens do not compute it again.
    monkeypatch.setattr("fpl_agent.review.service.replacement_insights", _no_recompute)
    assert "replacement_insights" in open_review(
        TestClient(create_app(tmp_path), base_url="http://localhost")
    )


def test_a_backfill_can_fill_a_field_on_the_plans_players_without_changing_the_plan_id(
    client, tmp_path, monkeypatch
):
    import fpl_agent.review.service as service

    plan_id = open_review(client)["plan"]["id"]
    step = service.Backfill(
        lambda review: "tag" not in review["plan"]["xi"][0],
        lambda review, sq: [p.__setitem__("tag", len(sq.players)) for p in review["plan"]["xi"]],
    )
    monkeypatch.setattr(service, "BACKFILLS", [*service.BACKFILLS, step])

    body = open_review(TestClient(create_app(tmp_path), base_url="http://localhost"))

    assert body["plan"]["id"] == plan_id
    assert all(p["tag"] for p in body["plan"]["xi"])


def _no_recompute(*_args, **_kwargs):
    raise AssertionError("a saved review reopens without recomputing the Plan")


def test_there_is_no_separate_plan_check_endpoint(client):
    """Confirm approval makes the live comparison (#178); the unused check was removed (#182)."""
    plan_id = open_review(client)["plan"]["id"]

    assert client.post(f"/api/plans/{plan_id}/check").status_code in (404, 405)


# ---- an accepted player the live refetch rules out is dropped with a notice (#196, A5) ----------


def accepted_star_review(tmp_path):
    write_data(tmp_path)
    finish_run(tmp_path, SnapshotStore(tmp_path).latest(), lambda: TEST_NOW)
    client = TestClient(create_app(tmp_path), base_url="http://localhost")
    client.app.state.review._rules = lambda: PlanRules(
        buy_only_accepted=True, accepted=frozenset({99})
    )
    plan = open_review(client)["plan"]
    assert [t["in"]["id"] for t in plan["transfers"]] == [99]
    return client, plan["id"]


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"status": "i", "chance_of_playing_next_round": 0}, "injured, suspended or doubtful"),
        ({"now_cost": STAR["now_cost"] + 5}, "more than you can afford"),
    ],
)
def test_an_accepted_player_who_becomes_unbuyable_is_dropped_with_a_notice(tmp_path, change, why):
    client, plan_id = accepted_star_review(tmp_path)
    write_data(tmp_path, owned_players(universe()) + [dict(STAR, **change)])

    result = refused_approval(client, plan_id)

    notice = next(r for r in result["reasons"] if "was dropped from your accepted players" in r)
    assert notice.startswith("P99 ") and why in notice
    assert result["plan_changed"] is True
    assert result["replacement"]["transfers"] == []
    assert any("P99 was dropped" in c for c in open_review(client)["plan"]["changes"])


def test_the_plan_is_rechecked_without_the_dropped_player_and_then_approves(tmp_path):
    client, plan_id = accepted_star_review(tmp_path)
    write_data(
        tmp_path,
        owned_players(universe()) + [dict(STAR, status="i", chance_of_playing_next_round=0)],
    )
    replacement = refused_approval(client, plan_id)["replacement"]["id"]

    assert client.post(f"/api/plans/{replacement}/approve").status_code == 200


def test_an_accepted_player_who_stays_buyable_gives_no_notice(tmp_path):
    client, plan_id = accepted_star_review(tmp_path)

    response = client.post(f"/api/plans/{plan_id}/approve")

    assert response.status_code == 200
