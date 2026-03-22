"""Tests for Kelly criterion position sizing."""

from core.kelly import compute_kelly


class TestComputeKelly:
    def test_positive_edge_yes_side(self):
        result = compute_kelly(
            your_probability=0.70,
            market_price=0.50,
            bankroll=1000.0,
            fraction=0.25,
        )
        assert result.edge > 0
        assert result.side == "YES"
        assert result.suggested_size > 0
        assert result.kelly_fraction > 0

    def test_negative_edge_no_side(self):
        result = compute_kelly(
            your_probability=0.30,
            market_price=0.50,
            bankroll=1000.0,
            fraction=0.25,
        )
        assert result.edge < 0
        assert result.side == "NO"
        assert result.suggested_size > 0

    def test_insufficient_edge_returns_zero(self):
        result = compute_kelly(
            your_probability=0.52,
            market_price=0.50,
            bankroll=1000.0,
            fraction=0.25,
            min_edge=0.05,
        )
        assert result.suggested_size == 0.0
        assert result.kelly_fraction == 0.0

    def test_max_position_cap(self):
        result = compute_kelly(
            your_probability=0.99,
            market_price=0.10,
            bankroll=1000.0,
            fraction=1.0,
            max_position_pct=0.25,
        )
        assert result.kelly_fraction <= 0.25
        assert result.suggested_size <= 250.0

    def test_extreme_price_near_one(self):
        result = compute_kelly(
            your_probability=0.99,
            market_price=0.995,
            bankroll=1000.0,
        )
        # Very small odds denominator
        assert result.suggested_size >= 0

    def test_extreme_price_near_zero(self):
        result = compute_kelly(
            your_probability=0.01,
            market_price=0.005,
            bankroll=1000.0,
        )
        assert result.suggested_size >= 0

    def test_zero_bankroll(self):
        result = compute_kelly(
            your_probability=0.70,
            market_price=0.50,
            bankroll=0.0,
        )
        assert result.suggested_size == 0.0

    def test_full_kelly_is_larger_than_fractional(self):
        result = compute_kelly(
            your_probability=0.70,
            market_price=0.50,
            bankroll=1000.0,
            fraction=0.25,
        )
        assert result.kelly_full > result.kelly_fraction

    def test_half_kelly_vs_quarter_kelly(self):
        quarter = compute_kelly(
            your_probability=0.70,
            market_price=0.50,
            bankroll=1000.0,
            fraction=0.25,
        )
        half = compute_kelly(
            your_probability=0.70,
            market_price=0.50,
            bankroll=1000.0,
            fraction=0.50,
        )
        assert half.suggested_size > quarter.suggested_size

    def test_edge_calculation_accuracy(self):
        result = compute_kelly(
            your_probability=0.65,
            market_price=0.50,
            bankroll=1000.0,
        )
        assert abs(result.edge - 0.15) < 0.001

    def test_near_zero_denominator_yes_side(self):
        # YES side: odds_denominator = 1 - 0.995 = 0.005 < 0.01
        result = compute_kelly(
            your_probability=0.999,
            market_price=0.995,
            bankroll=1000.0,
        )
        assert result.suggested_size == 0.0

    def test_near_zero_denominator_no_side(self):
        # NO side: odds_denominator = market_price = 0.005 < 0.01
        result = compute_kelly(
            your_probability=0.001,
            market_price=0.005,
            bankroll=1000.0,
        )
        assert result.suggested_size == 0.0
