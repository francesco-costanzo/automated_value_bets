"""The feed the original script used: "Odds API" on RapidAPI (odds-api1.p.rapidapi.com).

The request and response shapes here are taken from the original script, which is
the only description of this API available; it has not been re-tested against a
live key. The response carries no per-price timestamp that the original used, so
the age filter cannot apply to this source (Quote.checked_at stays None).

Each market id is one market at one line (for example a total at a single
number), so prices under the same id are comparable across books.
"""
from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any, Sequence

from ..config import env_list
from ..models import Event, Market, Quote
from .base import OddsSource, get_json

HOST = "odds-api1.p.rapidapi.com"

# Defaults carried over from the original script.
DEFAULT_TOURNAMENTS = "109"  # MLB
DEFAULT_MARKETS = "101,104,1010,131,1326,121"
DEFAULT_BOOKMAKERS = (
    "Pinnacle, Betsafe, bet365, Betano, BetMGM, Betway, Bwin, Draftkings, FanDuel, "
    "LeoVegas, PointsBet, 888Sport, theScore, Unibet, PokerStars"
)


def _event_start(obj: dict[str, Any]) -> datetime:
    return datetime.strptime(f"{obj['date']} {obj['time']}", "%Y-%m-%d %H:%M:%S").replace(
        tzinfo=timezone.utc
    )


def parse_event(payload: dict[str, Any], market_ids: Sequence[str]) -> Event:
    home, away = payload["participant1"], payload["participant2"]
    event = Event(
        id=str(payload["eventId"]),
        sport=str(payload.get("sportSlug", "")).title(),
        home=home,
        away=away,
        start=_event_start(payload),
    )
    links = {
        book: info.get("eventPath")
        for book, info in (payload.get("bookmakers") or {}).items()
        if isinstance(info, dict)
    }
    for market_id in market_ids:
        raw = (payload.get("markets") or {}).get(str(market_id))
        if not raw:
            continue
        odds_type = raw.get("oddsType")
        line = None
        if odds_type == "3Way":
            labels = (home, "Draw", away)
            name = raw.get("marketName") or f"Market {market_id}"
        elif odds_type == "Over/Under":
            labels = ("Over", "Under")
            handicap = raw.get("handicap")
            name = f"{raw.get('marketNameShort') or raw.get('marketName') or 'Total'} {handicap}".strip()
            try:
                line = float(handicap)
            except (TypeError, ValueError):
                line = None
        else:
            labels = (home, away)
            name = raw.get("marketName") or f"Market {market_id}"

        market = Market(key=str(market_id), name=name, outcomes=labels, line=line)
        # Outcome ids run consecutively from the market id.
        for offset, label in enumerate(labels):
            outcome = (raw.get("outcomes") or {}).get(str(int(market_id) + offset)) or {}
            for book, quote in (outcome.get("bookmakers") or {}).items():
                if book == "bestPrice" or not isinstance(quote, dict):
                    continue
                price = quote.get("price")
                if isinstance(price, (int, float)) and price > 1:
                    market.add(book, label, Quote(price=float(price), link=links.get(book)))
        if market.quotes:
            event.markets.append(market)
    return event


class OddsPapiRapidApiSource(OddsSource):
    name = "oddspapi_rapidapi"

    def __init__(self) -> None:
        key = os.environ.get("RAPIDAPI_KEY", "")
        if not key:
            raise RuntimeError("Set RAPIDAPI_KEY to use SOURCE=oddspapi_rapidapi.")
        self.headers = {"x-rapidapi-key": key, "x-rapidapi-host": HOST}
        self.tournaments = env_list("RAPIDAPI_TOURNAMENT_IDS", DEFAULT_TOURNAMENTS)
        self.market_ids = env_list("RAPIDAPI_MARKET_IDS", DEFAULT_MARKETS)
        self.bookmakers = os.environ.get("RAPIDAPI_BOOKMAKERS", DEFAULT_BOOKMAKERS)

    def list_events(self, start: datetime, end: datetime) -> dict[str, datetime]:
        schedule: dict[str, datetime] = {}
        for tournament in self.tournaments:
            data = get_json(
                f"https://{HOST}/events",
                {"tournamentId": tournament, "media": "false"},
                self.headers,
            )
            for obj in ((data or {}).get("events") or {}).values():
                try:
                    when = _event_start(obj)
                except (KeyError, ValueError):
                    continue
                if start <= when <= end:
                    schedule[str(obj["eventId"])] = when
        return schedule

    def fetch_odds(self, event_ids: Sequence[str]) -> list[Event]:
        events = []
        for event_id in event_ids:
            data = get_json(
                f"https://{HOST}/odds",
                {"eventId": event_id, "bookmakers": self.bookmakers,
                 "oddsFormat": "decimal", "raw": "false"},
                self.headers,
            )
            if data:
                events.append(parse_event(data, self.market_ids))
        return events
