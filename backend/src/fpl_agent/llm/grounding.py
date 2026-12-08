"""Grounding validator (ADR 0001): LLM output may only name players, teams, prices and
numbers that trace to the run's Snapshot or to values deterministic code supplied.

Structured claims (`player_id` objects) are checked field by field. Free text is checked for
capitalised names missing from the Snapshot and for numbers that match neither the Snapshot
facts of the players it names nor the numbers the caller allowed. A false alarm only costs a
retry and then the deterministic result, so the checks lean strict.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from typing import Any

from fpl_agent.chips.model import label
from fpl_agent.snapshot import Snapshot

_NUMBER = re.compile(r"\d+(?:\.\d+)?")
# Treat the FPL statistic as one token so it can be allowed where its value is supplied.
_WORD = re.compile(r"\bxGI\b|[A-Z][\w.'’-]*")
_SENTENCE_START = re.compile(r"(?:^|[.!?:;]\s+|\n)\s*$")
_BASE_NAMES = {"Gameweek", "GW", "FPL", "Swipe", "Plan", "Snapshot", "Horizon", "Deadline", "I"}


def _strings(node: Any) -> Iterator[str]:
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for v in node.values():
            yield from _strings(v)
    elif isinstance(node, list):
        for v in node:
            yield from _strings(v)


def _claims(node: Any) -> Iterator[dict[str, Any]]:
    if isinstance(node, dict):
        if "player_id" in node:
            yield node
        for v in node.values():
            yield from _claims(v)
    elif isinstance(node, list):
        for v in node:
            yield from _claims(v)


def _same(a: Any, b: Any) -> bool:
    try:
        return abs(float(a) - float(b)) < 1e-9
    except (TypeError, ValueError):
        return str(a).strip().lower() == str(b).strip().lower()


class _Facts:
    def __init__(self, snap: Snapshot) -> None:
        boot = snap.bootstrap
        self.players: dict[int, dict[str, Any]] = {p["id"]: p for p in boot["elements"]}
        self.teams: dict[int, dict[str, Any]] = {t["id"]: t for t in boot["teams"]}
        self.gameweeks = {e["id"] for e in boot.get("events", [])} | {snap.gameweek}
        names = {_fold(p["web_name"]) for p in self.players.values()}
        for p in self.players.values():
            names.update(_fold(part) for part in re.split(r"[ .]+", p["web_name"]) if part)
        for t in self.teams.values():
            names.update([_fold(t["name"]), _fold(t["short_name"])])
            names.update(_fold(part) for part in t["name"].split())
        names.update(_fold(c.name) for c in snap.rules.chips)
        names.update(_fold(part) for c in snap.rules.chips for part in label(c.name).split())
        self.names = names | {_fold(n) for n in _BASE_NAMES}

    @staticmethod
    def price(p: dict[str, Any]) -> float:
        return float(p["now_cost"]) / 10

    def numbers_of(self, p: dict[str, Any]) -> set[float]:
        out = {self.price(p), float(p["now_cost"]), float(p["total_points"])}
        for k in ("form", "chance_of_playing_next_round"):
            if p.get(k) is not None:
                out.add(float(p[k]))
        return out


def _fold(s: str) -> str:
    return s.strip(".'’-").lower()


def check_grounding(
    output: Any,
    snap: Snapshot,
    *,
    allowed_numbers: Iterable[float] = (),
    allowed_names: Iterable[str] = (),
) -> list[str]:
    """Problems that make `output` ungrounded; empty means it is safe to show."""
    facts = _Facts(snap)
    problems: list[str] = []
    for claim in _claims(output):
        problems.extend(_check_claim(claim, facts))
    names = facts.names | {_fold(n) for n in allowed_names}
    nums = {float(n) for n in allowed_numbers}
    for text in _strings(output):
        problems.extend(_check_text(text, facts, names, nums))
    return problems


def _check_claim(claim: dict[str, Any], facts: _Facts) -> list[str]:
    pid = claim["player_id"]
    p = facts.players.get(pid) if isinstance(pid, int) else None
    if p is None:
        return [f"player_id {pid!r} is not in the Snapshot"]
    out: list[str] = []
    for key in ("name", "web_name"):
        if key in claim and not _same(claim[key], p["web_name"]):
            out.append(f"player {pid} is {p['web_name']}, not {claim[key]}")
    if "price" in claim and not _same(claim["price"], facts.price(p)):
        out.append(f"price of {p['web_name']} is {facts.price(p)}, not {claim['price']}")
    for key in ("form", "total_points", "status"):
        if key in claim and not _same(claim[key], p[key]):
            out.append(f"{key} of {p['web_name']} is {p[key]}, not {claim[key]}")
    if "team" in claim:
        team = facts.teams[p["team"]]
        if not any(_same(claim["team"], team[k]) for k in ("name", "short_name")):
            out.append(f"{p['web_name']} plays for {team['name']}, not {claim['team']}")
    return out


def _check_text(text: str, facts: _Facts, names: set[str], nums: set[float]) -> list[str]:
    out: list[str] = []
    mentioned: list[dict[str, Any]] = []
    for m in _WORD.finditer(text):
        word = _fold(m.group())
        if _SENTENCE_START.search(text[: m.start()]) and word not in names:
            continue  # a capitalised sentence opener is usually just grammar
        if word not in names:
            out.append(f"{m.group()!r} is not a player, team or term in the Snapshot")
    folded = {_fold(w.group()) for w in _WORD.finditer(text)}
    for p in facts.players.values():
        if _fold(p["web_name"]) in folded or any(
            _fold(x) in folded for x in re.split(r"[ .]+", p["web_name"]) if len(x) > 2
        ):
            mentioned.append(p)
    ok = set(nums) | {float(g) for g in facts.gameweeks}
    for p in mentioned:
        ok |= facts.numbers_of(p)
    for m in _NUMBER.finditer(text):
        if float(m.group()) not in ok:
            out.append(f"number {m.group()} in text is not backed by the Snapshot or the Plan")
    return out
