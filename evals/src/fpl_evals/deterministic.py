"""Deterministic, offline evaluation metrics used by CI and local reports."""

from __future__ import annotations

from typing import Any


def check_sources(claims: list[dict[str, Any]], snapshot: dict[str, Any]) -> list[str]:
    """Return errors for cited claims not present, exact, and current in a Snapshot."""
    errors: list[str] = []
    facts = snapshot.get("facts", {})
    snapshot_gw = snapshot.get("gameweek")
    for index, claim in enumerate(claims):
        field = claim.get("field")
        if not field or field not in facts:
            errors.append(f"claim[{index}]: missing Snapshot field {field!r}")
            continue
        if claim.get("gameweek") != snapshot_gw:
            errors.append(f"claim[{index}]: wrong or stale Gameweek")
        if claim.get("value") != facts[field]:
            errors.append(f"claim[{index}]: value differs from Snapshot")
    return errors


def preference_adherence(plan: dict[str, Any], preferences: dict[str, Any]) -> float:
    """Return the fraction of declared lock, ban, and hit-policy rules satisfied."""
    xi = {int(pid) for pid in plan.get("starting_xi", [])}
    locks = {int(pid) for pid in preferences.get("locks", [])}
    bans = {int(pid) for pid in preferences.get("bans", [])}
    checks = [locks <= xi, not bool(bans & xi)]
    max_hits = preferences.get("max_hits")
    if max_hits is not None:
        checks.append(int(plan.get("hits", 0)) <= int(max_hits))
    return sum(checks) / len(checks)


def score_plan(
    *,
    plan: dict[str, Any],
    actual_points: dict[int, int],
    availability: dict[int, int],
    owner_plan: dict[str, Any],
    template_plan: dict[str, Any],
    transfer_plan: dict[str, Any],
) -> dict[str, Any]:
    """Score plans from realised points, isolating captain, hits, chip, and transfer effects."""
    points = {int(k): int(v) for k, v in actual_points.items()}
    played = {int(k) for k, v in availability.items() if int(v) > 0}

    def total(candidate: dict[str, Any]) -> int:
        xi = [int(pid) for pid in candidate.get("starting_xi", [])]
        captain = int(candidate.get("captain") or 0)
        bench = [int(pid) for pid in candidate.get("bench", [])]
        chip = candidate.get("chip")
        score = sum(points.get(pid, 0) for pid in xi if pid in played)
        score += points.get(captain, 0) if captain in played else 0
        if chip in {"triple_captain", "3xc"}:
            score += 2 * (points.get(captain, 0) if captain in played else 0)
        if chip in {"bench_boost", "bboost"}:
            score += sum(points.get(pid, 0) for pid in bench if pid in played)
        return score - int(candidate.get("hit_cost", 0))

    xi = [int(pid) for pid in plan.get("starting_xi", [])]
    captain = int(plan.get("captain") or 0)
    base = sum(points.get(pid, 0) for pid in xi if pid in played)
    captain_effect = points.get(captain, 0) if captain in played else 0
    hit_effect = -int(plan.get("hit_cost", 0))
    chip_effect = total(plan) - base - captain_effect - hit_effect
    transfers = plan.get("transfers", [])
    transfer_effect = sum(
        points.get(int(t.get("in_id", t.get("in", 0))), 0)
        - points.get(int(t.get("out_id", t.get("out", 0))), 0)
        for t in transfers
    )
    return {
        "agent_points": total(plan),
        "owner_points": total(owner_plan),
        "keep_team_points": total(transfer_plan),
        "template_points": total(template_plan),
        "effects": {
            "captain": captain_effect,
            "hits": hit_effect,
            "chip": chip_effect,
            "transfers": transfer_effect,
        },
    }


def aggregate_gameweeks(rows: list[dict[str, Any]], metric: str) -> dict[str, float | int]:
    """Summarize per-Gameweek metric values with population spread."""
    import statistics

    values = [float(row[metric]) for row in rows]
    if not values:
        raise ValueError("at least one Gameweek result is required")
    return {
        "gameweeks": len(values),
        "mean": statistics.fmean(values),
        "spread": statistics.pstdev(values),
    }


def evaluate_bundle(bundle: dict[str, Any]) -> dict[str, Any]:
    """Evaluate cached per-Gameweek inputs without constructing a client or Router."""
    rows = []
    for item in bundle.get("gameweeks", []):
        plan = item.get("plan", {})
        schema_valid = isinstance(plan.get("starting_xi"), list) and bool(plan.get("captain"))
        sources = check_sources(item.get("claims", []), item.get("snapshot", {}))
        scores = score_plan(
            plan=plan,
            actual_points=item.get("actual_points", {}),
            availability=item.get("availability", {}),
            owner_plan=item.get("owner_plan", {}),
            template_plan=item.get("template_plan", {}),
            transfer_plan=item.get("keep_team_plan", {}),
        )
        rows.append(
            {
                "gameweek": item.get("gameweek"),
                "schema_valid": schema_valid,
                "source_errors": sources,
                "preference_adherence": preference_adherence(plan, item.get("preferences", {})),
                "owner_points": int(item.get("owner_actual_points", scores["owner_points"])),
                "alpha_vs_owner": scores["agent_points"]
                - int(item.get("owner_actual_points", scores["owner_points"])),
                **scores,
            }
        )
    if not rows:
        raise ValueError("bundle must include at least one Gameweek")
    return {
        "mode": "ci-deterministic",
        "prompt_name": bundle.get("prompt_name", "unknown"),
        "prompt_version": bundle.get("prompt_version", "unknown"),
        "model": "none",
        "metrics": {
            "schema_valid_rate": sum(r["schema_valid"] for r in rows) / len(rows),
            "source_error_count": sum(len(r["source_errors"]) for r in rows),
            "preference_adherence_mean": aggregate_gameweeks(rows, "preference_adherence"),
            "agent_points_vs_owner": aggregate_gameweeks(
                [{"delta": r["alpha_vs_owner"]} for r in rows], "delta"
            ),
            "agent_points_vs_keep_team": aggregate_gameweeks(
                [{"delta": r["agent_points"] - r["keep_team_points"]} for r in rows], "delta"
            ),
            "agent_points_vs_template": aggregate_gameweeks(
                [{"delta": r["agent_points"] - r["template_points"]} for r in rows], "delta"
            ),
        },
        "gameweeks": rows,
    }
