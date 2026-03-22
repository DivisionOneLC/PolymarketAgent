"""
Kelly Criterion position sizing.

Uses fractional Kelly to balance growth rate against drawdown risk.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class KellyResult:
    """Output of a Kelly sizing calculation."""

    edge: float              # your_prob - market_price
    kelly_full: float        # Full Kelly fraction of bankroll
    kelly_fraction: float    # Fractional Kelly (scaled down)
    suggested_size: float    # Dollar amount to risk
    side: str                # "YES" or "NO"


def compute_kelly(
    your_probability: float,
    market_price: float,
    bankroll: float,
    fraction: float = 0.25,
    max_position_pct: float = 0.25,
    min_edge: float = 0.05,
) -> KellyResult:
    """
    Compute fractional Kelly bet size.

    For a binary market priced at `market_price`:
      - Buying YES at price p wins (1-p)/p if YES resolves
      - Edge = your_prob - market_price
      - Full Kelly f* = edge / (1 - price) for YES side
      - We use fraction * f* for safety

    Parameters
    ----------
    your_probability : float
        Your estimated true probability of YES (0-1).
    market_price : float
        Current market price of YES (0-1).
    bankroll : float
        Total available capital in USD.
    fraction : float
        Kelly fraction (0.25 = quarter Kelly, conservative).
    max_position_pct : float
        Maximum position as fraction of bankroll.
    min_edge : float
        Minimum |edge| required to trade.

    Returns
    -------
    KellyResult
    """
    edge = your_probability - market_price

    # Determine side
    if edge > 0:
        side = "YES"
        odds_denominator = 1.0 - market_price
    else:
        side = "NO"
        edge = abs(edge)
        odds_denominator = market_price

    # Avoid division by zero
    if odds_denominator < 0.01:
        return KellyResult(
            edge=your_probability - market_price,
            kelly_full=0.0,
            kelly_fraction=0.0,
            suggested_size=0.0,
            side=side,
        )

    # Full Kelly
    kelly_full = edge / odds_denominator

    # Fractional Kelly
    kelly_frac = kelly_full * fraction

    # Cap at max position
    kelly_frac = min(kelly_frac, max_position_pct)

    # Below minimum edge? Zero out.
    if edge < min_edge:
        kelly_frac = 0.0

    suggested_size = kelly_frac * bankroll

    return KellyResult(
        edge=your_probability - market_price,
        kelly_full=round(kelly_full, 6),
        kelly_fraction=round(kelly_frac, 6),
        suggested_size=round(suggested_size, 2),
        side=side,
    )
