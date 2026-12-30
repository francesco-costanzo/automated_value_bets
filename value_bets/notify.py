"""Alerts: always printed; also texted through Twilio when it is configured."""
from __future__ import annotations

import os
from zoneinfo import ZoneInfo

from .scanner import ValueBet


def format_bet(bet: ValueBet, tz: str = "America/Toronto") -> str:
    start = bet.start.astimezone(ZoneInfo(tz)).strftime("%a %b %d %I:%M %p")
    age = "unknown" if bet.quote_age is None else f"{bet.quote_age:.0f}s"
    lines = [
        f"Match: {bet.match}",
        f"Time: {start}",
        f"Sport: {bet.sport}",
        f"Market: {bet.market_name}",
        f"Side: {bet.outcome}",
        f"Bet Size: {bet.stake:.2f}",
        f"Odds: {bet.price:.3f} (fair {bet.fair_price:.3f}, EV {bet.ev * 100:.2f}%)",
        f"Bookmaker: {bet.book}",
        f"Price age: {age}",
    ]
    if bet.link:
        lines.append(f"Link: {bet.link}")
    return "\n".join(lines)


class Notifier:
    """Reads TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_FROM and TWILIO_TO.
    If any is missing, alerts are only printed."""

    def __init__(self, tz: str = "America/Toronto"):
        self.tz = tz
        self._sid = os.environ.get("TWILIO_ACCOUNT_SID", "")
        self._token = os.environ.get("TWILIO_AUTH_TOKEN", "")
        self._from = os.environ.get("TWILIO_FROM", "")
        self._to = os.environ.get("TWILIO_TO", "")
        self._client = None

    @property
    def sms_enabled(self) -> bool:
        return all((self._sid, self._token, self._from, self._to))

    def send(self, bet: ValueBet) -> None:
        body = format_bet(bet, self.tz)
        print("\n--- VALUE BET ---\n" + body + "\n", flush=True)
        if not self.sms_enabled:
            return
        try:
            if self._client is None:
                from twilio.rest import Client  # imported lazily: optional dependency

                self._client = Client(self._sid, self._token)
            self._client.messages.create(from_=self._from, to=self._to, body=body)
        except Exception as exc:  # a failed text must not stop the scanner
            print(f"SMS failed: {exc}", flush=True)
