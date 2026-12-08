"""The Plan's net points against the no-transfer baseline, scored from final FPL data (code only).

The baseline keeps the pre-Run squad and makes no transfers. It reuses the Plan's captain, vice-
captain, starting XI and bench order; a player the Plan bought is replaced in that role by the
player sold for them. A Bench Boost or Triple Captain is carried over; a Wildcard or Free Hit
baseline has no Chip. Scoring follows FPL: transfer hits, automatic substitutions, captaincy
(passing to the vice-captain) and Chip rules, using the squad and formation rules FPL publishes.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from fpl_agent.chips.model import SUPPORTED, TRANSFER_CHIPS, label


class ComparisonUnavailable(ValueError):
    """The saved inputs cannot reproduce a legal baseline; the message says which."""


@dataclass(frozen=True)
class PlanChoices:
    """The Plan being compared: the approved one, else the agent's recommendation."""

    transfers: tuple[tuple[int, int], ...]  # (out, in)
    starting_xi: tuple[int, ...]
    bench: tuple[int, ...]
    captain: int
    vice_captain: int
    chip: str | None


@dataclass(frozen=True)
class BaselineComparison:
    plan_net_points: int
    baseline_net_points: int
    delta: int
    plan_hit_cost: int
    baseline_hit_cost: int
    # The Plan player each sold player stands in for, in the Plan's role: (plan, baseline).
    fallbacks: tuple[tuple[int, int], ...]
    # The Plan's direct Chip effect; already part of `delta`, never added to it.
    chip_points: int | None


CHIP_EFFECTS = {
    "bboost": "Bench Boost bench points",
    "3xc": "Triple Captain extra captain points",
    "wildcard": "Wildcard hit savings",
    "freehit": "Free Hit points versus the hold team",
}


@dataclass(frozen=True)
class FinalScores:
    stats: dict[int, dict[str, int]]
    positions: dict[int, int]
    types: dict[int, dict[str, Any]]

    def points(self, pid: int) -> int:
        return self.stats[pid]["total_points"]

    def played(self, pid: int) -> bool:
        return self.stats[pid]["minutes"] > 0

    def legal_squad(self, ids: tuple[int, ...]) -> bool:
        counts = Counter(self.positions[pid] for pid in ids)
        return all(counts[pos] == rule["squad_select"] for pos, rule in self.types.items())

    def legal_formation(self, xi: tuple[int, ...]) -> bool:
        counts = Counter(self.positions[pid] for pid in xi)
        return all(
            rule["squad_min_play"] <= counts[pos] <= rule["squad_max_play"]
            for pos, rule in self.types.items()
        )

    def autosubs(self, xi: tuple[int, ...], bench: tuple[int, ...]) -> tuple[int, ...]:
        """The XI after FPL's automatic substitutions, in bench order.

        A bench player who played replaces a starter who did not when the formation stays legal;
        a goalkeeper only replaces a goalkeeper. When several starters could leave, the choice
        that admits the earliest later substitutes wins, so the result never depends on points.
        """

        def substitute(
            lineup: tuple[int, ...], index: int
        ) -> tuple[tuple[bool, ...], tuple[int, ...]]:
            if index == len(bench):
                return (), lineup
            incoming = bench[index]
            pos = self.positions[incoming]
            options = []
            if self.played(incoming):
                locked = bool(self.types[pos]["sub_positions_locked"])
                for slot, outgoing in enumerate(lineup):
                    # The formation check keeps an outfield player out of the goalkeeper's place.
                    if self.played(outgoing) or (locked and self.positions[outgoing] != pos):
                        continue
                    changed = (*lineup[:slot], incoming, *lineup[slot + 1 :])
                    if self.legal_formation(changed):
                        options.append(substitute(changed, index + 1))
            if options:
                order, scored = max(options, key=lambda option: option[0])
                return (True, *order), scored
            order, scored = substitute(lineup, index + 1)
            return (False, *order), scored

        return substitute(xi, 0)[1]

    def score(
        self,
        xi: tuple[int, ...],
        bench: tuple[int, ...],
        captain: int,
        vice: int,
        chip: str | None,
    ) -> tuple[int, int | None]:
        """Gross points and the separable Bench Boost or Triple Captain points."""
        armband = captain if self.played(captain) else vice
        extra = self.points(armband) if self.played(armband) else 0
        if chip == "bboost":
            bench_points = sum(self.points(pid) for pid in bench)
            return sum(self.points(pid) for pid in xi) + extra + bench_points, bench_points
        starters = sum(self.points(pid) for pid in self.autosubs(xi, bench))
        if chip == "3xc":
            return starters + 2 * extra, extra
        return starters + extra, None


def plan_choices(
    run: Mapping[str, Any] | None, approval: Mapping[str, Any] | None
) -> PlanChoices | None:
    """The approved Plan when there is one, else the Run's recommended Plan; None for no Plan."""
    if approval is not None:
        try:
            return PlanChoices(
                tuple((int(out), int(into)) for out, into in approval["transfers"]),
                tuple(int(pid) for pid in approval["starting_xi"]),
                tuple(int(pid) for pid in approval["bench"]),
                int(approval["captain"]),
                int(approval["vice_captain"]),
                approval.get("chip"),
            )
        except (KeyError, TypeError, ValueError) as error:
            raise ComparisonUnavailable("The approved Plan's lineup was not saved.") from error
    plan = (run or {}).get("plan")
    if not run or not plan:
        return None
    try:
        return PlanChoices(
            tuple((int(t["out_id"]), int(t["in_id"])) for t in plan["transfers"]),
            tuple(int(pid) for pid in plan["starting_xi"]),
            tuple(int(pid) for pid in plan["bench"]),
            int(plan["captain"]),
            int(plan["vice_captain"]),
            ((run.get("chip_report") or {}).get("recommended") or {}).get("name"),
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ComparisonUnavailable("The saved Plan's lineup is incomplete.") from error


def compare_with_baseline(
    *,
    bootstrap: Mapping[str, Any],
    live: Mapping[str, Any],
    pre_run_team: Mapping[str, Any] | None,
    plan: PlanChoices | None,
) -> BaselineComparison:
    """Replay the Plan and the no-transfer baseline on the Gameweek's final results."""
    if plan is None:
        raise ComparisonUnavailable("No Plan was saved for this Gameweek.")
    numbers = [
        (pre_run_team or {}).get(key)
        for key in ("free_transfers", "transfers_made", "hit_points_per_transfer")
    ]
    if (
        not pre_run_team
        or not pre_run_team.get("player_ids")
        or any(type(value) is not int or value < 0 for value in numbers)
    ):
        raise ComparisonUnavailable("The pre-Run squad and transfer state were not saved.")
    free_transfers, made, hit_per_transfer = (int(n) for n in numbers)  # type: ignore[arg-type]
    squad = list(pre_run_team["player_ids"])
    chip = plan.chip
    if chip is not None and chip not in SUPPORTED:
        raise ComparisonUnavailable("The Plan uses a Chip the comparison cannot score.")

    final = FinalScores(
        {int(p["id"]): p.get("stats") or {} for p in live.get("elements", [])},
        {int(p["id"]): int(p["element_type"]) for p in bootstrap.get("elements", [])},
        {int(p["id"]): p for p in bootstrap.get("element_types", [])},
    )
    settings = bootstrap.get("game_settings", {})
    size, starters = settings.get("squad_squadsize"), settings.get("squad_squadplay")
    if not final.types or not size or not starters:
        raise ComparisonUnavailable("FPL's squad and formation rules are missing.")

    sold_for = {into: out for out, into in plan.transfers}
    xi, bench, captain, vice = plan.starting_xi, plan.bench, plan.captain, plan.vice_captain
    baseline_xi = tuple(sold_for.get(pid, pid) for pid in xi)
    baseline_bench = tuple(sold_for.get(pid, pid) for pid in bench)
    plan_ids, baseline_ids = (*xi, *bench), (*baseline_xi, *baseline_bench)
    ids = set(plan_ids) | set(baseline_ids)
    if any(
        type(final.stats.get(pid, {}).get(stat)) is not int
        for pid in ids
        for stat in ("total_points", "minutes")
    ):
        raise ComparisonUnavailable("Final player points or minutes are missing.")
    if any(final.positions.get(pid) not in final.types for pid in ids):
        raise ComparisonUnavailable("FPL has no position for a player in the comparison.")
    if (
        len(xi) != starters
        or len(set(plan_ids)) != size
        or len(plan_ids) != size
        or captain == vice
        or captain not in xi
        or vice not in xi
        or not final.legal_formation(xi)
        or not final.legal_squad(plan_ids)
    ):
        raise ComparisonUnavailable("The Plan's lineup does not meet FPL squad rules.")
    if (
        len(sold_for) != len(plan.transfers)
        or set(sold_for) != set(plan_ids) - set(squad)
        or Counter(baseline_ids) != Counter(squad)
        or not final.legal_formation(baseline_xi)
    ):
        raise ComparisonUnavailable("The Plan's transfers do not start from the saved squad.")
    for ordered in (bench, baseline_bench):
        for pos, rule in final.types.items():
            if any(
                final.positions[ordered[slot - starters - 1]] != pos
                for slot in rule["sub_positions_locked"]
            ):
                raise ComparisonUnavailable("The bench order does not meet FPL rules.")

    baseline_hit = max(0, made - free_transfers) * hit_per_transfer
    hit_without_chip = max(0, made + len(plan.transfers) - free_transfers) * hit_per_transfer
    plan_hit = 0 if chip in TRANSFER_CHIPS else hit_without_chip
    plan_gross, chip_points = final.score(xi, bench, captain, vice, chip)
    baseline_gross, _ = final.score(
        baseline_xi,
        baseline_bench,
        sold_for.get(captain, captain),
        sold_for.get(vice, vice),
        None if chip in TRANSFER_CHIPS else chip,
    )
    plan_net, baseline_net = plan_gross - plan_hit, baseline_gross - baseline_hit
    if chip == "wildcard":
        chip_points = hit_without_chip
    elif chip == "freehit":
        chip_points = plan_net - baseline_net
    return BaselineComparison(
        plan_net,
        baseline_net,
        plan_net - baseline_net,
        plan_hit,
        baseline_hit,
        tuple((into, out) for out, into in plan.transfers),
        chip_points,
    )


def baseline_report(
    *,
    bootstrap: Mapping[str, Any],
    live: Mapping[str, Any],
    run: Mapping[str, Any] | None,
    approval: Mapping[str, Any] | None,
    fpl_result: tuple[int, int] | None,
) -> dict[str, Any]:
    """The Retrospective's net points comparison, or why it is unavailable.

    `fpl_result` is the FPL team's (net points, hit cost) when FPL was read back and matched the
    Plan, so the Plan was played; otherwise the Plan's points are a replay on final results.
    """
    try:
        plan = plan_choices(run, approval)
        result = compare_with_baseline(
            bootstrap=bootstrap,
            live=live,
            pre_run_team=(run or {}).get("pre_run_team"),
            plan=plan,
        )
    except ComparisonUnavailable as error:
        return {"available": False, "reason": str(error)}
    assert plan is not None
    plan_net, plan_hit = fpl_result or (result.plan_net_points, result.plan_hit_cost)
    delta = plan_net - result.baseline_net_points
    names = {
        int(p["id"]): str(p.get("web_name", f"Player {p['id']}"))
        for p in bootstrap.get("elements", [])
    }
    return {
        "available": True,
        "plan": {
            "net_points": plan_net,
            "source": "replay" if fpl_result is None else "fpl",
            "hit_cost": plan_hit,
            "chip": label(plan.chip) if plan.chip else None,
        },
        "baseline": {
            "net_points": result.baseline_net_points,
            "source": "replay",
            "hit_cost": result.baseline_hit_cost,
            "chip": label(plan.chip) if plan.chip and plan.chip not in TRANSFER_CHIPS else None,
        },
        "delta": delta,
        "result": "win" if delta > 0 else "loss" if delta < 0 else "tie",
        "chip_effect": (
            None
            if plan.chip is None or result.chip_points is None
            else {"label": CHIP_EFFECTS[plan.chip], "points": result.chip_points}
        ),
        "fallbacks": [
            f"{names.get(out, out)} replaces {names.get(into, into)} {_role(plan, into)}."
            for into, out in result.fallbacks
        ],
    }


def _role(plan: PlanChoices, pid: int) -> str:
    if pid == plan.captain:
        return "as captain"
    if pid == plan.vice_captain:
        return "as vice-captain"
    if pid in plan.starting_xi:
        return "in the starting XI"
    return f"at bench position {plan.bench.index(pid) + 1}"
