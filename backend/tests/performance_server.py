"""Serve an isolated, offline copy of saved data for the browser performance profile."""

import argparse
import json
import os
import shlex
import shutil
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest.mock import patch

import httpx
import uvicorn
from fastapi import Request

sys.path.insert(0, str(Path(__file__).parent / "workflow"))

from wf_support import GOOD_EXPLANATION, NO_OPINION, reply, router_factory  # noqa: E402

from fpl_agent.api import create_app  # noqa: E402
from fpl_agent.applier import FplAccountReader, PlanApplier, SignedInTeam  # noqa: E402
from fpl_agent.fpl_client import FplClient  # noqa: E402
from fpl_agent.image_cache import ImageCache  # noqa: E402
from fpl_agent.retro import RetrospectiveService  # noqa: E402
from fpl_agent.snapshot import SnapshotStore  # noqa: E402
from fpl_agent.workflow.lessons import LessonEvidence  # noqa: E402
from fpl_agent.workflow.store import AgentStore  # noqa: E402


def copy_data(source: Path, target: Path) -> None:
    # The source is a stopped copy. Copy the WAL alongside its database without opening
    # SQLite on the source (even a read-only connection may create sidecar files there).
    shutil.copyfile(source / "agent.db", target / "agent.db")
    for name in (
        "agent.db-wal",
        "approvals.jsonl",
        "retrospectives.json",
        "review-state.json",
        "team.json",
    ):
        if (source / name).is_file():
            shutil.copyfile(source / name, target / name)
    for name in ("snapshots", "images"):
        if (source / name).is_dir():
            shutil.copytree(source / name, target / name)


def saved_team(root: Path) -> SignedInTeam:
    if (root / "team.json").is_file():
        team = json.loads((root / "team.json").read_text())
    else:
        team = json.loads((root / "review-state.json").read_text())["record"]["team"]
    return SignedInTeam(
        1,
        {
            "picks": [
                {
                    "element": p.get("id", p.get("player_id")),
                    "selling_price": p["selling_price"],
                    "position": i,
                    "is_captain": p.get("id") == team["captain"] if "captain" in team else i == 1,
                    "is_vice_captain": (
                        p.get("id") == team["vice_captain"] if "vice_captain" in team else i == 2
                    ),
                }
                for i, p in enumerate(team["players"], start=1)
            ],
            "transfers": {"bank": team["bank"], "limit": team["free_transfers"]},
        },
    )


class ReplayAccount(FplAccountReader):
    def __init__(self, team: SignedInTeam) -> None:
        self.team = team

    def my_team(self, team_id_override: int | None = None) -> SignedInTeam:
        return self.team

    def manager_history_chips(self, entry_id: int) -> list[dict[str, Any]]:
        return []

    def save_picks(self, *_args, **_kwargs) -> None:
        raise AssertionError("An offline profile cannot write to FPL")


def serve(root: Path, dist: Path, port: int, nonce: str, *, final_prior: bool = False) -> None:
    for name in ("FPL_TEAM_ID", "FPL_OBSERVABILITY_ENABLED"):
        os.environ.pop(name, None)
    os.environ.update(
        FPL_DRY_RUN="1",
        FPL_METRICS_ENABLED="1",
        FPL_CREDENTIAL_FILE=str(root / "unused-token"),
        FPL_ODDS_API_KEY_FILE=str(root / "unused-odds-key"),
        FPL_CLAUDE_OAUTH_TOKEN_FILE=str(root / "unused-claude-token"),
        FPL_CODEX_SUBSCRIPTION_ONLY="1",
        CODEX_HOME=str(root / "unused-codex-home"),
    )
    # The subscription status endpoint still exercises exec using disposable CLI doubles.
    binaries = root / "bin"
    binaries.mkdir()
    Path(os.environ["FPL_CLAUDE_OAUTH_TOKEN_FILE"]).write_text("offline-fake")
    codex_home = Path(os.environ["CODEX_HOME"])
    codex_home.mkdir()
    (codex_home / "auth.json").write_text("{}")
    for name, script in {
        "claude": "echo " + shlex.quote(json.dumps({"result": "OK"})),
        "codex": 'while [ "$1" != "-o" ]; do shift; done; echo OK > "$2"',
    }.items():
        path = binaries / name
        path.write_text(f"#!/bin/sh\n{script}\n")
        path.chmod(0o700)
    os.environ["PATH"] = f"{binaries}{os.pathsep}{os.environ['PATH']}"

    store = SnapshotStore(root)
    recorded = store.latest()
    if recorded is None:
        raise ValueError("The source must contain a saved Snapshot and a team or review-state file")
    snapshot_path = store.paths(recorded.gameweek)[-1]
    if final_prior:
        # Exercise the conditional screen even when the source's prior results are provisional.
        # Replay a saved report at the prior slot, leaving the original capture untouched.
        prior = recorded.gameweek - 1
        event = next(event for event in recorded.bootstrap["events"] if event["id"] == prior)
        event.update(finished=True, data_checked=True)
        store.save(recorded)
        reports = root / "retrospectives.json"
        history = json.loads(reports.read_text())
        report = next((item for item in history if item["gameweek"] == prior), history[-1])
        history = [item for item in history if item["gameweek"] != prior]
        reports.write_text(
            json.dumps([*history, {**report, "gameweek": prior, "reviewed_at": None}])
        )

    # Preserve Run history, but allow the replay to start from Data even if the copy
    # contains an unfinished Run from an older checkpoint schema.
    runs = AgentStore(root / "agent.db")
    for run in runs.list_runs(limit=500):
        if run.status in {"paused", "running"}:
            run.status = "failed"
            runs.save_run(run)
    if final_prior and not runs.load_lessons():
        target = recorded.bootstrap["element_types"][0]["id"]
        club = recorded.bootstrap["elements"][0]["team"]
        for gw in range(recorded.gameweek - 5, recorded.gameweek):
            runs.save_lesson_evidence(gw, [LessonEvidence(club, "Profile", target, 20, 10, -1.0)])
        for lesson in runs.load_lessons():  # ignored, so the profiled Projections stay the same
            runs.set_lesson_enabled(lesson.id, False)

    def fetch_snapshot():
        return store.load(snapshot_path)

    def fpl_response(request: httpx.Request) -> httpx.Response:
        source = recorded.responses.get(request.url.path.removeprefix("/api"))
        return httpx.Response(200, json=source.body) if source else httpx.Response(404)

    reader = ReplayAccount(saved_team(root))
    clock = lambda: recorded.taken_at  # noqa: E731
    # Faked LLM responses are only needed for a new Run. Real saved history remains in the copy.
    router = router_factory([reply(NO_OPINION), reply(GOOD_EXPLANATION)] * 20)
    retrospectives = RetrospectiveService(
        root,
        client=FplClient(transport=httpx.MockTransport(fpl_response), min_interval_s=0),
        entry_id=1,
        router_factory=router,
        now=clock,
    )
    started = time.perf_counter()
    app = create_app(
        root,
        frontend_dist=dist,
        account_reader=reader,
        fetch_snapshot=fetch_snapshot,
        plan_applier=PlanApplier(reader, dry_run=True),
        router_factory=router,
        retrospectives=retrospectives,
        now=clock,
    )

    @app.middleware("http")
    async def replay_identity(request: Request, dispatch):
        response = await dispatch(request)
        response.headers["X-FPL-Performance-Replay"] = nonce
        return response

    print(
        f"App factory {1000 * (time.perf_counter() - started):.1f} ms; "
        f"GW {recorded.gameweek}, {len(recorded.bootstrap['elements'])} players",
        flush=True,
    )
    with patch.object(ImageCache, "warm"):
        uvicorn.run(app, host="127.0.0.1", port=port, access_log=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="a pre-existing, private copy of real app data")
    parser.add_argument("dist", type=Path)
    parser.add_argument("port", type=int)
    parser.add_argument("nonce")
    parser.add_argument("--final-prior", action="store_true")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="fpl-perf-replay-") as directory:
        root = Path(directory)
        copy_data(args.source.resolve(), root)
        serve(root, args.dist.resolve(), args.port, args.nonce, final_prior=args.final_prior)
