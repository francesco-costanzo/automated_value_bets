from datetime import datetime, timezone

import pytest

from value_bets.scanner import find_value_bets
from value_bets.sources import get_source, oddspapi_rapidapi, oddspapi_v4, the_odds_api

UTC = timezone.utc


# --- oddspapi_rapidapi: shape taken from the original script -----------------

def rapidapi_payload():
    def outcome(prices):
        return {"bookmakers": {**{b: {"price": p} for b, p in prices.items()},
                               "bestPrice": {"price": max(prices.values())}}}

    return {
        "eventId": "ev1", "date": "2026-07-01", "time": "23:10:00",
        "participant1": "Jays", "participant2": "Yankees", "sportSlug": "baseball",
        "bookmakers": {"pinnacle": {"eventPath": "https://pin/ev1"},
                       "bet365": {"eventPath": "https://b365/ev1"}},
        "markets": {
            "131": {"oddsType": "2Way", "marketName": "Winner",
                    "outcomes": {"131": outcome({"pinnacle": 2.39, "bet365": 2.50}),
                                 "132": outcome({"pinnacle": 1.65, "bet365": 1.58})}},
            "1326": {"oddsType": "Over/Under", "marketNameShort": "O/U", "handicap": "8.5",
                     "outcomes": {"1326": outcome({"pinnacle": 1.95, "bet365": 2.00}),
                                  "1327": outcome({"pinnacle": 1.95, "bet365": 1.85})}},
            "101": {"oddsType": "3Way", "marketName": "Full Time Result",
                    "outcomes": {"101": outcome({"pinnacle": 2.10}),
                                 "102": outcome({"pinnacle": 3.40}),
                                 "103": outcome({"pinnacle": 3.60})}},
        },
    }


def test_rapidapi_parse():
    event = oddspapi_rapidapi.parse_event(rapidapi_payload(), ["101", "131", "1326", "999"])
    assert (event.id, event.home, event.away, event.sport) == ("ev1", "Jays", "Yankees", "Baseball")
    assert event.start == datetime(2026, 7, 1, 23, 10, tzinfo=UTC)
    markets = {m.key: m for m in event.markets}
    assert set(markets) == {"101", "131", "1326"}  # 999 is absent from the payload

    winner = markets["131"]
    assert winner.outcomes == ("Jays", "Yankees")
    assert "bestPrice" not in winner.quotes
    assert winner.quotes["bet365"]["Jays"].price == 2.50
    assert winner.quotes["bet365"]["Jays"].link == "https://b365/ev1"
    assert winner.quotes["bet365"]["Jays"].checked_at is None

    total = markets["1326"]
    assert (total.name, total.line, total.outcomes) == ("O/U 8.5", 8.5, ("Over", "Under"))
    assert markets["101"].outcomes == ("Jays", "Draw", "Yankees")


def test_rapidapi_requests(monkeypatch):
    calls = []

    def fake(url, params, headers=None):
        calls.append((url, params, headers))
        if url.endswith("/events"):
            return {"events": {
                "0": {"eventId": "ev1", "date": "2026-07-01", "time": "23:10:00"},
                "1": {"eventId": "ev2", "date": "2026-07-05", "time": "23:10:00"}}}
        return rapidapi_payload()

    monkeypatch.setenv("RAPIDAPI_KEY", "k")
    monkeypatch.setattr(oddspapi_rapidapi, "get_json", fake)
    source = get_source("oddspapi_rapidapi")
    schedule = source.list_events(datetime(2026, 7, 1, tzinfo=UTC), datetime(2026, 7, 2, tzinfo=UTC))
    assert schedule == {"ev1": datetime(2026, 7, 1, 23, 10, tzinfo=UTC)}  # ev2 is outside the range
    events = source.fetch_odds(["ev1"])
    assert [e.id for e in events] == ["ev1"]
    url, params, headers = calls[-1]
    assert url == "https://odds-api1.p.rapidapi.com/odds"
    assert params["eventId"] == "ev1" and params["oddsFormat"] == "decimal"
    assert headers["x-rapidapi-key"] == "k"


def test_missing_key_is_a_clear_error(monkeypatch):
    monkeypatch.delenv("RAPIDAPI_KEY", raising=False)
    with pytest.raises(RuntimeError, match="RAPIDAPI_KEY"):
        get_source("oddspapi_rapidapi")
    with pytest.raises(ValueError, match="Unknown SOURCE"):
        get_source("nope")


# --- oddspapi_v4: shape from oddspapi.io/docs --------------------------------

CATALOGUE = {
    "131": {"marketId": 131, "marketName": "Moneyline", "handicap": 0,
            "outcomes": [{"outcomeId": 131, "outcomeName": "1"},
                         {"outcomeId": 132, "outcomeName": "2"}]},
    "1326": {"marketId": 1326, "marketName": "Total Runs", "handicap": 8.5,
             "outcomes": [{"outcomeId": 1326, "outcomeName": "Over"},
                          {"outcomeId": 1327, "outcomeName": "Under"}]},
}


def v4_price(price, active=True, betslip=None):
    return {"players": {"0": {"price": price, "active": active, "betslip": betslip,
                              "changedAt": "2026-07-01T22:00:00.000Z", "bookmakerChangedAt": None}}}


def v4_book(home, away, **flags):
    book = {"bookmakerIsActive": True, "suspended": False, "fixturePath": "https://book/fx",
            "markets": {"131": {"marketActive": True,
                                "outcomes": {"131": v4_price(home), "132": v4_price(away)}}}}
    book.update(flags)
    return book


def v4_payload():
    books = {
        "pinnacle": v4_book(2.39, 1.65),
        "sportsinteraction": v4_book(2.50, 1.58),
        "frozen": v4_book(3.00, 1.40, bookmakerIsActive=False),
        "suspended": v4_book(3.00, 1.40, suspended=True),
        "closedmarket": v4_book(3.00, 1.40),
        "oneside": v4_book(3.00, 1.40),
    }
    books["closedmarket"]["markets"]["131"]["marketActive"] = False
    books["oneside"]["markets"]["131"]["outcomes"]["131"] = v4_price(3.00, active=False)
    books["sportsinteraction"]["markets"]["131"]["outcomes"]["132"] = v4_price(1.58, betslip="https://sia/slip")
    books["pinnacle"]["markets"]["1326"] = {
        "marketActive": True, "outcomes": {"1326": v4_price(1.95), "1327": v4_price(1.95)}}
    return {"fixtureId": "id1", "startTime": "2026-07-01T23:10:00.000Z", "sportName": "Baseball",
            "participant1Name": "Jays", "participant2Name": "Yankees", "bookmakerOdds": books}


def test_v4_parse_drops_everything_flagged_inactive():
    event = oddspapi_v4.parse_event(v4_payload(), ["131", "1326", "999"], CATALOGUE)
    assert (event.id, event.home, event.away) == ("id1", "Jays", "Yankees")
    assert event.start == datetime(2026, 7, 1, 23, 10, tzinfo=UTC)
    markets = {m.key: m for m in event.markets}
    assert set(markets) == {"131", "1326"}  # 999 is not in the catalogue

    ml = markets["131"]
    assert ml.outcomes == ("Jays", "Yankees")
    assert set(ml.quotes) == {"pinnacle", "sportsinteraction", "oneside"}
    assert set(ml.quotes["oneside"]) == {"Yankees"}  # the inactive side is gone
    assert ml.quotes["sportsinteraction"]["Jays"].link == "https://book/fx"
    assert ml.quotes["sportsinteraction"]["Yankees"].link == "https://sia/slip"
    assert ml.quotes["pinnacle"]["Jays"].checked_at is None  # changedAt is not a freshness time

    total = markets["1326"]
    assert (total.name, total.line, total.outcomes) == ("Total Runs 8.5", 8.5, ("Over", "Under"))


def test_v4_requests(monkeypatch):
    calls = []

    def fake(url, params, headers=None):
        calls.append((url, params))
        if url.endswith("/markets"):
            return list(CATALOGUE.values()) + [{"marketId": 5, "outcomes": []}]
        if url.endswith("/fixtures"):
            return [{"fixtureId": "id1", "startTime": "2026-07-01T23:10:00.000Z"}]
        return v4_payload()

    monkeypatch.setenv("ODDSPAPI_KEY", "k")
    monkeypatch.setenv("ODDSPAPI_MARKET_IDS", "131,1326")
    monkeypatch.setattr(oddspapi_v4, "get_json", fake)
    monkeypatch.setattr(oddspapi_v4.time, "sleep", lambda s: None)
    source = get_source("oddspapi_v4")
    start, end = datetime(2026, 7, 1, 22, tzinfo=UTC), datetime(2026, 7, 2, 22, tzinfo=UTC)
    assert source.list_events(start, end) == {"id1": datetime(2026, 7, 1, 23, 10, tzinfo=UTC)}
    fixtures = calls[-1][1]
    assert fixtures["tournamentId"] == "109" and fixtures["from"] == "2026-07-01T22:00:00Z"

    events = source.fetch_odds(["id1", "id1"])
    assert len(events) == 2 and len(events[0].markets) == 2
    assert sum(1 for url, _ in calls if url.endswith("/markets")) == 1  # catalogue read once
    odds = calls[-1][1]
    assert odds["fixtureId"] == "id1" and odds["apiKey"] == "k" and "pinnacle" in odds["bookmakers"]


# --- the_odds_api: shape from the-odds-api.com v4 docs -----------------------

def toa_market(key, outcomes, last_update="2026-07-01T22:59:30Z"):
    return {"key": key, "last_update": last_update, "outcomes": outcomes}


def toa_payload():
    def h2h(home, away):
        return toa_market("h2h", [{"name": "Jays", "price": home}, {"name": "Yankees", "price": away}])

    def totals(point, over, under):
        return toa_market("totals", [{"name": "Over", "price": over, "point": point},
                                     {"name": "Under", "price": under, "point": point}])

    def spreads(home_point, home, away):
        return toa_market("spreads", [{"name": "Jays", "price": home, "point": home_point},
                                      {"name": "Yankees", "price": away, "point": -home_point}])

    return {
        "id": "abc", "sport_key": "baseball_mlb", "sport_title": "MLB",
        "commence_time": "2026-07-01T23:10:00Z", "home_team": "Jays", "away_team": "Yankees",
        "bookmakers": [
            {"key": "pinnacle", "title": "Pinnacle",
             "markets": [h2h(2.39, 1.65), totals(8.5, 1.95, 1.95), spreads(1.5, 1.60, 2.45)]},
            {"key": "betmgm_ca_on", "title": "BetMGM (CA - ON)", "link": "https://mgm/ev",
             "markets": [h2h(2.50, 1.58), totals(9.0, 2.30, 1.65), spreads(1.5, 1.70, 2.20)]},
            {"key": "unibet_fr", "title": "Unibet (FR)", "markets": [h2h(2.70, 1.50)]},
        ],
    }


def test_the_odds_api_parse_groups_by_line():
    event = the_odds_api.parse_event(toa_payload())
    assert (event.id, event.sport, event.home, event.away) == ("abc", "MLB", "Jays", "Yankees")
    by = {(m.key, m.line): m for m in event.markets}
    assert set(by) == {("h2h", None), ("totals", 8.5), ("totals", 9.0), ("spreads", 1.5)}

    ml = by[("h2h", None)]
    assert ml.outcomes == ("Jays", "Yankees")
    quote = ml.quotes["betmgm_ca_on"]["Jays"]
    assert quote.price == 2.50 and quote.link == "https://mgm/ev"
    assert quote.checked_at == datetime(2026, 7, 1, 22, 59, 30, tzinfo=UTC)

    # Pinnacle's 8.5 and BetMGM's 9 stay in separate markets.
    assert set(by[("totals", 8.5)].quotes) == {"pinnacle"}
    assert set(by[("totals", 9.0)].quotes) == {"betmgm_ca_on"}

    spread = by[("spreads", 1.5)]
    assert spread.outcomes == ("Jays +1.5", "Yankees -1.5")
    assert spread.quotes["betmgm_ca_on"]["Yankees -1.5"].price == 2.20


def test_the_odds_api_defaults_to_ontario_books(monkeypatch, now, settings):
    monkeypatch.setenv("THE_ODDS_API_KEY", "k")
    source = get_source("the_odds_api")
    event = the_odds_api.parse_event(toa_payload())
    bets = find_value_bets(event, settings, now, source.default_books)
    # unibet_fr has the best moneyline price but is not an Ontario book
    assert {(b.book, b.outcome) for b in bets} == {("betmgm_ca_on", "Jays"),
                                                   ("betmgm_ca_on", "Jays +1.5")}


def test_the_odds_api_requests(monkeypatch):
    calls = []

    def fake(url, params, headers=None):
        calls.append((url, params))
        if url.endswith("/events"):
            return [{"id": "abc", "commence_time": "2026-07-01T23:10:00Z"}]
        return [toa_payload()]

    monkeypatch.setenv("THE_ODDS_API_KEY", "k")
    monkeypatch.setattr(the_odds_api, "get_json", fake)
    source = get_source("the_odds_api")
    start, end = datetime(2026, 7, 1, 22, tzinfo=UTC), datetime(2026, 7, 2, 22, tzinfo=UTC)
    assert source.list_events(start, end) == {"abc": datetime(2026, 7, 1, 23, 10, tzinfo=UTC)}
    assert calls[-1][0].endswith("/sports/baseball_mlb/events")
    assert calls[-1][1]["commenceTimeFrom"] == "2026-07-01T22:00:00Z"

    assert [e.id for e in source.fetch_odds(["abc", "unknown"])] == ["abc"]
    url, params = calls[-1]
    assert url.endswith("/sports/baseball_mlb/odds")
    assert params["eventIds"] == "abc" and params["regions"] == "ca,eu"
    assert params["markets"] == "h2h,spreads,totals" and "bookmakers" not in params

    monkeypatch.setenv("THE_ODDS_API_BOOKMAKERS", "pinnacle, betmgm_ca_on")
    source = get_source("the_odds_api")
    source.list_events(start, end)
    source.fetch_odds(["abc"])
    assert calls[-1][1]["bookmakers"] == "pinnacle,betmgm_ca_on" and "regions" not in calls[-1][1]
