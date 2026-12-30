from dataclasses import replace
from datetime import timedelta

import pytest

from value_bets.models import Event, Market, Quote
from value_bets.scanner import find_value_bets, reference_probabilities


def make_event(now, market):
    return Event(id="e1", sport="MLB", home="Jays", away="Yankees",
                 start=now + timedelta(minutes=10), markets=[market])


def moneyline(quotes):
    """quotes: book -> (home price, away price[, checked_at])"""
    m = Market(key="h2h", name="Moneyline", outcomes=("Jays", "Yankees"))
    for book, (home, away, *rest) in quotes.items():
        checked = rest[0] if rest else None
        m.add(book, "Jays", Quote(home, checked))
        m.add(book, "Yankees", Quote(away, checked))
    return m


def test_takes_the_best_price_across_books(now, settings):
    market = moneyline({"pinnacle": (2.39, 1.6494), "a": (2.45, 1.60), "b": (2.50, 1.58)})
    bets = find_value_bets(make_event(now, market), settings, now)
    assert len(bets) == 1
    bet = bets[0]
    assert (bet.book, bet.outcome, bet.price) == ("b", "Jays", 2.50)
    assert bet.fair_prob == pytest.approx(0.4083, abs=1e-4)
    assert bet.ev == pytest.approx(0.0208, abs=1e-4)
    assert bet.stake > 0


def test_threshold_is_respected(now, settings):
    market = moneyline({"pinnacle": (2.39, 1.6494), "b": (2.50, 1.58)})
    event = make_event(now, market)
    assert find_value_bets(event, replace(settings, min_ev=0.03), now) == []
    assert len(find_value_bets(event, replace(settings, min_ev=0.02), now)) == 1


def test_reference_book_is_never_the_bet(now, settings):
    market = moneyline({"pinnacle": (2.39, 1.6494)})
    assert find_value_bets(make_event(now, market), replace(settings, min_ev=-1.0), now) == []


def test_no_reference_means_no_bet(now, settings):
    market = moneyline({"a": (2.45, 1.60), "b": (3.00, 1.58)})
    assert find_value_bets(make_event(now, market), settings, now) == []


def test_reference_missing_one_side_means_no_bet(now, settings):
    market = moneyline({"b": (2.50, 1.58)})
    market.add("pinnacle", "Jays", Quote(2.39))
    assert reference_probabilities(market, settings, now) is None
    assert find_value_bets(make_event(now, market), settings, now) == []


def test_stale_reference_is_rejected(now, settings):
    old = now - timedelta(seconds=settings.max_quote_age_seconds + 1)
    market = moneyline({"pinnacle": (2.39, 1.6494, old), "b": (2.50, 1.58, now)})
    assert find_value_bets(make_event(now, market), settings, now) == []


def test_stale_book_price_is_skipped_for_the_next_best(now, settings):
    old = now - timedelta(seconds=settings.max_quote_age_seconds + 1)
    fresh = now - timedelta(seconds=5)
    market = moneyline({"pinnacle": (2.39, 1.6494, fresh), "stale": (2.80, 1.50, old),
                        "fresh": (2.50, 1.58, fresh)})
    bets = find_value_bets(make_event(now, market), settings, now)
    assert [b.book for b in bets] == ["fresh"]
    assert bets[0].quote_age == pytest.approx(5.0)
    assert bets[0].ref_age == pytest.approx(5.0)


def test_unknown_age_allowed_unless_timestamps_required(now, settings):
    market = moneyline({"pinnacle": (2.39, 1.6494), "b": (2.50, 1.58)})
    event = make_event(now, market)
    assert len(find_value_bets(event, settings, now)) == 1
    assert find_value_bets(event, replace(settings, require_timestamps=True), now) == []


def test_book_allowlist_with_wildcards(now, settings):
    market = moneyline({"pinnacle": (2.39, 1.6494), "bet365": (2.60, 1.55),
                        "betmgm_ca_on": (2.50, 1.58)})
    event = make_event(now, market)
    # Setting wins
    only = find_value_bets(event, replace(settings, books=("*_ca_on",)), now)
    assert [b.book for b in only] == ["betmgm_ca_on"]
    # Source default is used when the setting is empty
    default = find_value_bets(event, settings, now, default_books=("*_ca_on",))
    assert [b.book for b in default] == ["betmgm_ca_on"]
    # No allowlist at all: best price anywhere
    assert [b.book for b in find_value_bets(event, settings, now)] == ["bet365"]


def test_three_way_market_works(now, settings):
    """The original returned nothing for three-way markets and then crashed."""
    m = Market(key="101", name="Full Time Result", outcomes=("Home", "Draw", "Away"))
    for book, prices in {"pinnacle": (2.10, 3.40, 3.60), "b": (2.05, 3.90, 3.50)}.items():
        for outcome, price in zip(m.outcomes, prices):
            m.add(book, outcome, Quote(price))
    bets = find_value_bets(make_event(now, m), settings, now)
    assert [(b.outcome, b.book) for b in bets] == [("Draw", "b")]


def test_every_market_on_an_event_is_checked(now, settings):
    """The original returned after the first hit and dropped the game."""
    ml = moneyline({"pinnacle": (2.39, 1.6494), "b": (2.50, 1.58)})
    total = Market(key="totals", name="Total 8.5", outcomes=("Over", "Under"), line=8.5)
    for book, (over, under) in {"pinnacle": (1.95, 1.95), "b": (2.10, 1.80)}.items():
        total.add(book, "Over", Quote(over))
        total.add(book, "Under", Quote(under))
    event = make_event(now, ml)
    event.markets.append(total)
    bets = find_value_bets(event, settings, now)
    assert {b.market_name for b in bets} == {"Moneyline", "Total 8.5"}
    assert len({b.key for b in bets}) == 2


def test_different_lines_are_never_compared(now, settings):
    at_85 = Market(key="totals", name="Total 8.5", outcomes=("Over", "Under"), line=8.5)
    at_85.add("pinnacle", "Over", Quote(1.95))
    at_85.add("pinnacle", "Under", Quote(1.95))
    at_9 = Market(key="totals", name="Total 9", outcomes=("Over", "Under"), line=9.0)
    at_9.add("b", "Over", Quote(2.30))  # looks huge against the 8.5 price, but is a different bet
    at_9.add("b", "Under", Quote(1.65))
    event = make_event(now, at_85)
    event.markets.append(at_9)
    assert find_value_bets(event, settings, now) == []
