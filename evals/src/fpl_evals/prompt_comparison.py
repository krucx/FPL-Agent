"""Paired per-prompt judge and grounding summaries."""

from __future__ import annotations

from collections import defaultdict
from statistics import mean
from typing import Any

from fpl_evals.runner import JUDGE_PROMPTS

PROMPTS = tuple(JUDGE_PROMPTS)
DIMENSIONS = ("faithfulness", "clarity", "tone", "strategy")


def render_prompt_comparison(results: list[dict[str, Any]]) -> str:
    """Render paired v1/v2 means, retaining available v1 baselines if v2 is incomplete."""
    versions: dict[str, dict[str, dict[int, dict[str, Any]]]] = defaultdict(
        lambda: defaultdict(dict)
    )
    for row in results:
        selected_name = str(row.get("prompt_name", ""))
        selected_version = str(row.get("prompt_version", ""))
        gameweek = int(row["gameweek"])
        for prompt in row.get("judge_results", {}):
            if prompt not in PROMPTS:
                continue
            version = selected_version if prompt == selected_name else f"{prompt}-v1"
            if version in {f"{prompt}-v1", f"{prompt}-v2"}:
                versions[prompt][version][gameweek] = row

    lines = [
        "# Prompt v1/v2 paired evaluation",
        "",
        "When both versions have a valid score, means use the shared Gameweeks. If v2 has no paired score, the v1 row shows all available baseline Gameweeks and v2 is marked unavailable. Grounding failures are summed over the Gameweeks shown for each version.",
        "",
        "| Prompt | Gameweeks | Version | Mean score | Faithfulness | Clarity | Tone | Strategy | Grounding failures |",
        "|---|---:|---|---:|---:|---:|---:|---:|---:|",
    ]
    for prompt in PROMPTS:
        before = versions[prompt].get(f"{prompt}-v1", {})
        after = versions[prompt].get(f"{prompt}-v2", {})
        paired = sorted(
            gw
            for gw in set(before) & set(after)
            if prompt in before[gw].get("judge_results", {})
            and prompt in after[gw].get("judge_results", {})
        )
        if paired:
            samples = (("v1", before, paired), ("v2", after, paired))
        else:
            baseline_gws = sorted(
                gw for gw, row in before.items() if prompt in row.get("judge_results", {})
            )
            samples = (("v1", before, baseline_gws), ("v2", after, []))
        for version, mapping, gameweeks in samples:
            if not gameweeks:
                lines.append(f"| {prompt} | 0 | {version} | unavailable | — | — | — | — | — |")
                continue
            dimension_means: list[str] = []
            for dimension in DIMENSIONS:
                observed = [
                    mapping[gw]
                    .get("judge_results", {})
                    .get(prompt, {})
                    .get("dimensions", {})
                    .get(dimension, {})
                    .get("score")
                    for gw in gameweeks
                ]
                scores = [float(value) for value in observed if value is not None]
                dimension_means.append(f"{mean(scores):.3f}" if scores else "—")
            overall = [
                mapping[gw].get("judge_results", {}).get(prompt, {}).get("mean") for gw in gameweeks
            ]
            overall_scores = [float(value) for value in overall if value is not None]
            overall_mean = f"{mean(overall_scores):.3f}" if overall_scores else "—"
            grounding = sum(
                int(mapping[gw].get("score", {}).get("ungrounded_claims", 0)) for gw in gameweeks
            )
            lines.append(
                f"| {prompt} | {len(gameweeks)} | {version} | "
                + overall_mean
                + " | "
                + " | ".join(dimension_means)
                + f" | {grounding} |"
            )
    return "\n".join(lines) + "\n"
