"""Learn from the final results even when there is no owner Retrospective to review."""

import json
import sqlite3
from contextlib import closing
from dataclasses import asdict
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from fpl_agent.api import create_app
from fpl_agent.retro import RetrospectiveService
from fpl_agent.workflow.lessons import LessonEvidence
from fpl_agent.workflow.store import AgentStore


def saturday(gw, hour):
    return (datetime(2026, 8, 22, hour, tzinfo=UTC) + timedelta(weeks=gw - 1)).isoformat()


def season(routes):
    players = [
        {"id": 1, "team": 1, "element_type": 3, "now_cost": 50},
        {"id": 2, "team": 2, "element_type": 3, "now_cost": 50},
    ]
    events = [
        {
            "id": gw,
            "finished": gw <= 14,
            "data_checked": gw <= 14,
            "deadline_time": saturday(gw, 10),
        }
        for gw in range(1, 16)
    ]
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
                {
                    "round": gw,
                    "fixture": gw,
                    "was_home": pid == 1,
                    "kickoff_time": saturday(gw, 14),
                    **stats(pid, gw),
                }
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
    assert (lesson.team, lesson.positions, lesson.factor, lesson.expires_gw) == (1, [3], 0.15, 20)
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
    assert (lesson.team, lesson.positions) == (1, [2])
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


def record(store, gameweeks, positions=(2,), actual=10, team=2):
    side = 1.0 if actual > 20 else -1.0
    for gw in gameweeks:
        store.save_lesson_evidence(
            gw, [LessonEvidence(team, "Arsenal", pos, 20, actual, side) for pos in positions]
        )


def active(store):
    return [(lesson.positions, lesson.enabled) for lesson in store.load_lessons()]


def test_an_ignored_lesson_stays_ignored_when_renewed(tmp_path):
    store = AgentStore(tmp_path / "agent.db")
    record(store, range(8, 13))
    updated = store.set_lesson_enabled("lesson-2-2-below", False)
    assert updated is not None and updated.enabled is False

    record(store, [13])

    [renewed] = store.load_lessons()
    assert renewed.expires_gw == 19
    assert not renewed.applies(14)
    assert store.set_lesson_enabled("lesson-2-2-below", True).applies(14)
    assert store.load_lessons()[0].applies(14)


def test_an_ignored_lesson_returns_ignored_after_a_short_absence(tmp_path):
    store = AgentStore(tmp_path / "agent.db")
    record(store, range(1, 6))
    store.set_lesson_enabled("lesson-2-2-below", False)
    record(store, [6, 7], actual=22)
    assert active(store) == []
    record(store, range(8, 12))
    assert active(store) == [([2], False)]


def test_ignoring_advice_does_not_ignore_the_opposite(tmp_path):
    store = AgentStore(tmp_path / "agent.db")
    record(store, range(1, 6))
    store.set_lesson_enabled("lesson-2-2-below", False)
    record(store, range(6, 11), actual=40)
    assert active(store) == [([2], True)]


def test_a_merge_or_split_never_brings_back_what_the_owner_ignored(tmp_path):
    store = AgentStore(tmp_path / "agent.db")
    record(store, range(1, 6))
    store.set_lesson_enabled("lesson-2-2-below", False)
    record(store, range(6, 11), positions=(1, 2))
    assert active(store) == [([1, 2], False)]

    # Using the merged Lesson brings back both halves, and ignoring it ignores both.
    store.set_lesson_enabled("lesson-2-1-2-below", True)
    assert active(store) == [([1, 2], True)]
    store.set_lesson_enabled("lesson-2-1-2-below", False)
    record(store, range(11, 16), positions=(1,))
    assert active(store) == [([1], False)]


def test_an_ignored_lesson_keeps_its_place(tmp_path):
    store = AgentStore(tmp_path / "agent.db")
    for gw in range(1, 6):
        store.save_lesson_evidence(
            gw,
            [LessonEvidence(team, f"Club{team}", 3, 20, 40 + team, 1.0) for team in range(1, 10)],
        )
    before = [lesson.team for lesson in store.load_lessons()]
    store.set_lesson_enabled("lesson-9-3-above", False)
    assert [lesson.team for lesson in store.load_lessons()] == before == [9, 8, 7, 6, 5, 4, 3, 2]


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


def test_upgrade_replaces_the_piled_up_lessons_and_keeps_what_was_off(tmp_path):
    def saved(team, position, factor, enabled, **extra):
        doc = {"team": team, "position": position, "factor": factor, "enabled": enabled, **extra}
        return f"retro-club-position-{team}-{position}", json.dumps(doc)

    db_path = tmp_path / "agent.db"
    evidence = [
        asdict(LessonEvidence(2, "Arsenal", 1, 20, 10, -1.0)),
        asdict(LessonEvidence(2, "Arsenal", 2, 20, 10, -1.0)),
        asdict(LessonEvidence(3, "Chelsea", 3, 20, 30, 1.0)),
    ]
    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute("CREATE TABLE lessons (id TEXT PRIMARY KEY, doc TEXT NOT NULL)")
        db.execute("CREATE TABLE lesson_evidence (gameweek INTEGER PRIMARY KEY, doc TEXT NOT NULL)")
        db.executemany(
            "INSERT INTO lesson_evidence VALUES (?, ?)",
            [(gw, json.dumps(evidence)) for gw in range(10, 15)],
        )
        db.executemany(
            "INSERT INTO lessons VALUES (?, ?)",
            [
                saved(2, 2, -0.15, False),
                saved(3, 3, 0.15, True),
                *(saved(team, 4, -0.15, True) for team in range(4, 20)),
                ("retro-position-3", json.dumps({"scope": "position", "enabled": False})),
            ],
        )
    report = {"gameweek": 13, "reviewed_at": "yesterday", "narrative": {"source": "llm"}}
    (tmp_path / "retrospectives.json").write_text(
        json.dumps([{**report, "lessons": [{"id": "old"}]}])
    )

    for _ in range(2):  # a second start changes nothing
        api = TestClient(create_app(tmp_path, frontend_dist=None), base_url="http://localhost")
        result = api.get("/api/retrospectives").json()
        assert [(x["id"], x["enabled"]) for x in result["lessons"]] == [
            ("lesson-2-1-2-below", False),
            ("lesson-3-3-above", True),
        ]
        assert result["lessons_gameweek"] == 14
        assert result["retrospectives"] == [report]
    assert sorted(AgentStore(db_path).load_lesson_evidence()) == [10, 11, 12, 13, 14]
    stale = api.put("/api/lessons/retro-club-position-2-2", json={"enabled": True})
    assert stale.status_code == 404
