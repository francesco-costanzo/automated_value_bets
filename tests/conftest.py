import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from value_bets.config import Settings  # noqa: E402


@pytest.fixture
def now():
    return datetime(2026, 7, 1, 23, 0, 0, tzinfo=timezone.utc)


@pytest.fixture
def settings():
    return Settings()
