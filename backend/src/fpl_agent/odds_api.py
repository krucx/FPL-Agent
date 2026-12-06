"""The Odds API adapter for the optional shadow signal seam."""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

ODDS_API_URL = "https://api.the-odds-api.com/v4/sports/soccer_epl/odds"
EVENT_ODDS_URL = "https://api.the-odds-api.com/v4/sports/soccer_epl/events/{event_id}/odds"
DEFAULT_KEY_FILE = Path(
    os.environ.get(
        "FPL_ODDS_API_KEY_FILE", str(Path.home() / ".config" / "fpl-agent" / "odds-api-key")
    )
)


class MissingOddsApiKey(RuntimeError):
    """Raised when odds have been requested but the owner has not configured a key."""


@dataclass(frozen=True)
class OddsFetchResult:
    fixture_odds: Mapping[int, Mapping[str, float]]
    credits_used: int | None = None
    credits_remaining: int | None = None


class OddsApiSource:
    """Fetch normalized EPL odds once per Gameweek and reuse them for later Runs."""

    def __init__(
        self,
        *,
        key_file: Path = DEFAULT_KEY_FILE,
        http: Any | None = None,
        region: str = "uk",
    ) -> None:
        self.key_file = Path(key_file)
        self.http = http or httpx.Client(timeout=10.0)
        self.region = region
        self._cache: dict[int, OddsFetchResult] = {}

    def fetch(self, fixtures: Sequence[dict[str, Any]]) -> OddsFetchResult:
        gameweeks = {int(fixture["event"]) for fixture in fixtures if fixture.get("event")}
        if not gameweeks:
            return OddsFetchResult({})
        if len(gameweeks) != 1:
            raise ValueError("Odds API requests must contain one Gameweek")
        gameweek = next(iter(gameweeks))
        if gameweek in self._cache:
            return self._cache[gameweek]
        if not self.key_file.is_file():
            raise MissingOddsApiKey
        api_key = self.key_file.read_text().strip()
        if not api_key:
            raise MissingOddsApiKey

        by_match = {
            (_name(fixture.get("team_h_name")), _name(fixture.get("team_a_name"))): int(
                fixture["id"]
            )
            for fixture in fixtures
            if fixture.get("id") is not None
        }
        odds: dict[int, dict[str, float]] = {}
        used: int | None = None
        remaining: int | None = None

        # One featured-market request obtains 1X2 prices for all upcoming EPL fixtures.
        response = self.http.get(
            ODDS_API_URL,
            params={
                "apiKey": api_key,
                "regions": self.region,
                "markets": "h2h",
                "oddsFormat": "decimal",
            },
        )
        response.raise_for_status()
        used, remaining = _usage(response, used, remaining)
        for event in response.json():
            fixture_id = by_match.get(
                (_name(event.get("home_team")), _name(event.get("away_team")))
            )
            if fixture_id is not None:
                _add_h2h(odds.setdefault(fixture_id, {}), event)

        # team_totals is an additional market, available only through event odds.
        for fixture in fixtures:
            if fixture.get("id") is None:
                continue
            event_id = _find_event_id(response.json(), fixture)
            if event_id is None:
                continue
            try:
                team_response = self.http.get(
                    EVENT_ODDS_URL.format(event_id=event_id),
                    params={
                        "apiKey": api_key,
                        "regions": self.region,
                        "markets": "team_totals",
                        "oddsFormat": "decimal",
                    },
                )
                team_response.raise_for_status()
            except httpx.HTTPError:
                # The additional team market can be unavailable for a fixture/bookmaker.
                continue
            used, remaining = _usage(team_response, used, remaining)
            _add_team_totals(odds.setdefault(int(fixture["id"]), {}), team_response.json())

        result = OddsFetchResult(odds, used, remaining)
        self._cache[gameweek] = result
        return result


def _name(value: Any) -> str:
    normalized = " ".join(str(value or "").casefold().replace("&", "and").split())
    aliases = {
        "man city": "manchester city",
        "man utd": "manchester united",
        "spurs": "tottenham hotspur",
        "wolves": "wolverhampton wanderers",
        "nott'm forest": "nottingham forest",
        "brighton and hove albion": "brighton",
        "afc bournemouth": "bournemouth",
    }
    return aliases.get(normalized, normalized)


def _usage(response: Any, used: int | None, remaining: int | None) -> tuple[int | None, int | None]:
    headers = response.headers
    return (
        _int_header(headers, "x-requests-used", used),
        _int_header(headers, "x-requests-remaining", remaining),
    )


def _int_header(headers: Mapping[str, Any], name: str, fallback: int | None) -> int | None:
    try:
        return int(headers[name])
    except (KeyError, TypeError, ValueError):
        return fallback


def _find_event_id(events: Any, fixture: Mapping[str, Any]) -> str | None:
    home, away = _name(fixture.get("team_h_name")), _name(fixture.get("team_a_name"))
    for event in events:
        if _name(event.get("home_team")) == home and _name(event.get("away_team")) == away:
            return str(event["id"])
    return None


def _add_h2h(markets: dict[str, float], event: Mapping[str, Any]) -> None:
    home, away = _name(event.get("home_team")), _name(event.get("away_team"))
    prices: dict[str, float] = {}
    for bookmaker in event.get("bookmakers", []):
        for market in bookmaker.get("markets", []):
            if market.get("key") != "h2h":
                continue
            for outcome in market.get("outcomes", []):
                name = _name(outcome.get("name"))
                try:
                    price = float(outcome["price"])
                except (KeyError, TypeError, ValueError):
                    continue
                if price > 1:
                    prices[name] = price
            if {home, away, "draw"} <= prices.keys():
                break
        if {home, away, "draw"} <= prices.keys():
            break
    if {home, away, "draw"} <= prices.keys():
        inverse = {name: 1 / prices[name] for name in (home, away, "draw")}
        total = sum(inverse.values())
        markets.update(
            home_win=round(inverse[home] / total, 6),
            draw=round(inverse["draw"] / total, 6),
            away_win=round(inverse[away] / total, 6),
        )


def _add_team_totals(markets: dict[str, float], event: Any) -> None:
    if isinstance(event, list):
        events = event
    else:
        events = [event]
    if not events:
        return
    prices: dict[str, dict[str, float]] = {}
    for bookmaker in events[0].get("bookmakers", []):
        for market in bookmaker.get("markets", []):
            if market.get("key") != "team_totals":
                continue
            for outcome in market.get("outcomes", []):
                side = _name(outcome.get("name"))
                if side not in {"under", "over"} or outcome.get("point") != 0.5:
                    continue
                description = _name(outcome.get("description"))
                try:
                    price = float(outcome["price"])
                except (KeyError, TypeError, ValueError):
                    continue
                if price > 1:
                    prices.setdefault(description, {})[side] = price
            break
    for team, totals in prices.items():
        if "under" not in totals or "over" not in totals:
            continue
        implied_under = 1 / totals["under"]
        implied_over = 1 / totals["over"]
        probability = round(implied_under / (implied_under + implied_over), 6)
        if team in {_name(events[0].get("home_team")), "home"}:
            markets["home_clean_sheet"] = probability
        elif team in {_name(events[0].get("away_team")), "away"}:
            markets["away_clean_sheet"] = probability
