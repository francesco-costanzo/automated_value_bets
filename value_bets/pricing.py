"""Source-independent maths: remove the vig, price the bet, size the stake."""
from __future__ import annotations

from typing import Sequence

DEVIG_METHODS = ("multiplicative", "power")


def devig(prices: Sequence[float], method: str = "multiplicative") -> list[float]:
    """Turn one book's decimal odds on every outcome of a market into fair probabilities.

    multiplicative: divide each implied probability by their sum (the original
        behaviour). Spreads the margin in proportion to each outcome's probability.
    power: raise each implied probability to the same exponent so they sum to 1.
        Puts more of the margin on longshots.
    """
    if len(prices) < 2:
        raise ValueError("need a price for every outcome of the market")
    if any(p <= 1.0 for p in prices):
        raise ValueError("decimal odds must be greater than 1")
    raw = [1.0 / p for p in prices]
    total = sum(raw)

    if method == "multiplicative" or (method == "power" and total <= 1.0):
        return [r / total for r in raw]

    if method == "power":
        # sum(r ** k) falls as k rises (every r < 1), so bisect for sum == 1.
        lo, hi = 1.0, 2.0
        while sum(r**hi for r in raw) > 1.0:
            lo, hi = hi, hi * 2.0
        for _ in range(100):
            mid = (lo + hi) / 2.0
            if sum(r**mid for r in raw) > 1.0:
                lo = mid
            else:
                hi = mid
        probs = [r ** ((lo + hi) / 2.0) for r in raw]
        scale = sum(probs)
        return [p / scale for p in probs]

    raise ValueError(f"unknown devig method {method!r}; use one of {DEVIG_METHODS}")


def fair_price(prob: float) -> float:
    """The no-vig decimal odds for a probability."""
    return 1.0 / prob


def expected_value(prob: float, price: float) -> float:
    """Expected profit per unit staked: p * (d - 1) - (1 - p) = p * d - 1."""
    return prob * price - 1.0


def kelly_fraction(prob: float, price: float) -> float:
    """Full-Kelly share of bankroll: p - (1 - p) / (d - 1). Never negative."""
    if price <= 1.0:
        return 0.0
    return max(0.0, (prob * price - 1.0) / (price - 1.0))


def kelly_stake(prob: float, price: float, bankroll: float, fraction: float = 1.0) -> float:
    """Stake in currency units, at `fraction` of full Kelly."""
    return round(bankroll * fraction * kelly_fraction(prob, price), 2)
