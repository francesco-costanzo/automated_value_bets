"""OddsPapi v4 (api.oddspapi.io): the current, direct version of the feed the
original script reached through RapidAPI. Same market and outcome ids.

Written from the public docs (oddspapi.io/docs) and tested against sample
payloads built from them, not against a live key.

Freshness: this feed does not report when a price was last *checked*; its
`changedAt` is when the price last *changed*, which says nothing about staleness.
Instead it flags what it cannot keep current, so this adapter drops any book with
bookmakerIsActive false or suspended true, any market with marketActive false,
and any price with active false. Quote.checked_at stays None.

Pinnacle: per OddsPapi, paid self-serve keys read the slug "pinnacle+30" (about
30 seconds behind); the real-time "pinnacle" slug is on the free and B2B plans.
Set REFERENCE_BOOK and ODDSPAPI_BOOKMAKERS to the slug your key can read.
"""
from __future__ import annotations

import os
import time
from datetime import datetime
from typing import Any, Sequence

from ..config import env_list
from ..models import Event, Market, Quote, parse_utc
from .base import OddsSource, get_json

BASE = "https://api.oddspapi.io/v4"

DEFAULT_TOURNAMENTS = "109"  # MLB, as in the original script
DEFAULT_MARKETS = "101,104,1010,131,1326,121"
# Slugs from OddsPapi's bookmaker list. The first group is Canada-specific; the
# rest are generic feeds that may not be the Ontario site's prices.
DEFAULT_BOOKMAKERS = (
    "pinnacle,sportsinteraction,prolineplus,betano.ca,888sport.ca,thescore,tonybet,"
    "bet365,fanduel,draftkings,betmgm,betrivers,caesars,betway,leovegas"
)


def _outcome_label(name: str, home: str, away: str) -> str:
    return {"1": home, "2": away, "X": "Draw"}.get(str(name), str(name))


def parse_event(
    payload: dict[str, Any], market_ids: Sequence[str], catalogue: dict[str, dict[str, Any]]
) -> Event:
    home = payload.get("participant1Name") or str(payload.get("participant1Id", "Home"))
    away = payload.get("participant2Name") or str(payload.get("participant2Id", "Away"))
    event = Event(
        id=str(payload["fixtureId"]),
        sport=payload.get("sportName") or "",
        home=home,
        away=away,
        start=parse_utc(payload["startTime"]),
    )
    books = payload.get("bookmakerOdds") or {}
    for market_id in market_ids:
        meta = catalogue.get(str(market_id))
        if not meta:
            continue  # unknown id: cannot tell how many outcomes it has
        outcomes = [(str(o["outcomeId"]), _outcome_label(o["outcomeName"], home, away))
                    for o in meta.get("outcomes") or []]
        handicap = meta.get("handicap") or 0
        name = meta.get("marketName") or f"Market {market_id}"
        market = Market(
            key=str(market_id),
            name=f"{name} {handicap:g}" if handicap else name,
            outcomes=tuple(label for _, label in outcomes),
            line=float(handicap) if handicap else None,
        )
        for slug, book in books.items():
            if not book.get("bookmakerIsActive", True) or book.get("suspended", False):
                continue
            raw = (book.get("markets") or {}).get(str(market_id))
            if not raw or raw.get("marketActive", True) is False:
                continue
            for outcome_id, label in outcomes:
                price_obj = (((raw.get("outcomes") or {}).get(outcome_id) or {})
                             .get("players") or {}).get("0")
                if not price_obj or price_obj.get("active", True) is False:
                    continue
                price = price_obj.get("price")
                if isinstance(price, (int, float)) and price > 1:
                    link = price_obj.get("betslip") or book.get("fixturePath")
                    market.add(slug, label, Quote(price=float(price), link=link))
        if market.quotes:
            event.markets.append(market)
    return event


class OddsPapiV4Source(OddsSource):
    name = "oddspapi_v4"

    def __init__(self) -> None:
        self.key = os.environ.get("ODDSPAPI_KEY", "")
        if not self.key:
            raise RuntimeError("Set ODDSPAPI_KEY to use SOURCE=oddspapi_v4.")
        self.tournaments = env_list("ODDSPAPI_TOURNAMENT_IDS", DEFAULT_TOURNAMENTS)
        self.market_ids = env_list("ODDSPAPI_MARKET_IDS", DEFAULT_MARKETS)
        self.bookmakers = ",".join(env_list("ODDSPAPI_BOOKMAKERS", DEFAULT_BOOKMAKERS))
        self._catalogue: dict[str, dict[str, Any]] | None = None

    def _markets(self) -> dict[str, dict[str, Any]]:
        """Market id -> name, handicap and outcomes, read once from /v4/markets."""
        if self._catalogue is None:
            data = get_json(f"{BASE}/markets", {"apiKey": self.key, "language": "en"})
            if not isinstance(data, list):
                raise RuntimeError("Could not read the OddsPapi market list.")
            wanted = set(self.market_ids)
            self._catalogue = {str(m["marketId"]): m for m in data if str(m.get("marketId")) in wanted}
        return self._catalogue

    def list_events(self, start: datetime, end: datetime) -> dict[str, datetime]:
        schedule: dict[str, datetime] = {}
        for i, tournament in enumerate(self.tournaments):
            if i:
                time.sleep(0.5)  # documented limit: one /fixtures call per 0.5 s
            data = get_json(f"{BASE}/fixtures", {
                "apiKey": self.key,
                "tournamentId": tournament,
                "from": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "to": end.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "statusId": 0,
                "hasOdds": "true",
            })
            for fixture in data if isinstance(data, list) else []:
                try:
                    schedule[str(fixture["fixtureId"])] = parse_utc(fixture["startTime"])
                except (KeyError, ValueError):
                    continue
        return schedule

    def fetch_odds(self, event_ids: Sequence[str]) -> list[Event]:
        catalogue = self._markets()
        events = []
        for i, event_id in enumerate(event_ids):
            if i:
                time.sleep(0.25)  # documented limit: one /odds call per 0.25 s
            data = get_json(f"{BASE}/odds", {
                "apiKey": self.key,
                "fixtureId": event_id,
                "bookmakers": self.bookmakers,
                "oddsFormat": "decimal",
            })
            if isinstance(data, dict) and data.get("fixtureId"):
                events.append(parse_event(data, self.market_ids, catalogue))
        return events
