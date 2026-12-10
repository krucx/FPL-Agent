"""A small but complete FPL history for running the real Recommendation workflow offline."""

from fpl_evals.runner import HistoryReplay


def workflow_history(gameweek: int = 2) -> HistoryReplay:
    events = [
        {
            "id": gw,
            "finished": True,
            "data_checked": True,
            "deadline_time": f"2026-08-{gw:02d}T10:00:00Z",
        }
        for gw in range(1, 5)
    ]
    elements, picks, points, minutes = [], [], {}, {}
    for player_id in range(1, 16):
        position = 1 if player_id <= 2 else 2 if player_id <= 7 else 3 if player_id <= 12 else 4
        elements.append(
            {
                "id": player_id,
                "element_type": position,
                "team": (player_id - 1) // 3 + 1,
                "now_cost": 50,
                "cost_change_start": 0,
                "web_name": f"Player{player_id}",
            }
        )
        picks.append({"element": player_id, "position": player_id, "is_captain": player_id == 15})
        points[player_id] = player_id
        minutes[player_id] = 90
    bootstrap = {
        "events": events,
        "elements": elements,
        "element_types": [
            {"id": 1, "squad_select": 2, "squad_min_play": 1, "squad_max_play": 1},
            {"id": 2, "squad_select": 5, "squad_min_play": 3, "squad_max_play": 5},
            {"id": 3, "squad_select": 5, "squad_min_play": 2, "squad_max_play": 5},
            {"id": 4, "squad_select": 3, "squad_min_play": 1, "squad_max_play": 3},
        ],
        "teams": [{"id": i, "name": f"Team{i}", "short_name": f"T{i}"} for i in range(1, 6)],
        "game_settings": {
            "transfers_cap": 5,
            "squad_squadsize": 15,
            "squad_select": 15,
            "squad_squadplay": 11,
            "squad_team_limit": 3,
            "squad_total_spend": 1000,
            "max_extra_free_transfers": 5,
        },
        "chips": [],
    }
    fixtures = [
        {
            "id": gw * 10 + home,
            "event": gw,
            "kickoff_time": f"2026-08-{gw:02d}T14:00:00Z",
            "team_h": home,
            "team_a": home + 1,
            "team_h_difficulty": 3,
            "team_a_difficulty": 3,
        }
        for gw in range(1, 5)
        for home in (1, 3)
    ]
    return HistoryReplay(
        2026,
        2026,
        gameweek,
        points,
        minutes,
        raw={
            "bootstrap": bootstrap,
            "fixtures": fixtures,
            "candidate_ids": list(range(1, 16)),
            "player_history": {
                pid: [
                    {
                        "round": gw,
                        "kickoff_time": f"2026-08-{gw:02d}T14:00:00Z",
                        "value": 50,
                        "minutes": 0 if (pid == 15 and gw == gameweek - 1) else 90,
                        "total_points": 4,
                        "expected_goals": "0.1",
                        "expected_assists": "0.1",
                    }
                    for gw in range(1, gameweek)
                ]
                for pid in range(1, 16)
            },
            "picks_before_gameweek": {"picks": picks},
            "picks_for_gameweek": {"picks": picks},
            "entry_history_current": [
                {"event": gw, "bank": 0, "value": 750, "points": 60, "event_transfers_cost": 0}
                for gw in range(1, gameweek + 1)
            ],
            "transfers_before_gameweek": [],
            "transfers_for_gameweek": [],
        },
        owner_override_points=60,
    )
