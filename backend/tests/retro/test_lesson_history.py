"""Learn from the final results even when there is no owner Retrospective to review."""

from fpl_agent.retro import RetrospectiveService
from fpl_agent.workflow.store import AgentStore


def season(routes):
    players = [
        {"id": 1, "team": 1, "element_type": 3, "now_cost": 50},
        {"id": 2, "team": 2, "element_type": 3, "now_cost": 50},
    ]
    events = [{"id": gw, "finished": gw <= 14, "data_checked": gw <= 14} for gw in range(1, 16)]
    routes["/api/bootstrap-static/"] = {
        "events": events,
        "elements": players,
        "teams": [{"id": 1, "name": "Bournemouth"}, {"id": 2, "name": "Arsenal"}],
    }
    routes["/api/fixtures/"] = [
        {
            "id": gw,
            "event": gw,
            "team_h": 1,
            "team_a": 2,
            "team_h_difficulty": 3,
            "team_a_difficulty": 3,
        }
        for gw in range(1, 16)
    ]

    def stats(pid, gw):
        return {
            "minutes": 90,
            "starts": 1,
            "total_points": 2 if gw < 11 else 10,
            "expected_goals": "1.10" if pid == 1 and gw >= 11 else "0.10",
            "expected_assists": "0.10",
        }

    for player in players:
        pid = player["id"]
        routes[f"/api/element-summary/{pid}/"] = {
            "history": [
                {"round": gw, "fixture": gw, "was_home": pid == 1, **stats(pid, gw)}
                for gw in range(1, 15)
            ],
            "history_past": [
                {
                    "minutes": 3420,
                    "total_points": 76,
                    "expected_goals": 3.8,
                    "expected_assists": 3.8,
                }
            ],
        }
    for gw in range(1, 15):
        routes[f"/api/event/{gw}/live/"] = {
            "elements": [{"id": p["id"], "stats": stats(p["id"], gw)} for p in players]
        }


def test_backfills_all_players_and_luck_alone_creates_no_lesson(make_client, routes, tmp_path):
    season(routes)
    store = AgentStore(tmp_path / "agent.db")
    service = RetrospectiveService(tmp_path, client=make_client())

    assert service.run_finalized() == []
    [lesson] = store.load_lessons()
    assert (lesson.team, lesson.position, lesson.factor, lesson.expires_gw) == (1, 3, 0.15, 20)
    assert lesson.note == (
        "Bournemouth MID +15%: above projection in 4 of the last 5 Gameweeks, xG + xA agrees"
    )


def test_clean_sheets_need_the_expected_goals_conceded_to_improve_too(
    make_client, routes, tmp_path
):
    season(routes)
    for player in routes["/api/bootstrap-static/"]["elements"]:
        pid = player["id"]
        player["element_type"] = 2
        for row in routes[f"/api/element-summary/{pid}/"]["history"]:
            row["expected_goals_conceded"] = "0.25" if pid == 1 and row["round"] >= 11 else "1.50"
    for gw in range(1, 15):
        for player in routes[f"/api/event/{gw}/live/"]["elements"]:
            player["stats"].update(
                goals_conceded=0 if gw >= 11 else 2,
                expected_goals_conceded="0.25" if player["id"] == 1 and gw >= 11 else "1.50",
            )
    store = AgentStore(tmp_path / "agent.db")
    RetrospectiveService(tmp_path, client=make_client()).run_finalized()

    [lesson] = store.load_lessons()
    assert (lesson.team, lesson.position) == (1, 2)
    assert lesson.note.endswith("goals conceded against xGC agrees")


def test_uses_a_saved_run_projection_in_place_of_replayed_points(make_client, routes, tmp_path):
    from fpl_agent.workflow.store import Run

    season(routes)
    store = AgentStore(tmp_path / "agent.db")
    for gw in (11, 12):
        # These Runs reached Swipes without saving a Plan. They still made point forecasts.
        store.save_run(
            Run(
                f"run-{gw}",
                "paused",
                f"2026-11-{gw}T12:00:00+00:00",
                gameweek=gw,
                projections={"1": {"by_gameweek": {str(gw): 12, str(gw + 1): 50}}},
            )
        )

    RetrospectiveService(tmp_path, client=make_client()).run_finalized()

    # Replay alone would give four positive residuals. With the saved Runs only two survive.
    assert store.load_lessons() == []


def test_a_lesson_expires_from_its_last_supporting_week():
    from fpl_agent.workflow.lessons import LessonEvidence, derive_lessons

    def evidence(points, underlying):
        return [LessonEvidence(1, "Bournemouth", 3, 10, points, underlying)]

    history = {
        6: evidence(12, 0.5),
        7: evidence(11, 0.3),
        8: evidence(10, 0.1),
        9: evidence(11, 0.9),
        # Points go up again, but underlying xG + xA no longer agrees.
        10: evidence(15, -0.5),
        11: evidence(18, 0.0),
    }
    [lesson] = derive_lessons(history)
    assert lesson.factor == 4 / 30
    assert lesson.expires_gw == 15
    assert lesson.applies(15)
    assert not lesson.applies(16)
    assert derive_lessons({6: history[6], 7: history[7], 11: evidence(11, 0.3)}) == []


def test_a_switch_stays_off_when_the_same_group_renews(tmp_path):
    from fpl_agent.workflow.lessons import LessonEvidence

    store = AgentStore(tmp_path / "agent.db")
    for gw in (10, 11, 12):
        store.save_lesson_evidence(gw, [LessonEvidence(2, "Arsenal", 2, 10, 6, -0.5)])
    [lesson] = store.load_lessons()
    updated = store.set_lesson_enabled(lesson.id, False)
    assert updated is not None and updated.enabled is False

    store.save_lesson_evidence(13, [LessonEvidence(2, "Arsenal", 2, 10, 7, -0.5)])

    [renewed] = store.load_lessons()
    assert renewed.enabled is False
    assert renewed.factor == -0.15
    assert renewed.expires_gw == 19
    assert renewed.note.startswith("Arsenal DEF -15%: below projection in 4")
    assert not renewed.applies(14)


def test_new_season_clears_previous_season_lessons_before_any_results(
    make_client, routes, tmp_path
):
    season(routes)
    routes["/api/bootstrap-static/"]["events"][0]["deadline_time"] = "2026-08-10T10:00:00Z"
    store = AgentStore(tmp_path / "agent.db")
    service = RetrospectiveService(tmp_path, client=make_client(cache_ttl_s=0))
    service.run_finalized()
    assert store.load_lessons()

    routes["/api/bootstrap-static/"]["events"] = [
        {"id": 1, "deadline_time": "2027-08-10T10:00:00Z", "finished": False},
    ]
    service.run_finalized()

    assert store.load_lessons() == []


def test_upgrade_removes_position_only_lessons_from_both_lists(tmp_path):
    import json
    import sqlite3
    from contextlib import closing

    from fastapi.testclient import TestClient

    from fpl_agent.api import create_app

    legacy = {"id": "retro-position-3", "scope": "position", "target": 3, "factor": -0.1}
    db_path = tmp_path / "agent.db"
    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute("CREATE TABLE lessons (id TEXT PRIMARY KEY, doc TEXT NOT NULL)")
        db.execute("INSERT INTO lessons VALUES (?, ?)", (legacy["id"], json.dumps(legacy)))
    (tmp_path / "retrospectives.json").write_text(
        json.dumps([{"gameweek": 13, "lessons": [legacy], "reviewed_at": "yesterday"}])
    )

    api = TestClient(create_app(tmp_path, frontend_dist=None), base_url="http://localhost")
    result = api.get("/api/retrospectives").json()

    assert result["lessons"] == []
    assert result["retrospectives"] == [{"gameweek": 13, "lessons": [], "reviewed_at": "yesterday"}]
    assert api.put("/api/lessons/retro-position-3", json={"enabled": False}).status_code == 404
