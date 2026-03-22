"""Tests for trade execution."""

from __future__ import annotations

import pytest

from core.config import AgentConfig
from core.models import Recommendation, TradeSignal
from execution.trader import Trader


class TestTraderDryRun:
    @pytest.mark.asyncio
    async def test_dry_run_buy_yes(self, buy_yes_signal):
        config = AgentConfig()  # dry_run=True by default
        trader = Trader(config)

        result = await trader.execute(buy_yes_signal)
        assert result.dry_run is True
        assert result.status == "simulated"
        assert result.order_id == "DRY_RUN"
        assert result.fill_price > 0
        assert result.fill_size > 0

    @pytest.mark.asyncio
    async def test_dry_run_skip_signal(self, skip_signal):
        config = AgentConfig()
        trader = Trader(config)

        result = await trader.execute(skip_signal)
        assert result.status == "skipped"

    @pytest.mark.asyncio
    async def test_dry_run_zero_size(self, sample_market):
        config = AgentConfig()
        trader = Trader(config)

        signal = TradeSignal(
            market=sample_market,
            recommendation=Recommendation.BUY_YES,
            your_probability=0.70,
            market_price=0.62,
            edge=0.08,
            confidence="medium",
            kelly_fraction=0.0,
            suggested_size=0.0,
            reasoning="test",
        )

        result = await trader.execute(signal)
        assert result.status == "skipped"

    @pytest.mark.asyncio
    async def test_dry_run_no_token_id(self):
        from core.models import Market

        market = Market(
            condition_id="x",
            question="?",
            description="",
            outcomes=[],
            outcome_prices=[0.5],
            token_ids=[],
        )
        config = AgentConfig()
        trader = Trader(config)

        signal = TradeSignal(
            market=market,
            recommendation=Recommendation.BUY_YES,
            your_probability=0.70,
            market_price=0.50,
            edge=0.20,
            confidence="high",
            kelly_fraction=0.10,
            suggested_size=10.0,
            reasoning="test",
        )

        result = await trader.execute(signal)
        assert result.status == "error"
        assert "token ID" in result.error.lower() or "token" in result.error.lower()
