"""Tests for LLM-powered market analyzer."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from core.analyzer import _parse_llm_response, analyze_market
from core.config import AgentConfig
from core.models import Recommendation


class TestParseLLMResponse:
    def test_parse_clean_json(self, sample_llm_response_json):
        result = _parse_llm_response(sample_llm_response_json)
        assert result["recommendation"] == "BUY_YES"
        assert result["your_probability"] == 0.75
        assert result["confidence"] == "high"

    def test_parse_markdown_wrapped_json(self, sample_llm_response_markdown):
        result = _parse_llm_response(sample_llm_response_markdown)
        assert result["recommendation"] == "SKIP"
        assert result["your_probability"] == 0.51

    def test_parse_json_with_surrounding_text(self):
        raw = (
            'Here is my analysis:\n'
            '{"recommendation": "BUY_NO", "your_probability": 0.3,'
            ' "market_price": 0.5, "edge": -0.2, "confidence": "medium",'
            ' "reasoning": "test", "key_factors": []}\nThat is all.'
        )
        result = _parse_llm_response(raw)
        assert result["recommendation"] == "BUY_NO"

    def test_parse_invalid_json_raises(self):
        with pytest.raises(ValueError, match="Could not parse JSON"):
            _parse_llm_response("This is not JSON at all")

    def test_parse_empty_raises(self):
        with pytest.raises((ValueError, Exception)):
            _parse_llm_response("")


class TestAnalyzeMarket:
    @pytest.mark.asyncio
    async def test_analyze_returns_trade_signal(self, sample_market, sample_llm_response_json):
        config = AgentConfig()

        with patch("core.analyzer.call_llm", new_callable=AsyncMock) as mock_llm:
            mock_llm.return_value = sample_llm_response_json
            signal = await analyze_market(config, sample_market, news_context="BTC is rallying")

        assert signal.recommendation == Recommendation.BUY_YES
        assert signal.your_probability == 0.75
        assert signal.market_price == 0.62
        assert abs(signal.edge - 0.13) < 0.01
        assert signal.reasoning != ""

    @pytest.mark.asyncio
    async def test_analyze_skip_on_no_edge(self, sample_market):
        config = AgentConfig()
        no_edge_response = (
            '{"recommendation": "SKIP", "your_probability": 0.50,'
            ' "market_price": 0.50, "edge": 0.0, "confidence": "low",'
            ' "reasoning": "No edge", "key_factors": []}'
        )

        with patch("core.analyzer.call_llm", new_callable=AsyncMock) as mock_llm:
            mock_llm.return_value = no_edge_response
            signal = await analyze_market(config, sample_market)

        assert signal.recommendation == Recommendation.SKIP
        assert signal.suggested_size == 0.0

    @pytest.mark.asyncio
    async def test_analyze_invalid_recommendation_defaults_skip(self, sample_market):
        config = AgentConfig()
        bad_rec = (
            '{"recommendation": "YOLO", "your_probability": 0.70,'
            ' "market_price": 0.50, "edge": 0.20, "confidence": "high",'
            ' "reasoning": "test", "key_factors": []}'
        )

        with patch("core.analyzer.call_llm", new_callable=AsyncMock) as mock_llm:
            mock_llm.return_value = bad_rec
            signal = await analyze_market(config, sample_market)

        assert signal.recommendation == Recommendation.SKIP
