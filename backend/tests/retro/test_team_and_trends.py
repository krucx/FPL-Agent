"""The saved Retrospective has "Your team", "Club and position trends" and cited notes (#199)."""

import json

import pytest
from fastapi.testclient import TestClient
from retro_support import ENTRY, GW, NAMES, RECORDED_BOOTSTRAP, final_gameweek, save_run

from fpl_agent.api import create_app
from fpl_agent.llm.backends import BackendResult
from fpl_agent.llm.router import NodeConfig, ProviderChoice, Router, RouterConfig
from fpl_agent.retro import RETRO_NODE, RetrospectiveService
from fpl_agent.workflow.lessons import LessonEvidence


def serve(tmp_path, make_client, routes, answer=None):
    """A service whose LLM answers with `answer` (a callable of the prompt) or is not configured."""
    asked = []

    class Narrator:
        def complete(self, prompt, *, system, schema, model):
            asked.append(prompt)
            result = answer(prompt)
            if isinstance(result, Exception):
                raise result
            return BackendResult(json.dumps(result))

    config = RouterConfig({RETRO_NODE: NodeConfig((ProviderChoice("fake"),))})
    service = RetrospectiveService(
        tmp_path,
        client=make_client(cache_ttl_s=0),
        entry_id=ENTRY,
        router_factory=None if answer is None else lambda: Router({"fake": Narrator()}, config),
    )
    app = create_app(tmp_path, frontend_dist=None)
    app.state.retrospectives = service
    final_gameweek(routes)
    recorded = json.loads(RECORDED_BOOTSTRAP.read_text())
    routes["/api/bootstrap-static/"] = {**recorded, **routes["/api/bootstrap-static/"]}
    return service, TestClient(app, base_url="http://localhost"), asked


def report(api):
    docs = api.get("/api/retrospectives").json()["retrospectives"]
    return next(doc for doc in docs if doc["gameweek"] == GW)


def notes_of(doc):
    return [item for kind in ("went_well", "went_wrong", "improve") for item in doc[kind]]


def test_the_report_has_every_squad_player_with_projected_and_actual_points(
    tmp_path, make_client, routes
):
    service, api, _ = serve(tmp_path, make_client, routes)
    save_run(tmp_path)

    service.run(GW)

    players = {p["id"]: p for p in report(api)["team"]["players"]}
    assert set(players) == set(range(1, 16))
    assert (players[2]["projected"], players[2]["actual"]) == (4.0, 2)
    assert players[2]["captain"] and players[12]["role"] == "bench"


def test_the_report_has_the_best_affordable_alternative_from_saved_deadline_data(
    tmp_path, make_client, routes
):
    from datetime import UTC, datetime

    from fpl_agent.fpl_client import FplResponse
    from fpl_agent.snapshot import Snapshot, SnapshotStore

    service, api, _ = serve(tmp_path, make_client, routes)
    deadline = routes["/api/bootstrap-static/"]
    # Player 5 (squad) sells for 5.0 with 1.0 in the bank; player 17 costs 6.0 and scored most.
    for element in deadline["elements"]:
        element["now_cost"] = 60 if element["id"] == 17 else 50
        element["status"] = "a"
        element["team"] = 2 if element["id"] == 17 else 1  # the club limit is 3 per club
    stamp = datetime(2026, 11, 13, 9, 0, tzinfo=UTC)
    SnapshotStore(tmp_path).save(
        Snapshot(
            GW,
            stamp,
            {
                "/bootstrap-static/": FplResponse("/bootstrap-static/", stamp, deadline),
                "/fixtures/": FplResponse("/fixtures/", stamp, []),
            },
        )
    )
    routes[f"/api/event/{GW}/live/"]["elements"][16]["stats"]["total_points"] = 9
    save_run(
        tmp_path,
        pre_run_team={
            "player_ids": list(range(1, 16)),
            "free_transfers": 1,
            "transfers_made": 0,
            "hit_points_per_transfer": 4,
            "bank": 10,
            "selling_prices": {str(pid): 50 for pid in range(1, 16)},
        },
    )

    service.run(GW)

    alternative = next(p for p in report(api)["team"]["players"] if p["id"] == 5)["alternative"]
    assert (alternative["id"], alternative["price"], alternative["actual"]) == (17, 6.0, 9)


def test_the_report_has_trends_that_flag_cold_groups_the_owner_holds(tmp_path, make_client, routes):
    service, api, _ = serve(tmp_path, make_client, routes)
    store = save_run(tmp_path)
    # Every squad player is at club 1 in this data: it stays under projection in 4 of 5 Gameweeks.
    for gw in range(GW - 4, GW + 1):
        store.save_lesson_evidence(
            gw, [LessonEvidence(1, "Club1", 3, 10.0, 12 if gw == GW - 4 else 5, 0.0)]
        )

    service.run(GW)

    trends = report(api)["trends"]
    assert trends["gameweeks"] == list(range(GW - 4, GW + 1))
    group = trends["groups"][0]
    assert (group["club"], group["position"], group["flag"]) == ("Club1", "MID", "cold_owned")
    assert group["owned"] is True


def test_cited_llm_notes_are_kept(tmp_path, make_client, routes):
    def answer(prompt):
        return {
            "went_well": [{"text": "The headline held up.", "cite": "headline"}],
            "went_wrong": [],
            "improve": [],
        }

    service, api, asked = serve(tmp_path, make_client, routes, answer)
    save_run(tmp_path)

    service.run(GW)

    narrative = report(api)["narrative"]
    assert narrative["source"] == "llm"
    assert narrative["went_well"] == [{"text": "The headline held up.", "cite": "headline"}]
    assert "player:2" in asked[0]  # the model is shown the ids it may cite


@pytest.mark.parametrize(
    "answer",
    [
        lambda prompt: {
            "went_well": [{"text": "Great week.", "cite": ""}],
            "went_wrong": [],
            "improve": [],
        },
        lambda prompt: {
            "went_well": [{"text": "Great week.", "cite": "player:999"}],
            "went_wrong": [],
            "improve": [],
        },
        lambda prompt: {"went_well": [], "went_wrong": [], "improve": []},
        lambda prompt: RuntimeError("model is down"),
    ],
    ids=["no citation", "unknown row", "empty", "llm fails"],
)
def test_when_the_llm_notes_fail_grounding_or_fail_code_writes_the_three_largest_findings(
    tmp_path, make_client, routes, answer
):
    service, api, _ = serve(tmp_path, make_client, routes, answer)
    save_run(tmp_path)

    service.run(GW)

    narrative = report(api)["narrative"]
    notes = notes_of(narrative)
    assert narrative["source"] == "code"
    assert len(notes) == 3
    valid = {f"player:{pid}" for pid in NAMES} | {"headline", "captain"}
    assert all(note["text"] and note["cite"] in valid for note in notes)


def test_without_a_configured_llm_the_notes_are_still_never_empty(tmp_path, make_client, routes):
    service, api, _ = serve(tmp_path, make_client, routes)
    save_run(tmp_path)

    service.run(GW)

    assert report(api)["narrative"]["source"] == "code"
    assert len(notes_of(report(api)["narrative"])) == 3


def test_the_report_scores_the_cards_and_the_experts(tmp_path, make_client, routes):
    from fpl_agent.shadow import ShadowLog

    service, api, _ = serve(tmp_path, make_client, routes)
    cards = [
        {"player_id": 16, "name": NAMES[16], "category": "transfer", "position": 3},
        {"player_id": 17, "name": NAMES[17], "category": "transfer", "position": 3},
        {"player_id": 12, "name": NAMES[12], "category": "bench", "position": 3},
    ]
    store = save_run(tmp_path, shortlist=cards)
    store.save_swipes(
        "run-13",
        GW,
        cards,
        [{"player_id": 16, "kind": "accept"}, {"player_id": 17, "kind": "reject"}],
    )
    view = {"expert": "Ann Pundit", "publisher": "Site A", "link": "https://a.example/x"}
    store.save_player_dataset(
        "run-13",
        {
            "experts": {
                "researched": True,
                "views": [
                    {
                        **view,
                        "date": "2026-11-12",
                        "picks": [
                            {
                                "player_id": 16,
                                "name": NAMES[16],
                                "reasons": [],
                                "supported": ["form"],
                            }
                        ],
                    }
                ],
                "dropped": [
                    {
                        **view,
                        "date": "2026-11-12",
                        "player_id": 17,
                        "name": NAMES[17],
                        "reasons": [],
                        "why": "Data contradicts it.",
                    }
                ],
                "skipped": [],
            }
        },
    )
    ShadowLog(tmp_path).append(
        [
            {
                "run_id": "run-13",
                "gameweek": GW,
                "player_id": 16,
                "curated_rank": 1,
                "code_rank": None,
            },
            {
                "run_id": "run-13",
                "gameweek": GW,
                "player_id": 17,
                "curated_rank": None,
                "code_rank": 1,
            },
            {
                "run_id": "other",
                "gameweek": GW,
                "player_id": 5,
                "curated_rank": 1,
                "code_rank": None,
            },
        ]
    )
    live = routes[f"/api/event/{GW}/live/"]["elements"]
    live[15]["stats"]["total_points"] = 10  # player 16
    live[16]["stats"]["total_points"] = 1  # player 17
    # An earlier report holds the expert's GW12 pick, for the season record.
    (tmp_path / "retrospectives.json").write_text(
        json.dumps(
            [
                {
                    "gameweek": GW - 1,
                    "report_version": 3,
                    "actual_points": 40,
                    "experts": {
                        "picks": [
                            {
                                "gameweek": GW - 1,
                                "expert": "ann pundit",
                                "publisher": "Site A",
                                "player_id": 3,
                                "name": "C",
                                "kept": True,
                                "actual": 4,
                            }
                        ]
                    },
                }
            ]
        )
    )

    service.run(GW)

    doc = report(api)
    groups = {g["decision"]: g for g in doc["cards"]["groups"]}
    assert [c["id"] for c in groups["accept"]["cards"]] == [16]
    assert groups["accept"]["actual"] == 10
    assert [c["id"] for c in groups["reject"]["cards"]] == [17]
    assert [c["id"] for c in groups["none"]["cards"]] == [12]
    comparison = doc["cards"]["comparison"]
    assert comparison["available"] is True
    assert (comparison["curated"]["average"], comparison["code"]["average"]) == (10.0, 1.0)
    experts = doc["experts"]
    assert [(p["name"], p["kept"], p["actual"]) for p in experts["picks"]] == [
        (NAMES[16], True, 10),
        (NAMES[17], False, 1),
    ]
    (record,) = experts["records"]
    assert record["gameweeks"] == [GW - 1, GW]
    assert record["kept"]["picks"] == 2 and record["dropped"]["picks"] == 1


def test_a_report_without_cards_and_experts_is_recalculated(tmp_path, make_client, routes):
    service, api, _ = serve(tmp_path, make_client, routes)
    save_run(tmp_path)
    (tmp_path / "retrospectives.json").write_text(
        json.dumps(
            [
                {
                    "gameweek": GW,
                    "report_version": 2,
                    "actual_points": 1,
                    "reviewed_at": "2026-11-20T00:00:00+00:00",
                }
            ]
        )
    )

    service.run(GW)

    doc = report(api)
    assert doc["cards"] == {
        "groups": [],
        "comparison": {
            "cite": "curation",
            "available": False,
            "reason": "This Run has no shadow log rows to compare.",
        },
    }
    assert doc["experts"] == {"picks": [], "records": [], "notice": None}
    assert doc["reviewed_at"] == "2026-11-20T00:00:00+00:00"
