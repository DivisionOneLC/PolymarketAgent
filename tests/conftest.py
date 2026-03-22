"""Shared test fixtures for the Polymarket agent test suite."""

from __future__ import annotations

import pytest

from core.models import (
    Confidence,
    Market,
    Position,
    Recommendation,
    TradeSignal,
)


@pytest.fixture
def sample_market() -> Market:
    """A typical active binary market."""
    return Market(
        condition_id="0xabc123",
        question="Will BTC exceed $100k by end of March 2026?",
        description="Resolves YES if Bitcoin price exceeds $100,000 USD on any major exchange.",
        outcomes=["Yes", "No"],
        outcome_prices=[0.62, 0.38],
        token_ids=["token_yes_123", "token_no_456"],
        volume=50000.0,
        liquidity=25000.0,
        end_date="2026-03-31T23:59:59Z",
        category="Crypto",
        active=True,
        closed=False,
    )


@pytest.fixture
def low_volume_market() -> Market:
    """A market that should be filtered out by volume checks."""
    return Market(
        condition_id="0xdef456",
        question="Will it rain in NYC tomorrow?",
        description="Resolves YES if measurable precipitation occurs.",
        outcomes=["Yes", "No"],
        outcome_prices=[0.50, 0.50],
        token_ids=["token_yes_789", "token_no_012"],
        volume=100.0,
        liquidity=50.0,
        end_date="2026-03-20T23:59:59Z",
        category="Weather",
        active=True,
        closed=False,
    )


@pytest.fixture
def near_resolved_market() -> Market:
    """A market near resolution (price very close to 0 or 1)."""
    return Market(
        condition_id="0xghi789",
        question="Has event X already happened?",
        description="Already resolved or near resolution.",
        outcomes=["Yes", "No"],
        outcome_prices=[0.98, 0.02],
        token_ids=["token_yes_aaa", "token_no_bbb"],
        volume=10000.0,
        liquidity=5000.0,
        end_date="2026-03-19T12:00:00Z",
        category="Politics",
        active=True,
        closed=False,
    )


@pytest.fixture
def buy_yes_signal(sample_market: Market) -> TradeSignal:
    """A signal recommending BUY_YES with positive edge."""
    return TradeSignal(
        market=sample_market,
        recommendation=Recommendation.BUY_YES,
        your_probability=0.75,
        market_price=0.62,
        edge=0.13,
        confidence=Confidence.HIGH,
        kelly_fraction=0.15,
        suggested_size=15.0,
        reasoning="Strong momentum in BTC price action.",
        key_factors=["BTC rally", "institutional buying", "ETF inflows"],
    )


@pytest.fixture
def skip_signal(sample_market: Market) -> TradeSignal:
    """A signal recommending SKIP."""
    return TradeSignal(
        market=sample_market,
        recommendation=Recommendation.SKIP,
        your_probability=0.63,
        market_price=0.62,
        edge=0.01,
        confidence=Confidence.LOW,
        kelly_fraction=0.0,
        suggested_size=0.0,
        reasoning="Insufficient edge.",
        key_factors=[],
    )


@pytest.fixture
def sample_position() -> Position:
    """An open position."""
    return Position(
        id=1,
        token_id="token_yes_123",
        market_condition_id="0xabc123",
        side="YES",
        entry_price=0.60,
        size=25.0,
        current_price=0.65,
        status="open",
        question="Will BTC exceed $100k by end of March 2026?",
        opened_at="2026-03-18T10:00:00Z",
    )


@pytest.fixture
def sample_llm_response_json() -> str:
    """A valid JSON response from the LLM."""
    return """{
  "recommendation": "BUY_YES",
  "your_probability": 0.75,
  "market_price": 0.62,
  "edge": 0.13,
  "confidence": "high",
  "reasoning": "BTC showing strong momentum with ETF inflows.",
  "key_factors": ["BTC rally", "institutional buying", "ETF inflows"]
}"""


@pytest.fixture
def sample_llm_response_markdown() -> str:
    """An LLM response wrapped in markdown code blocks."""
    return """Here's my analysis:

```json
{
  "recommendation": "SKIP",
  "your_probability": 0.51,
  "market_price": 0.50,
  "edge": 0.01,
  "confidence": "low",
  "reasoning": "No clear edge. Market is fairly priced.",
  "key_factors": ["uncertain outcome", "low information"]
}
```"""


SAMPLE_GAMMA_MARKET_RAW = {
    "condition_id": "0xabc123",
    "question": "Will BTC exceed $100k?",
    "description": "Resolves YES if BTC > $100k",
    "tokens": [
        {"outcome": "Yes", "token_id": "tok_yes", "price": "0.62"},
        {"outcome": "No", "token_id": "tok_no", "price": "0.38"},
    ],
    "volume": "50000",
    "liquidity": "25000",
    "end_date_iso": "2026-03-31T23:59:59Z",
    "category": "Crypto",
    "active": True,
    "closed": False,
}

SAMPLE_GAMMA_MARKET_INVALID = {
    "question": "Missing condition_id",
}
