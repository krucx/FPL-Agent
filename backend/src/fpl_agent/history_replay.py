"""Reconstruct the FPL data available before a Gameweek's Deadline."""

from datetime import UTC, datetime
from typing import Any

from fpl_agent.fpl_client import FplResponse
from fpl_agent.plan.projections import FORM_WINDOW, recent_minutes_profile
from fpl_agent.prior import PlayerPrior, build_priors, previous_season
from fpl_agent.prior_source import select_prior_targets
from fpl_agent.snapshot import Snapshot

# FPL identity fields that do not change over a season. Every other element field is a
# season-to-date figure or today's status, so the replay rebuilds it from earlier Gameweeks.
_ELEMENT_IDENTITY = (
    "id",
    "code",
    "photo",
    "web_name",
    "first_name",
    "second_name",
    "element_type",
    "team",
    "team_code",
)
# League-table fields of a club, filled in from results the replay must not see.
_TEAM_TABLE = ("played", "win", "draw", "loss", "points", "position", "form")
# Scheduling fields of a Gameweek or fixture that FPL publishes before it is played.
_EVENT_SCHEDULE = ("id", "name", "deadline_time", "deadline_time_epoch")
_FIXTURE_SCHEDULE = (
    "id",
    "code",
    "event",
    "kickoff_time",
    "team_h",
    "team_a",
    "team_h_difficulty",
    "team_a_difficulty",
)
# "estimated" judges availability from earlier matches; "blind" is the round-3 replay assumption.
AVAILABILITY_MODES = ("estimated", "blind")
# Recent team matches used to estimate whether a player will play.
AVAILABILITY_WINDOW = 3


def snapshot_from_history(
    gameweek: int, raw: dict[str, Any], *, availability: str = "estimated", prior: bool = False
) -> Snapshot:
    """Rebuild the Snapshot as FPL showed it before the replayed Gameweek's Deadline.

    Only rows from earlier Gameweeks feed player figures. Gameweeks and fixtures from the
    replayed one onwards keep their schedule only. ``availability="estimated"`` estimates each
    player's status and chance of playing from earlier appearances; ``"blind"`` keeps the round-3
    replay's assumption that everyone is fully available. ``prior=True`` adds the early-season
    prior (previous-season history) for the squad and top candidates, as a live Run does.
    """
    if availability not in AVAILABILITY_MODES:
        raise ValueError(f"unknown availability mode: {availability}")
    bootstrap = dict(raw["bootstrap"])
    bootstrap["events"] = [_event_before(event, gameweek) for event in bootstrap["events"]]
    bootstrap["teams"] = [
        {key: value for key, value in team.items() if key not in _TEAM_TABLE}
        for team in bootstrap.get("teams", [])
    ]
    fixtures = [_fixture_before(fixture, gameweek) for fixture in raw["fixtures"]]
    selected = set(raw.get("candidate_ids", []))
    picks = raw.get("picks_before_gameweek") or {}
    selected.update(int(p["element"]) for p in picks.get("picks", []))
    fixtures_by_id = {
        int(fixture["id"]): fixture for fixture in raw["fixtures"] if fixture.get("id") is not None
    }
    deadline = next(
        datetime.fromisoformat(event["deadline_time"])
        for event in bootstrap["events"]
        if int(event["id"]) == gameweek
    )
    elements = []
    for original in bootstrap["elements"]:
        player_id = int(original["id"])
        if player_id not in selected:
            continue
        rows = sorted(
            (
                row
                for row in raw.get("player_history", {}).get(player_id, [])
                if int(row["round"]) < gameweek
            ),
            key=lambda row: (int(row["round"]), int(row.get("fixture", 0))),
        )
        player = {key: original[key] for key in _ELEMENT_IDENTITY if key in original}
        player["now_cost"] = int(original.get("now_cost", 0)) - int(
            original.get("cost_change_start", 0)
        )
        player.update(_season_to_date(rows, deadline))
        minutes_profile = recent_minutes_profile(rows)
        if minutes_profile is not None:
            player["recent_minutes_profile"] = minutes_profile
        if rows:
            last = rows[-1]
            fixture = fixtures_by_id.get(int(last.get("fixture", 0)))
            if fixture is not None:
                player["team"] = int(
                    fixture["team_h"] if last.get("was_home") else fixture["team_a"]
                )
            if last.get("value") is not None:
                player["now_cost"] = int(last["value"])
        status, chance = ("a", 100) if availability == "blind" else _estimated_availability(rows)
        player["status"] = status
        player["chance_of_playing_next_round"] = chance
        player["chance_of_playing_this_round"] = chance
        player["news"] = ""
        elements.append(player)
    bootstrap["elements"] = elements
    now = datetime.now(UTC)
    responses = {
        "/bootstrap-static/": FplResponse("/bootstrap-static/", now, bootstrap),
        "/fixtures/": FplResponse("/fixtures/", now, fixtures),
    }
    snapshot = Snapshot(gameweek, now, responses)
    if prior:
        snapshot = snapshot.with_priors(_replay_priors(snapshot, raw, picks))
    return snapshot


def _replay_priors(
    snapshot: Snapshot, raw: dict[str, Any], picks: dict[str, Any]
) -> dict[int, PlayerPrior]:
    """Priors for the same players a live Run fetches: the squad and the top candidates."""
    history_past = raw.get("history_past", {})
    squad = {int(p["element"]) for p in picks.get("picks", [])}
    targets = select_prior_targets(snapshot, squad)
    return build_priors(
        snapshot.bootstrap["elements"],
        {pid: history_past[pid] for pid in targets if pid in history_past},
        finished=snapshot.gameweek - 1,
        season=previous_season(snapshot.bootstrap["events"]),
    )


def _event_before(event: dict[str, Any], gameweek: int) -> dict[str, Any]:
    event_id = int(event["id"])
    played = event_id < gameweek
    out = dict(event) if played else {k: event[k] for k in _EVENT_SCHEDULE if k in event}
    out.update(
        finished=played,
        data_checked=played,
        is_previous=event_id == gameweek - 2,
        is_current=event_id == gameweek - 1,
        is_next=event_id == gameweek,
    )
    return out


def _fixture_before(fixture: dict[str, Any], gameweek: int) -> dict[str, Any]:
    event = fixture.get("event")
    if event is not None and int(event) < gameweek:
        return fixture
    out = {key: fixture[key] for key in _FIXTURE_SCHEDULE if key in fixture}
    out.update(finished=False, started=False, team_h_score=None, team_a_score=None)
    return out


def _season_to_date(rows: list[dict[str, Any]], deadline: datetime) -> dict[str, Any]:
    """Season figures as FPL reported them before the Deadline, from earlier match rows.

    FPL averages points per game over the matches played, and form over every club match of the
    last 30 days, played or not.
    """
    minutes = sum(int(r.get("minutes", 0)) for r in rows)
    total_points = sum(int(r.get("total_points", 0)) for r in rows)
    appearances = sum(int(r.get("minutes", 0)) > 0 for r in rows)
    recent = [
        int(r.get("total_points", 0))
        for r in rows
        if datetime.fromisoformat(r["kickoff_time"]) >= deadline - FORM_WINDOW
    ]
    played = max(1, minutes / 90)
    return {
        "minutes": minutes,
        "total_points": total_points,
        "clean_sheets": sum(int(r.get("clean_sheets", 0)) for r in rows),
        "starts": sum(int(r.get("starts", 0)) for r in rows),
        "form": str(round(sum(recent) / max(1, len(recent)), 1)),
        "points_per_game": str(round(total_points / max(1, appearances), 1)),
        "expected_goals_per_90": str(
            sum(float(r.get("expected_goals", 0) or 0) for r in rows) / played
        ),
        "expected_assists_per_90": str(
            sum(float(r.get("expected_assists", 0) or 0) for r in rows) / played
        ),
        "expected_goals_conceded_per_90": (
            sum(float(r["expected_goals_conceded"]) for r in rows) / (minutes / 90)
            if minutes and all(r.get("expected_goals_conceded") not in (None, "") for r in rows)
            else None
        ),
    }


def _estimated_availability(rows: list[dict[str, Any]]) -> tuple[str, int | None]:
    """FPL-style status and chance of playing, estimated from the player's earlier matches.

    A player who played the last match is available. Otherwise the chance is the share of the
    last few matches they played, rounded to FPL's 25% steps, and the status is doubtful, so
    the projection drops them for this Gameweek but not for later ones.
    """
    if not rows or int(rows[-1].get("minutes", 0)) > 0:
        return "a", None
    window = rows[-AVAILABILITY_WINDOW:]
    played = sum(1 for row in window if int(row.get("minutes", 0)) > 0)
    return "d", 25 * round(4 * played / len(window))
