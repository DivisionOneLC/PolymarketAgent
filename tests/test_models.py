"""Tests for data models."""

from core.models import (
    Confidence,
    Market,
    Position,
    Recommendation,
    Side,
)


class TestMarket:
    def test_yes_price(self, sample_market):
        assert sample_market.yes_price == 0.62

    def test_no_price(self, sample_market):
        assert sample_market.no_price == 0.38

    def test_yes_token_id(self, sample_market):
        assert sample_market.yes_token_id == "token_yes_123"

    def test_no_token_id(self, sample_market):
        assert sample_market.no_token_id == "token_no_456"

    def test_empty_prices(self):
        m = Market(
            condition_id="x",
            question="?",
            description="",
            outcomes=[],
            outcome_prices=[],
            token_ids=[],
        )
        assert m.yes_price == 0.0
        assert m.no_price == 1.0
        assert m.yes_token_id == ""
        assert m.no_token_id == ""

    def test_single_outcome(self):
        m = Market(
            condition_id="x",
            question="?",
            description="",
            outcomes=["Yes"],
            outcome_prices=[0.7],
            token_ids=["tok1"],
        )
        assert m.yes_price == 0.7
        assert abs(m.no_price - 0.3) < 1e-10  # 1 - yes_price


class TestTradeSignal:
    def test_to_dict(self, buy_yes_signal):
        d = buy_yes_signal.to_dict()
        assert d["recommendation"] == "BUY_YES"
        assert d["your_probability"] == 0.75
        assert d["market_price"] == 0.62
        assert d["edge"] == 0.13
        assert d["confidence"] == "high"
        assert d["suggested_size_usd"] == 15.0
        assert isinstance(d["key_factors"], list)
        assert "timestamp" in d

    def test_skip_signal_dict(self, skip_signal):
        d = skip_signal.to_dict()
        assert d["recommendation"] == "SKIP"
        assert d["suggested_size_usd"] == 0.0


class TestPosition:
    def test_unrealized_pnl_yes_side(self, sample_position):
        # entry=0.60, current=0.65, size=25, side=YES
        # pnl = (0.65 - 0.60) * 25 = 1.25
        assert abs(sample_position.unrealized_pnl - 1.25) < 0.01

    def test_unrealized_pnl_no_side(self):
        p = Position(
            id=2,
            token_id="tok",
            market_condition_id="0x",
            side="NO",
            entry_price=0.40,
            size=20.0,
            current_price=0.35,
            status="open",
            question="?",
            opened_at="2026-01-01",
        )
        # NO side: pnl = (entry - current) * size = (0.40 - 0.35) * 20 = 1.0
        assert abs(p.unrealized_pnl - 1.0) < 0.01

    def test_market_value(self, sample_position):
        # current_price * size = 0.65 * 25 = 16.25
        assert abs(sample_position.market_value - 16.25) < 0.01


class TestEnums:
    def test_side_values(self):
        assert Side.BUY == "BUY"
        assert Side.SELL == "SELL"

    def test_recommendation_values(self):
        assert Recommendation.BUY_YES == "BUY_YES"
        assert Recommendation.BUY_NO == "BUY_NO"
        assert Recommendation.SKIP == "SKIP"

    def test_confidence_values(self):
        assert Confidence.LOW == "low"
        assert Confidence.MEDIUM == "medium"
        assert Confidence.HIGH == "high"
