"""Settings, read from environment variables (and an optional .env file)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def load_dotenv(path: str | Path = ".env") -> None:
    """Load KEY=VALUE lines from a .env file. Real environment variables win."""
    p = Path(path)
    if not p.is_file():
        return
    for raw in p.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        os.environ.setdefault(key.strip(), value)


def env_list(name: str, default: str = "") -> tuple[str, ...]:
    """Comma-separated environment variable as a tuple of trimmed strings."""
    return tuple(x.strip() for x in os.environ.get(name, default).split(",") if x.strip())


def _float(name: str, default: float) -> float:
    return float(os.environ.get(name, default))


def _bool(name: str, default: bool) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class Settings:
    # Which odds feed to use; see value_bets/sources.
    source: str = "oddspapi_rapidapi"
    # The sharp book whose no-vig price is treated as the fair price.
    reference_book: str = "pinnacle"
    # Books you can actually bet at. Supports wildcards (e.g. "*_ca_on").
    # Empty means "whatever the source returns" (or the source's own default).
    books: tuple[str, ...] = ()
    # Minimum expected value to alert on (0.01 = 1%).
    min_ev: float = 0.01
    # Only scan games starting within this many minutes...
    window_minutes: float = 20.0
    # ...and not closer to the start than this many seconds.
    min_lead_seconds: float = 90.0
    # Seconds between passes.
    poll_seconds: float = 30.0
    # How often to re-read the schedule.
    schedule_refresh_minutes: float = 30.0
    # Drop any price the source last checked longer ago than this.
    max_quote_age_seconds: float = 60.0
    # If true, also drop prices whose age the source does not report.
    require_timestamps: bool = False
    # "multiplicative" (original behaviour) or "power".
    devig_method: str = "multiplicative"
    bankroll: float = 5000.0
    # 1.0 = full Kelly (original behaviour); 0.5 = half Kelly, etc.
    kelly_fraction: float = 1.0
    bet_log_path: str = "bet_log.csv"
    # Used only for display in alerts.
    timezone: str = "America/Toronto"

    @classmethod
    def from_env(cls) -> "Settings":
        d = cls()
        return cls(
            source=os.environ.get("SOURCE", d.source).strip(),
            reference_book=os.environ.get("REFERENCE_BOOK", d.reference_book).strip(),
            books=env_list("BOOKS"),
            min_ev=_float("MIN_EV", d.min_ev),
            window_minutes=_float("WINDOW_MINUTES", d.window_minutes),
            min_lead_seconds=_float("MIN_LEAD_SECONDS", d.min_lead_seconds),
            poll_seconds=_float("POLL_SECONDS", d.poll_seconds),
            schedule_refresh_minutes=_float("SCHEDULE_REFRESH_MINUTES", d.schedule_refresh_minutes),
            max_quote_age_seconds=_float("MAX_QUOTE_AGE_SECONDS", d.max_quote_age_seconds),
            require_timestamps=_bool("REQUIRE_TIMESTAMPS", d.require_timestamps),
            devig_method=os.environ.get("DEVIG_METHOD", d.devig_method).strip().lower(),
            bankroll=_float("BANKROLL", d.bankroll),
            kelly_fraction=_float("KELLY_FRACTION", d.kelly_fraction),
            bet_log_path=os.environ.get("BET_LOG_PATH", d.bet_log_path).strip(),
            timezone=os.environ.get("TIMEZONE", d.timezone).strip(),
        )
