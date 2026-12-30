"""Odds sources. Each converts one vendor's feed into Event/Market/Quote objects."""
from __future__ import annotations

from .base import OddsSource

SOURCES = ("oddspapi_rapidapi", "oddspapi_v4", "the_odds_api")


def get_source(name: str) -> OddsSource:
    if name == "oddspapi_rapidapi":
        from .oddspapi_rapidapi import OddsPapiRapidApiSource

        return OddsPapiRapidApiSource()
    if name == "oddspapi_v4":
        from .oddspapi_v4 import OddsPapiV4Source

        return OddsPapiV4Source()
    if name == "the_odds_api":
        from .the_odds_api import TheOddsApiSource

        return TheOddsApiSource()
    raise ValueError(f"Unknown SOURCE {name!r}. Choose one of: {', '.join(SOURCES)}")
