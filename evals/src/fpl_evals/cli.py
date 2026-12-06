"""Command line for history-based recommendation evaluation."""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import sys
from pathlib import Path
from typing import Any

from fpl_agent.applier import ApplyError, FplAccountReader, default_token_store
from fpl_agent.fpl_client import FplClient
from fpl_agent.llm.router import NodeConfig, ProviderChoice, Router, RouterConfig
from fpl_agent.telemetry import setup_tracing
from fpl_agent.workflow.service import default_router_factory
from fpl_agent.workflow.store import AgentStore

from fpl_evals.deterministic import evaluate_bundle
from fpl_evals.history import HistoryReplaySource
from fpl_evals.judge_report import render_judge_report
from fpl_evals.runner import DEFAULT_CALL_CAP, run_evaluation
from fpl_evals.season import VARIANTS, compare, format_comparison, replay_from_fpl, variant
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
    ci = commands.add_parser("ci", help="run deterministic metrics from a cached JSON bundle")
    ci.add_argument("--input", type=Path, required=True)
    ci.add_argument("--output", type=Path, help="write JSON and a sibling .txt summary")
    replay = commands.add_parser("replay", help="evaluate a completed current-season Gameweek")
    replay.add_argument("--gameweek", type=int, required=True)
    replay.add_argument("--prompt-name")
    replay.add_argument("--prompt-version", required=True)
    replay.add_argument("--model", required=True)
    replay.add_argument("--call-cap", type=int, default=DEFAULT_CALL_CAP)
    replay.add_argument("--judge", action="store_true", help="add the local-only LLM rubric judge")
    replay.add_argument("--judge-model", help="optional separate model for the local judge")
    replay.add_argument(
        "--estimated-cost-per-call",
        type=float,
        help="your estimated cost per LLM call in account currency (used for before/after estimate)",
    )
    replay.add_argument("--data-dir", type=Path, default=argparse.SUPPRESS)
    names = sorted(VARIANTS)
    season = commands.add_parser(
        "season", help="replay finished Gameweeks with one variant, no LLM calls"
    )
    season.add_argument("--variant", choices=names, default="baseline")
    compare_cmd = commands.add_parser(
        "compare", help="replay two variants on the same Gameweeks and compare their points"
    )
    compare_cmd.add_argument("base", choices=names)
    compare_cmd.add_argument("other", choices=names)
    for command in (season, compare_cmd):
        command.add_argument("--team-id", type=int, help="defaults to FPL_TEAM_ID or sign-in")
        command.add_argument(
            "--gameweeks", help="for example 2-14 (default: every finished Gameweek)"
        )
        command.add_argument("--output", type=Path, help="write the JSON result here")
        command.add_argument("--data-dir", type=Path, default=argparse.SUPPRESS)
    batch = commands.add_parser(
        "judge-history", help="judge prompt outputs across a Gameweek range"
    )
    batch.add_argument("--from-gameweek", type=int, default=2)
    batch.add_argument("--to-gameweek", type=int, default=14)
    batch.add_argument("--prompt-version", default="explain-v1")
    batch.add_argument("--model", required=True)
    batch.add_argument("--judge-model")
    batch.add_argument("--call-cap", type=int, default=DEFAULT_CALL_CAP)
    batch.add_argument("--data-dir", type=Path, required=True)
    batch.add_argument(
        "--output",
        type=Path,
        required=True,
        help="JSON result path; also writes sibling Markdown report",
    )
    args = parser.parse_args(argv)
    if args.command in ("season", "compare"):
        return _season_command(args, client)
    if args.command == "ci":
        try:
            result = evaluate_bundle(json.loads(args.input.read_text()))
        except (OSError, ValueError, KeyError, TypeError) as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
        print(json.dumps(result, indent=2))
        metrics = result["metrics"]
        summary = (
            f"CI eval: {len(result['gameweeks'])} GWs; source errors: "
            f"{metrics['source_error_count']}; schema valid: {metrics['schema_valid_rate']:.0%}"
        )
        print(summary)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(result, indent=2) + "\n")
            args.output.with_suffix(".txt").write_text(summary + "\n")
        return 0 if metrics["source_error_count"] == 0 and metrics["schema_valid_rate"] == 1 else 1
    if args.command == "judge-history":
        if args.from_gameweek < 1 or args.to_gameweek < args.from_gameweek:
            parser.error("invalid Gameweek range")
        results = []
        for gameweek in range(args.from_gameweek, args.to_gameweek + 1):
            invocation = [
                "replay",
                "--gameweek",
                str(gameweek),
                "--prompt-version",
                args.prompt_version,
                "--model",
                args.model,
                "--call-cap",
                str(args.call_cap),
                "--judge",
                "--data-dir",
                str(args.data_dir),
            ]
            if args.judge_model:
                invocation.extend(("--judge-model", args.judge_model))
            captured = io.StringIO()
            with contextlib.redirect_stdout(captured):
                status = main(invocation, client=client, router_factory=router_factory)
            output = captured.getvalue()
            start = output.find("{\n")
            if start < 0:
                print(f"GW{gameweek}: replay produced no JSON result", file=sys.stderr)
                continue
            try:
                result, _end = json.JSONDecoder().raw_decode(output[start:])
            except json.JSONDecodeError as error:
                print(f"GW{gameweek}: could not read replay result: {error}", file=sys.stderr)
                continue
            results.append(result)
            print(f"GW{gameweek}: {result.get('judge_status')} ({result.get('llm_calls')} calls)")
            expected_prompts = {"explain", "interpret", "shortlist-reasons", "retrospective"}
            if (
                result.get("judge_status") != "scored"
                or set(result.get("judge_results", {})) != expected_prompts
            ):
                print(
                    f"Stopping after GW{gameweek}: incomplete prompt judge batch; "
                    f"scored {len(set(result.get('judge_results', {})) & expected_prompts)}/4 prompts."
                )
                break
            if status not in (0, 1):
                print(f"GW{gameweek}: replay exited {status}", file=sys.stderr)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(results, indent=2) + "\n")
        report_path = args.output.with_suffix(".md")
        report_path.write_text(render_judge_report(results))
        print(f"Results: {args.output}")
        print(f"Report: {report_path}")
        return 0
    if args.command != "replay":
        parser.error("expected replay or judge-history")
    if args.estimated_cost_per_call is not None and args.estimated_cost_per_call < 0:
        parser.error("--estimated-cost-per-call must be non-negative")
    args.model = normalize_model(args.model)
    if args.judge_model:
        args.judge_model = normalize_model(args.judge_model)
    try:
        team_id = resolve_team_id()
    except (ApplyError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    try:
        if args.judge:
            if args.estimated_cost_per_call is None:
                print("LLM cost estimate before: unavailable (provide --estimated-cost-per-call)")
            else:
                print(
                    "LLM cost estimate before: up to "
                    f"{args.call_cap * args.estimated_cost_per_call:.4f} account-currency units"
                )
        provider = setup_tracing()
        tracer = provider.get_tracer("fpl_agent")
        saved_preferences = AgentStore(args.data_dir / "agent.db").load_preferences()
        api = client or FplClient()
        api.set_tracer(tracer)
        preference_player_ids = {bet.player_id for bet in saved_preferences.conviction_bets}
        history = HistoryReplaySource(
            api,
            cache_dir=args.data_dir / "eval-cache",
        ).load(
            args.gameweek,
            team_id=team_id,
            extra_candidate_ids=preference_player_ids,
        )
        retrospective_path = args.data_dir / "retrospectives.json"
        if retrospective_path.is_file():
            stored_retrospectives = json.loads(retrospective_path.read_text())
            if isinstance(stored_retrospectives, list):
                retro = next(
                    (
                        item
                        for item in stored_retrospectives
                        if int(item.get("gameweek", 0)) == args.gameweek
                    ),
                    None,
                )
                if retro and retro.get("narrative"):
                    history.raw["retrospective_output"] = json.dumps(
                        retro["narrative"], sort_keys=True
                    )
        engine = WorkflowReplayEngine(preferences=saved_preferences, tracer=tracer)
        selected_router_factory = router_factory or _router_factory(args.data_dir, tracer=tracer)
        result = run_evaluation(
            history,
            prompt_version=args.prompt_version,
            model=args.model,
            replay=engine,
            router_factory=selected_router_factory,
            call_cap=args.call_cap,
            prompt_name=args.prompt_name,
            judge=args.judge,
            judge_model=args.judge_model,
        )
    except (OSError, RuntimeError, ValueError, KeyError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    finally:
        if "provider" in locals():
            provider.shutdown()
    print(json.dumps(result.to_dict(), indent=2))
    if args.judge:
        if args.estimated_cost_per_call is None:
            print("LLM cost estimate after: unavailable (provide --estimated-cost-per-call)")
        else:
            print(
                "LLM cost estimate after: "
                f"{result.llm_calls * args.estimated_cost_per_call:.4f} account-currency units"
            )
    return 0 if result.passed else 1


def _season_command(args: argparse.Namespace, client: FplClient | None) -> int:
    names = [args.variant] if args.command == "season" else [args.base, args.other]
    try:
        team_id = args.team_id or resolve_team_id()
        gameweeks = _gameweek_range(args.gameweeks) if args.gameweeks else None
    except (ApplyError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    api = client or FplClient()
    results = replay_from_fpl(
        api,
        data_dir=args.data_dir,
        team_id=team_id,
        variants=[variant(name) for name in dict.fromkeys(names)],
        gameweeks=gameweeks,
    )
    if args.command == "season":
        output: dict[str, Any] = results[args.variant]
        summary = {k: v for k, v in output.items() if k not in {"gameweeks", "skipped"}}
        print(json.dumps(summary, indent=2))
        print(f"Replayed {len(output['gameweeks'])} Gameweeks; skipped {output['skipped']}")
    else:
        comparison = compare(results[args.base], results[args.other])
        output = {"comparison": comparison, "seasons": results}
        print(format_comparison(comparison))
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(output, indent=2) + "\n")
    return 0


def _gameweek_range(text: str) -> list[int]:
    first, _, last = text.partition("-")
    if not first.isdigit() or (last and not last.isdigit()):
        raise ValueError("--gameweeks must look like 5 or 2-14")
    return list(range(int(first), int(last or first) + 1))


def resolve_team_id() -> int:
    """Use the optional override, otherwise resolve player.entry from signed-in `/api/me/`."""
    override = os.getenv("FPL_TEAM_ID")
    if override:
        if not override.isdigit() or int(override) < 1:
            raise ValueError("FPL_TEAM_ID must be a positive team id")
        return int(override)
    return FplAccountReader(default_token_store()).my_team().entry_id


def normalize_model(model: str) -> str:
    """Map documentation-friendly backend aliases to Claude Code's accepted aliases."""
    return {"claude-sonnet": "sonnet"}.get(model, model)


def _router_factory(data_dir: Path, *, tracer):
    configured = default_router_factory(data_dir, tracer=tracer)()
    configured_judge = configured.config.nodes.get("eval_judge")

    def create(*, model: str, call_cap: int, judge_model: str | None = None) -> Router:
        nodes = {
            name: NodeConfig(
                tuple(ProviderChoice(choice.provider, model) for choice in node.providers)
            )
            for name, node in configured.config.nodes.items()
        }
        explanation = nodes.get("explain_plan")
        if explanation is not None:
            judge_chain = configured_judge or explanation
            nodes["eval_judge"] = NodeConfig(
                tuple(
                    ProviderChoice(choice.provider, judge_model or choice.model or model)
                    for choice in judge_chain.providers
                )
            )
        return Router(
            configured.backends,
            RouterConfig(nodes, call_cap, configured.config.retry_cap),
            tracer=configured.tracer,
        )

    return create


if __name__ == "__main__":
    raise SystemExit(main())
