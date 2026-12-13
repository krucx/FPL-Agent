import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fpl_agent.fpl_client import FplClient
from fpl_agent.llm.backends import BackendResult, UsageLimitError
from fpl_agent.llm.router import NodeConfig, ProviderChoice, Router, RouterConfig
from history_fixture import workflow_history

from fpl_evals import workflow
from fpl_evals.cli import main


@pytest.mark.parametrize(
    "command",
    [
        ["replay", "--gameweek", "2", "--prompt-version", "explain-v1", "--judge"],
        ["judge-history", "--from-gameweek", "2", "--to-gameweek", "3"],
    ],
)
def test_judged_cli_requires_phoenix_before_reading_history(command, tmp_path, monkeypatch, capsys):
    def unavailable(request):
        raise httpx.ConnectError("connection refused", request=request)

    monkeypatch.setenv("FPL_TEAM_ID", "7")
    status = main(
        [*command, "--model", "fake", "--data-dir", str(tmp_path)],
        client=object(),
        phoenix_transport=httpx.MockTransport(unavailable),
    )

    output = capsys.readouterr()
    assert status == 1
    assert "docker compose --profile evaluation up -d phoenix" in output.err
    assert "Saved" not in output.out
    assert not list(tmp_path.iterdir())


def offline_fpl():
    previous, current = workflow_history(2), workflow_history(3)
    raw = current.raw
    endpoints = {
        "/api/bootstrap-static/": raw["bootstrap"],
        "/api/fixtures/": raw["fixtures"],
        "/api/entry/7/history/": {"current": raw["entry_history_current"]},
        "/api/entry/7/transfers/": [],
    }
    for gameweek in (1, 2, 3):
        endpoints[f"/api/entry/7/event/{gameweek}/picks/"] = raw["picks_before_gameweek"]
    for history in (previous, current):
        endpoints[f"/api/event/{history.gameweek}/live/"] = {
            "elements": [
                {"id": pid, "stats": {"total_points": points, "minutes": 90}}
                for pid, points in history.actual_points.items()
            ]
        }
    for pid, rows in raw["player_history"].items():
        endpoints[f"/api/element-summary/{pid}/"] = {"history": rows}
    return FplClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json=endpoints[request.url.path])
        ),
        min_interval_s=0,
    )


def curation_answer(prompt, schema):
    """One query for the Candidate pool, then every row it returned as a card."""
    if "sql" in schema["properties"]:
        sql = (
            "SELECT player_id FROM players WHERE in_pool = 1 OR (owned = 1 AND in_starting_xi = 0"
            " AND proj_gw_1 > 0) ORDER BY player_id LIMIT 10"
        )
        return {"sql": sql, "last_query": True}
    rows = json.loads(prompt.split("Query results: ", 1)[1].split("\n", 1)[0])[0]["rows"]
    return {
        "cards": [
            {"player_id": pid, "reason": "In the pool.", "citations": [{"round": 1, "row": row}]}
            for row, pid in rows
        ]
    }


def offline_router(*, model, call_cap, judge_model=None):
    class Backend:
        def complete(self, prompt, *, system, schema, model):
            if "dimensions" in schema["properties"]:
                value = {
                    "dimensions": {
                        name: {"score": 0.75, "reason": "Grounded in the replay."}
                        for name in ("faithfulness", "clarity", "tone", "strategy")
                    },
                    "mean": 0.75,
                }
            elif "Shortlist cards" in system:
                value = curation_answer(prompt, schema)
            elif "went_well" in schema["properties"]:
                value = {"went_well": ["Reviewed the evidence."], "went_wrong": [], "improve": []}
            else:
                value = {"summary": "Plan based on supplied facts", "risks": []}
            return BackendResult(json.dumps(value))

    nodes = {
        name: NodeConfig((ProviderChoice("fake", model),))
        for name in ("explain_plan", "retrospective", "curate_shortlist")
    }
    nodes["eval_judge"] = NodeConfig((ProviderChoice("fake", judge_model or model),))
    return Router({"fake": Backend()}, RouterConfig(nodes, call_cap))


class FakePhoenix:
    def __init__(self):
        self.dataset = None
        self.experiments = []
        self.runs = []
        self.evaluations = []
        self.projects = []
        self.spans = []

    def __call__(self, request):
        path = request.url.path
        body = json.loads(request.content) if request.content else {}
        if path == "/v1/datasets":
            data = [{"id": "dataset-1"}] if self.dataset else []
        elif path == "/v1/datasets/upload":
            assert self.dataset is None
            self.dataset = body
            data = {"dataset_id": "dataset-1", "version_id": "dataset-version-1"}
        elif path == "/v1/datasets/dataset-1/examples":
            data = {
                "version_id": "dataset-version-1",
                "examples": [
                    {"id": f"example-{index}", "input": inputs, "output": outputs}
                    for index, (inputs, outputs) in enumerate(
                        zip(self.dataset["inputs"], self.dataset["outputs"], strict=True)
                    )
                ],
            }
        elif path == "/v1/projects":
            self.projects.append(body)
            data = {"id": f"project-{len(self.projects)}"}
        elif path.startswith("/v1/projects/") and path.endswith("/spans"):
            self.spans.extend(body["data"])
            return httpx.Response(200, json={"total_received": 1, "total_queued": 1})
        elif path == "/v1/datasets/dataset-1/experiments":
            self.experiments.append(body)
            data = {"id": f"experiment-{len(self.experiments)}"}
        elif path.startswith("/v1/experiments/") and path.endswith("/runs"):
            self.runs.append((path, body))
            data = {"id": f"run-{len(self.runs)}"}
        elif path == "/v1/experiment_evaluations":
            self.evaluations.append(body)
            data = {"id": f"evaluation-{len(self.evaluations)}"}
        else:
            raise AssertionError(f"unexpected Phoenix request {request.method} {path}")
        return httpx.Response(200, json={"data": data})


def test_judge_history_compares_versions_on_the_same_phoenix_examples(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setenv("FPL_TEAM_ID", "7")
    phoenix = FakePhoenix()
    fpl = offline_fpl()
    for version in ("explain-v1", "explain-v2"):
        assert (
            main(
                [
                    "judge-history",
                    "--from-gameweek",
                    "2",
                    "--to-gameweek",
                    "3",
                    "--prompt-version",
                    version,
                    "--model",
                    "fake",
                    "--judge-model",
                    "fake-judge",
                    "--data-dir",
                    str(tmp_path),
                ],
                client=fpl,
                router_factory=offline_router,
                phoenix_transport=httpx.MockTransport(phoenix),
            )
            == 0
        )

    assert [row["gameweek"] for row in phoenix.dataset["inputs"]] == [2, 3]
    assert [row["metadata"]["prompt_version"] for row in phoenix.experiments] == [
        "explain-v1",
        "explain-v2",
    ]
    assert [row["version_id"] for row in phoenix.experiments] == ["dataset-version-1"] * 2
    assert [run["dataset_example_id"] for _, run in phoenix.runs] == [
        "example-0",
        "example-1",
        "example-0",
        "example-1",
    ]
    output = phoenix.runs[0][1]["output"]
    assert output["prompt_outputs"]["explain"] == "Plan based on supplied facts"
    assert output["score"]["agent_points_against_override"] is not None
    assert any(
        call["prompt_version"] == "explain-v2" and call["outcome"] == "ok"
        for call in phoenix.runs[2][1]["output"]["call_records"]
    )
    annotation = next(
        item for item in phoenix.evaluations if item["name"] == "explain.faithfulness"
    )
    assert annotation["result"] == {"score": 0.75, "explanation": "Grounded in the replay."}
    assert annotation["annotator_kind"] == "LLM"
    assert "Saved in Phoenix" in capsys.readouterr().out
    assert not list(tmp_path.glob("*.json"))
    assert not list(tmp_path.glob("*.md"))


def test_incomplete_batch_keeps_the_comparison_examples_and_reports_a_failure(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setenv("FPL_TEAM_ID", "7")
    phoenix = FakePhoenix()

    status = main(
        [
            "judge-history",
            "--from-gameweek",
            "2",
            "--to-gameweek",
            "3",
            "--model",
            "fake",
            "--call-cap",
            "2",
            "--data-dir",
            str(tmp_path),
        ],
        client=offline_fpl(),
        router_factory=offline_router,
        phoenix_transport=httpx.MockTransport(phoenix),
    )

    assert status == 1
    assert [row["gameweek"] for row in phoenix.dataset["inputs"]] == [2, 3]
    assert [run["output"]["gameweek"] for _, run in phoenix.runs] == [2]
    output = capsys.readouterr()
    assert "Stopping after GW2" in output.err
    assert "Saved in Phoenix (1/2 Gameweeks)" in output.out


def test_named_history_experiment_links_a_scored_replay_trace_per_gameweek(tmp_path, monkeypatch):
    monkeypatch.setenv("FPL_TEAM_ID", "7")
    phoenix = FakePhoenix()
    name = "fpl-eval-gw02-03-test"
    assert (
        main(
            [
                "judge-history",
                "--from-gameweek",
                "2",
                "--to-gameweek",
                "3",
                "--model",
                "fake",
                "--run-name",
                name,
                "--data-dir",
                str(tmp_path),
            ],
            client=offline_fpl(),
            router_factory=offline_router,
            phoenix_transport=httpx.MockTransport(phoenix),
        )
        == 0
    )

    assert [project["name"] for project in phoenix.projects] == [name]
    assert [experiment["name"] for experiment in phoenix.experiments] == [name]
    assert [span["name"] for span in phoenix.spans] == ["GW02 replay", "GW03 replay"]
    for (_, run), span in zip(phoenix.runs, phoenix.spans, strict=True):
        assert run["trace_id"] == span["context"]["trace_id"]
        inputs = json.loads(span["attributes"]["input.value"])
        output = json.loads(span["attributes"]["output.value"])
        assert len(inputs["pre_run_squad"]["players"]) == 15
        assert len(output["plan"]["starting_xi"]) == 11
        captain = str(output["plan"]["captain"])
        assert captain in output["projections"]
        assert captain in output["actual_points"]
        assert output["judgments"]["explain"]["mean"] == 0.75


def test_judge_history_finishes_when_the_wall_clock_jumps_during_a_replay(tmp_path, monkeypatch):
    wall_time = datetime(2026, 12, 13, tzinfo=UTC)

    class JumpingWallClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return wall_time.astimezone(tz)

    def router_during_clock_change(**kwargs):
        router = offline_router(**kwargs)
        backend = router.backends["fake"]

        class Backend:
            def complete(self, *args, **kwargs):
                nonlocal wall_time
                result = backend.complete(*args, **kwargs)
                if "sql" in kwargs["schema"]["properties"]:
                    wall_time += timedelta(minutes=10)
                return result

        return Router({"fake": Backend()}, router.config)

    monkeypatch.setattr(workflow, "datetime", JumpingWallClock)
    monkeypatch.setenv("FPL_TEAM_ID", "7")
    phoenix = FakePhoenix()
    status = main(
        [
            "judge-history",
            "--from-gameweek",
            "2",
            "--to-gameweek",
            "2",
            "--model",
            "fake",
            "--data-dir",
            str(tmp_path),
        ],
        client=offline_fpl(),
        router_factory=router_during_clock_change,
        phoenix_transport=httpx.MockTransport(phoenix),
    )

    assert status == 0
    assert set(phoenix.runs[0][1]["output"]["judge_results"]) == {
        "explain",
        "interpret",
        "shortlist-curation",
        "retrospective",
    }


def test_judge_history_saves_the_gameweek_and_stops_if_a_subscription_hits_its_limit(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setenv("FPL_TEAM_ID", "7")
    phoenix = FakePhoenix()

    def router_with_exhausted_provider(**kwargs):
        router = offline_router(**kwargs)
        generator = router.backends["fake"]

        class LimitedBackend:
            def complete(self, *args, **kwargs):
                raise UsageLimitError("Subscription usage limit reached")

        nodes = {
            name: NodeConfig((ProviderChoice("limited", "fake"), *node.providers))
            for name, node in router.config.nodes.items()
        }
        return Router(
            {"limited": LimitedBackend(), "fake": generator},
            RouterConfig(nodes, router.config.call_cap),
        )

    assert (
        main(
            [
                "judge-history",
                "--from-gameweek",
                "2",
                "--to-gameweek",
                "3",
                "--model",
                "fake",
                "--data-dir",
                str(tmp_path),
            ],
            client=offline_fpl(),
            router_factory=router_with_exhausted_provider,
            phoenix_transport=httpx.MockTransport(phoenix),
        )
        == 1
    )
    assert [run["output"]["gameweek"] for _, run in phoenix.runs] == [2]
    assert "subscription usage limit reached" in capsys.readouterr().err


def test_judge_history_retains_available_examples_when_a_gameweek_cannot_be_replayed(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setenv("FPL_TEAM_ID", "7")
    phoenix = FakePhoenix()

    status = main(
        [
            "judge-history",
            "--from-gameweek",
            "1",
            "--to-gameweek",
            "2",
            "--model",
            "fake",
            "--data-dir",
            str(tmp_path),
        ],
        client=offline_fpl(),
        router_factory=offline_router,
        phoenix_transport=httpx.MockTransport(phoenix),
    )

    assert status == 1
    assert [row["gameweek"] for row in phoenix.dataset["inputs"]] == [2]
    assert phoenix.runs[0][1]["output"]["gameweek"] == 2
    output = capsys.readouterr()
    assert "GW1: Gameweek 1 has no prior squad" in output.err
    assert "Saved in Phoenix (1/2 Gameweeks)" in output.out


def test_judged_replay_reports_annotation_write_failure_without_claiming_it_was_saved(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setenv("FPL_TEAM_ID", "7")
    phoenix = FakePhoenix()

    def fail_annotation_write(request):
        if request.url.path == "/v1/experiment_evaluations":
            return httpx.Response(503)
        return phoenix(request)

    status = main(
        [
            "replay",
            "--gameweek",
            "2",
            "--prompt-version",
            "explain-v1",
            "--judge",
            "--model",
            "fake",
            "--data-dir",
            str(tmp_path),
        ],
        client=offline_fpl(),
        router_factory=offline_router,
        phoenix_transport=httpx.MockTransport(fail_annotation_write),
    )

    assert status == 1
    output = capsys.readouterr()
    assert "HTTP 503" in output.err
    assert "Saved in Phoenix" not in output.out
    assert not list(tmp_path.glob("*.json"))
