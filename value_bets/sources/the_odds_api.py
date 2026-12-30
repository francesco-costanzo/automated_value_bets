"""The Odds API v4 (the-odds-api.com). Polling only, but it has Ontario-tagged
books (keys ending in _ca_on) and a "last checked" time on every market, so the
age filter works with it.

Written from the public docs and tested against sample payloads built from them,
not against a live key.

Cost: each odds call uses (markets x regions) credits; the schedule call is free.
With the defaults (3 markets, regions ca + eu for Pinnacle) that is 6 credits per
sport per pass. Setting THE_ODDS_API_BOOKMAKERS to at most 10 book keys counts as
one region instead.
"""
from __future__ import annotations

import os
from datetime import datetime
from typing import Any, Sequence

from ..config import env_list
from ..models import Event, Market, Quote, parse_utc
from .base import OddsSource, get_json

BASE = "https://api.the-odds-api.com/v4"

MARKET_NAMES = {"h2h": "Moneyline", "totals": "Total", "spreads": "Spread"}


def parse_event(payload: dict[str, Any]) -> Event:
    home, away = payload["home_team"], payload["away_team"]
    event = Event(
        id=str(payload["id"]),
        sport=payload.get("sport_title") or payload.get("sport_key", ""),
        home=home,
        away=away,
        start=parse_utc(payload["commence_time"]),
    )
    markets: dict[tuple[str, float | None], Market] = {}

    for book in payload.get("bookmakers") or []:
        for raw in book.get("markets") or []:
            key = raw.get("key")
            outcomes = raw.get("outcomes") or []
            checked = parse_utc(raw["last_update"]) if raw.get("last_update") else None
            by_name = {o.get("name"): o for o in outcomes}

            # Work out the line this book is quoting and label its outcomes.
            if key == "h2h":
                line = None
                labels = {home: home, away: away}
                if "Draw" in by_name:
                    labels["Draw"] = "Draw"
                order = (home, "Draw", away) if "Draw" in by_name else (home, away)
            elif key == "totals":
                points = {o.get("point") for o in outcomes}
                if len(points) != 1 or None in points:
                    continue
                line = float(points.pop())
                labels = {"Over": "Over", "Under": "Under"}
                order = ("Over", "Under")
            elif key == "spreads":
                h, a = by_name.get(home), by_name.get(away)
                if not h or not a or h.get("point") is None or a.get("point") is None:
                    continue
                if abs(float(h["point"]) + float(a["point"])) > 1e-9:
                    continue  # the two sides are not the same line
                line = float(h["point"])  # the home side's handicap identifies the line
                labels = {home: f"{home} {line:+g}", away: f"{away} {-line:+g}"}
                order = (labels[home], labels[away])
            else:
                continue

            market = markets.get((key, line))
            if market is None:
                name = MARKET_NAMES[key] if line is None or key == "spreads" else f"{MARKET_NAMES[key]} {line:g}"
                market = Market(key=key, name=name, outcomes=tuple(order), line=line)
                markets[(key, line)] = market
            elif key == "h2h" and len(order) > len(market.outcomes):
                market.outcomes = tuple(order)  # a later book listed the draw

            for outcome in outcomes:
                label = labels.get(outcome.get("name"))
                price = outcome.get("price")
                if label and isinstance(price, (int, float)) and price > 1:
                    link = outcome.get("link") or raw.get("link") or book.get("link")
                    market.add(book["key"], label, Quote(float(price), checked, link))

    event.markets = list(markets.values())
    return event


class TheOddsApiSource(OddsSource):
    name = "the_odds_api"
    default_books = ("*_ca_on",)  # Ontario sites only, unless BOOKS says otherwise

    def __init__(self) -> None:
        self.key = os.environ.get("THE_ODDS_API_KEY", "")
        if not self.key:
            raise RuntimeError("Set THE_ODDS_API_KEY to use SOURCE=the_odds_api.")
        self.sports = env_list("THE_ODDS_API_SPORTS", "baseball_mlb")
        self.regions = ",".join(env_list("THE_ODDS_API_REGIONS", "ca,eu"))
        self.bookmakers = ",".join(env_list("THE_ODDS_API_BOOKMAKERS"))
        self.markets = ",".join(env_list("THE_ODDS_API_MARKETS", "h2h,spreads,totals"))
        self._sport_of: dict[str, str] = {}

    def list_events(self, start: datetime, end: datetime) -> dict[str, datetime]:
        schedule: dict[str, datetime] = {}
        for sport in self.sports:
            data = get_json(f"{BASE}/sports/{sport}/events", {
                "apiKey": self.key,
                "dateFormat": "iso",
                "commenceTimeFrom": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "commenceTimeTo": end.strftime("%Y-%m-%dT%H:%M:%SZ"),
            })
            for obj in data if isinstance(data, list) else []:
                try:
                    schedule[str(obj["id"])] = parse_utc(obj["commence_time"])
                except (KeyError, ValueError):
                    continue
                self._sport_of[str(obj["id"])] = sport
        return schedule

    def fetch_odds(self, event_ids: Sequence[str]) -> list[Event]:
        by_sport: dict[str, list[str]] = {}
        for event_id in event_ids:
            sport = self._sport_of.get(event_id)
            if sport:
                by_sport.setdefault(sport, []).append(event_id)

        events = []
        for sport, ids in by_sport.items():
            params = {
                "apiKey": self.key,
                "markets": self.markets,
                "oddsFormat": "decimal",
                "dateFormat": "iso",
                "eventIds": ",".join(ids),
                "includeLinks": "true",
            }
            if self.bookmakers:
                params["bookmakers"] = self.bookmakers  # takes priority over regions
            else:
                params["regions"] = self.regions
            data = get_json(f"{BASE}/sports/{sport}/odds", params)
            for obj in data if isinstance(data, list) else []:
                events.append(parse_event(obj))
        return events
