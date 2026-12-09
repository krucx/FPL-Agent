"""Readable summary for a local multi-Gameweek judge run."""

from __future__ import annotations

from collections import Counter
from typing import Any

from fpl_evals.runner import JUDGE_PROMPTS

DIMENSIONS = ("faithfulness", "clarity", "tone", "strategy")
PROMPTS = tuple(JUDGE_PROMPTS)


def render_judge_report(results: list[dict[str, Any]]) -> str:
    """Render judge scores, reasons, model identities, and recurring low-score faults."""
    lines = [
        "# Round 4 judge results (GW2–14)",
        "",
        "Local-only judge run. Scores range from 0 to 1; each dimension includes the judge's reason.",
        "Generator and judge model identities are recorded for every Gameweek.",
        "",
        "| GW | Generator | Judge | Prompt | Mean | Faithfulness (reason) | Clarity (reason) | Tone (reason) | Strategy (reason) |",
        "|---:|---|---|---|---:|---|---|---|---|",
    ]
    faults: Counter[str] = Counter()
    quotes: dict[str, str] = {}
    fault_labels = {
        "faithfulness": "Unsupported or inconsistent facts",
        "clarity": "Unclear or uninformative output",
        "tone": "Tone does not fit the manager",
        "strategy": "Owner strategy is not reflected",
    }
    for result in results:
        for prompt in PROMPTS:
            judged = result.get("judge_results", {}).get(prompt)
            if not judged:
                continue
            cells = []
            for dimension in DIMENSIONS:
                item = judged["dimensions"][dimension]
                reason = str(item["reason"]).replace("|", "\\|").replace("\n", " ")
                cells.append(f"{float(item['score']):.2f}: {reason}")
                if float(item["score"]) < 0.6:
                    faults[dimension] += 1
                    quotes.setdefault(dimension, reason)
            lines.append(
                f"| {result['gameweek']} | {result.get('generator_model', result['model'])} "
                f"| {result.get('judge_model') or result.get('generator_model', result['model'])} "
                f"| {prompt} | {float(judged['mean']):.2f} | " + " | ".join(cells) + " |"
            )
    lines.extend(("", "## Three most common faults", ""))
    if not faults:
        lines.append(
            "No dimension scored below 0.60, so the reasons identify no recurring low-score fault."
        )
    else:
        for dimension, count in faults.most_common(3):
            lines.append(
                f"- {fault_labels[dimension]} ({count} low score(s)); example: ‘{quotes[dimension]}’"
            )
    lines.extend(("", "## Coverage", ""))
    for result in results:
        present = sorted(result.get("judge_results", {}))
        missing = sorted(set(PROMPTS) - set(present))
        if missing:
            lines.append(
                f"- GW{result['gameweek']}: no judged output for {', '.join(missing)}; "
                f"judge status: {result.get('judge_status')}; error: {result.get('judge_error') or 'none'}."
            )
    if not any(set(PROMPTS) - set(result.get("judge_results", {})) for result in results):
        lines.append("All four prompt outputs were judged for every listed Gameweek.")
    lines.append("")
    return "\n".join(lines)
