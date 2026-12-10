"""Expert views from web search, kept only when the data holds their reasons (spec D3-D5, R5, A6).

The research step can only search the web and open public pages, and is shown no FPL data, so a
page can never steer the curation step. Code then checks what came back: views must be recent and
readable, every pick must name one dataset player, and each stated reason is checked against the
Player dataset. A pick the data contradicts, or that gives no reason the data can confirm, is
dropped and kept for the Retrospective. A player counts as expert-backed only with at least two
independent experts (different authors, and one article counts once).
"""

from __future__ import annotations

import unicodedata
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any
from urllib.parse import urlsplit

from fpl_agent.llm.prompts import load_prompt
from fpl_agent.llm.router import TIME_BUDGET_NOTICE, WEB_SEARCH_NODE, LlmUnavailable, Router
from fpl_agent.shortlist.dataset import ExpertBacking, PlayerDataset, fit_to_play

NODE = WEB_SEARCH_NODE
PROMPT = "research-experts"
MAX_AGE_DAYS = 7  # spec D4
MIN_EXPERTS = 2  # spec D4
NO_EXPERT_INPUT = "No expert input"
NOTHING_FOUND = "No expert advice found for this Gameweek."
NONE_BACKED = (
    f"Expert advice was found, but no player has {MIN_EXPERTS} independent experts whose reasons "
    "the FPL data supports."
)
MAX_NAME = 80  # an expert's or publisher's name is shown to the owner; longer text is not a name
UNIDENTIFIED = "Unidentified player"

CLAIMS = ("minutes", "fixtures", "form", "goal_threat", "clean_sheets", "other")
_RESEARCH_SCHEMA = {
    "type": "object",
    "properties": {
        "views": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "expert": {"type": "string"},
                    "publisher": {"type": "string"},
                    "link": {"type": "string"},
                    "published": {"type": "string"},
                    "readable": {"type": "boolean"},
                    "picks": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "player": {"type": "string"},
                                "club": {"type": ["string", "null"]},
                                "reasons": {
                                    "type": "array",
                                    "items": {
                                        "type": "object",
                                        "properties": {
                                            "claim": {"enum": list(CLAIMS)},
                                            "text": {"type": "string"},
                                        },
                                        "required": ["claim", "text"],
                                        "additionalProperties": False,
                                    },
                                },
                            },
                            "required": ["player", "club", "reasons"],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": ["expert", "publisher", "link", "published", "readable", "picks"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["views"],
    "additionalProperties": False,
}

CLAIM_LABELS = {
    "minutes": "secure minutes",
    "fixtures": "good fixtures",
    "form": "good form",
    "goal_threat": "goal threat",
    "clean_sheets": "clean sheets",
}

# Thresholds a claim must meet in the last five finished Gameweeks or the Horizon fixtures.
_MIN_STARTS = 3
_MIN_POINTS = 20
_MIN_XGI = 1.5
_MIN_FIXTURE_SCORE = 3.5  # mean difficulty of 2.5 or easier
_MIN_CLEAN_SHEET_RATE = 0.4  # spec R2's example


@dataclass(frozen=True)
class ExpertViews:
    """What research found, as saved with the Run."""

    researched: bool = False
    notice: str | None = None
    views: list[dict[str, Any]] = field(default_factory=list)
    dropped: list[dict[str, Any]] = field(default_factory=list)
    skipped: list[dict[str, Any]] = field(default_factory=list)

    def owner_notice(self) -> str | None:
        """Why no player has expert backing: research failed, found nothing, or none held up."""
        if not self.researched:
            return f"Expert research failed. {self.notice}" if self.notice else None
        if not self.views and not self.dropped:
            return NOTHING_FOUND
        return None if self.backing() else NONE_BACKED

    def backing(self) -> dict[int, ExpertBacking]:
        """Dataset backing for players with at least two independent experts."""
        backing = {}
        for player_id in {p["player_id"] for v in self.views for p in v["picks"]}:
            sources = self._independent(player_id)
            if len(sources) >= MIN_EXPERTS:
                # Code's own words for the claims the data confirmed, never the experts' text:
                # nothing a web page wrote reaches the step that chooses (spec D3).
                claims = dict.fromkeys(c for s in sources for c in s["supported"])
                backing[player_id] = ExpertBacking(
                    len(sources),
                    ", ".join(CLAIM_LABELS[c] for c in claims) or None,
                    max(s["date"] for s in sources),
                )
        return backing

    def sources(self, player_id: int) -> list[dict[str, str]]:
        """The named, linked sources shown on his card; none unless he is expert-backed."""
        sources = self._independent(player_id)
        if len(sources) < MIN_EXPERTS:
            return []
        return [{k: s[k] for k in ("expert", "publisher", "link", "date")} for s in sources]

    def _independent(self, player_id: int) -> list[dict[str, Any]]:
        seen_links: set[str] = set()
        seen_experts: set[str] = set()
        found = []
        for v in self.views:
            for p in v["picks"]:
                if p["player_id"] != player_id:
                    continue
                link, expert = _link_key(v["link"]), " ".join(v["expert"].casefold().split())
                if link in seen_links or expert in seen_experts:
                    continue
                seen_links.add(link)
                seen_experts.add(expert)
                found.append({**v, "reasons": p["reasons"], "supported": p["supported"]})
        return found

    def to_doc(self) -> dict[str, Any]:
        return {
            "researched": self.researched,
            "notice": self.notice,
            "views": self.views,
            "dropped": self.dropped,
            "skipped": self.skipped,
        }

    @classmethod
    def from_doc(cls, doc: Mapping[str, Any] | None) -> ExpertViews:
        if not doc:
            return cls()
        return cls(
            bool(doc.get("researched")),
            doc.get("notice"),
            list(doc.get("views", [])),
            list(doc.get("dropped", [])),
            list(doc.get("skipped", [])),
        )


def research_experts(
    dataset: PlayerDataset,
    router: Router | None,
    *,
    today: date,
    prompt_version: str | None = None,
) -> ExpertViews:
    """Search the web for expert advice and keep what the data supports. Never raises: when
    research fails, cards are built from data and Lessons alone and say "No expert input"."""
    if router is None:
        return ExpertViews(notice=TIME_BUDGET_NOTICE)
    if NODE not in router.config.nodes:
        return ExpertViews(notice="No provider is configured for expert research.")
    try:
        prompt = load_prompt(PROMPT, prompt_version)
        user, system = prompt.render(
            {
                "gameweek": str(dataset.gameweek),
                "today": today.isoformat(),
                "earliest": (today - timedelta(days=MAX_AGE_DAYS)).isoformat(),
            }
        )
        raw = router.call(
            NODE,
            user,
            system=system,
            schema=_RESEARCH_SCHEMA,
            prompt_name=prompt.name,
            prompt_version=f"{prompt.name}-{prompt.version}",
            grounding_retry_template=prompt.grounding_retry_template,
        ).data
    except LlmUnavailable as error:
        return ExpertViews(notice=str(error))
    except (OSError, ValueError):
        return ExpertViews(notice="Expert research could not use its prompt.")
    return check_views(raw["views"], dataset, today)


def check_views(raw: list[dict[str, Any]], dataset: PlayerDataset, today: date) -> ExpertViews:
    """Skip stale or unreadable views, then keep only picks whose reasons the data supports."""
    names = _name_index(dataset)
    views: list[dict[str, Any]] = []
    dropped: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for item in raw:
        who = {k: item.get(k) for k in ("expert", "publisher", "link")}
        published, why = _publication(item, today)
        if why:
            skipped.append({**who, "why": why})
            continue
        source = {**who, "date": published}
        picks = []
        for pick in item["picks"]:
            row = _find(names, pick["player"], pick.get("club"))
            if row is None:
                dropped.append(
                    {
                        **source,
                        "player_id": None,
                        "name": UNIDENTIFIED,
                        "as_written": pick["player"],
                        "reasons": pick["reasons"],
                        "why": "The name given is not one player in the FPL data.",
                    }
                )
                continue
            why, supported = _verdict(pick["reasons"], row)
            if why:
                dropped.append(
                    {
                        **source,
                        "player_id": row["player_id"],
                        "name": row["name"],
                        "reasons": pick["reasons"],
                        "why": why,
                    }
                )
            else:
                picks.append(
                    {
                        "player_id": row["player_id"],
                        "name": row["name"],
                        "reasons": pick["reasons"],
                        "supported": supported,
                    }
                )
        if picks:
            views.append({**source, "picks": picks})
    return ExpertViews(True, None, views, dropped, skipped)


def _publication(item: Mapping[str, Any], today: date) -> tuple[str, str | None]:
    parts = urlsplit(str(item.get("link") or ""))
    if not item.get("readable") or parts.scheme not in ("http", "https") or not parts.netloc:
        return "", "Unreadable: no readable link to the source."
    if not str(item.get("expert") or "").strip():
        return "", "Unreadable: the expert is not named."
    if any(len(str(item.get(k) or "")) > MAX_NAME for k in ("expert", "publisher")):
        return "", "Unreadable: the expert or publisher given is not a name."
    try:
        published = date.fromisoformat(str(item.get("published"))[:10])
    except ValueError:
        return "", "Unreadable: no publication date."
    if published > today:
        return "", f"Dated {published.isoformat()}, after today."
    if (today - published).days > MAX_AGE_DAYS:
        return "", f"Published {published.isoformat()}, more than {MAX_AGE_DAYS} days ago."
    return published.isoformat(), None


def _verdict(reasons: list[dict[str, str]], row: Mapping[str, Any]) -> tuple[str | None, list[str]]:
    """Why the pick is dropped (None when the data supports it), and the claims it confirmed."""
    supported: list[str] = []
    for reason in reasons:
        check = _CHECKS.get(reason["claim"])
        if check is None:
            continue
        outcome, detail = check(row)
        if outcome is False:
            # Code's words for the claim: the owner reads this, so it never quotes a page.
            return f"Data contradicts {CLAIM_LABELS[reason['claim']]}: {detail}.", []
        if outcome is True and reason["claim"] not in supported:
            supported.append(reason["claim"])
    if not supported:
        return "No reason the data can check supports this pick.", []
    return None, supported


def _minutes(row: Mapping[str, Any]) -> tuple[bool | None, str]:
    starts = row.get("starts_total")
    if starts is None:
        return None, "no finished Gameweek to check"
    ok = starts >= _MIN_STARTS and fit_to_play(row["status"], row.get("chance_of_playing"))
    return ok, f"status {row['status']}, starts in {starts:g} of the last 5 finished Gameweeks"


def _threshold(
    column: str, minimum: float, label: str
) -> Callable[[Mapping[str, Any]], tuple[bool | None, str]]:
    def check(row: Mapping[str, Any]) -> tuple[bool | None, str]:
        value = row.get(column)
        if value is None:
            return None, f"no {label} to check"
        return value >= minimum, f"{label} {value:g}, needs {minimum:g}"

    return check


def _goal_threat(row: Mapping[str, Any]) -> tuple[bool | None, str]:
    xg, xa = row.get("xg_total"), row.get("xa_total")
    if xg is None or xa is None:
        return None, "no xG or xA to check"
    return xg + xa >= _MIN_XGI, f"xG plus xA {xg + xa:g} in the last 5, needs {_MIN_XGI:g}"


_CHECKS: dict[str, Callable[[Mapping[str, Any]], tuple[bool | None, str]]] = {
    "minutes": _minutes,
    "fixtures": _threshold("fixture_run_score", _MIN_FIXTURE_SCORE, "fixture score"),
    "form": _threshold("points_total", _MIN_POINTS, "points in the last 5"),
    "goal_threat": _goal_threat,
    "clean_sheets": _threshold(
        "club_clean_sheet_rate_5", _MIN_CLEAN_SHEET_RATE, "club clean-sheet rate"
    ),
}


def _plain(text: str) -> str:
    folded = unicodedata.normalize("NFKD", text)
    return " ".join("".join(c for c in folded if not unicodedata.combining(c)).casefold().split())


def _name_index(dataset: PlayerDataset) -> dict[str, list[dict[str, Any]]]:
    index: dict[str, list[dict[str, Any]]] = {}
    for row in dataset.rows:
        index.setdefault(_plain(str(row["name"])), []).append(row)
    return index


def _find(
    names: Mapping[str, list[dict[str, Any]]], player: str, club: str | None
) -> dict[str, Any] | None:
    rows = names.get(_plain(player), [])
    if club:
        rows = [r for r in rows if str(r["club"]).upper() == club.strip().upper()]
    return rows[0] if len(rows) == 1 else None


def _link_key(link: str) -> str:
    parts = urlsplit(link.strip())
    return f"{parts.netloc.lower().removeprefix('www.')}{parts.path.rstrip('/')}"
