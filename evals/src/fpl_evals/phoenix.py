"""Local Phoenix datasets and experiments over its REST API."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

import httpx

from fpl_evals.runner import JUDGE_PROMPTS, EvaluationResult


class PhoenixError(RuntimeError):
    """An evaluation could not be stored in Phoenix."""


@dataclass(frozen=True)
class PhoenixDataset:
    id: str
    version_id: str
    example_ids: dict[int, str]


class PhoenixStore:
    def __init__(self, http: httpx.Client) -> None:
        self.http = http

    @staticmethod
    def connect(transport: httpx.BaseTransport | None = None) -> httpx.Client:
        url = os.getenv("PHOENIX_BASE_URL", "http://127.0.0.1:6006").rstrip("/")
        try:
            parsed = urlsplit(url)
            local = (
                parsed.scheme in {"http", "https"}
                and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
                and parsed.netloc
                and parsed.username is None
                and parsed.password is None
                and not (parsed.path or parsed.query or parsed.fragment)
            )
            if local:
                return httpx.Client(base_url=url, timeout=30, trust_env=False, transport=transport)
        except (ValueError, httpx.InvalidURL):
            pass
        raise PhoenixError("PHOENIX_BASE_URL must be a loopback HTTP(S) origin")

    def check_available(self) -> None:
        self._request("GET", "/v1/datasets", params={"limit": 1})

    def dataset(self, examples: list[dict[str, Any]]) -> PhoenixDataset:
        # Content identity includes the exact scoring inputs and Preferences, independently
        # of prompt selection and whether the judge finishes scoring all selected Gameweeks.
        digest = hashlib.sha256(_canonical(examples).encode()).hexdigest()
        first, last = examples[0]["input"], examples[-1]["input"]
        name = f"FPL {first['season_start_year']} GW{first['gameweek']}-{last['gameweek']} {digest[:12]}"
        matches = self._request("GET", "/v1/datasets", params={"name": name})
        if matches:
            dataset_id = matches[0]["id"]
        else:
            uploaded = self._request(
                "POST",
                "/v1/datasets/upload",
                params={"sync": "true"},
                allow_conflict=True,
                json={
                    "action": "create",
                    "name": name,
                    "description": f"Frozen FPL history replay inputs. SHA-256 {digest}.",
                    "inputs": [example["input"] for example in examples],
                    "outputs": [example["output"] for example in examples],
                },
            )
            if uploaded is None:
                # Another CLI invocation may have uploaded these inputs after our lookup.
                matches = self._request("GET", "/v1/datasets", params={"name": name})
                if not matches:
                    raise PhoenixError(
                        f"Phoenix dataset {name!r} could not be found after upload conflict"
                    )
                dataset_id = matches[0]["id"]
            else:
                dataset_id = uploaded["dataset_id"]
        dataset = self._request("GET", f"/v1/datasets/{dataset_id}/examples")
        stored = sorted(dataset["examples"], key=lambda row: row["input"]["gameweek"])
        if _canonical(examples) != _canonical(
            [{"input": row["input"], "output": row["output"]} for row in stored]
        ):
            raise PhoenixError(
                f"Phoenix dataset {name!r} has different inputs or scoring references. "
                "Restore the original examples or rename the edited dataset before retrying."
            )
        return PhoenixDataset(
            dataset_id,
            dataset["version_id"],
            {row["input"]["gameweek"]: row["id"] for row in stored},
        )

    def create_project(self, name: str) -> str:
        project = self._request("POST", "/v1/projects", json={"name": name})
        return project["id"]

    def create_experiment(
        self, dataset: PhoenixDataset, metadata: dict[str, Any], *, name: str | None = None
    ) -> str:
        experiment = self._request(
            "POST",
            f"/v1/datasets/{dataset.id}/experiments",
            json={
                "name": name or f"{metadata['prompt_version']} · {metadata['generator_model']}",
                "description": "FPL history replay and local prompt rubric scores",
                "version_id": dataset.version_id,
                "metadata": metadata,
            },
        )
        return experiment["id"]

    def save_trace(
        self,
        project_id: str,
        example: dict[str, Any],
        result: EvaluationResult,
        started: datetime,
        ended: datetime,
    ) -> str:
        trace_id, span_id = secrets.token_hex(16), secrets.token_hex(8)
        squad = example["input"]["pre_run_squad"]
        player_ids = {str(pid) for pid in (*result.plan["starting_xi"], *result.plan["bench"])}
        player_ids.update(str(player["player_id"]) for player in squad["players"])
        output = {
            "plan": result.plan,
            "projections": result.projections,
            "actual_points": {
                pid: points
                for pid, points in example["output"]["actual_points"].items()
                if pid in player_ids
            },
            "owner_actual_points": example["output"]["owner_actual_points"],
            "score": result.score.to_dict(),
            "judgments": result.judge_results,
            "judge_status": result.judge_status,
            "judge_error": result.judge_error,
        }
        complete = (
            result.passed
            and result.judge_status == "scored"
            and result.judge_results.keys() == JUDGE_PROMPTS.keys()
        )
        ingestion = self._request(
            "POST",
            f"/v1/projects/{project_id}/spans",
            unwrap_data=False,
            json={
                "data": [
                    {
                        "name": f"GW{result.gameweek:02d} replay",
                        "context": {"trace_id": trace_id, "span_id": span_id},
                        "span_kind": "CHAIN",
                        "start_time": started.isoformat(),
                        "end_time": ended.isoformat(),
                        "status_code": "OK" if complete else "ERROR",
                        "attributes": {
                            "input.mime_type": "application/json",
                            "input.value": _canonical(
                                {"gameweek": result.gameweek, "pre_run_squad": squad}
                            ),
                            "output.mime_type": "application/json",
                            "output.value": _canonical(output),
                        },
                    }
                ]
            },
        )
        if ingestion["total_queued"] != 1:
            raise PhoenixError(f"Phoenix did not queue the GW{result.gameweek} replay span")
        return trace_id

    def save_run(
        self,
        experiment_id: str,
        example_id: str,
        result: EvaluationResult,
        started: datetime,
        ended: datetime,
        *,
        trace_id: str | None = None,
    ) -> None:
        timing = {"start_time": started.isoformat(), "end_time": ended.isoformat()}
        output = {**result.to_dict(), "prompt_outputs": result.prompt_outputs}
        run = self._request(
            "POST",
            f"/v1/experiments/{experiment_id}/runs",
            json={
                "dataset_example_id": example_id,
                "repetition_number": 1,
                "output": output,
                "trace_id": trace_id,
                **timing,
            },
        )
        annotations = [
            (name, "CODE", {"score": float(score)})
            for name, score in result.score.to_dict().items()
            if name != "judge_explanation_score" and isinstance(score, (int, float))
        ]
        for prompt, judgment in result.judge_results.items():
            annotations.append((f"{prompt}.mean", "CODE", {"score": judgment["mean"]}))
            annotations.extend(
                (
                    f"{prompt}.{dimension}",
                    "LLM",
                    {"score": item["score"], "explanation": item["reason"]},
                )
                for dimension, item in judgment["dimensions"].items()
            )
        for name, kind, score in annotations:
            self._request(
                "POST",
                "/v1/experiment_evaluations",
                json={
                    "experiment_run_id": run["id"],
                    "name": name,
                    "annotator_kind": kind,
                    "result": score,
                    **timing,
                },
            )

    def experiment_url(self, dataset: PhoenixDataset, experiment_id: str) -> str:
        return f"{str(self.http.base_url).rstrip('/')}/datasets/{dataset.id}/experiments/{experiment_id}"

    def _request(
        self,
        method: str,
        path: str,
        *,
        allow_conflict: bool = False,
        unwrap_data: bool = True,
        **kwargs: Any,
    ) -> Any:
        try:
            response = self.http.request(method, path, **kwargs)
            if allow_conflict and response.status_code == 409:
                return None
            response.raise_for_status()
            body = response.json()
            return body["data"] if unwrap_data else body
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
            reason = type(error).__name__
            if isinstance(error, httpx.HTTPStatusError):
                reason = f"HTTP {error.response.status_code}"
            raise PhoenixError(
                f"Phoenix at {str(self.http.base_url).rstrip('/')} could not complete "
                f"{method} {path} ({reason}). Run "
                "`docker compose --profile evaluation up -d phoenix` from the repository root "
                "and verify PHOENIX_BASE_URL."
            ) from None


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))
