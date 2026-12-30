"""The scan loop: schedule -> odds for games in the window -> alerts -> closing prices."""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

from .betlog import BetLog
from .config import Settings
from .notify import Notifier
from .scanner import ValueBet, find_value_bets
from .sources.base import OddsSource


class Runner:
    def __init__(self, source: OddsSource, settings: Settings, log: BetLog, notifier: Notifier):
        self.source = source
        self.settings = settings
        self.log = log
        self.notifier = notifier
        self.schedule: dict[str, datetime] = {}
        self._schedule_at: datetime | None = None

    def _refresh_schedule(self, now: datetime) -> None:
        refresh = timedelta(minutes=self.settings.schedule_refresh_minutes)
        if self._schedule_at is not None and now - self._schedule_at < refresh:
            return
        self.schedule = dict(self.source.list_events(now, now + timedelta(hours=24)))
        self._schedule_at = now
        print(f"Schedule: {len(self.schedule)} games in the next 24 hours.", flush=True)

    def run_pass(self, now: datetime | None = None) -> list[ValueBet]:
        """One pass. Returns the new bets it alerted on."""
        now = now or datetime.now(timezone.utc)
        self._refresh_schedule(now)

        window = timedelta(minutes=self.settings.window_minutes)
        tracked = [eid for eid, start in self.schedule.items() if timedelta(0) < start - now <= window]
        if not tracked:
            return []

        events = self.source.fetch_odds(tracked)
        new_bets: list[ValueBet] = []
        for event in events:
            self.schedule[event.id] = event.start  # start times do move
            lead = (event.start - now).total_seconds()
            if not self.settings.min_lead_seconds <= lead <= window.total_seconds():
                continue
            for bet in find_value_bets(event, self.settings, now, self.source.default_books):
                if self.log.has(bet.key):
                    continue
                self.log.add(bet, self.source.name)
                self.notifier.send(bet)
                new_bets.append(bet)

        # Games inside the window keep being fetched right up to the start, so the
        # last update here is the closing price for every bet already logged.
        self.log.update_closing(events, now, self.settings)
        return new_bets

    def run_forever(self) -> None:
        print(
            f"Scanning with source={self.source.name}, min EV {self.settings.min_ev:.2%}, "
            f"window {self.settings.window_minutes:g} min, every {self.settings.poll_seconds:g}s. "
            "Ctrl+C to stop.",
            flush=True,
        )
        while True:
            try:
                self.run_pass()
            except KeyboardInterrupt:
                raise
            except Exception as exc:  # one bad response must not end the session
                print(f"Pass failed: {exc!r}", flush=True)
            time.sleep(self.settings.poll_seconds)
