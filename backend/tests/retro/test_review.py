"""One Retrospective per finished Gameweek: eligibility, choices, review and Lessons (#154)."""

import json
import threading

import pytest
from fastapi.testclient import TestClient
from retro_support import (
    ENTRY,
    GW,
    NAMES,
    PRE_RUN_TEAM,
    RECORDED_BOOTSTRAP,
    applied,
    approve,
    final_gameweek,
    save_run,
)

from fpl_agent.api import create_app
from fpl_agent.applier import MissingCredentials
from fpl_agent.llm.backends import BackendResult
from fpl_agent.llm.router import NodeConfig, ProviderChoice, Router, RouterConfig
from fpl_agent.retro import RETRO_NODE, RetrospectiveService
from fpl_agent.workflow.lessons import Lesson


@pytest.fixture
def service(make_client, tmp_path):
    return RetrospectiveService(tmp_path, client=make_client(cache_ttl_s=0), entry_id=ENTRY)


@pytest.fixture
def api(service, tmp_path):
    app = create_app(tmp_path, frontend_dist=None)
    app.state.retrospectives = service
    return TestClient(app, base_url="http://localhost")


def state(api, gameweek=GW):
    return api.get(f"/api/retrospectives/{gameweek}").json()["state"]


def report(api, gameweek=GW):
    docs = api.get("/api/retrospectives").json()["retrospectives"]
    return next(doc for doc in docs if doc["gameweek"] == gameweek)


# ---- Eligibility ----------------------------------------------------------------------------


def test_provisional_results_are_never_reviewed(api, service, routes, tmp_path):
    final_gameweek(routes, final=False)
    save_run(tmp_path)

    assert service.run_finalized() == []
    assert state(api) == "not_final"
    assert api.post(f"/api/retrospectives/{GW}").status_code == 409


def test_a_gameweek_without_owner_or_agent_choices_is_not_reviewed(api, service, routes):
    final_gameweek(routes)

    assert service.run_finalized() == []
    assert state(api) == "not_eligible"
    refused = api.post(f"/api/retrospectives/{GW}")
    assert refused.status_code == 409
    assert "no choices" in refused.json()["detail"]["message"]


def test_season_actuals_include_final_gameweeks_without_a_plan(api, routes):
    final_gameweek(routes)
    routes["/api/bootstrap-static/"]["events"].extend(
        [
            {"id": 1, "finished": True, "data_checked": True},
            {"id": 14, "finished": True, "data_checked": False},
        ]
    )
    routes[f"/api/entry/{ENTRY}/history/"]["current"].extend(
        [{"event": 1, "points": 0}, {"event": 14, "points": 33}]
    )

    response = api.get("/api/retrospectives/season-actuals")

    assert response.status_code == 200
    assert response.json() == [
        {"gameweek": 1, "actual_points": 0},
        {"gameweek": GW, "actual_points": 52},
    ]


def test_saved_reports_are_readable_when_season_actuals_need_sign_in(
    api, service, make_client, routes, tmp_path
):
    final_gameweek(routes)
    save_run(tmp_path)
    service.run(GW)

    def missing_sign_in():
        raise MissingCredentials("Sign in to FPL.")

    api.app.state.retrospectives = RetrospectiveService(
        tmp_path, client=make_client(), entry_id_provider=missing_sign_in
    )

    assert api.get("/api/retrospectives/season-actuals").status_code == 502
    assert report(api)["actual_points"] == 52


def test_a_plan_that_was_never_approved_is_still_reviewed(api, service, routes, tmp_path):
    final_gameweek(routes)
    save_run(tmp_path)
    assert state(api) == "ready"

    service.run_finalized()

    decisions = report(api)["decisions"]
    assert decisions["plan_status"] == "not_approved"
    assert decisions["approved"] is None
    assert decisions["recommended"]["captain"] == NAMES[2]
    assert decisions["actual"]["captain"] == NAMES[2]


# ---- Net points against the no-transfer baseline (#158) -------------------------------------


def test_an_unplayed_plan_is_replayed_against_the_no_transfer_baseline(
    api, service, routes, tmp_path
):
    final_gameweek(routes, rules=True)
    save_run(tmp_path, pre_run_team=PRE_RUN_TEAM)

    service.run_finalized()

    doc = report(api)
    assert doc["actual_net_points"] == 52
    # Both score 11 x 2 + captain 2; only the Plan pays the 4-point hit for selling 15.
    assert doc["baseline_comparison"] == {
        "available": True,
        "plan": {"net_points": 20, "source": "replay", "hit_cost": 4, "chip": None},
        "baseline": {"net_points": 24, "source": "replay", "hit_cost": 0, "chip": None},
        "delta": -4,
        "result": "loss",
        "chip_effect": None,
        "fallbacks": [f"{NAMES[15]} replaces {NAMES[16]} at bench position 4."],
    }


def test_an_applied_plan_that_fpl_still_matches_uses_the_fpl_result(api, service, routes, tmp_path):
    final_gameweek(routes, rules=True, bench=[12, 13, 14, 16])
    routes[f"/api/entry/{ENTRY}/transfers/"] = [{"event": GW, "element_out": 15, "element_in": 16}]
    routes[f"/api/entry/{ENTRY}/event/{GW}/picks/"]["entry_history"]["event_transfers_cost"] = 4
    save_run(tmp_path, pre_run_team=PRE_RUN_TEAM)
    approve(tmp_path, captain=2)
    applied(tmp_path)

    service.run_finalized()

    comparison = report(api)["baseline_comparison"]
    # FPL's 52 points less its 4-point hit, against the baseline's 24.
    assert comparison["plan"] == {"net_points": 48, "source": "fpl", "hit_cost": 4, "chip": None}
    assert (comparison["delta"], comparison["result"]) == (24, "win")


def test_a_run_without_its_pre_run_team_shows_the_comparison_as_unavailable(
    api, service, routes, tmp_path
):
    final_gameweek(routes, rules=True)
    save_run(tmp_path)

    service.run_finalized()

    assert report(api)["baseline_comparison"] == {
        "available": False,
        "reason": "The pre-Run squad and transfer state were not saved.",
    }


# ---- The owner's decisions against the agent's recommendation -------------------------------


def test_recommendation_approval_and_actual_choices_are_kept_apart(api, service, routes, tmp_path):
    final_gameweek(routes, captain=5, chip="bboost")
    save_run(tmp_path)
    approve(tmp_path)  # the owner moved the armband to player 4 and approved

    service.run_finalized()

    decisions = report(api)["decisions"]
    assert decisions["plan_status"] == "approved_not_applied"
    assert decisions["recommended"]["captain"] == NAMES[2]
    assert decisions["approved"]["captain"] == NAMES[4]
    assert decisions["actual"]["captain"] == NAMES[5]
    assert decisions["recommended"]["transfers"] == [f"{NAMES[15]} → {NAMES[16]}"]
    assert decisions["actual"]["transfers"] == []
    assert decisions["actual"]["chip"] == "Bench Boost"
    assert decisions["changed"]["approved"] == ["captain"]
    assert decisions["changed"]["actual"] == ["captain", "transfers", "chip"]


def test_a_verified_apply_marks_the_plan_applied(api, service, routes, tmp_path):
    final_gameweek(routes)
    save_run(tmp_path)
    approve(tmp_path)
    applied(tmp_path)

    service.run_finalized()

    assert report(api)["decisions"]["plan_status"] == "applied"


def test_automatic_substitutions_are_not_the_owners_choice(api, service, routes, tmp_path):
    # FPL reports the team after autosubs: 12 came on for 11.
    final_gameweek(
        routes,
        xi=[1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12],
        bench=[11, 13, 14, 15],
        automatic_subs=[{"element_in": 12, "element_out": 11}],
    )
    save_run(tmp_path, transfers=[], bench=[12, 13, 14, 15])

    service.run_finalized()

    assert report(api)["decisions"]["changed"]["actual"] == []


def test_the_projection_compared_is_that_gameweeks_not_the_horizons(api, service, routes, tmp_path):
    final_gameweek(routes)
    store = save_run(tmp_path, projected_points=257.7)
    run = store.get_run("run-13")
    assert run is not None and run.projections is not None
    run.projections["2"]["by_gameweek"][str(GW)] = 11.85
    store.save_run(run)

    service.run_finalized()

    # Ten starters on 4.0 and 11.85 counted twice for the captain.
    assert report(api)["projected_points"] == 63.7
    assert report(api)["projection_delta"] == -11.7


@pytest.mark.parametrize(("chip", "projected"), [("bboost", 64.0), ("3xc", 52.0)])
def test_the_projection_applies_the_recommended_chip(
    api, service, routes, tmp_path, chip, projected
):
    final_gameweek(routes)
    save_run(tmp_path, chip=chip)

    service.run_finalized()

    assert report(api)["projected_points"] == projected


def test_the_api_omits_all_player_projections_from_new_and_legacy_reports(
    api, service, routes, tmp_path
):
    final_gameweek(routes)
    save_run(tmp_path)
    (tmp_path / "retrospectives.json").write_text(
        json.dumps([{"gameweek": 12, "players": [{"player_id": 1, "projected_points": 9}]}])
    )
    service.run(GW)

    assert "players" not in report(api, 12)
    assert "players" not in report(api)
    assert "players" not in api.post("/api/retrospectives/12/done").json()


# ---- One per Gameweek, generation and review -------------------------------------------------


def test_there_is_one_retrospective_per_gameweek(api, service, routes, tmp_path):
    final_gameweek(routes)
    save_run(tmp_path)
    first = service.run(GW)

    workers = [threading.Thread(target=service.run, args=(GW,)) for _ in range(4)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()
    routes[f"/api/entry/{ENTRY}/history/"] = {"current": [{"event": GW, "points": 99}]}

    assert service.run_finalized() == []
    assert service.run(GW) == first
    assert [doc["actual_points"] for doc in service.list()] == [52]


def test_opening_the_report_leaves_it_pending_until_done(api, service, routes, tmp_path):
    final_gameweek(routes)
    save_run(tmp_path)
    service.run_finalized()

    for _ in range(2):
        assert state(api) == "review"
        assert report(api)["reviewed_at"] is None
    assert report(api)["generated_at"]

    done = api.post(f"/api/retrospectives/{GW}/done")

    assert done.status_code == 200
    assert state(api) == "done"
    reviewed_at = report(api)["reviewed_at"]
    assert reviewed_at
    api.post(f"/api/retrospectives/{GW}/done")
    assert report(api)["reviewed_at"] == reviewed_at


def test_done_needs_a_generated_retrospective(api, routes):
    final_gameweek(routes)

    assert api.post(f"/api/retrospectives/{GW}/done").status_code == 404


def test_one_unreadable_gameweek_does_not_block_the_others(service, routes, tmp_path):
    final_gameweek(routes)
    routes["/api/bootstrap-static/"]["events"].insert(
        0, {"id": 12, "finished": True, "data_checked": True}
    )
    save_run(tmp_path)
    save_run(tmp_path, gameweek=12, run_id="run-12")  # FPL has no picks for it

    with pytest.raises(Exception, match="404"):
        service.run_finalized()

    assert [doc["gameweek"] for doc in service.list()] == [GW]


# ---- Restart ---------------------------------------------------------------------------------


def test_catching_up_after_a_restart_starts_no_run_and_keeps_the_checkpoint(
    make_client, routes, tmp_path
):
    final_gameweek(routes)
    store = save_run(tmp_path)
    save_run(tmp_path, gameweek=14, run_id="run-14")
    (tmp_path / "approvals.jsonl").write_text("")
    with store._db() as db:
        db.execute("CREATE TABLE IF NOT EXISTS checkpoints (thread_id TEXT, doc TEXT)")
        db.execute("INSERT INTO checkpoints VALUES ('run-14', 'paused at Swipes')")
    before = [run.to_dict() for run in store.list_runs()]

    restarted = RetrospectiveService(tmp_path, client=make_client(), entry_id=ENTRY)
    restarted.run_finalized()

    assert [doc["gameweek"] for doc in restarted.list()] == [GW]
    assert [run.to_dict() for run in store.list_runs()] == before
    with store._db() as db:
        assert db.execute("SELECT * FROM checkpoints").fetchall() == [
            ("run-14", "paused at Swipes")
        ]


def test_upgrade_recalculates_saved_reports_and_keeps_done(api, service, routes, tmp_path):
    final_gameweek(routes, rules=True)
    save_run(tmp_path, pre_run_team=PRE_RUN_TEAM)
    routes["/api/bootstrap-static/"]["events"].insert(
        0, {"id": 12, "finished": True, "data_checked": True}
    )
    routes[f"/api/entry/{ENTRY}/event/12/picks/"] = routes[f"/api/entry/{ENTRY}/event/{GW}/picks/"]
    routes["/api/event/12/live/"] = routes[f"/api/event/{GW}/live/"]
    routes[f"/api/entry/{ENTRY}/history/"]["current"].append({"event": 12, "points": 40})
    reviewed_at = "2026-11-16T10:00:00+00:00"
    generated_at = "2026-11-15T10:00:00+00:00"
    (tmp_path / "retrospectives.json").write_text(
        json.dumps(
            [
                {"gameweek": 12, "actual_points": 39, "projected_points": 123, "reviewed_at": None},
                {
                    "gameweek": GW,
                    "actual_points": 50,
                    "projected_points": 250,
                    "reviewed_at": reviewed_at,
                    "generated_at": generated_at,
                },
            ]
        )
    )

    service.run_finalized()

    without_plan = report(api, 12)
    assert without_plan["actual_points"] == 40
    assert without_plan["projected_points"] is None
    assert without_plan["projection_delta"] is None
    assert state(api, 12) == "review"
    updated = report(api)
    assert (updated["projected_points"], updated["actual_points"], updated["projection_delta"]) == (
        48.0,
        52,
        4.0,
    )
    assert updated["baseline_comparison"]["delta"] == -4
    assert updated["reviewed_at"] == reviewed_at
    assert updated["generated_at"] == generated_at
    assert state(api) == "done"
    assert service.run_finalized() == []


@pytest.mark.parametrize("restart", [False, True])
def test_final_results_produce_one_retrospective_notification(
    api, service, make_client, routes, tmp_path, restart
):
    save_run(tmp_path)
    final_gameweek(routes, final=False)
    assert service.run_finalized() == []
    assert api.get("/api/workflow/notifications").json() == []

    final_gameweek(routes)
    if restart:
        service = RetrospectiveService(tmp_path, client=make_client(), entry_id=ENTRY)
        api.app.state.retrospectives = service
    service.run_finalized()

    notifications = api.get("/api/workflow/notifications").json()
    assert [(n["kind"], n["gameweek"]) for n in notifications] == [("retrospective_ready", GW)]
    assert service.run_finalized() == []
    assert api.get("/api/workflow/notifications").json() == notifications
    assert state(api) == "review"


# ---- Lessons ---------------------------------------------------------------------------------


def three_gameweeks_of_evidence(service, routes, tmp_path):
    for gameweek in (11, 12, 13):
        save_run(tmp_path, gameweek=gameweek, run_id=f"run-{gameweek}")
        final_gameweek(routes, gameweek=gameweek)
        service.run(gameweek)


def test_generated_lessons_are_saved_with_the_retrospective_without_approval(
    api, service, routes, tmp_path
):
    three_gameweeks_of_evidence(service, routes, tmp_path)

    lessons = report(api)["lessons"]

    assert [(item["id"], item["enabled"]) for item in lessons] == [("retro-position-3", True)]
    assert api.get("/api/retrospectives").json()["lessons_enabled"] is True


def test_the_lessons_setting_still_decides_whether_new_lessons_count(
    api, service, routes, tmp_path
):
    from fpl_agent.workflow.store import AgentStore

    AgentStore(tmp_path / "agent.db").set_setting("lessons_enabled", False)

    three_gameweeks_of_evidence(service, routes, tmp_path)

    assert [x["enabled"] for x in api.get("/api/retrospectives").json()["lessons"]] == [False]
    assert api.get("/api/retrospectives").json()["lessons_enabled"] is False


def test_a_switched_off_lesson_stays_off_when_derived_again(service, routes, tmp_path):
    from fpl_agent.workflow.store import AgentStore

    store = AgentStore(tmp_path / "agent.db")
    store.save_lesson(Lesson("retro-position-3", "position", 3, -0.1, 3, 18, enabled=False))

    three_gameweeks_of_evidence(service, routes, tmp_path)

    assert [x.enabled for x in store.load_lessons()] == [False]


def test_completing_an_older_gameweek_later_does_not_shorten_lessons(service, routes, tmp_path):
    from fpl_agent.workflow.store import AgentStore

    for gameweek in (11, 12, 13, 10):
        save_run(tmp_path, gameweek=gameweek, run_id=f"run-{gameweek}")
        final_gameweek(routes, gameweek=gameweek)
        service.run(gameweek)

    assert [x.expires_gw for x in AgentStore(tmp_path / "agent.db").load_lessons()] == [19]


def test_the_narrative_is_stored_with_what_it_was_asked_and_never_asked_again(
    make_client, routes, tmp_path
):
    asked = []

    class Narrator:
        def complete(self, prompt, *, system, schema, model):
            asked.append(prompt)
            return BackendResult(json.dumps({"went_well": [], "went_wrong": [], "improve": []}))

    config = RouterConfig({RETRO_NODE: NodeConfig((ProviderChoice("fake"),))})
    service = RetrospectiveService(
        tmp_path,
        client=make_client(cache_ttl_s=0),
        entry_id=ENTRY,
        router_factory=lambda: Router({"fake": Narrator()}, config),
    )
    app = create_app(tmp_path, frontend_dist=None)
    app.state.retrospectives = service
    api = TestClient(app, base_url="http://localhost")
    final_gameweek(routes)
    # Grounding reads the narrative against a whole bootstrap.
    routes["/api/bootstrap-static/"] = {
        **json.loads(RECORDED_BOOTSTRAP.read_text()),
        **routes["/api/bootstrap-static/"],
    }
    routes["/api/fixtures/"] = []
    save_run(tmp_path)

    service.run(GW)
    narrative = report(api)["narrative"]
    service.run(GW)
    service.run_finalized()
    state(api)
    report(api)

    assert len(asked) == 1
    assert narrative["source"] == "llm"
    assert narrative["prompt_version"] == "retrospective-v1"
    assert len(narrative["inputs_hash"]) == 64
