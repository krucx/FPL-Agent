from __future__ import annotations

import json
from pathlib import Path

from fpl_agent.shadow import ShadowLog, build_report, make_run_records


def test_run_log_captures_squad_candidates_and_optional_odds_over_horizon(tmp_path: Path) -> None:
    records = make_run_records(
        run_id="run-1",
        gameweek=14,
        started_at="2026-12-06T10:00:00+00:00",
        horizon=2,
        team_ids={1},
        candidate_ids={2},
        elements=[
            {"id": 1, "team": 1, "ep_next": "3.1", "penalties_order": 1},
            {"id": 2, "team": 2, "ep_next": "4.2", "corners_and_indirect_freekicks_order": 2},
        ],
        projections={1: {14: 3.0, 15: 2.0}, 2: {14: 4.5, 15: 3.5}},
        fixtures=[{"id": 90, "event": 14, "team_h": 1, "team_a": 9}],
        fixture_odds={90: {"home_win": 1.7, "api_key": "do-not-log", "provider": "vendor"}},
    )

    assert [record["player_id"] for record in records] == [1, 2]
    assert records[0]["projection_by_gameweek"] == {"14": 3.0, "15": 2.0}
    assert records[0]["signals"]["ep_next"] == 3.1
    assert records[0]["signals"]["penalties_order"] == 1
    assert records[1]["signals"]["corners_and_indirect_freekicks_order"] == 2
    assert records[0]["signals"]["odds"] == {"90": {"home_win": 1.7}}
    assert records[1]["signals"]["odds"] == {}


def test_log_is_bounded_and_replacing_a_run_does_not_duplicate_it(tmp_path: Path) -> None:
    log = ShadowLog(tmp_path, max_records=2)
    first = {"run_id": "old", "gameweek": 1, "player_id": 1}
    newer = {"run_id": "new", "gameweek": 2, "player_id": 2}
    log.append([first])
    log.append([newer])
    log.append([{**first, "gameweek": 3}])

    saved = [json.loads(line) for line in log.path.read_text().splitlines()]
    assert saved == [newer, {**first, "gameweek": 3}]
    log.append([{**first, "gameweek": 4}])
    assert len(log.read()) == 2


def test_report_compares_ep_next_and_projection_and_summarizes_set_piece_residuals() -> None:
    records = [
        {
            "run_id": "r1",
            "gameweek": 14,
            "player_id": 1,
            "projection": 4.0,
            "signals": {
                "ep_next": 6.0,
                "penalties_order": 1,
                "corners_and_indirect_freekicks_order": None,
            },
        },
        {
            "run_id": "r2",
            "gameweek": 14,
            "player_id": 2,
            "projection": 5.0,
            "signals": {
                "ep_next": 3.0,
                "penalties_order": None,
                "corners_and_indirect_freekicks_order": 1,
            },
        },
    ]

    report = build_report(records, gameweek=14, actual_points={1: 8, 2: 2})

    assert report["points_forecasts"]["ep_next"] == {
        "players": 2,
        "mae": 1.5,
        "bias": 0.5,
    }
    assert report["points_forecasts"]["projection"] == {
        "players": 2,
        "mae": 3.5,
        "bias": 0.5,
    }
    penalty = report["set_pieces"]["penalties_order"]
    assert penalty["coverage"] == {"players": 1, "eligible": 2, "rate": 0.5}
    assert penalty["on_duty"]["mean_residual"] == 4.0
    assert penalty["off_duty"]["mean_residual"] == -3.0


def test_shadow_report_compares_clean_sheet_odds_with_finished_fixtures_and_projection() -> None:
    report = build_report(
        [
            {
                "run_id": "r1",
                "gameweek": 14,
                "player_id": 1,
                "projection": 4.0,
                "clean_sheet_projection_term": 0.8,
                "signals": {"ep_next": 4.0, "odds": {"91": {"home_clean_sheet": 0.6}}},
                "odds_usage": {"credits_used": 4, "credits_remaining": 496},
            }
        ],
        gameweek=14,
        actual_points={1: 4},
        fixtures=[{"id": 91, "finished": True, "team_h_score": 0, "team_a_score": 2}],
    )

    assert report["odds_clean_sheets"] == {
        "teams": 1,
        "mean_implied_clean_sheet_probability": 0.6,
        "actual_clean_sheets": 1,
        "actual_clean_sheet_rate": 1.0,
        "brier_score": 0.16,
        "projection_clean_sheet_term_points": 0.8,
    }
    assert report["odds_usage"] == {"credits_used": 4, "credits_remaining": 496}


def test_shadow_report_command_joins_fpl_points_and_writes_report(tmp_path: Path) -> None:
    from argparse import Namespace

    from fpl_agent.shadow_cli import run

    class Client:
        def get(self, path: str):
            if path == "/bootstrap-static/":
                return type("Response", (), {"body": {"events": [{"id": 14, "finished": True}]}})()
            if path == "/fixtures/":
                return type("Response", (), {"body": []})()
            assert path == "/event/14/live/"
            return type(
                "Response",
                (),
                {"body": {"elements": [{"id": 7, "stats": {"total_points": 5}}]}},
            )()

    ShadowLog(tmp_path).append(
        [
            {
                "run_id": "r",
                "gameweek": 14,
                "player_id": 7,
                "projection": 4.0,
                "signals": {"ep_next": 3.0},
            }
        ]
    )
    output = tmp_path / "report.md"

    status = run(Namespace(gameweek=14, output=output, data_dir=tmp_path), client=Client())

    assert status == 0
    report = output.read_text()
    assert "| ep_next | 1 | 2.00 | 2.00 |" in report
    assert "| projection | 1 | 1.00 | 1.00 |" in report
    assert "Odds clean-sheet signal" in report


def test_disabled_odds_source_has_no_external_behavior() -> None:
    from fpl_agent.shadow import DisabledOddsSource

    assert DisabledOddsSource().fetch({1, 2}) == {}


def test_odds_api_adapter_normalizes_prices_caches_gameweek_and_records_credit_headers(
    tmp_path: Path,
) -> None:
    from fpl_agent.odds_api import OddsApiSource

    class Response:
        headers = {"x-requests-used": "12", "x-requests-remaining": "488"}

        def raise_for_status(self) -> None:
            pass

        def json(self):
            return [
                {
                    "id": "event-8",
                    "home_team": "Arsenal",
                    "away_team": "Chelsea",
                    "bookmakers": [
                        {
                            "markets": [
                                {
                                    "key": "h2h",
                                    "outcomes": [
                                        {"name": "Arsenal", "price": 2.0},
                                        {"name": "Draw", "price": 4.0},
                                        {"name": "Chelsea", "price": 4.0},
                                    ],
                                },
                                {
                                    "key": "team_totals",
                                    "outcomes": [
                                        {
                                            "name": "Over",
                                            "point": 0.5,
                                            "description": "Arsenal",
                                            "price": 2.0,
                                        },
                                        {
                                            "name": "Under",
                                            "point": 0.5,
                                            "description": "Arsenal",
                                            "price": 2.0,
                                        },
                                        {
                                            "name": "Over",
                                            "point": 0.5,
                                            "description": "Chelsea",
                                            "price": 1.5,
                                        },
                                        {
                                            "name": "Under",
                                            "point": 0.5,
                                            "description": "Chelsea",
                                            "price": 3.0,
                                        },
                                    ],
                                },
                            ]
                        }
                    ],
                }
            ]

    class Http:
        calls = 0

        def get(self, *_args, **_kwargs):
            self.calls += 1
            return Response()

    http = Http()
    key_file = tmp_path / "odds-api-key"
    key_file.write_text("secret-key")
    source = OddsApiSource(key_file=key_file, http=http)
    fixtures = [
        {
            "id": 8,
            "event": 14,
            "team_h": 1,
            "team_a": 2,
            "team_h_name": "Arsenal",
            "team_a_name": "Chelsea",
        }
    ]

    result = source.fetch(fixtures)
    assert result.fixture_odds[8]["home_win"] == 0.5
    assert result.fixture_odds[8]["draw"] == 0.25
    assert result.fixture_odds[8]["home_clean_sheet"] == 0.5
    assert result.fixture_odds[8]["away_clean_sheet"] == 0.333333
    assert result.credits_used == 12
    assert result.credits_remaining == 488
    assert source.fetch(fixtures) is result
    assert http.calls == 2


def test_odds_api_adapter_requires_a_key_without_making_an_http_request(tmp_path: Path) -> None:
    import pytest

    from fpl_agent.odds_api import MissingOddsApiKey, OddsApiSource

    class Http:
        calls = 0

        def get(self, *_args, **_kwargs):
            self.calls += 1
            raise AssertionError("HTTP is disabled without the credential file")

    http = Http()
    source = OddsApiSource(key_file=tmp_path / "missing-key", http=http)
    with pytest.raises(MissingOddsApiKey):
        source.fetch([{"id": 1, "event": 14, "team_h_name": "Arsenal", "team_a_name": "Chelsea"}])
    assert http.calls == 0
