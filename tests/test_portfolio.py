"""Tests for portfolio and position management."""

from __future__ import annotations

import os
import tempfile

import pytest

from core.portfolio import PortfolioManager


@pytest.fixture
async def portfolio():
    """Create a temporary portfolio manager."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = os.path.join(tmpdir, "test_portfolio.db")
        pm = PortfolioManager(db_path=db_path)
        await pm.initialize()
        yield pm


class TestPortfolioManager:
    @pytest.mark.asyncio
    async def test_initialize_creates_tables(self, portfolio):
        # Should not raise
        positions = await portfolio.get_open_positions()
        assert positions == []

    @pytest.mark.asyncio
    async def test_open_and_get_position(self, portfolio):
        await portfolio.open_position(
            market_condition_id="0xabc",
            token_id="tok_yes",
            side="YES",
            entry_price=0.60,
            size=25.0,
            question="Will BTC > $100k?",
        )

        positions = await portfolio.get_open_positions()
        assert len(positions) == 1
        assert positions[0].side == "YES"
        assert positions[0].entry_price == 0.60
        assert positions[0].size == 25.0

    @pytest.mark.asyncio
    async def test_close_position(self, portfolio):
        await portfolio.open_position(
            market_condition_id="0xabc",
            token_id="tok_yes",
            side="YES",
            entry_price=0.60,
            size=25.0,
            question="Test",
        )

        positions = await portfolio.get_open_positions()
        pos_id = positions[0].id

        await portfolio.close_position(pos_id, exit_price=0.75)

        open_positions = await portfolio.get_open_positions()
        assert len(open_positions) == 0

    @pytest.mark.asyncio
    async def test_update_price(self, portfolio):
        await portfolio.open_position(
            market_condition_id="0xabc",
            token_id="tok_yes",
            side="YES",
            entry_price=0.60,
            size=25.0,
            question="Test",
        )

        await portfolio.update_price("tok_yes", 0.70)

        positions = await portfolio.get_open_positions()
        assert positions[0].current_price == 0.70

    @pytest.mark.asyncio
    async def test_total_exposure(self, portfolio):
        await portfolio.open_position(
            market_condition_id="0x1",
            token_id="tok1",
            side="YES",
            entry_price=0.50,
            size=20.0,
            question="Market 1",
        )
        await portfolio.open_position(
            market_condition_id="0x2",
            token_id="tok2",
            side="NO",
            entry_price=0.40,
            size=30.0,
            question="Market 2",
        )

        exposure = await portfolio.get_total_exposure()
        # tok1: 0.50 * 20 = 10.0, tok2: 0.40 * 30 = 12.0
        assert abs(exposure - 22.0) < 0.01

    @pytest.mark.asyncio
    async def test_portfolio_snapshot(self, portfolio):
        await portfolio.open_position(
            market_condition_id="0x1",
            token_id="tok1",
            side="YES",
            entry_price=0.50,
            size=20.0,
            question="Test",
        )

        snapshot = await portfolio.get_portfolio_snapshot()
        assert len(snapshot.positions) == 1
        assert snapshot.total_value >= 0

    @pytest.mark.asyncio
    async def test_multiple_positions(self, portfolio):
        for i in range(5):
            await portfolio.open_position(
                market_condition_id=f"0x{i}",
                token_id=f"tok_{i}",
                side="YES" if i % 2 == 0 else "NO",
                entry_price=0.50 + i * 0.05,
                size=10.0,
                question=f"Market {i}",
            )

        positions = await portfolio.get_open_positions()
        assert len(positions) == 5
