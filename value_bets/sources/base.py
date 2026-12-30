"""What an odds source has to provide.

To add a feed, subclass OddsSource, convert its payload into Event/Market/Quote
objects, and register the class in sources/__init__.py. Nothing else changes.

A streaming feed fits the same interface: keep the latest prices in memory as
messages arrive, have fetch_odds() return that snapshot, set Quote.checked_at to
the time of the last message, and lower POLL_SECONDS to 1.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any, Sequence

import requests

from ..models import Event


class OddsSource(ABC):
    name: str = ""
    # Book allowlist (wildcards allowed) used when the BOOKS setting is empty.
    default_books: tuple[str, ...] = ()

    @abstractmethod
    def list_events(self, start: datetime, end: datetime) -> dict[str, datetime]:
        """Event id -> start time (aware UTC) for games starting in [start, end]."""

    @abstractmethod
    def fetch_odds(self, event_ids: Sequence[str]) -> list[Event]:
        """Current prices for these events, normalised.

        Rules for implementers:
        - One Market per market *and line*; never mix lines in a Market.
        - Leave out prices the feed marks suspended or inactive.
        - Set Quote.checked_at only if the feed says when it last confirmed the
          price with the book; otherwise leave it None.
        """


def get_json(url: str, params: dict[str, Any], headers: dict[str, str] | None = None) -> Any:
    """GET a JSON document. Returns None (after printing why) on any HTTP error."""
    try:
        response = requests.get(url, params=params, headers=headers, timeout=15)
    except requests.RequestException as exc:
        print(f"Request failed: {url}: {exc}", flush=True)
        return None
    if response.status_code != 200:
        print(f"{response.status_code} {response.reason}: {url}", flush=True)
        return None
    return response.json()
