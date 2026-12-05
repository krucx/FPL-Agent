"""Chip recommendations from the Horizon Projections. Every number is computed here from the
Snapshot (ADR 0001); the reasons are built from those numbers and nothing else."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable

from fpl_agent.chips.model import (
    ChipAdvice,
    ChipReport,
    ChipRules,
    ChipScheduleEntry,
    ChipSlot,
    ChipVerdict,
    UsedChip,
    label,
)
from fpl_agent.chips.state import build_slots
from fpl_agent.plan import Projection, Team, project
from fpl_agent.snapshot import Snapshot

# When several chips want the same Gameweek only one can be played: the most specific first.
PRIORITY = ("freehit", "wildcard", "bboost", "3xc")


def advise(
    snap: Snapshot,
    team: Team,
    used: Iterable[UsedChip] | None,
    rules: ChipRules | None = None,
    *,
    proj: dict[int, Projection] | None = None,
) -> ChipReport:
    rules = rules or ChipRules()
    if used is None:
        return ChipReport((), (), None, ("Chip history unavailable: sign in to check",))
    used = list(used)
    gw = snap.gameweek
    slots = build_slots(snap.rules.chips, used, gw)
    ctx = _Context(snap, team, proj or project(snap, rules.horizon), rules)
    advice = [
        _assess(s, ctx) if s.supported else _unsupported(s, gw)
        for s in slots
        if s.status == "available"
    ]
    advice = _only_one(advice)
    recommended = next((a for a in advice if a.action == "play"), None)
    last_window = max((s.stop for s in slots), default=gw)
    schedule_proj = project(snap, max(rules.horizon, last_window - gw + 1))
    schedule_ctx = _Context(snap, team, schedule_proj, rules)
    schedule = _schedule(slots, used, schedule_ctx, recommended)
    verdict = _verdict(recommended, schedule, gw)
    return ChipReport(
        tuple(slots),
        tuple(advice),
        recommended,
        tuple(_warnings(slots, gw, rules)),
        tuple(schedule),
        verdict,
    )


class _Context:
    def __init__(self, snap: Snapshot, team: Team, proj: dict[int, Projection], r: ChipRules):
        self.snap, self.proj, self.rules = snap, proj, r
        self.squad = [o.player_id for o in team.players]
        projected_gws = [set(p.by_gameweek) for p in proj.values()]
        self.gws = sorted(set.intersection(*projected_gws)) if projected_gws else []
        self.players = {p["id"]: p for p in snap.bootstrap["elements"]}
        self.types = {t["id"]: t for t in snap.bootstrap["element_types"]}
        self.play = snap.rules.squad_play
        self.fixture_counts: Counter[tuple[int, int]] = Counter()
        for f in snap.fixtures:
            for club in (f["team_h"], f["team_a"]):
                self.fixture_counts[(club, f["event"])] += 1
        self.published_through = max(
            (f["event"] for f in snap.fixtures if f.get("event") is not None), default=snap.gameweek
        )

    def pts(self, pid: int, gw: int) -> float:
        return self.proj[pid].by_gameweek[gw]

    def xi_bench(self, gw: int) -> tuple[list[int], list[int]]:
        """Best XI for a Gameweek by Projection, within FPL's formation limits."""

        def key(i: int) -> tuple[float, int]:
            return (-self.pts(i, gw), i)

        pos = {i: self.players[i]["element_type"] for i in self.squad}
        chosen: list[int] = []
        for t, info in self.types.items():
            chosen += sorted((i for i in self.squad if pos[i] == t), key=key)[
                : info["squad_min_play"]
            ]
        count = {t: sum(1 for i in chosen if pos[i] == t) for t in self.types}
        for i in sorted((i for i in self.squad if i not in chosen), key=key):
            if len(chosen) == self.play:
                break
            if count[pos[i]] < self.types[pos[i]]["squad_max_play"]:
                chosen.append(i)
                count[pos[i]] += 1
        return chosen, [i for i in self.squad if i not in chosen]

    def bench_points(self, gw: int) -> float:
        return sum(self.pts(i, gw) for i in self.xi_bench(gw)[1])

    def captain_points(self, gw: int) -> float:
        return max(self.pts(i, gw) for i in self.squad)

    def holes(self, gw: int) -> int:
        """Starting slots that would have no one playing: blanks, injuries, suspensions."""
        return sum(1 for i in self.xi_bench(gw)[0] if self.pts(i, gw) <= 0)

    def doubles(self, gw: int) -> int:
        return sum(1 for i in self.squad if self.fixture_counts[(self.players[i]["team"], gw)] > 1)

    def blanks(self, gw: int) -> int:
        return sum(1 for i in self.squad if self.fixture_counts[(self.players[i]["team"], gw)] == 0)

    def note(self, gw: int) -> str:
        d, b = self.doubles(gw), self.blanks(gw)
        parts = []
        if d:
            parts.append(f"{d} of your players have a double Gameweek")
        if b:
            parts.append(f"{b} of your players have no match")
        return "; ".join(parts)


def _assess(s: ChipSlot, ctx: _Context) -> ChipAdvice:
    gw = ctx.snap.gameweek
    final = s.stop == gw
    window = [g for g in ctx.gws if s.start <= g <= s.stop]
    name, lab = s.name, s.label
    r = ctx.rules

    def advice(action: str, reason: str, value: float | None) -> ChipAdvice:
        if s.stop > max(ctx.gws, default=gw):
            reason += " Part of this chip window is beyond the planning horizon."
        return ChipAdvice(name, lab, action, gw, reason, value, s.start, s.stop)  # type: ignore[arg-type]

    if gw not in ctx.gws:
        return advice(
            "hold",
            "Chip advice is unavailable because this Gameweek is beyond the planning horizon.",
            None,
        )

    if name in ("bboost", "3xc"):
        bench = name == "bboost"
        fn = ctx.bench_points if bench else ctx.captain_points
        minimum = r.bench_boost_min_points if bench else r.triple_captain_min_points
        what = "bench" if bench else "captain"
        values = {g: fn(g) for g in window}
        now = values[gw]
        best_gw = max(values, key=lambda g: (values[g], -g))
        note = ctx.note(gw)
        tail = f" ({note})" if note else ""
        if final:
            return advice(
                "play",
                f"{lab} expires after this Gameweek; your {what} is projected {now:.1f} points"
                f"{tail}, so play it rather than lose it.",
                now,
            )
        if now >= minimum and values[best_gw] <= now:
            return advice(
                "play",
                f"Your {what} is projected {now:.1f} points this Gameweek, the best of the "
                f"Horizon{tail}.",
                now,
            )
        if now >= minimum:
            return advice(
                "hold",
                f"Your {what} is projected {now:.1f} points now but {values[best_gw]:.1f} in "
                f"Gameweek {best_gw}; wait.",
                now,
            )
        return advice(
            "hold",
            f"Your {what} is projected {now:.1f} points, under the {minimum:.1f} that makes "
            f"{lab} worth it.",
            now,
        )
    if name == "freehit":
        holes = ctx.holes(gw)
        note = ctx.note(gw)
        if final:
            return advice(
                "play",
                f"{lab} expires after this Gameweek and {holes} starting places have no "
                "player to field; play it rather than lose it.",
                float(holes),
            )
        if holes >= r.free_hit_min_holes:
            return advice(
                "play",
                f"{holes} starting places would have no player to field ({note or 'injuries'}); "
                f"a {lab} fixes the squad for one Gameweek.",
                float(holes),
            )
        return advice(
            "hold",
            f"Only {holes} starting places have no player to field, under the "
            f"{r.free_hit_min_holes} that justify a {lab}.",
            float(holes),
        )
    # wildcard
    unhealthy = sum(1 for i in ctx.squad if ctx.proj[i].chance < r.unhealthy_below)
    if final:
        return advice(
            "play",
            f"{lab} expires after this Gameweek; {unhealthy} of your players are unlikely to "
            "play. Use it rather than lose it.",
            float(unhealthy),
        )
    if unhealthy >= r.wildcard_min_unhealthy:
        return advice(
            "play",
            f"{unhealthy} of your players are unlikely to play, so the squad needs a rebuild.",
            float(unhealthy),
        )
    return advice(
        "hold",
        f"{unhealthy} of your players are unlikely to play, under the "
        f"{r.wildcard_min_unhealthy} that justify a {lab}.",
        float(unhealthy),
    )


def _unsupported(s: ChipSlot, gw: int) -> ChipAdvice:
    return ChipAdvice(
        s.name,
        s.label,
        "unsupported",
        gw,
        f"FPL lists the {s.name} chip but the agent does not judge it; decide on it yourself.",
        None,
        s.start,
        s.stop,
    )


def _only_one(advice: list[ChipAdvice]) -> list[ChipAdvice]:
    plays = [a for a in advice if a.action == "play"]
    if len(plays) < 2:
        return advice
    keep = min(plays, key=lambda a: PRIORITY.index(a.name) if a.name in PRIORITY else 99)
    return [
        a
        if a is keep or a.action != "play"
        else ChipAdvice(
            a.name,
            a.label,
            "hold",
            a.gameweek,
            f"{a.reason} Only one chip can be played per Gameweek; {keep.label} is recommended.",
            a.value,
            a.window_start,
            a.window_stop,
        )
        for a in advice
    ]


def _warnings(slots: list[ChipSlot], gw: int, rules: ChipRules) -> list[str]:
    out = []
    for s in slots:
        if s.status == "available" and s.stop - gw <= rules.expiry_warning_gws:
            when = "after this Gameweek" if s.stop == gw else f"after Gameweek {s.stop}"
            out.append(f"{s.label} expires {when} and is still unused.")
    for name in dict.fromkeys(s.name for s in slots if not s.supported):
        out.append(
            f"The {label(name)} chip is listed by FPL but not supported by the agent; "
            "it never recommends it."
        )
    return out


def _chip_value(name: str, gw: int, ctx: _Context) -> float:
    if name == "bboost":
        return ctx.bench_points(gw)
    if name == "3xc":
        return ctx.captain_points(gw)
    if name == "freehit":
        return float(ctx.holes(gw))
    if name == "wildcard":
        return float(sum(1 for i in ctx.squad if ctx.proj[i].chance < ctx.rules.unhealthy_below))
    return 0.0


def _schedule(
    slots: list[ChipSlot],
    used: Iterable[UsedChip],
    ctx: _Context,
    recommended: ChipAdvice | None,
) -> list[ChipScheduleEntry]:
    pending = [s for s in slots if s.remaining > 0 and s.stop >= ctx.snap.gameweek]
    pending.sort(
        key=lambda s: (
            0 if recommended and s.name == recommended.name else 1,
            s.stop,
            PRIORITY.index(s.name) if s.name in PRIORITY else 99,
        )
    )
    claimed: set[int] = set()
    result: list[ChipScheduleEntry] = []
    for slot in pending:
        candidates = [
            g
            for g in range(max(ctx.snap.gameweek, slot.start), slot.stop + 1)
            if g not in claimed and g in ctx.gws
        ]
        if not candidates:
            # API windows can extend beyond the published fixture list. Keep a provisional target.
            candidates = [
                g
                for g in range(max(ctx.snap.gameweek, slot.start), slot.stop + 1)
                if g not in claimed
            ]
        if recommended and recommended.name == slot.name and ctx.snap.gameweek in candidates:
            candidates = [ctx.snap.gameweek]
        if not candidates:
            continue
        all_window = [
            (g, _chip_value(slot.name, g, ctx))
            for g in range(max(ctx.snap.gameweek, slot.start), slot.stop + 1)
            if g in ctx.gws
        ]
        scored = [(g, _chip_value(slot.name, g, ctx)) for g in candidates]
        gw, value = max(scored, key=lambda item: (item[1], -item[0]))
        preferred = max(all_window or scored, key=lambda item: (item[1], -item[0]))[0]
        claimed.add(gw)
        closing = slot.stop - ctx.snap.gameweek <= ctx.rules.expiry_warning_gws
        provisional = gw > ctx.published_through
        if closing:
            reason = (
                f"{slot.label} expires after Gameweek {slot.stop}; projected value is "
                f"{value:.1f}, so use it rather than lose it."
            )
        elif value <= 0:
            reason = (
                f"Projected value is {value:.1f} in Gameweek {gw}; hold this chip until "
                "a Gameweek has positive projected value."
            )
        else:
            reason = (
                f"Projected value is {value:.1f} in Gameweek {gw}, the best available "
                "Gameweek in its window."
            )
        if gw != preferred:
            reason += f" Moved from Gameweek {preferred} because another chip is scheduled then."
        if provisional:
            reason += " Provisional because FPL has not published fixtures that far ahead."
        result.append(
            ChipScheduleEntry(
                slot.name,
                slot.label,
                gw,
                round(value, 1) if slot.supported else None,
                reason,
                provisional,
                closing,
                slot.start,
                slot.stop,
                gw != preferred,
            )
        )
    return sorted(
        result, key=lambda e: (e.gameweek, PRIORITY.index(e.name) if e.name in PRIORITY else 99)
    )


def _verdict(
    recommended: ChipAdvice | None, schedule: list[ChipScheduleEntry], gw: int
) -> ChipVerdict:
    expiring_now = next(
        (entry for entry in schedule if entry.window_stop == gw and entry.use_it_or_lose_it),
        None,
    )
    if expiring_now:
        return ChipVerdict("use it or lose it", expiring_now.reason)
    if recommended:
        if recommended.value is None or recommended.value > 0:
            return ChipVerdict("play now", recommended.reason)
        return ChipVerdict(
            "hold",
            f"Hold this Gameweek; projected value is {recommended.value:.1f}, "
            "so playing the chip has no projected benefit.",
        )
    scheduled_now = next(
        (e for e in schedule if e.gameweek == gw and e.value is not None and e.value > 0), None
    )
    if scheduled_now:
        return ChipVerdict("play now", scheduled_now.reason)
    held = next((e for e in schedule if e.name), None)
    if held:
        if held.gameweek == gw and held.value is not None and held.value <= 0:
            return ChipVerdict("hold", held.reason)
        return ChipVerdict(
            "hold", f"Hold this Gameweek; the schedule targets Gameweek {held.gameweek}."
        )
    return ChipVerdict("hold", "No unused chip is available in this Gameweek.")
