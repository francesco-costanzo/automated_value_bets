"""CSV log of every alert, plus the reference book's closing price for each one.

The closing columns answer the question "is a measured 1% edge real?": if the
bets in an EV bucket beat the closing no-vig price on average, the edge is real.
"""
from __future__ import annotations

import csv
import os
from datetime import datetime
from pathlib import Path
from typing import Iterable

from .config import Settings
from .models import Event, parse_utc
from .scanner import ValueBet, reference_probabilities

FIELDS = [
    "bet_key", "found_at", "source", "event_id", "sport", "match", "start_time",
    "market", "line", "bet_side", "book", "odds", "fair_odds", "fair_prob",
    "ev_pct", "stake", "quote_age_s", "ref_age_s", "link",
    "closing_fair_odds", "closing_at", "clv_pct",
]

# (label, lower bound inclusive, upper bound exclusive), in percent EV at alert time
EV_BUCKETS = [("under 1%", float("-inf"), 1.0), ("1-2%", 1.0, 2.0), ("2-3%", 2.0, 3.0),
              ("3-5%", 3.0, 5.0), ("5%+", 5.0, float("inf"))]


def _fmt(value: float | None, digits: int) -> str:
    return "" if value is None else f"{value:.{digits}f}"


class BetLog:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.rows: list[dict[str, str]] = []
        if self.path.is_file() and self.path.stat().st_size > 0:
            with self.path.open(newline="") as f:
                reader = csv.DictReader(f)
                if reader.fieldnames != FIELDS:
                    raise ValueError(
                        f"{self.path} is not in this version's format (for example, a "
                        "bet_list.csv written by the original script). Move it aside or "
                        "set BET_LOG_PATH to a new file."
                    )
                self.rows = list(reader)

    def has(self, bet_key: str) -> bool:
        return any(r["bet_key"] == bet_key for r in self.rows)

    def add(self, bet: ValueBet, source: str) -> None:
        self.rows.append({
            "bet_key": bet.key,
            "found_at": bet.found_at.isoformat(timespec="seconds"),
            "source": source,
            "event_id": bet.event_id,
            "sport": bet.sport,
            "match": bet.match,
            "start_time": bet.start.isoformat(timespec="seconds"),
            "market": bet.market_name,
            "line": "" if bet.line is None else f"{bet.line:g}",
            "bet_side": bet.outcome,
            "book": bet.book,
            "odds": _fmt(bet.price, 3),
            "fair_odds": _fmt(bet.fair_price, 3),
            "fair_prob": _fmt(bet.fair_prob, 4),
            "ev_pct": _fmt(bet.ev * 100.0, 2),
            "stake": _fmt(bet.stake, 2),
            "quote_age_s": _fmt(bet.quote_age, 0),
            "ref_age_s": _fmt(bet.ref_age, 0),
            "link": bet.link or "",
            "closing_fair_odds": "",
            "closing_at": "",
            "clv_pct": "",
        })
        self._save()

    def update_closing(self, events: Iterable[Event], now: datetime, settings: Settings) -> int:
        """Refresh the reference book's no-vig price for every logged bet whose game
        has not started. The last refresh before the start is the closing price.

        clv_pct = odds taken / closing fair odds - 1. Positive means the bet beat the close.
        """
        by_id = {e.id: e for e in events}
        updated = 0
        for row in self.rows:
            event = by_id.get(row["event_id"])
            if event is None or now >= parse_utc(row["start_time"]):
                continue
            _, market_key, line, outcome = row["bet_key"].split("|", 3)
            for market in event.markets:
                market_line = "" if market.line is None else f"{market.line:g}"
                if market.key != market_key or market_line != line:
                    continue
                probs = reference_probabilities(market, settings, now)
                if probs is None or outcome not in probs:
                    continue
                closing = 1.0 / probs[outcome]
                row["closing_fair_odds"] = _fmt(closing, 3)
                row["closing_at"] = now.isoformat(timespec="seconds")
                row["clv_pct"] = _fmt((float(row["odds"]) / closing - 1.0) * 100.0, 2)
                updated += 1
                break
        if updated:
            self._save()
        return updated

    def report(self) -> str:
        """Average closing-line value by EV bucket."""
        scored = [r for r in self.rows if r["clv_pct"]]
        if not scored:
            return "No logged bets have a closing price yet."
        lines = [f"{'EV at alert':<12}{'bets':>6}{'avg EV':>9}{'avg CLV':>9}{'beat close':>12}"]
        for label, lo, hi in EV_BUCKETS:
            rows = [r for r in scored if lo <= float(r["ev_pct"]) < hi]
            if not rows:
                continue
            ev = sum(float(r["ev_pct"]) for r in rows) / len(rows)
            clv = sum(float(r["clv_pct"]) for r in rows) / len(rows)
            beat = sum(1 for r in rows if float(r["clv_pct"]) > 0) / len(rows)
            lines.append(f"{label:<12}{len(rows):>6}{ev:>8.2f}%{clv:>8.2f}%{beat:>11.0%}")
        lines.append(f"({len(self.rows) - len(scored)} logged bets have no closing price)")
        return "\n".join(lines)

    def _save(self) -> None:
        tmp = self.path.with_name(self.path.name + ".tmp")
        with tmp.open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(self.rows)
        os.replace(tmp, self.path)
