"""Find value bets in a normalised Event: fair price from the reference book,
best available price at every other book, alert when the edge clears the bar."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from fnmatch import fnmatch
from typing import Sequence

from .config import Settings
from .models import Event, Market, Quote
from .pricing import devig, expected_value, fair_price, kelly_stake


@dataclass(frozen=True)
class ValueBet:
    event_id: str
    match: str
    sport: str
    start: datetime
    market_key: str
    market_name: str
    line: float | None
    outcome: str
    book: str
    price: float
    fair_prob: float
    fair_price: float
    ev: float
    stake: float
    quote_age: float | None  # seconds since the source last checked the book's price
    ref_age: float | None  # same, for the oldest reference price used
    link: str | None
    found_at: datetime

    @property
    def key(self) -> str:
        """One alert per event, market, line and side."""
        line = "" if self.line is None else f"{self.line:g}"
        return f"{self.event_id}|{self.market_key}|{line}|{self.outcome}"


def quote_age(quote: Quote, now: datetime) -> float | None:
    if quote.checked_at is None:
        return None
    return max(0.0, (now - quote.checked_at).total_seconds())


def is_usable(quote: Quote | None, settings: Settings, now: datetime) -> bool:
    """A real price that is fresh enough to act on."""
    if quote is None or quote.price <= 1.0:
        return False
    age = quote_age(quote, now)
    if age is None:
        return not settings.require_timestamps
    return age <= settings.max_quote_age_seconds


def reference_probabilities(
    market: Market, settings: Settings, now: datetime
) -> dict[str, float] | None:
    """Fair probability of each outcome from the reference book, or None when the
    reference is missing a side or any of its prices is too old."""
    ref = market.quotes.get(settings.reference_book)
    if not ref:
        return None
    quotes = [ref.get(o) for o in market.outcomes]
    if not all(is_usable(q, settings, now) for q in quotes):
        return None
    probs = devig([q.price for q in quotes], settings.devig_method)
    return dict(zip(market.outcomes, probs))


def _book_allowed(book: str, settings: Settings, default_books: Sequence[str]) -> bool:
    if book == settings.reference_book:
        return False  # the reference is the yardstick, never the bet
    patterns = settings.books or tuple(default_books)
    return not patterns or any(fnmatch(book, p) for p in patterns)


def find_value_bets(
    event: Event,
    settings: Settings,
    now: datetime,
    default_books: Sequence[str] = (),
) -> list[ValueBet]:
    """Every outcome whose best available price beats the fair price by min_ev."""
    bets: list[ValueBet] = []
    for market in event.markets:
        probs = reference_probabilities(market, settings, now)
        if probs is None:
            continue
        ref = market.quotes[settings.reference_book]
        ref_ages = [a for a in (quote_age(ref[o], now) for o in market.outcomes) if a is not None]
        ref_age = max(ref_ages) if ref_ages else None

        for outcome, prob in probs.items():
            best_book, best = None, None
            for book, quotes in market.quotes.items():
                if not _book_allowed(book, settings, default_books):
                    continue
                quote = quotes.get(outcome)
                if not is_usable(quote, settings, now):
                    continue
                if best is None or quote.price > best.price:
                    best_book, best = book, quote
            if best is None:
                continue
            ev = expected_value(prob, best.price)
            if ev < settings.min_ev:
                continue
            bets.append(
                ValueBet(
                    event_id=event.id,
                    match=event.name,
                    sport=event.sport,
                    start=event.start,
                    market_key=market.key,
                    market_name=market.name,
                    line=market.line,
                    outcome=outcome,
                    book=best_book,
                    price=best.price,
                    fair_prob=prob,
                    fair_price=fair_price(prob),
                    ev=ev,
                    stake=kelly_stake(prob, best.price, settings.bankroll, settings.kelly_fraction),
                    quote_age=quote_age(best, now),
                    ref_age=ref_age,
                    link=best.link,
                    found_at=now,
                )
            )
    return bets
