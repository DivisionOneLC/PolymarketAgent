"""Tests for market data fetching and parsing."""

from __future__ import annotations

import httpx
import pytest
import respx

from core.config import PolymarketConfig
from core.market_data import CLOBPriceClient, GammaClient
from tests.conftest import SAMPLE_GAMMA_MARKET_INVALID, SAMPLE_GAMMA_MARKET_RAW


@pytest.fixture
def gamma_config():
    return PolymarketConfig(
        gamma_api_url="https://gamma-api.polymarket.com",
        clob_api_url="https://clob.polymarket.com",
    )


class TestGammaClientParsing:
    def test_parse_valid_market(self):
        market = GammaClient._parse_market(SAMPLE_GAMMA_MARKET_RAW)
        assert market.condition_id == "0xabc123"
        assert market.question == "Will BTC exceed $100k?"
        assert market.yes_price == 0.62
        assert market.no_price == 0.38
        assert market.volume == 50000.0
        assert market.category == "Crypto"

    def test_is_valid_with_valid_data(self):
        assert GammaClient._is_valid(SAMPLE_GAMMA_MARKET_RAW) is True

    def test_is_valid_with_invalid_data(self):
        assert GammaClient._is_valid(SAMPLE_GAMMA_MARKET_INVALID) is False

    def test_parse_market_missing_optional_fields(self):
        data = {
            "condition_id": "0x123",
            "question": "Test?",
            "tokens": [{"outcome": "Yes", "token_id": "tok", "price": "0.5"}],
        }
        market = GammaClient._parse_market(data)
        assert market.condition_id == "0x123"
        assert market.volume == 0.0
        assert market.category == ""

    def test_parse_market_bad_price_defaults_zero(self):
        data = {
            "condition_id": "0x123",
            "question": "Test?",
            "tokens": [{"outcome": "Yes", "token_id": "tok", "price": "bad"}],
        }
        market = GammaClient._parse_market(data)
        assert market.yes_price == 0.0


class TestGammaClientAPI:
    @pytest.mark.asyncio
    @respx.mock
    async def test_get_markets(self, gamma_config):
        respx.get("https://gamma-api.polymarket.com/markets").mock(
            return_value=httpx.Response(200, json=[SAMPLE_GAMMA_MARKET_RAW])
        )

        client = GammaClient(gamma_config)
        markets = await client.get_markets(limit=10)
        assert len(markets) == 1
        assert markets[0].condition_id == "0xabc123"
        await client.close()

    @pytest.mark.asyncio
    @respx.mock
    async def test_get_market_single(self, gamma_config):
        respx.get("https://gamma-api.polymarket.com/markets/0xabc123").mock(
            return_value=httpx.Response(200, json=SAMPLE_GAMMA_MARKET_RAW)
        )

        client = GammaClient(gamma_config)
        market = await client.get_market("0xabc123")
        assert market is not None
        assert market.question == "Will BTC exceed $100k?"
        await client.close()

    @pytest.mark.asyncio
    @respx.mock
    async def test_get_market_not_found(self, gamma_config):
        respx.get("https://gamma-api.polymarket.com/markets/0xnotfound").mock(
            return_value=httpx.Response(404)
        )

        client = GammaClient(gamma_config)
        market = await client.get_market("0xnotfound")
        assert market is None
        await client.close()


class TestCLOBPriceClient:
    @pytest.mark.asyncio
    @respx.mock
    async def test_get_price(self, gamma_config):
        respx.get("https://clob.polymarket.com/price").mock(
            return_value=httpx.Response(200, json={"price": 0.65})
        )

        client = CLOBPriceClient(gamma_config)
        price = await client.get_price("tok_yes")
        assert price == 0.65
        await client.close()

    @pytest.mark.asyncio
    @respx.mock
    async def test_get_price_failure(self, gamma_config):
        respx.get("https://clob.polymarket.com/price").mock(
            return_value=httpx.Response(500)
        )

        client = CLOBPriceClient(gamma_config)
        price = await client.get_price("tok_yes")
        assert price is None
        await client.close()
