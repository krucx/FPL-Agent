"""Command line for history-based recommendation evaluation."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from fpl_agent.applier import ApplyError, FplAccountReader, KeychainTokenStore
from fpl_agent.fpl_client import FplClient
from fpl_agent.llm.router import NodeConfig, ProviderChoice, Router, RouterConfig
from fpl_agent.telemetry import setup_tracing
from fpl_agent.workflow.service import default_router_factory
from fpl_agent.workflow.store import AgentStore

from fpl_evals.history import HistoryReplaySource
from fpl_evals.runner import DEFAULT_CALL_CAP, run_evaluation
from fpl_evals.workflow import WorkflowReplayEngine


def main(
    argv: list[str] | None = None,
    *,
    client: FplClient | None = None,
    router_factory: Any = None,
) -> int:
    parser = argparse.ArgumentParser(prog="fpl-eval")
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    commands = parser.add_subparsers(dest="command", required=True)
    replay = commands.add_parser("replay", help="evaluate a completed current-season Gameweek")
    replay.add_argument("--gameweek", type=int, required=True)
    replay.add_argument("--prompt-version", required=True)
    replay.add_argument("--model", required=True)
    replay.add_argument("--call-cap", type=int, default=DEFAULT_CALL_CAP)
    replay.add_argument("--data-dir", type=Path, default=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.command != "replay":
        parser.error("expected replay")
    try:
        team_id = resolve_team_id()
    except (ApplyError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    try:
        provider = setup_tracing()
        tracer = provider.get_tracer("fpl_agent")
        saved_preferences = AgentStore(args.data_dir / "agent.db").load_preferences()
        api = client or FplClient()
        api.set_tracer(tracer)
        history = HistoryReplaySource(
            api,
            cache_dir=args.data_dir / "eval-cache",
            candidate_limit_per_position=4,
        ).load(args.gameweek, team_id=team_id)
        engine = WorkflowReplayEngine(preferences=saved_preferences, tracer=tracer)
        selected_router_factory = router_factory or _router_factory(args.data_dir, tracer=tracer)
        result = run_evaluation(
            history,
            prompt_version=args.prompt_version,
            model=args.model,
            replay=engine,
            router_factory=selected_router_factory,
            call_cap=args.call_cap,
        )
    except (OSError, RuntimeError, ValueError, KeyError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    finally:
        if "provider" in locals():
            provider.shutdown()
    print(json.dumps(result.to_dict(), indent=2))
    return 0 if result.passed else 1


def resolve_team_id() -> int:
    """Use the optional override, otherwise resolve player.entry from signed-in `/api/me/`."""
    override = os.getenv("FPL_TEAM_ID")
    if override:
        if not override.isdigit() or int(override) < 1:
            raise ValueError("FPL_TEAM_ID must be a positive team id")
        return int(override)
    return FplAccountReader(KeychainTokenStore()).my_team().entry_id


def _router_factory(data_dir: Path, *, tracer):
    configured = default_router_factory(data_dir, tracer=tracer)()

    def create(*, model: str, call_cap: int) -> Router:
        nodes = {
            name: NodeConfig(
                tuple(ProviderChoice(choice.provider, model) for choice in node.providers)
            )
            for name, node in configured.config.nodes.items()
        }
        explanation = nodes.get("explain_plan")
        if explanation is not None:
            nodes.setdefault("eval_judge", explanation)
        return Router(
            configured.backends,
            RouterConfig(nodes, call_cap, configured.config.retry_cap),
            tracer=configured.tracer,
        )

    return create


if __name__ == "__main__":
    raise SystemExit(main())
