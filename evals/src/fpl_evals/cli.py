"""Command line for history-based recommendation evaluation."""

from __future__ import annotations

import argparse
import json
import os
import sys
from contextlib import nullcontext
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from fpl_agent.applier import ApplyError, FplAccountReader, default_token_store
from fpl_agent.fpl_client import FplApiError, FplClient
from fpl_agent.llm.prompts import prompt_identity
from fpl_agent.llm.router import (
    WEB_SEARCH_NODE,
    NodeConfig,
    ProviderChoice,
    Router,
    RouterConfig,
)
from fpl_agent.telemetry import setup_tracing
from fpl_agent.workflow.preferences import PRESETS, Preferences
from fpl_agent.workflow.service import default_router_factory
from fpl_agent.workflow.store import AgentStore
from opentelemetry.trace import Tracer

from fpl_evals import projection_accuracy, projection_spread
from fpl_evals.deterministic import evaluate_bundle
from fpl_evals.history import HistoryReplaySource
from fpl_evals.lessons import replay, report
from fpl_evals.phoenix import PhoenixStore
from fpl_evals.runner import DEFAULT_CALL_CAP, JUDGE_PROMPTS, RouterFactory, run_evaluation
from fpl_evals.season import VARIANTS, compare, format_comparison, replay_from_fpl, variant
from fpl_evals.workflow import WorkflowReplayEngine


def main(
    argv: list[str] | None = None,
    *,
    client: FplClient | None = None,
    router_factory: RouterFactory | None = None,
    phoenix_transport: httpx.BaseTransport | None = None,
) -> int:
    parser = argparse.ArgumentParser(prog="fpl-eval")
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    commands = parser.add_subparsers(dest="command", required=True)
    ci = commands.add_parser("ci", help="run deterministic metrics from a cached JSON bundle")
    ci.add_argument("--input", type=Path, required=True)
    ci.add_argument("--output", type=Path, help="write JSON and a sibling .txt summary")
    replay_cmd = commands.add_parser("replay", help="evaluate a completed current-season Gameweek")
    replay_cmd.add_argument("--gameweek", type=int, required=True)
    replay_cmd.add_argument("--prompt-name")
    replay_cmd.add_argument("--prompt-version", required=True)
    replay_cmd.add_argument("--model", required=True)
    replay_cmd.add_argument("--call-cap", type=int, default=DEFAULT_CALL_CAP)
    replay_cmd.add_argument(
        "--judge", action="store_true", help="add the local-only LLM rubric judge"
    )
    replay_cmd.add_argument("--judge-model", help="optional separate model for the local judge")
    replay_cmd.add_argument(
        "--estimated-cost-per-call",
        type=float,
        help="your estimated cost per LLM call in account currency (used for before/after estimate)",
    )
    replay_cmd.add_argument("--data-dir", type=Path, default=argparse.SUPPRESS)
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
        command.add_argument(
            "--preset",
            choices=["default", *sorted(PRESETS)],
            help="plan with the product defaults, or one preset, not the owner's Preferences",
        )
        command.add_argument("--output", type=Path, help="write the JSON result here")
        command.add_argument("--data-dir", type=Path, default=argparse.SUPPRESS)
    lessons = commands.add_parser(
        "lessons", help="compare Projection accuracy with and without Lessons, no LLM calls"
    )
    lessons.add_argument("--data-dir", type=Path, default=argparse.SUPPRESS)
    accuracy = commands.add_parser(
        "projections", help="measure Projection bias and error by group and term, no LLM calls"
    )
    accuracy.add_argument(
        "--no-club-strength", action="store_true", help="switch the club strength setting off"
    )
    accuracy.add_argument(
        "--prior", action="store_true", help="use last season's prior, which live Runs do not"
    )
    accuracy.add_argument("--gameweeks", help="for example 2-5 (default: 6 on)")
    accuracy.add_argument("--data-dir", type=Path, default=argparse.SUPPRESS)
    spread = commands.add_parser(
        "spread", help="test corrections for too high and too low Projections, no LLM calls"
    )
    spread.add_argument("--prior", action="store_true", help="use last season's prior")
    spread.add_argument("--gameweeks", help="for example 2-14 (default: all final ones)")
    spread.add_argument("--data-dir", type=Path, default=argparse.SUPPRESS)
    batch = commands.add_parser(
        "judge-history", help="judge prompt outputs across a Gameweek range"
    )
    batch.add_argument("--from-gameweek", type=int, default=2)
    batch.add_argument("--to-gameweek", type=int, default=14)
    batch.add_argument("--prompt-version", default="explain-v1")
    batch.add_argument("--prompt-name")
    batch.add_argument("--model", required=True)
    batch.add_argument("--judge-model")
    batch.add_argument("--run-name", help="name this Phoenix experiment and its trace project")
    batch.add_argument("--call-cap", type=int, default=DEFAULT_CALL_CAP)
    batch.add_argument("--data-dir", type=Path, required=True)
    batch.set_defaults(judge=True, estimated_cost_per_call=None)
    args = parser.parse_args(argv)
    if args.command in ("season", "compare"):
        return _season_command(args, client)
    if args.command == "lessons":
        try:
            print(report(replay(client or FplClient(), args.data_dir / "lesson-eval-cache")))
        except (FplApiError, OSError, ValueError) as error:
            print(f"error: {error}", file=sys.stderr)
            return 1
        return 0
    if args.command == "projections":
        return _projections_command(args, client or FplClient())
    if args.command == "spread":
        return _spread_command(args, client or FplClient())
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
        if args.run_name is not None and (
            not args.run_name.strip() or any(char in args.run_name for char in "/?#")
        ):
            parser.error("--run-name must be nonempty and cannot contain /, ? or #")
        gameweeks = range(args.from_gameweek, args.to_gameweek + 1)
    else:
        gameweeks = range(args.gameweek, args.gameweek + 1)
    if args.estimated_cost_per_call is not None and args.estimated_cost_per_call < 0:
        parser.error("--estimated-cost-per-call must be non-negative")
    args.model = normalize_model(args.model)
    if args.judge_model:
        args.judge_model = normalize_model(args.judge_model)
    try:
        connection = PhoenixStore.connect(phoenix_transport) if args.judge else nullcontext()
        with connection as http:
            phoenix = PhoenixStore(http) if http is not None else None
            if phoenix is not None:
                phoenix.check_available()
                _resolve_judged_prompt(args)
            return _replay_command(args, gameweeks, phoenix, client, router_factory)
    except (FplApiError, OSError, RuntimeError, ValueError, KeyError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1


def _resolve_judged_prompt(args: argparse.Namespace) -> None:
    selected = args.prompt_name or args.prompt_version.rpartition("-")[0]
    if selected not in JUDGE_PROMPTS:
        raise ValueError(
            "select a versioned explain, interpret, shortlist-curation or retrospective prompt"
        )
    args.prompt_name, version = prompt_identity(selected, args.prompt_version)
    args.prompt_version = f"{args.prompt_name}-{version}"


def _replay_command(
    args: argparse.Namespace,
    gameweeks: range,
    phoenix: PhoenixStore | None,
    client: FplClient | None,
    router_factory: RouterFactory | None,
) -> int:
    try:
        team_id = resolve_team_id()
    except (ApplyError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    provider = setup_tracing(enabled=False if phoenix else None)
    try:
        return _run_replays(
            args,
            gameweeks,
            phoenix,
            client,
            router_factory,
            team_id,
            provider.get_tracer("fpl_agent"),
        )
    finally:
        provider.shutdown()


def _run_replays(
    args: argparse.Namespace,
    gameweeks: range,
    phoenix: PhoenixStore | None,
    client: FplClient | None,
    router_factory: RouterFactory | None,
    team_id: int,
    tracer: Tracer,
) -> int:
    preferences = AgentStore(args.data_dir / "agent.db").load_preferences()
    api = client or FplClient()
    api.set_tracer(tracer)
    source = HistoryReplaySource(api, cache_dir=args.data_dir / "eval-cache")
    preference_player_ids = {bet.player_id for bet in preferences.conviction_bets}
    batch = args.command == "judge-history"
    histories = []
    for gameweek in gameweeks:
        try:
            histories.append(
                source.load(gameweek, team_id=team_id, extra_candidate_ids=preference_player_ids)
            )
        except (FplApiError, OSError, ValueError, KeyError) as error:
            if not batch:
                raise
            print(f"GW{gameweek}: {error}", file=sys.stderr)
    if not histories:
        return 1
    engine = WorkflowReplayEngine(preferences=preferences, tracer=tracer)
    examples = [engine.dataset_example(history) for history in histories] if phoenix else []
    dataset = phoenix.dataset(examples) if phoenix else None
    run_name = getattr(args, "run_name", None)
    project_id = phoenix.create_project(run_name) if phoenix and run_name else None
    examples_by_gw = {example["input"]["gameweek"]: example for example in examples}
    selected_router_factory = router_factory or _router_factory(args.data_dir, tracer=tracer)
    if phoenix and not batch:
        _print_cost_estimate("before", args.call_cap, args.estimated_cost_per_call)

    experiment_id = None
    passed = len(histories) == len(gameweeks)
    saved = 0
    for history in histories:
        started = datetime.now(UTC)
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
        ended = datetime.now(UTC)
        if phoenix is None or dataset is None:
            print(json.dumps(result.to_dict(), indent=2))
            return 0 if result.passed else 1
        if experiment_id is None:
            experiment_id = phoenix.create_experiment(
                dataset,
                {
                    "prompt_name": result.prompt_name,
                    "prompt_version": result.prompt_version,
                    "generator_model": result.model,
                    "judge_model": result.judge_model,
                    "gameweeks": list(gameweeks),
                    "dataset_version_id": dataset.version_id,
                    "call_cap": args.call_cap,
                },
                name=run_name,
            )
        trace_id = None
        if project_id is not None:
            trace_id = phoenix.save_trace(
                project_id, examples_by_gw[result.gameweek], result, started, ended
            )
        phoenix.save_run(
            experiment_id,
            dataset.example_ids[result.gameweek],
            result,
            started,
            ended,
            trace_id=trace_id,
        )
        saved += 1
        print(f"GW{result.gameweek}: {result.judge_status} ({result.llm_calls} calls)")
        passed = passed and result.passed and result.judge_status == "scored"
        if batch and any(record["outcome"] == "usage_limit" for record in result.call_records):
            print(
                f"Stopping after GW{result.gameweek}: subscription usage limit reached.",
                file=sys.stderr,
            )
            passed = False
            break
        if batch and (
            result.judge_status != "scored" or result.judge_results.keys() != JUDGE_PROMPTS.keys()
        ):
            print(
                f"Stopping after GW{result.gameweek}: incomplete prompt judge batch "
                f"({len(result.judge_results)}/{len(JUDGE_PROMPTS)} prompts scored).",
                file=sys.stderr,
            )
            passed = False
            break
        if not batch:
            _print_cost_estimate("after", result.llm_calls, args.estimated_cost_per_call)
    if phoenix is not None and dataset is not None and experiment_id is not None:
        print(
            f"Saved in Phoenix ({saved}/{len(gameweeks)} Gameweeks): "
            f"{phoenix.experiment_url(dataset, experiment_id)}"
        )
    return 0 if passed else 1


def _print_cost_estimate(when: str, calls: int, rate: float | None) -> None:
    if rate is None:
        print(f"LLM cost estimate {when}: unavailable (provide --estimated-cost-per-call)")
    else:
        prefix = "up to " if when == "before" else ""
        print(f"LLM cost estimate {when}: {prefix}{calls * rate:.4f} account-currency units")


def _projections_command(args: argparse.Namespace, client: FplClient) -> int:
    strength = not args.no_club_strength
    cache = args.data_dir / "lesson-eval-cache"
    try:
        rows = projection_accuracy.replay(
            client,
            cache,
            club_strength=strength,
            prior=args.prior,
            gameweeks=_gameweek_range(args.gameweeks) if args.gameweeks else None,
        )
        print(projection_accuracy.report(rows))
        for live in projection_accuracy.saved_live(client, args.data_dir, club_strength=strength):
            print("\n" + projection_accuracy.live_report(*live))
    except (FplApiError, OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


def _spread_command(args: argparse.Namespace, client: FplClient) -> int:
    try:
        rows = projection_spread.replay(
            client,
            args.data_dir / "lesson-eval-cache",
            prior=args.prior,
            gameweeks=_gameweek_range(args.gameweeks) if args.gameweeks else None,
        )
        print(projection_spread.report(rows))
    except (FplApiError, OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


def _season_command(args: argparse.Namespace, client: FplClient | None) -> int:
    names = [args.variant] if args.command == "season" else [args.base, args.other]
    try:
        team_id = args.team_id or resolve_team_id()
        gameweeks = _gameweek_range(args.gameweeks) if args.gameweeks else None
    except (ApplyError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    preferences = None
    if args.preset:
        preferences = Preferences(presets=() if args.preset == "default" else (args.preset,))
    api = client or FplClient()
    results = replay_from_fpl(
        api,
        data_dir=args.data_dir,
        team_id=team_id,
        variants=[variant(name) for name in dict.fromkeys(names)],
        gameweeks=gameweeks,
        preferences=preferences,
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
            # A replay must not search today's web for a past Gameweek (ADR 0004), so its
            # cards are curated from data and Lessons alone, with "No expert input".
            if name != WEB_SEARCH_NODE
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
