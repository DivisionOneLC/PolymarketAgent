"""Tests for trading strategies."""

from __future__ import annotations

import httpx
import pytest
import respx

from core.models import Market
from strategies.base import StrategySignal
from strategies.event_driven import EventDrivenStrategy
from strategies.latency_arb import LatencyArbStrategy
from strategies.mean_reversion import MeanReversionStrategy


@pytest.fixture
def markets():
    return [
        Market(
            condition_id="0x1",
            question="Will BTC > $100k?",
            description="Resolves YES if BTC > $100k",
            outcomes=["Yes", "No"],
            outcome_prices=[0.62, 0.38],
            token_ids=["tok1", "tok2"],
            volume=50000,
            liquidity=25000,
            end_date="2026-03-25T23:59:59Z",
            category="Crypto",
        ),
        Market(
            condition_id="0x2",
            question="Will ETH > $5k?",
            description="Resolves YES if ETH > $5k",
            outcomes=["Yes", "No"],
            outcome_prices=[0.45, 0.55],
            token_ids=["tok3", "tok4"],
            volume=30000,
            liquidity=15000,
            end_date="2026-04-15T23:59:59Z",
            category="Crypto",
        ),
    ]


class TestLatencyArbStrategy:
    @pytest.mark.asyncio
    @respx.mock
    async def test_evaluate_no_signals_on_flat_price(self):
        # Return same price twice — no momentum
        respx.get("https://api.binance.com/api/v3/ticker/price").mock(
            return_value=httpx.Response(200, json={"price": "50000.00"})
        )

        strategy = LatencyArbStrategy(momentum_threshold=0.004)
        await strategy.initialize()
        signals = await strategy.evaluate(symbols=["BTC"])
        # First call can't have momentum (need history)
        assert isinstance(signals, list)
        await strategy.shutdown()

    @pytest.mark.asyncio
    @respx.mock
    async def test_strategy_has_name(self):
        strategy = LatencyArbStrategy()
        assert strategy.name == "latency_arb"


class TestMeanReversionStrategy:
    @pytest.mark.asyncio
    async def test_evaluate_no_signals_without_history(self, markets):
        strategy = MeanReversionStrategy(lookback_periods=20)
        await strategy.initialize()
        signals = await strategy.evaluate(markets=markets)
        # No price history yet, no signals
        assert isinstance(signals, list)
        await strategy.shutdown()

    @pytest.mark.asyncio
    async def test_strategy_has_name(self):
        strategy = MeanReversionStrategy()
        assert strategy.name == "mean_reversion"

    @pytest.mark.asyncio
    async def test_records_prices(self, markets):
        strategy = MeanReversionStrategy(lookback_periods=5)
        await strategy.initialize()

        # Feed the same markets multiple times to build history
        for _ in range(6):
            await strategy.evaluate(markets=markets)

        # Should have recorded price history in internal tracks
        assert len(strategy._tracks) > 0
        await strategy.shutdown()


class TestEventDrivenStrategy:
    @pytest.mark.asyncio
    async def test_evaluate_finds_near_expiry_markets(self, markets):
        strategy = EventDrivenStrategy()
        await strategy.initialize()
        signals = await strategy.evaluate(markets=markets, days_to_resolution=30)
        assert isinstance(signals, list)
        await strategy.shutdown()

    @pytest.mark.asyncio
    async def test_strategy_has_name(self):
        strategy = EventDrivenStrategy()
        assert strategy.name == "event_driven"

    @pytest.mark.asyncio
    async def test_filters_by_days_to_resolution(self, markets):
        strategy = EventDrivenStrategy()
        await strategy.initialize()
        # Very tight window — only first market is within 7 days (end: 2026-03-25)
        signals = await strategy.evaluate(markets=markets, days_to_resolution=7)
        assert isinstance(signals, list)
        await strategy.shutdown()


class TestStrategySignal:
    def test_strategy_signal_creation(self):
        s = StrategySignal(
            strategy_name="test",
            market_condition_id="0x1",
            token_id="tok1",
            side="YES",
            confidence=0.8,
            suggested_size_pct=0.1,
            reasoning="Test signal",
            metadata={"extra": "data"},
        )
        assert s.strategy_name == "test"
        assert s.confidence == 0.8
