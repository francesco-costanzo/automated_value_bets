import pytest

from value_bets.pricing import devig, expected_value, fair_price, kelly_fraction, kelly_stake

# Pinnacle at +139 / -154
PIN = [2.39, 1 + 100 / 154]


def test_multiplicative_matches_original_formula():
    total = sum(1 / d for d in PIN)
    assert devig(PIN) == pytest.approx([(1 / d) / total for d in PIN])
    assert sum(devig(PIN)) == pytest.approx(1.0)
    assert devig(PIN)[0] == pytest.approx(0.4083, abs=1e-4)


def test_three_way_market_sums_to_one():
    probs = devig([2.10, 3.40, 3.60])
    assert len(probs) == 3 and sum(probs) == pytest.approx(1.0)


def test_power_sums_to_one_and_shades_the_longshot():
    prices = [5.0, 1.2]
    mult, power = devig(prices), devig(prices, "power")
    assert sum(power) == pytest.approx(1.0)
    assert power[0] < mult[0]  # more of the margin comes off the longshot
    assert power[1] > mult[1]


def test_power_on_a_market_with_no_margin_is_unchanged():
    assert devig([2.0, 2.0], "power") == pytest.approx([0.5, 0.5])


@pytest.mark.parametrize("prices", [[2.0], [1.0, 2.0], [0.5, 3.0]])
def test_bad_prices_are_rejected(prices):
    with pytest.raises(ValueError):
        devig(prices)


def test_unknown_method_is_rejected():
    with pytest.raises(ValueError):
        devig(PIN, "shin")


def test_expected_value_matches_original_formula():
    p, d = 0.4083, 2.50
    assert expected_value(p, d) == pytest.approx(p * (d - 1) - (1 - p))
    assert expected_value(p, d) == pytest.approx(0.0208, abs=1e-4)


def test_fair_price():
    assert fair_price(0.4) == pytest.approx(2.5)


def test_kelly_matches_original_formula_and_never_goes_negative():
    p, d = 0.55, 2.0
    assert kelly_fraction(p, d) == pytest.approx(p - (1 - p) / (d - 1))
    assert kelly_fraction(0.40, 2.0) == 0.0
    assert kelly_stake(p, d, 5000) == pytest.approx(500.0)
    assert kelly_stake(p, d, 5000, fraction=0.5) == pytest.approx(250.0)
