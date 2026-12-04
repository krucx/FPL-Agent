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
            if schema and schema.get("type") == "number":
                assert "The captain returned eight points" in prompt
                return BackendResult("0.8")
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
        )

    result = run_evaluation(
        HistoryReplay(2026, 2026, 4, {1: 5}, {1: 90}),
        prompt_version="explain-v2",
        model="model-b",
        replay=replay,
        router_factory=make_router,
    )

    assert result.call_cap == 40
    assert result.llm_calls == 2
    assert result.score.realised_points == 10
    assert result.score.judge_explanation_score == 0.8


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
                            "elements": [{"id": 1, "element_type": 1}],
                        }
                    },
                )()
            if path == "/event/4/live/":
                return type(
                    "Response",
                    (),
                    {
                        "body": {
                            "elements": [{"id": 1, "stats": {"total_points": 7, "minutes": 90}}]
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
                                {"round": 3, "value": 54},
                                {"round": 4, "value": 55},
                            ]
                        }
                    },
                )()
            if path == "/fixtures/":
                return type("Response", (), {"body": [{"event": 4}]})()
            raise AssertionError(path)

    client = Client()
    history = load_gameweek_history(client, 4, cache_dir=tmp_path)
    first_request_count = len(client.requests)
    same_history = load_gameweek_history(client, 4, cache_dir=tmp_path)

    assert history.actual_points == {1: 7}
    assert history.minutes_played == {1: 90}
    assert history.season_start_year == history.current_season_start_year == 2026
    assert history.raw["player_history"][1] == [{"round": 3, "value": 54}]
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
