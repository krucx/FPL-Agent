"""The optimiser: a MILP (HiGHS, via SciPy) picks transfers, XI, bench order and captain.

Squad rules, formation limits and the budget come from the Snapshot; the Hit policy, Locks, Bans
and risk come from PlanRules. Transfers are scored over the whole Horizon, and only the first
Gameweek's XI, bench and captain are reported. Same inputs always give the same Plan.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import lil_matrix

from fpl_agent.plan.model import LocksClashError, Plan, PlanRules, Team, Transfer
from fpl_agent.plan.projections import Projection, project
from fpl_agent.prior import prior_weight
from fpl_agent.snapshot import Snapshot

CANDIDATES_PER_POSITION = 25  # beyond owned and Locked players; keeps a run to a few seconds
TIE_BREAK = 1e-6  # lowest id wins ties
BENCH_WEIGHT = 0.01  # a better bench is a tiebreaker, never a reason to transfer
CHIPS_WITH_NO_HIT = {"wildcard", "freehit"}


@dataclass(frozen=True)
class _Solution:
    squad: frozenset[int]
    xi: dict[int, frozenset[int]]  # gameweek -> XI
    captain: dict[int, int]
    objective: float  # Horizon points with captain doubling, before Hits


def make_plan(
    snap: Snapshot,
    team: Team,
    rules: PlanRules | None = None,
    *,
    projections: dict[int, Projection] | None = None,
    chip: str | None = None,
) -> Plan:
    """`projections` overrides the ones computed from `rules` (e.g. after Lessons adjust them)."""
    rules = rules or PlanRules()
    boot = snap.bootstrap
    players = {p["id"]: p for p in boot["elements"]}
    unknown = sorted((rules.locks | rules.bans) - players.keys())
    if unknown:
        raise ValueError(f"Locks or Bans name players not in the Snapshot: {unknown}")
    proj = (
        projections
        if projections is not None
        else project(snap, rules.horizon, rules.risk_aversion)
    )
    ctx = _Context(snap, team, rules, players, proj, chip)

    owned = {o.player_id for o in team.players}
    keep = ctx.solve(fixed=frozenset(owned), use_rules=False)
    if keep is None:
        raise ValueError("the current team is not a valid squad under the Snapshot's rules")
    best = ctx.solve()
    if best is None and ctx.buys_restricted:
        # A Ban on an owned player (or similar) forces a sale no accepted player can cover:
        # a replacement is bought because the rules leave no other way, and the Plan says so.
        ctx.forced_replacement = True
        best = ctx.solve()
    if best is None:
        raise LocksClashError(ctx.find_clash())
    return ctx.build_plan(best, keep)


class _Context:
    def __init__(
        self,
        snap: Snapshot,
        team: Team,
        rules: PlanRules,
        players: dict[int, dict[str, Any]],
        proj: dict[int, Projection],
        chip: str | None,
    ) -> None:
        self.snap, self.team, self.rules, self.players, self.proj = snap, team, rules, players, proj
        self.chip = chip
        self.forced_replacement = False
        self.sell = {o.player_id: o.selling_price for o in team.players}
        self.owned = set(self.sell)
        self.gws = sorted(next(iter(proj.values())).by_gameweek)
        self.season = snap.rules
        self.positions = {t["id"]: t for t in snap.bootstrap["element_types"]}
        self.max_free = 1 + self.season.max_extra_free_transfers
        self.finished = sum(1 for e in snap.bootstrap["events"] if e.get("finished"))
        # A Hit must clear more while few matches are played; the extra fades as they accumulate.
        self.evidence_margin = rules.hit_evidence_margin * prior_weight(self.finished)

    # ---- model ----------------------------------------------------------------------------

    @property
    def buys_restricted(self) -> bool:
        return (
            self.rules.buy_only_accepted
            and self.chip not in CHIPS_WITH_NO_HIT
            and not self.forced_replacement
        )

    def candidates(self, locks: frozenset[int]) -> list[int]:
        keep = set(self.owned) | set(locks) | set(self.rules.accepted)
        if self.buys_restricted:
            return sorted(keep)  # nobody else may be bought, so nobody else is considered
        for pos in self.positions:
            pool = sorted(
                (i for i, p in self.players.items() if p["element_type"] == pos and i not in keep),
                key=lambda i: (-self.proj[i].total, self.players[i]["now_cost"], i),
            )
            keep.update(i for i in pool[:CANDIDATES_PER_POSITION] if self.proj[i].total > 0)
        return sorted(keep)

    def solve(
        self,
        *,
        fixed: frozenset[int] | None = None,
        use_rules: bool = True,
        locks: frozenset[int] | None = None,
        bans: frozenset[int] | None = None,
    ) -> _Solution | None:
        locks = (self.rules.locks if locks is None else locks) if use_rules else frozenset()
        bans = (self.rules.bans if bans is None else bans) if use_rules else frozenset()
        ids = self.candidates(locks)
        n, G = len(ids), len(self.gws)
        idx = {pid: k for k, pid in enumerate(ids)}

        def S(k: int) -> int:  # noqa: N802 - squad membership variable
            return k

        def X(k: int, g: int) -> int:  # noqa: N802 - starts in gameweek g
            return n + g * n + k

        def C(k: int, g: int) -> int:  # noqa: N802 - captain in gameweek g
            return n + G * n + g * n + k

        T = n + 2 * G * n  # transfers in
        H = T + 1  # Hits (transfers beyond the free ones)
        nvar = H + 1

        cost = np.zeros(nvar)
        for k, pid in enumerate(ids):
            pr = self.proj[pid].by_gameweek
            selection_value = (
                pr[self.gws[0]]
                if self.chip == "freehit"
                else BENCH_WEIGHT * sum(pr.values()) / max(G, 1)
            )
            cost[S(k)] -= selection_value - TIE_BREAK * pid
            if self.chip == "bboost":
                cost[S(k)] -= pr[self.gws[0]]
            if pid in self.rules.accepted:
                cost[S(k)] -= 0.25  # small owner preference; feasibility and projections dominate
            for g, gw in enumerate(self.gws):
                if self.chip == "freehit" and g > 0:
                    continue
                cost[X(k, g)] -= pr[gw]
                if g == 0 and pid in self.rules.start_preferences:
                    cost[X(k, g)] -= 0.5
                cost[C(k, g)] -= pr[gw]
                if self.chip == "3xc" and g == 0:
                    cost[C(k, g)] -= pr[gw]
        free_value = (
            0.0
            if self.team.free_transfers >= self.max_free or self.chip in CHIPS_WITH_NO_HIT
            else self.rules.free_transfer_value
        )
        # t - h free transfers used (each forgoes a banked one); h Hits cost points plus the margin
        cost[T] += free_value
        cost[H] += (
            0.0
            if self.chip in CHIPS_WITH_NO_HIT
            else self.rules.hit_cost + self.rules.hit_margin + self.evidence_margin - free_value
        )

        rows: list[tuple[dict[int, float], float, float]] = []

        def add(coef: dict[int, float], lo: float, hi: float) -> None:
            rows.append((coef, lo, hi))

        pos_of = {pid: self.players[pid]["element_type"] for pid in ids}
        team_of = {pid: self.players[pid]["team"] for pid in ids}
        add({S(k): 1 for k in range(n)}, self.season.squad_size, self.season.squad_size)
        for pos, info in self.positions.items():
            ks = [k for pid, k in idx.items() if pos_of[pid] == pos]
            add({S(k): 1 for k in ks}, info["squad_select"], info["squad_select"])
        for club in sorted(set(team_of.values())):
            add({S(idx[p]): 1 for p in ids if team_of[p] == club}, 0, self.season.team_limit)
        for g in range(G):
            add({X(k, g): 1 for k in range(n)}, self.season.squad_play, self.season.squad_play)
            add({C(k, g): 1 for k in range(n)}, 1, 1)
            for pos, info in self.positions.items():
                lo, hi = info["squad_min_play"], info["squad_max_play"]
                lo, hi = _narrow((lo, hi), self.rules.formation.get(pos))
                add({X(k, g): 1 for p, k in idx.items() if pos_of[p] == pos}, lo, hi)
            for k in range(n):
                add({X(k, g): 1, S(k): -1}, -np.inf, 0)
                add({C(k, g): 1, X(k, g): -1}, -np.inf, 0)
        in_ks = [idx[p] for p in ids if p not in self.owned]
        if self.forced_replacement:
            # only as many unaccepted buys as the rules force: one for each banned owned player
            # sold, and one to fund each Lock on a player not yet owned
            unaccepted = [
                S(idx[p])
                for p in ids
                if p not in self.owned and p not in self.rules.accepted and p not in locks
            ]
            add({k: 1 for k in unaccepted}, 0, len(bans & self.owned) + len(locks - self.owned))
        add({**{S(k): 1 for k in in_ks}, T: -1}, 0, 0)
        add({T: 1, H: -1}, -np.inf, self.team.free_transfers)  # h >= t - free
        # budget: bought cost + selling price of those kept <= bank + selling price of the team
        budget: dict[int, float] = {}
        for p in ids:
            budget[S(idx[p])] = self.sell[p] if p in self.owned else self.players[p]["now_cost"]
        add(budget, -np.inf, self.team.bank + sum(self.sell.values()))

        lb, ub = np.zeros(nvar), np.ones(nvar)
        ub[T] = self.season.squad_size
        ub[H] = self.season.squad_size if self.chip in CHIPS_WITH_NO_HIT else self.rules.max_hits
        if fixed is not None:
            for p in ids:
                lb[S(idx[p])] = ub[S(idx[p])] = 1.0 if p in fixed else 0.0
        for p in locks:
            lb[S(idx[p])] = 1.0
        for p in bans:
            if p in idx:
                ub[S(idx[p])] = 0.0
        if np.any(lb > ub):
            return None

        a = lil_matrix((len(rows), nvar))
        lo = np.zeros(len(rows))
        hi = np.zeros(len(rows))
        for r, (coef, row_lo, row_hi) in enumerate(rows):
            for c, v in coef.items():
                a[r, c] = v
            lo[r], hi[r] = row_lo, row_hi
        res = milp(
            cost,
            constraints=LinearConstraint(a.tocsr(), lo, hi),
            integrality=np.ones(nvar, dtype=np.int_),
            bounds=Bounds(lb, ub),
            options={"mip_rel_gap": 1e-9, "presolve": True},
        )
        if res.x is None:
            return None
        x = np.round(res.x).astype(int)
        squad = frozenset(p for p in ids if x[S(idx[p])])
        xi = {gw: frozenset(p for p in ids if x[X(idx[p], g)]) for g, gw in enumerate(self.gws)}
        cap = {gw: next(p for p in ids if x[C(idx[p], g)]) for g, gw in enumerate(self.gws)}
        if self.chip == "3xc":
            gw = self.gws[0]
            cap[gw] = max(xi[gw], key=lambda p: (self.proj[p].by_gameweek[gw], -p))
        scoring_gws = self.gws[:1] if self.chip == "freehit" else self.gws
        points = sum(
            self.proj[p].by_gameweek[gw] * (1 + (p == cap[gw]))
            for gw in scoring_gws
            for p in xi[gw]
        )
        if self.chip == "bboost":
            points += sum(self.proj[p].by_gameweek[self.gws[0]] for p in squad - xi[self.gws[0]])
        elif self.chip == "3xc":
            points += self.proj[cap[self.gws[0]]].by_gameweek[self.gws[0]]
        return _Solution(squad, xi, cap, points)

    # ---- clashes --------------------------------------------------------------------------

    def find_clash(self) -> list[str]:
        """A minimal set of Locks and Bans that cannot all hold (deletion filter)."""
        rules: list[tuple[str, int]] = [("Lock", p) for p in sorted(self.rules.locks)] + [
            ("Ban", p) for p in sorted(self.rules.bans)
        ]
        kept = list(rules)
        for r in rules:
            trial = [x for x in kept if x != r]
            locks = frozenset(p for k, p in trial if k == "Lock")
            bans = frozenset(p for k, p in trial if k == "Ban")
            if self.solve(locks=locks, bans=bans) is None:
                kept = trial
        return [f"{k} {self.players[p]['web_name']}" for k, p in kept]

    # ---- the Plan -------------------------------------------------------------------------

    def build_plan(self, best: _Solution, keep: _Solution) -> Plan:
        gw1 = self.gws[0]

        def pr(p: int) -> float:
            return self.proj[p].by_gameweek[gw1]

        def pos(p: int) -> int:
            return int(self.players[p]["element_type"])

        xi_set = best.xi[gw1]
        xi = tuple(sorted(xi_set, key=lambda p: (pos(p), -pr(p), p)))
        rest = sorted(best.squad - xi_set, key=lambda p: (pos(p) != 1, -pr(p), p))
        captain = best.captain[gw1]
        vice = max((p for p in xi if p != captain), key=lambda p: (pr(p), -p))

        ins = sorted(best.squad - self.owned, key=lambda p: (pos(p), -self.proj[p].total, p))
        outs = sorted(self.owned - best.squad, key=lambda p: (pos(p), self.proj[p].total, p))
        transfers: list[Transfer] = []
        # pair each incoming player with an outgoing one of the same position
        for p_in in ins:
            p_out = next(o for o in outs if pos(o) == pos(p_in))
            outs.remove(p_out)
            transfers.append(
                Transfer(
                    p_out,
                    self.players[p_out]["web_name"],
                    self.sell[p_out],
                    p_in,
                    self.players[p_in]["web_name"],
                    self.players[p_in]["now_cost"],
                    (
                        self.proj[p_in].by_gameweek[gw1] - self.proj[p_out].by_gameweek[gw1]
                        if self.chip == "freehit"
                        else self.proj[p_in].total - self.proj[p_out].total
                    ),
                )
            )
        n = len(transfers)
        free_used = min(n, self.team.free_transfers)
        hits = 0 if self.chip in {"wildcard", "freehit"} else n - free_used
        hit_cost = 0 if self.chip in CHIPS_WITH_NO_HIT else hits * self.rules.hit_cost
        if self.chip in {"wildcard", "freehit"}:
            free_used = 0
        next_ft = min(self.team.free_transfers - free_used + 1, self.max_free)
        bank_after = (
            self.team.bank
            + sum(t.sell_price for t in transfers)
            - sum(t.buy_price for t in transfers)
        )

        warnings = []
        for p in sorted(self.rules.locks):
            if p in best.squad and p not in xi_set:
                warnings.append(
                    f"Locked player {self.players[p]['web_name']} is on the bench, not in the XI"
                )
        if self.forced_replacement:
            for p in ins:
                if p not in self.rules.accepted | self.rules.locks:
                    warnings.append(
                        f"{self.players[p]['web_name']} was bought to replace a sold player "
                        "because no accepted player could"
                    )
        names = {
            p: self.players[p]["web_name"]
            for p in [*best.squad, *self.owned, *self.rules.locks, *self.rules.bans]
        }
        return Plan(
            gameweek=gw1,
            horizon=1 if self.chip == "freehit" else len(self.gws),
            transfers=tuple(transfers),
            starting_xi=xi,
            bench=tuple(rest),
            captain=captain,
            vice_captain=vice,
            hits=hits,
            hit_cost=hit_cost,
            free_transfers_used=free_used,
            free_transfers_next=next_ft,
            banking="use" if free_used else "roll",
            bank_after=bank_after,
            projected_points=best.objective,
            keep_points=keep.objective,
            net_gain=best.objective - keep.objective - hit_cost,
            warnings=tuple(warnings),
            names=names,
            hit_margin=self.rules.hit_margin,
            evidence_margin=self.evidence_margin,
            finished_gameweeks=self.finished,
        )


def _narrow(api: tuple[int, int], owner: tuple[int, int] | None) -> tuple[int, int]:
    if owner is None:
        return api
    return max(api[0], owner[0]), min(api[1], owner[1])
