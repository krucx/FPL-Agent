import fpl_evals


def test_package_imports():
    assert fpl_evals.__doc__


def test_scores_realised_points_and_labels_replay_availability_approximate():
    from fpl_evals.scoring import score_replay

    result = score_replay(
        plan={"starting_xi": [1, 2], "captain": 1, "hit_cost": 0, "chip": None},
        actual_points={1: 8, 2: 2},
        availability={1: 90, 2: 90},
        ungrounded_claims=0,
        schema_valid=True,
        preference_adherence=1.0,
    )

    assert result.realised_points == 18  # XI 10 + captain's additional 8
    assert result.captain_hit_rate is True
    assert result.hit_efficiency == 0
    assert result.ungrounded_claims == 0
    assert result.replay_label == "approximate availability"


def test_eval_replay_uses_router_model_prompt_and_default_cap():
    import json

    from fpl_agent.llm.backends import BackendResult
    from fpl_agent.llm.router import NodeConfig, ProviderChoice, Router, RouterConfig

    from fpl_evals.runner import HistoryReplay, ReplayObservation, run_evaluation

    class Backend:
        def complete(self, prompt, *, system, schema, model):
            assert model == "model-b"
            if schema and schema.get("properties", {}).get("score"):
                assert "The captain returned eight points" in prompt
                assert '"gameweek": 4' in prompt
                assert schema["type"] == "object"
                assert schema["required"] == ["score"]
                return BackendResult(json.dumps({"score": 0.8}))
            return BackendResult(json.dumps({"ok": True}))

    def make_router(*, model, call_cap):
        return Router(
            {"fake": Backend()},
            RouterConfig(
                {
                    "eval": NodeConfig((ProviderChoice("fake", model),)),
                    "eval_judge": NodeConfig((ProviderChoice("fake", model),)),
                },
                call_cap,
            ),
        )

    def replay(history, router, *, prompt_version, dry_run):
        assert history.gameweek == 4
        assert prompt_version == "explain-v2"
        assert dry_run is True
        router.call("eval", "historic preference", prompt_version=prompt_version)
        return ReplayObservation(
            plan={"starting_xi": [1], "captain": 1, "hit_cost": 0},
            schema_valid=True,
            ungrounded_claims=0,
            preference_adherence=1.0,
            explanation="The captain returned eight points.",
            preferences={"strategy": "captain returns"},
            snapshot_context='{"gameweek": 4}',
        )

    result = run_evaluation(
        HistoryReplay(2026, 2026, 4, {1: 5}, {1: 90}),
        prompt_version="explain-v2",
        model="model-b",
        replay=replay,
        router_factory=make_router,
        judge=True,
    )

    assert result.call_cap == 40
    assert result.llm_calls == 2
    assert result.prompt_name == "explain"
    assert result.score.realised_points == 10
    assert result.score.judge_explanation_score == 0.8
    assert result.judge_status == "scored"
    assert [record["node"] for record in result.call_records] == ["eval", "eval_judge"]


def test_history_loader_reads_only_a_finished_gameweek_from_the_current_fpl_season(tmp_path):
    from fpl_evals.history import load_gameweek_history

    class Client:
        def __init__(self):
            self.requests = []

        def get(self, path):
            self.requests.append(path)
            if path == "/bootstrap-static/":
                return type(
                    "Response",
                    (),
                    {
                        "body": {
                            "events": [
                                {
                                    "id": 4,
                                    "finished": True,
                                    "deadline_time": "2026-09-19T10:00:00Z",
                                }
                            ],
                            "elements": [
                                {"id": 1, "element_type": 1},
                                {"id": 2, "element_type": 1},
                            ],
                        }
                    },
                )()
            if path == "/event/4/live/":
                return type(
                    "Response",
                    (),
                    {
                        "body": {
                            "elements": [
                                {"id": 1, "stats": {"total_points": 50, "minutes": 90}},
                                {"id": 2, "stats": {"total_points": 1, "minutes": 90}},
                            ]
                        }
                    },
                )()
            if path == "/element-summary/1/":
                return type(
                    "Response",
                    (),
                    {
                        "body": {
                            "history": [
                                {"round": 3, "value": 54, "total_points": 1},
                                {"round": 4, "value": 55, "total_points": 50},
                            ]
                        }
                    },
                )()
            if path == "/element-summary/2/":
                return type(
                    "Response",
                    (),
                    {"body": {"history": [{"round": 3, "value": 50, "total_points": 4}]}},
                )()
            if path == "/fixtures/":
                return type("Response", (), {"body": [{"event": 4}]})()
            raise AssertionError(path)

    client = Client()
    history = load_gameweek_history(
        client,
        4,
        cache_dir=tmp_path,
        candidate_limit_per_position=1,
        extra_candidate_ids=[1],
    )
    first_request_count = len(client.requests)
    same_history = load_gameweek_history(client, 4, cache_dir=tmp_path)

    assert history.actual_points == {1: 50, 2: 1}
    assert history.minutes_played == {1: 90, 2: 90}
    assert history.season_start_year == history.current_season_start_year == 2026
    assert history.raw["player_history"][1] == [{"round": 3, "value": 54, "total_points": 1}]
    assert history.raw["candidate_ids"] == [1, 2]
    assert same_history.gameweek == 4
    assert len(client.requests) == first_request_count
    assert list(tmp_path.glob("*.json"))


def test_evaluation_rejects_prior_seasons():
    import pytest

    from fpl_evals.runner import HistoryReplay, run_evaluation

    with pytest.raises(ValueError, match="current season"):
        run_evaluation(
            HistoryReplay(2025, 2026, 4, {}, {}),
            prompt_version="v1",
            model="model-a",
            replay=lambda *_args, **_kwargs: None,
            router_factory=lambda **_kwargs: None,
        )


def test_evaluation_rejects_call_caps_above_session_limit():
    import pytest

    from fpl_evals.runner import HistoryReplay, run_evaluation

    with pytest.raises(ValueError, match="cannot exceed 40"):
        run_evaluation(
            HistoryReplay(2026, 2026, 2, {}, {}),
            prompt_version="v1",
            model="model-a",
            replay=lambda *_args, **_kwargs: None,
            router_factory=lambda **_kwargs: None,
            call_cap=41,
        )


def test_history_replay_runs_recommendation_workflow_with_fake_router_and_selected_prompt(
    tmp_path,
):
    import json

    from fpl_agent.llm.backends import BackendResult
    from fpl_agent.llm.router import NodeConfig, ProviderChoice, Router, RouterConfig
    from fpl_agent.workflow.preferences import Preferences

    from fpl_evals.runner import HistoryReplay, run_evaluation
    from fpl_evals.workflow import WorkflowReplayEngine

    class Backend:
        def complete(self, prompt, *, system, schema, model):
            assert model == "fake-model"
            assert "Facts:" in prompt
            return BackendResult(
                json.dumps({"summary": "Plan based on provided facts", "risks": []})
            )

    events = [
        {"id": 1, "finished": True, "deadline_time": "2026-08-01T10:00:00Z"},
        {"id": 2, "finished": True, "deadline_time": "2026-08-08T10:00:00Z"},
        {"id": 3, "is_next": True, "deadline_time": "2026-08-15T10:00:00Z"},
        {"id": 4, "deadline_time": "2026-08-22T10:00:00Z"},
    ]
    elements = []
    picks = []
    points = {}
    minutes = {}
    position_by_player = {}
    for player_id in range(1, 16):
        position = 1 if player_id <= 2 else 2 if player_id <= 7 else 3 if player_id <= 12 else 4
        team = (player_id - 1) // 3 + 1
        elements.append(
            {
                "id": player_id,
                "element_type": position,
                "team": team,
                "now_cost": 50,
                "cost_change_start": 0,
                "web_name": f"Player{player_id}",
                "status": "a",
                "chance_of_playing_next_round": 100,
                "minutes": 90,
                "form": "4.0",
                "points_per_game": "4.0",
                "clean_sheets": 1,
                "expected_goals_per_90": "0.1",
                "expected_assists_per_90": "0.1",
                "total_points": 10,
            }
        )
        picks.append({"element": player_id, "position": player_id})
        points[player_id] = player_id
        minutes[player_id] = 90
        position_by_player[player_id] = position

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
    history = HistoryReplay(
        2026,
        2026,
        2,
        points,
        minutes,
        raw={
            "bootstrap": bootstrap,
            "fixtures": [
                {
                    "event": 2,
                    "team_h": 1,
                    "team_a": 2,
                    "team_h_difficulty": 3,
                    "team_a_difficulty": 3,
                },
                {
                    "event": 3,
                    "team_h": 3,
                    "team_a": 4,
                    "team_h_difficulty": 3,
                    "team_a_difficulty": 3,
                },
            ],
            "position_by_player": position_by_player,
            "candidate_ids": list(range(1, 16)),
            "player_history": {
                pid: [
                    {
                        "round": 1,
                        "value": 50,
                        "minutes": 90,
                        "total_points": 4,
                        "clean_sheets": 0,
                        "expected_goals": "0.1",
                        "expected_assists": "0.1",
                    }
                ]
                for pid in range(1, 16)
            },
            "picks_before_gameweek": {"picks": picks},
            "entry_history_current": [{"event": 1, "bank": 0, "value": 750}],
            "transfers_before_gameweek": [
                {
                    "event": 1,
                    "element_in": 2,
                    "element_in_cost": 53,
                    "element_out": 15,
                    "element_out_cost": 50,
                }
            ],
            "transfers_for_gameweek": [],
        },
    )

    def router_factory(*, model, call_cap):
        return Router(
            {"fake": Backend()},
            RouterConfig({"explain_plan": NodeConfig((ProviderChoice("fake", model),))}, call_cap),
        )

    engine = WorkflowReplayEngine(preferences=Preferences())
    result = run_evaluation(
        history,
        prompt_version="explain-v1",
        model="fake-model",
        replay=engine,
        router_factory=router_factory,
    )

    assert result.llm_calls == 1
    assert result.prompt_version == "explain-v1"
    assert result.score.replay_label == "approximate availability"
    assert result.score.realised_points > 0
    assert result.preferences == Preferences().model_dump(mode="json")


def test_history_team_reconstructs_selling_prices_from_fpl_history_schema():
    from fpl_evals.runner import HistoryReplay
    from fpl_evals.workflow import _team_from_history

    elements = [
        {"id": player_id, "now_cost": 50, "cost_change_start": 0} for player_id in range(1, 16)
    ]
    picks = [{"element": player_id, "position": player_id} for player_id in range(1, 16)]
    history = HistoryReplay(
        2026,
        2026,
        2,
        {},
        {},
        raw={
            "bootstrap": {"elements": elements, "game_settings": {"transfers_cap": 5}},
            "picks_before_gameweek": {"picks": picks},
            "entry_history_current": [{"event": 1, "bank": 0, "value": 750}],
            "player_history": {
                1: [{"round": 1, "value": 55}],
                2: [{"round": 1, "value": 57}],
            },
            "transfers_before_gameweek": [{"event": 1, "element_in": 2, "element_in_cost": 53}],
        },
    )

    team = _team_from_history(history)

    assert team.players[0].selling_price == 52
    assert team.players[1].selling_price == 55


def test_history_snapshot_uses_the_players_historical_club():
    from fpl_evals.runner import HistoryReplay
    from fpl_evals.workflow import _snapshot_from_history

    history = HistoryReplay(
        2026,
        2026,
        2,
        {},
        {},
        raw={
            "bootstrap": {
                "events": [{"id": 2, "deadline_time": "2026-08-08T10:00:00Z"}],
                "elements": [{"id": 1, "team": 99, "element_type": 2}],
            },
            "fixtures": [
                {"id": 11, "event": 1, "team_h": 5, "team_a": 6},
                {"id": 12, "event": 2, "team_h": 6, "team_a": 5},
            ],
            "candidate_ids": [1],
            "player_history": {1: [{"round": 1, "fixture": 11, "was_home": False}]},
        },
    )

    snapshot = _snapshot_from_history(history)

    assert snapshot.bootstrap["elements"][0]["team"] == 6
    assert snapshot.bootstrap["elements"][0]["status"] == "a"
    assert snapshot.bootstrap["elements"][0]["chance_of_playing_next_round"] == 100


def test_history_candidate_pool_uses_pre_gameweek_points():
    from fpl_evals.history import _top_candidates_from_history

    candidates = _top_candidates_from_history(
        {
            1: [{"round": 1, "total_points": 1}, {"round": 2, "total_points": 2}],
            2: [{"round": 1, "total_points": 4}, {"round": 2, "total_points": 3}],
        },
        {1: 3, 2: 3},
        limit_per_position=1,
    )

    assert candidates == [2]


def test_fpl_eval_cli_requires_login_without_fetching_history(monkeypatch, capsys):
    from fpl_evals import cli

    monkeypatch.delenv("FPL_TEAM_ID", raising=False)
    monkeypatch.setattr(
        cli, "resolve_team_id", lambda: (_ for _ in ()).throw(ValueError("run make fpl-login"))
    )
    assert cli.main(["replay", "--gameweek", "2", "--prompt-version", "v1", "--model", "fake"])
    assert "make fpl-login" in capsys.readouterr().err


def test_eval_cli_normalizes_documented_claude_model_alias():
    from fpl_evals.cli import normalize_model

    assert normalize_model("claude-sonnet") == "sonnet"
    assert normalize_model("sonnet") == "sonnet"
