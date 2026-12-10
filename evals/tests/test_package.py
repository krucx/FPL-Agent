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
            if schema and schema.get("properties", {}).get("dimensions"):
                assert "The captain returned eight points" in prompt
                assert '"gameweek": 4' in prompt
                assert schema["type"] == "object"
                assert schema["required"] == ["dimensions", "mean"]
                return BackendResult(
                    json.dumps(
                        {
                            "dimensions": {
                                key: {"score": 0.8, "reason": "The output supports this score."}
                                for key in ("faithfulness", "clarity", "tone", "strategy")
                            },
                            "mean": 0.8,
                        }
                    )
                )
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


def test_judge_scores_every_prompt_with_validated_dimensions_and_records_models():
    import json

    from fpl_agent.llm.backends import BackendResult
    from fpl_agent.llm.router import NodeConfig, ProviderChoice, Router, RouterConfig

    from fpl_evals.runner import HistoryReplay, ReplayObservation, run_evaluation

    judged_prompts = []

    class Backend:
        def complete(self, prompt, *, system, schema, model):
            assert model == "judge-model"
            if schema:
                judged_prompts.append((prompt, system))
                assert schema["required"] == ["dimensions", "mean"]
                assert set(schema["properties"]["dimensions"]["properties"]) == {
                    "faithfulness",
                    "clarity",
                    "tone",
                    "strategy",
                }
                return BackendResult(
                    json.dumps(
                        {
                            "dimensions": {
                                key: {"score": 0.8, "reason": f"{key} is supported."}
                                for key in ("faithfulness", "clarity", "tone", "strategy")
                            },
                            "mean": 0.8,
                        }
                    )
                )
            return BackendResult("{}")

    def make_router(*, model, call_cap, judge_model=None):
        return Router(
            {"fake": Backend()},
            RouterConfig(
                {
                    "eval": NodeConfig((ProviderChoice("fake", model),)),
                    "eval_judge": NodeConfig((ProviderChoice("fake", judge_model),)),
                },
                call_cap,
            ),
        )

    outputs = {
        "explain": "Plan explanation",
        "interpret": '{"risk_aversion": 0.4}',
        "shortlist-curation": '[{"reason":"good value"}]',
        "retrospective": "The Plan earned 42 points.",
    }

    result = run_evaluation(
        HistoryReplay(2026, 2026, 4, {1: 5}, {1: 90}),
        prompt_version="explain-v1",
        model="generator-model",
        replay=lambda *_args, **_kwargs: ReplayObservation(
            plan={"starting_xi": [1], "captain": 1, "hit_cost": 0},
            schema_valid=True,
            ungrounded_claims=0,
            preference_adherence=1.0,
            prompt_outputs=outputs,
        ),
        router_factory=make_router,
        judge=True,
        judge_model="judge-model",
    )

    assert len(judged_prompts) == 4
    assert set(result.judge_results) == set(outputs)
    assert all(item["mean"] == 0.8 for item in result.judge_results.values())
    assert result.model == "generator-model"
    assert result.judge_model == "judge-model"
    assert result.to_dict()["generator_model"] == "generator-model"
    assert result.to_dict()["judge_model"] == "judge-model"
    assert len(result.call_records) == 4


def test_judge_result_rejects_a_mean_that_does_not_match_its_dimensions():
    import pytest

    from fpl_evals.runner import validate_judge_result

    with pytest.raises(ValueError, match="mean does not match"):
        validate_judge_result(
            {
                "dimensions": {
                    key: {"score": 0.5, "reason": "Evidence from the output."}
                    for key in ("faithfulness", "clarity", "tone", "strategy")
                },
                "mean": 0.9,
            }
        )


def test_judge_result_normalizes_a_rounded_mean_to_dimension_average():
    from fpl_evals.runner import validate_judge_result

    result = validate_judge_result(
        {
            "dimensions": {
                key: {"score": score, "reason": "Evidence from the output."}
                for key, score in zip(
                    ("faithfulness", "clarity", "tone", "strategy"),
                    (0.7, 0.65, 0.8, 0.5),
                )
            },
            "mean": 0.66,
        }
    )

    assert result["mean"] == 0.6625


def test_missing_historical_retrospective_is_generated_from_scored_facts_before_judging():
    import json

    from fpl_agent.llm.backends import BackendResult
    from fpl_agent.llm.router import NodeConfig, ProviderChoice, Router, RouterConfig

    from fpl_evals.runner import HistoryReplay, ReplayObservation, run_evaluation

    calls = []

    class Backend:
        def complete(self, prompt, *, system, schema, model):
            calls.append((schema, model, prompt))
            if schema.get("properties", {}).get("went_well"):
                return BackendResult(json.dumps({"went_well": [], "went_wrong": [], "improve": []}))
            return BackendResult(
                json.dumps(
                    {
                        "dimensions": {
                            key: {"score": 0.8, "reason": "The output is supported."}
                            for key in ("faithfulness", "clarity", "tone", "strategy")
                        },
                        "mean": 0.8,
                    }
                )
            )

    def make_router(*, model, call_cap, judge_model=None):
        return Router(
            {"fake": Backend()},
            RouterConfig(
                {
                    "eval_judge": NodeConfig((ProviderChoice("fake", judge_model or model),)),
                    "retrospective": NodeConfig((ProviderChoice("fake", model),)),
                },
                call_cap,
            ),
        )

    result = run_evaluation(
        HistoryReplay(2026, 2026, 14, {1: 5}, {1: 90}, owner_override_points=4),
        prompt_version="explain-v1",
        model="generator-model",
        replay=lambda *_args, **_kwargs: ReplayObservation(
            plan={"starting_xi": [1], "captain": 1, "hit_cost": 0},
            schema_valid=True,
            ungrounded_claims=0,
            preference_adherence=1.0,
            prompt_outputs={"explain": "Plan explanation"},
        ),
        router_factory=make_router,
        judge=True,
        judge_model="judge-model",
    )

    assert len(calls) == 3
    assert calls[0][1] == "generator-model"
    assert '"gameweek": 14' in calls[0][2]
    assert set(result.judge_results) == {"explain", "retrospective"}
    assert result.judge_model == "judge-model"


def test_judge_report_lists_reasons_models_and_recurring_fault_quotes():
    from fpl_evals.judge_report import render_judge_report

    dimensions = {
        key: {"score": 0.4, "reason": "The output misses the strategy detail."}
        for key in ("faithfulness", "clarity", "tone", "strategy")
    }
    report = render_judge_report(
        [
            {
                "gameweek": 2,
                "model": "generator",
                "judge_model": "judge",
                "judge_results": {"explain": {"mean": 0.4, "dimensions": dimensions}},
            }
        ]
    )

    assert "| 2 | generator | judge | explain | 0.40 |" in report
    assert "Three most common faults" in report
    assert "The output misses the strategy detail." in report
    assert "no judged output for interpret, retrospective, shortlist-curation" in report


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


def _replay_history(extra: int = 0):
    """Two finished Gameweeks of FPL history; `extra` adds players nobody owns."""
    from fpl_evals.runner import HistoryReplay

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
    for player_id in range(1, 16 + extra):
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
        if player_id <= 15:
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
        "teams": [{"id": i, "name": f"Team{i}", "short_name": f"T{i}"} for i in range(1, 8)],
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
            "candidate_ids": list(range(1, 16 + extra)),
            "player_history": {
                pid: [
                    {
                        "round": 1,
                        "kickoff_time": "2026-08-01T14:00:00Z",
                        "value": 50,
                        "minutes": 90,
                        "total_points": 4,
                        "clean_sheets": 0,
                        "expected_goals": "0.1",
                        "expected_assists": "0.1",
                    }
                ]
                for pid in range(1, 16 + extra)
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
    return history


def test_history_replay_runs_recommendation_workflow_with_fake_router_and_selected_prompt(
    tmp_path,
):
    import json

    from fpl_agent.llm.backends import BackendResult
    from fpl_agent.llm.router import NodeConfig, ProviderChoice, Router, RouterConfig
    from fpl_agent.workflow.preferences import Preferences

    from fpl_evals.runner import run_evaluation
    from fpl_evals.workflow import WorkflowReplayEngine

    class Backend:
        def complete(self, prompt, *, system, schema, model):
            assert model == "fake-model"
            assert "Facts:" in prompt
            return BackendResult(
                json.dumps({"summary": "Plan based on provided facts", "risks": []})
            )

    history = _replay_history()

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
            "player_history": {
                1: [
                    {
                        "round": 1,
                        "fixture": 11,
                        "was_home": False,
                        "kickoff_time": "2026-08-01T14:00:00Z",
                    }
                ]
            },
        },
    )

    snapshot = _snapshot_from_history(history)

    assert snapshot.bootstrap["elements"][0]["team"] == 6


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


def test_paired_prompt_report_uses_fake_judge_scores_and_grounding_counts():
    import json

    from fpl_agent.llm.backends import BackendResult
    from fpl_agent.llm.router import NodeConfig, ProviderChoice, Router, RouterConfig

    from fpl_evals.prompt_comparison import render_prompt_comparison
    from fpl_evals.runner import HistoryReplay, ReplayObservation, run_evaluation

    class FakeJudge:
        def complete(self, prompt, *, system, schema, model):
            score = 0.9 if "explanation-explain-v2" in prompt else 0.7
            return BackendResult(
                json.dumps(
                    {
                        "dimensions": {
                            name: {"score": score, "reason": "Fake paired score."}
                            for name in ("faithfulness", "clarity", "tone", "strategy")
                        },
                        "mean": score,
                    }
                )
            )

    def router_factory(*, model, call_cap):
        return Router(
            {"fake": FakeJudge()},
            RouterConfig({"eval_judge": NodeConfig((ProviderChoice("fake", model),))}, call_cap),
        )

    results = []
    for version in ("explain-v1", "explain-v2"):
        output = f"explanation-{version}"
        evaluated = run_evaluation(
            HistoryReplay(2026, 2026, 2, {}, {}),
            prompt_version=version,
            model="fake-model",
            replay=lambda *_args, output=output, version=version, **_kwargs: ReplayObservation(
                plan={},
                schema_valid=True,
                ungrounded_claims=int(version.endswith("v2")),
                preference_adherence=1,
                prompt_outputs={"explain": output},
            ),
            router_factory=router_factory,
            judge=True,
        )
        results.append(evaluated.to_dict())

    report = render_prompt_comparison(results)

    assert "| explain | 1 | v1 | 0.700 | 0.700 | 0.700 | 0.700 | 0.700 | 0 |" in report
    assert "| explain | 1 | v2 | 0.900 | 0.900 | 0.900 | 0.900 | 0.900 | 1 |" in report, report
    partial = render_prompt_comparison(results[:1])
    assert "| explain | 1 | v1 | 0.700 |" in partial
    assert "| explain | 0 | v2 | unavailable |" in partial


def test_history_replay_scores_the_cards_the_curation_prompt_picks():
    """The replay reviews Swipes so the live curation prompt runs, accepts every transfer
    card, and hands the curated cards to the shortlist-curation judge."""
    import json

    from fpl_agent.llm.backends import BackendResult
    from fpl_agent.llm.router import NodeConfig, ProviderChoice, Router, RouterConfig
    from fpl_agent.workflow.preferences import Preferences

    from fpl_evals.runner import run_evaluation
    from fpl_evals.workflow import WorkflowReplayEngine

    class Backend:
        def complete(self, prompt, *, system, schema, model):
            if "Shortlist cards" in system:
                if "sql" in schema["properties"]:
                    sql = (
                        "SELECT player_id, name FROM players WHERE in_pool = 1 OR (owned = 1"
                        " AND in_starting_xi = 0 AND proj_gw_1 > 0) ORDER BY player_id LIMIT 10"
                    )
                    return BackendResult(json.dumps({"sql": sql, "last_query": True}))
                rows = json.loads(prompt.split("Query results: ", 1)[1].split("\n", 1)[0])
                cards = [
                    {
                        "player_id": pid,
                        "reason": "In the Candidate pool.",
                        "citations": [{"round": 1, "row": row}],
                    }
                    for row, pid, _name in rows[0]["rows"]
                ]
                return BackendResult(json.dumps({"cards": cards}))
            return BackendResult(json.dumps({"summary": "Plan based on facts", "risks": []}))

    def router_factory(*, model, call_cap):
        chain = NodeConfig((ProviderChoice("fake", model),))
        return Router(
            {"fake": Backend()},
            RouterConfig({"explain_plan": chain, "curate_shortlist": chain}, call_cap),
        )

    history = _replay_history(extra=3)
    engine = WorkflowReplayEngine(preferences=Preferences())
    router = router_factory(model="fake-model", call_cap=40)

    observation = engine(history, router, prompt_version="explain-v1", dry_run=True)

    versions = {record.prompt_version for record in router.records}
    assert "shortlist-curation-v1" in versions
    assert "shortlist-reasons-v1" not in versions
    assert "shortlist-reasons" not in observation.prompt_outputs
    curated = json.loads(observation.prompt_outputs["shortlist-curation"])
    transfers = [c["player_id"] for c in curated["cards"] if c["category"] == "transfer"]
    assert transfers == [16, 17, 18]
    assert {c["reason"] for c in curated["cards"]} == {"In the Candidate pool."}
    assert curated["queries"][0]["sql"].startswith("SELECT player_id")
    # The accepted cards may be bought: Swipes do not end the replay before a Plan.
    assert observation.plan["starting_xi"]

    result = run_evaluation(
        history,
        prompt_version="explain-v1",
        model="fake-model",
        replay=engine,
        router_factory=router_factory,
    )
    assert result.llm_calls >= 3


def test_code_picked_cards_are_not_judged_as_the_curation_prompt():
    from fpl_agent.llm.backends import BackendResult
    from fpl_agent.llm.router import NodeConfig, ProviderChoice, Router, RouterConfig
    from fpl_agent.workflow.preferences import Preferences

    from fpl_evals.workflow import WorkflowReplayEngine

    class Backend:
        def complete(self, prompt, *, system, schema, model):
            return BackendResult('{"summary": "Plan based on facts", "risks": []}')

    router = Router(
        {"fake": Backend()},
        RouterConfig({"explain_plan": NodeConfig((ProviderChoice("fake", "m"),))}, 40),
    )

    observation = WorkflowReplayEngine(preferences=Preferences())(
        _replay_history(extra=3), router, prompt_version="explain-v1", dry_run=True
    )

    assert "shortlist-curation" not in observation.prompt_outputs


def test_the_eval_router_never_searches_the_web_for_a_past_gameweek(tmp_path):
    """ADR 0004: a replay sees only what was known before its Deadline, so research is off."""
    from fpl_agent.llm.router import WEB_SEARCH_NODE

    from fpl_evals.cli import _router_factory

    router = _router_factory(tmp_path, tracer=None)(model="sonnet", call_cap=40)

    assert WEB_SEARCH_NODE not in router.config.nodes
    assert "curate_shortlist" in router.config.nodes
