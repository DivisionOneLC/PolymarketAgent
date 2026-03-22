"""Tests for risk management."""

from __future__ import annotations

import os
import tempfile

import pytest

from core.models import Confidence, Recommendation, TradeSignal
from core.portfolio import PortfolioManager
from core.risk import RiskManager


@pytest.fixture
def risk_manager():
    return RiskManager(
        max_position_pct=0.25,
        max_total_exposure_pct=0.75,
        max_drawdown_pct=0.20,
        max_positions=3,
        bankroll=100.0,
    )


@pytest.fixture
async def empty_portfolio():
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = os.path.join(tmpdir, "test.db")
        pm = PortfolioManager(db_path=db_path)
        await pm.initialize()
        yield pm


@pytest.fixture
async def loaded_portfolio():
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = os.path.join(tmpdir, "test.db")
        pm = PortfolioManager(db_path=db_path)
        await pm.initialize()
        # Add 3 positions (at max)
        for i in range(3):
            await pm.open_position(
                market_condition_id=f"0x{i}",
                token_id=f"tok_{i}",
                side="YES",
                entry_price=0.50,
                size=20.0,
                question=f"Market {i}",
            )
        yield pm


def _make_signal(market, size=15.0):
    return TradeSignal(
        market=market,
        recommendation=Recommendation.BUY_YES,
        your_probability=0.75,
        market_price=0.62,
        edge=0.13,
        confidence=Confidence.HIGH,
        kelly_fraction=0.15,
        suggested_size=size,
        reasoning="test",
    )


class TestRiskManager:
    @pytest.mark.asyncio
    async def test_passes_all_checks_empty_portfolio(
        self, risk_manager, sample_market, empty_portfolio
    ):
        signal = _make_signal(sample_market, size=15.0)
        result = await risk_manager.check_trade(signal, empty_portfolio)
        assert result.passed is True

    @pytest.mark.asyncio
    async def test_fails_position_too_large(
        self, risk_manager, sample_market, empty_portfolio
    ):
        # Max position = 25% of 100 = $25, try $30
        signal = _make_signal(sample_market, size=30.0)
        result = await risk_manager.check_trade(signal, empty_portfolio)
        assert result.passed is False
        assert "position size" in result.reason.lower()

    @pytest.mark.asyncio
    async def test_fails_max_positions_reached(
        self, risk_manager, sample_market, loaded_portfolio
    ):
        signal = _make_signal(sample_market, size=10.0)
        result = await risk_manager.check_trade(signal, loaded_portfolio)
        assert result.passed is False
        assert "position" in result.reason.lower() or "limit" in result.reason.lower()

    @pytest.mark.asyncio
    async def test_fails_zero_size(
        self, risk_manager, sample_market, empty_portfolio
    ):
        signal = _make_signal(sample_market, size=0.0)
        result = await risk_manager.check_trade(signal, empty_portfolio)
        assert result.passed is False

    @pytest.mark.asyncio
    async def test_check_result_has_individual_checks(
        self, risk_manager, sample_market, empty_portfolio
    ):
        signal = _make_signal(sample_market, size=15.0)
        result = await risk_manager.check_trade(signal, empty_portfolio)
        assert isinstance(result.checks, dict)
        assert len(result.checks) > 0
