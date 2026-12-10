"""The next Gameweek's Run waits for its prior Retrospective when applicable."""

import json
import time

import pytest
from fastapi.testclient import TestClient
from retro_support import ENTRY, GW, final_gameweek, save_run

from fpl_agent.api import create_app
from fpl_agent.applier import FplAccountReader, MissingCredentials, PlanApplier
from fpl_agent.retro import RetrospectiveService
from fpl_agent.workflow.lessons import LessonEvidence
from fpl_agent.workflow.service import team_file
from fpl_agent.workflow.store import AgentStore
from plan_helpers import TAKEN, snapshot, team
from review.test_approval_apply import FakeAccount, players, write_data


@pytest.fixture(autouse=True)
def no_odds_service(tmp_path, monkeypatch):
    monkeypatch.setenv("FPL_ODDS_API_KEY_FILE", str(tmp_path / "unused-odds-key"))


class EmptyTokenStore:
    def get(self):
        raise MissingCredentials("Test uses team.json")

    def set(self, _token):
        raise AssertionError("Test must not persist credentials")


def planning_client(tmp_path, make_client, routes, *, roster=None, **app_options):
    (tmp_path / "team.json").write_text(
        json.dumps(
            {
                "bank": 0,
                "free_transfers": 1,
                "players": [
                    {"id": p.player_id, "selling_price": p.selling_price} for p in team().players
                ],
            }
        )
    )

    def fetch_snapshot():
        current = snapshot(roster)
        for event in current.bootstrap["events"]:
            for result in routes["/api/bootstrap-static/"]["events"]:
                if result["id"] == event["id"]:
                    event.update(result)
        return current

    app = create_app(
        tmp_path,
        frontend_dist=None,
        account_reader=FplAccountReader(EmptyTokenStore()),
        run_team=team_file(tmp_path / "team.json"),
        fetch_snapshot=fetch_snapshot,
        router_factory=lambda: None,
        now=lambda: TAKEN,
        retrospectives=RetrospectiveService(
            tmp_path, client=make_client(cache_ttl_s=0), entry_id=ENTRY
        ),
        **app_options,
    )
    return TestClient(app, base_url="http://localhost")


def test_final_results_pause_next_gameweek_and_trigger_the_existing_retrospective(
    tmp_path, make_client, routes
):
    final_gameweek(routes)
    save_run(tmp_path)
    api = planning_client(tmp_path, make_client, routes)
    run = start_waiting_run(api)

    assert run["stage"] == "prior_retrospective"
    assert run["prior_retrospective_gameweek"] == GW
    assert run["stages"]["data"] == "done"
    assert run["stages"]["strategy"] == "pending"
    assert wait_for_report(api)["gameweek"] == GW


def test_review_gate_requires_an_explicit_done_or_acknowledged_bypass(
    tmp_path, make_client, routes
):
    final_gameweek(routes)
    save_run(tmp_path)
    api = planning_client(tmp_path, make_client, routes)
    run = start_waiting_run(api)
    url = f"/api/runs/{run['run_id']}"
    gate = f"{url}/prior-retrospective"
    assert api.post(f"{url}/strategy", json={}).status_code == 409
    assert api.post(gate, json={"action": "reviewed"}).status_code == 409
    assert api.post(gate, json={"action": "bypass"}).status_code == 409
    wait_for_report(api)

    # A restarted service sees the same checkpoint, and continuing does not fetch Data again.
    api = planning_client(tmp_path, make_client, routes)
    assert api.get(url).json()["stage"] == "prior_retrospective"
    assert api.post(gate, json={"action": "bypass", "acknowledged": True}).status_code == 200
    strategy = eventually(lambda: api.get(url).json(), paused_at_strategy)
    assert strategy["stages"]["prior_retrospective"] == "bypassed"
    assert strategy["sources"] == run["sources"]
    assert api.get(f"/api/retrospectives/{GW}").json()["state"] == "review"


@pytest.mark.parametrize("decision", ["reviewed", "bypass", "provisional"])
def test_only_the_reviewed_prior_gameweek_informs_the_plan(decision, tmp_path, make_client, routes):
    api = planning_client(tmp_path, make_client, routes)
    seed_lesson_evidence(api, tmp_path, routes, (10, 11, 12))
    final_gameweek(routes, final=decision != "provisional")
    save_run(tmp_path)
    run = start_waiting_run(api)
    url = f"/api/runs/{run['run_id']}"

    if decision == "provisional":
        assert run["stage"] == "strategy"
        assert run["prior_retrospective_gameweek"] is None
        assert api.get(f"/api/retrospectives/{GW}").json()["state"] == "not_final"
        # Results may become final while Strategy is open. The Run still uses its Snapshot.
        final_gameweek(routes)
        assert api.post(f"/api/retrospectives/{GW}").status_code == 202
    record_lesson_evidence(tmp_path, GW)
    report = wait_for_report(api)
    current = api.get("/api/retrospectives").json()
    assert [lesson["id"] for lesson in current["lessons"]] == ["lesson-1-3-below"]
    assert current["lessons_gameweek"] == GW
    if decision == "reviewed":
        assert api.post(f"/api/retrospectives/{GW}/done").status_code == 200
    if decision != "provisional":
        assert (
            api.post(
                f"{url}/prior-retrospective", json={"action": decision, "acknowledged": True}
            ).status_code
            == 200
        )

    plan = finish_plan(api, url)
    assert plan["lessons_applied"] == (["lesson-1-3-below"] if decision == "reviewed" else [])
    if decision == "bypass":
        proposed = api.get("/api/review").json()["plan"]
        assert api.post(f"/api/plans/{proposed['id']}/approve").status_code == 200
        approved = api.get(url).json()
        assert approved["approved"] is True
        reviewed = api.post(f"/api/retrospectives/{GW}/done").json()
        assert reviewed["generated_at"] == report["generated_at"]
        assert api.get(url).json() == approved
        assert len(saved_reports(api, GW)) == 1


@pytest.mark.parametrize("enabled", [True, False])
def test_an_already_reviewed_gameweek_does_not_reopen_the_gate(
    enabled, tmp_path, make_client, routes
):
    api = planning_client(tmp_path, make_client, routes)
    seed_lesson_evidence(api, tmp_path, routes, (10, 11, 12, GW))
    if not enabled:
        assert api.put("/api/lessons/lesson-1-3-below", json={"enabled": False}).status_code == 200
    run = start_waiting_run(api)
    assert run["stage"] == "strategy"
    assert "prior_retrospective" not in run["stages"]
    plan = finish_plan(api, f"/api/runs/{run['run_id']}")
    assert plan["lessons_applied"] == (["lesson-1-3-below"] if enabled else [])


def test_a_gameweek_with_nothing_to_review_goes_straight_to_strategy(tmp_path, make_client, routes):
    final_gameweek(routes)
    run = start_waiting_run(planning_client(tmp_path, make_client, routes))
    assert run["stage"] == "strategy"
    assert "prior_retrospective" not in run["stages"]


def test_a_generated_but_unreviewed_report_is_the_one_opened(tmp_path, make_client, routes):
    final_gameweek(routes)
    save_run(tmp_path)
    api = planning_client(tmp_path, make_client, routes)
    assert api.post(f"/api/retrospectives/{GW}").status_code == 202
    report = wait_for_report(api)
    run = start_waiting_run(api)
    assert run["stage"] == "prior_retrospective"
    assert saved_reports(api, GW) == [report]


def test_a_recheck_run_does_not_wait_and_keeps_off_pending_lessons(tmp_path, make_client, routes):
    api = planning_client(tmp_path, make_client, routes)
    seed_lesson_evidence(api, tmp_path, routes, (10, 11, 12))
    final_gameweek(routes)
    save_run(tmp_path)
    assert api.post(f"/api/retrospectives/{GW}").status_code == 202
    wait_for_report(api)
    record_lesson_evidence(tmp_path, GW)

    # The scheduler's entry point for a re-check, which reuses the earlier rules.
    run_id = api.app.state.workflow.start_run(rules_override={"horizon": 5})
    url = f"/api/runs/{run_id}"
    run = eventually(lambda: api.get(url).json(), lambda result: result["status"] != "running")

    assert run["stage"] == "swipes"
    assert "prior_retrospective" not in run["stages"]
    assert run["lessons_applied"] == []


def test_completing_the_retrospective_later_leaves_an_applied_plan_alone(
    tmp_path, make_client, routes
):
    final_gameweek(routes)
    save_run(tmp_path)
    account = FakeAccount(players())
    write_data(tmp_path, players())
    api = planning_client(
        tmp_path,
        make_client,
        routes,
        roster=players(),
        plan_applier=PlanApplier(account, dry_run=False),
    )
    run = start_waiting_run(api)
    url = f"/api/runs/{run['run_id']}"
    wait_for_report(api)
    bypass = {"action": "bypass", "acknowledged": True}
    assert api.post(f"{url}/prior-retrospective", json=bypass).status_code == 200
    finish_plan(api, url)
    plan_id = api.get("/api/review").json()["plan"]["id"]
    assert api.post(f"/api/plans/{plan_id}/approve").status_code == 200
    confirm = {"plan_id": plan_id, "confirm": True}
    result = api.post("/api/apply/confirm", json=confirm).json()
    assert result.get("phase") == "verified", result
    applied, writes = api.get(url).json(), list(account.saved)

    assert api.post(f"/api/retrospectives/{GW}/done").status_code == 200

    assert api.get(url).json() == applied
    assert api.get("/api/apply").json()["phase"] == "verified"
    assert account.saved == writes
    assert len(saved_reports(api, GW)) == 1


def record_lesson_evidence(data_dir, gameweek):
    AgentStore(data_dir / "agent.db").save_lesson_evidence(
        gameweek, [LessonEvidence(1, "Club 1", 3, 20.0, 10, -0.5)]
    )


def seed_lesson_evidence(api, data_dir, routes, gameweeks):
    for gameweek in gameweeks:
        final_gameweek(routes, gameweek=gameweek)
        save_run(data_dir, gameweek=gameweek, run_id=f"run-{gameweek}")
        assert api.post(f"/api/retrospectives/{gameweek}").status_code == 202
        wait_for_report(api, gameweek)
        record_lesson_evidence(data_dir, gameweek)
        assert api.post(f"/api/retrospectives/{gameweek}/done").status_code == 200


def saved_reports(api, gameweek):
    docs = api.get("/api/retrospectives").json()["retrospectives"]
    return [report for report in docs if report["gameweek"] == gameweek]


def wait_for_report(api, gameweek=GW):
    eventually(
        lambda: api.get(f"/api/retrospectives/{gameweek}").json(),
        lambda result: result["state"] == "review",
    )
    return saved_reports(api, gameweek)[0]


def paused_at_strategy(run):
    # A running Run already names the stage it is working on; it can be answered once it waits.
    return run["stage"] == "strategy" and run["status"] == "paused"


def finish_plan(api, url):
    eventually(lambda: api.get(url).json(), paused_at_strategy)
    assert api.post(f"{url}/strategy", json={}).status_code == 200
    eventually(lambda: api.get(url).json(), lambda result: result["status"] == "paused")
    response = api.post(f"{url}/continue", json={"acknowledged": True})
    assert response.status_code == 200, response.text
    return response.json()


def start_waiting_run(api):
    started = api.post("/api/runs")
    assert started.status_code == 202
    url = f"/api/runs/{started.json()['run_id']}"
    return eventually(lambda: api.get(url).json(), lambda run: run["status"] != "running")


def eventually(read, check):
    stop = time.monotonic() + 5
    while time.monotonic() < stop:
        result = read()
        if check(result):
            return result
        time.sleep(0.02)
    raise AssertionError(f"API did not settle: {result}")
