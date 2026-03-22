"""Tests for news gathering."""

from __future__ import annotations

import httpx
import pytest
import respx

from core.news import gather_news_context, search_web


class TestSearchWeb:
    @pytest.mark.asyncio
    @respx.mock
    async def test_duckduckgo_with_abstract(self):
        respx.get("https://api.duckduckgo.com/").mock(
            return_value=httpx.Response(200, json={
                "Heading": "Bitcoin",
                "AbstractText": "Bitcoin is a decentralized cryptocurrency.",
                "AbstractURL": "https://en.wikipedia.org/wiki/Bitcoin",
                "RelatedTopics": [],
            })
        )

        results = await search_web("Bitcoin price prediction")
        assert len(results) >= 1
        assert results[0]["title"] == "Bitcoin"
        assert "cryptocurrency" in results[0]["snippet"]

    @pytest.mark.asyncio
    @respx.mock
    async def test_duckduckgo_with_related_topics(self):
        respx.get("https://api.duckduckgo.com/").mock(
            return_value=httpx.Response(200, json={
                "Heading": "",
                "AbstractText": "",
                "RelatedTopics": [
                    {"Text": "Topic one about BTC", "FirstURL": "https://example.com/1"},
                    {"Text": "Topic two about ETH", "FirstURL": "https://example.com/2"},
                ],
            })
        )

        results = await search_web("crypto")
        assert len(results) == 2

    @pytest.mark.asyncio
    @respx.mock
    async def test_search_handles_error(self):
        respx.get("https://api.duckduckgo.com/").mock(
            return_value=httpx.Response(500)
        )

        results = await search_web("failing query")
        assert results == []


class TestGatherNewsContext:
    @pytest.mark.asyncio
    @respx.mock
    async def test_gathers_context_string(self):
        respx.get("https://api.duckduckgo.com/").mock(
            return_value=httpx.Response(200, json={
                "Heading": "Test",
                "AbstractText": "Some useful context about the market.",
                "AbstractURL": "https://example.com",
                "RelatedTopics": [],
            })
        )

        context = await gather_news_context("Will X happen?")
        assert "useful context" in context.lower() or "Test" in context

    @pytest.mark.asyncio
    @respx.mock
    async def test_no_results_returns_skip_message(self):
        respx.get("https://api.duckduckgo.com/").mock(
            return_value=httpx.Response(200, json={
                "Heading": "",
                "AbstractText": "",
                "RelatedTopics": [],
            })
        )

        context = await gather_news_context("Obscure question nobody knows about")
        assert "no recent news" in context.lower() or "skip" in context.lower()

    @pytest.mark.asyncio
    @respx.mock
    async def test_respects_max_chars(self):
        respx.get("https://api.duckduckgo.com/").mock(
            return_value=httpx.Response(200, json={
                "Heading": "Test",
                "AbstractText": "A" * 1000,
                "AbstractURL": "https://example.com",
                "RelatedTopics": [
                    {"Text": "B" * 1000, "FirstURL": "https://example.com/2"},
                ],
            })
        )

        context = await gather_news_context("test", max_chars=500)
        assert len(context) <= 600  # Some overhead for formatting
