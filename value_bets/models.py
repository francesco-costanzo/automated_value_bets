"""The normalised shape every odds source is converted into."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone


def parse_utc(value: str) -> datetime:
    """Parse an ISO 8601 timestamp (with or without a trailing Z) as aware UTC."""
    dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


@dataclass(frozen=True)
class Quote:
    """One book's price on one outcome."""

    price: float  # decimal odds
    # When the source last confirmed this price with the book. None = not reported.
    # This is a "last checked" time, not a "last changed" time: a price that has
    # simply not moved is not stale.
    checked_at: datetime | None = None
    link: str | None = None


@dataclass
class Market:
    """One market at one line, e.g. the moneyline, or the total at 8.5.

    Every book in `quotes` is quoting exactly this line, so prices are comparable.
    """

    key: str  # stable id, e.g. "h2h", "totals", or the source's market id
    name: str  # label for alerts, e.g. "Total 8.5"
    outcomes: tuple[str, ...]  # every outcome of the market, in a fixed order
    line: float | None = None
    quotes: dict[str, dict[str, Quote]] = field(default_factory=dict)  # book -> outcome -> Quote

    def add(self, book: str, outcome: str, quote: Quote) -> None:
        self.quotes.setdefault(book, {})[outcome] = quote


@dataclass
class Event:
    id: str
    sport: str
    home: str
    away: str
    start: datetime  # aware, UTC
    markets: list[Market] = field(default_factory=list)

    @property
    def name(self) -> str:
        return f"{self.home} vs. {self.away}"
