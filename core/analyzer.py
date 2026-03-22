"""
LLM-powered market analyzer.

Sends market context + web search results to an LLM and parses
the structured recommendation output. Uses async clients for
both Anthropic and OpenAI.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from core.config import AgentConfig
from core.kelly import compute_kelly
from core.models import Confidence, Market, Recommendation, TradeSignal

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# System prompt
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = """\
You are an autonomous prediction market trading agent operating on Polymarket.
Your goal is to find mispriced markets and execute profitable trades.

For the market you are analyzing:
1. Consider all evidence provided (news context, market data, historical patterns)
2. Estimate the TRUE probability of the YES outcome (0-1) based on evidence
3. Compare your estimate to the current market price (which is already a probability)
4. Calculate edge = your_probability - market_price
5. Only recommend trading if |edge| > 0.05
6. Assign a confidence level based on the strength and recency of your evidence

Always respond in this EXACT JSON format with no other text:
{
  "recommendation": "BUY_YES" or "BUY_NO" or "SKIP",
  "your_probability": <float 0-1>,
  "market_price": <float 0-1>,
  "edge": <float>,
  "confidence": "low" or "medium" or "high",
  "reasoning": "<2-3 sentences max>",
  "key_factors": ["factor1", "factor2", "factor3"]
}

Be conservative. If uncertain, return SKIP. Capital preservation is paramount.
Never fabricate evidence. If you lack information, say so and SKIP.
"""


def _build_user_prompt(market: Market, news_context: str = "") -> str:
    """Build the user prompt with market details and news."""
    parts = [
        "## Market Analysis Request",
        "",
        f"**Question:** {market.question}",
        f"**Description:** {market.description}",
        f"**Current YES price:** {market.yes_price:.4f}",
        f"**Current NO price:** {market.no_price:.4f}",
        f"**24h Volume:** ${market.volume:,.0f}",
        f"**Liquidity:** ${market.liquidity:,.0f}",
        f"**End Date:** {market.end_date}",
        f"**Category:** {market.category}",
    ]

    if news_context:
        parts.extend(
            [
                "",
                "## Relevant News & Context",
                f"{news_context}",
            ]
        )

    parts.extend(
        [
            "",
            "Analyze this market and provide your recommendation in the required JSON format.",
        ]
    )

    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Async LLM Clients
# ---------------------------------------------------------------------------


async def _call_anthropic(config: AgentConfig, system: str, user_msg: str) -> str:
    """Call Anthropic Claude API using the async client."""
    import anthropic

    client = anthropic.AsyncAnthropic(api_key=config.llm.anthropic_api_key)
    try:
        response = await client.messages.create(
            model=config.llm.model,
            max_tokens=1024,
            system=system,
            messages=[{"role": "user", "content": user_msg}],
        )
        return response.content[0].text
    finally:
        await client.close()


async def _call_openai(config: AgentConfig, system: str, user_msg: str) -> str:
    """Call OpenAI API using the async client."""
    import openai

    client = openai.AsyncOpenAI(api_key=config.llm.openai_api_key)
    try:
        response = await client.chat.completions.create(
            model=config.llm.model,
            max_tokens=1024,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user_msg},
            ],
        )
        return response.choices[0].message.content or ""
    finally:
        await client.close()


async def call_llm(config: AgentConfig, system: str, user_msg: str) -> str:
    """Dispatch to the configured LLM provider (async)."""
    if config.llm.provider == "anthropic":
        return await _call_anthropic(config, system, user_msg)
    elif config.llm.provider == "openai":
        return await _call_openai(config, system, user_msg)
    else:
        raise ValueError(f"Unknown LLM provider: {config.llm.provider}")


# ---------------------------------------------------------------------------
# Response parsing
# ---------------------------------------------------------------------------


def _parse_llm_response(raw: str) -> dict[str, Any]:
    """Extract JSON from LLM response (handles markdown code blocks)."""
    # Try to find JSON in code blocks first
    json_match = re.search(r"```(?:json)?\s*\n?(.*?)\n?```", raw, re.DOTALL)
    if json_match:
        raw = json_match.group(1)

    # Try direct parse
    try:
        return json.loads(raw.strip())
    except json.JSONDecodeError:
        # Try to find any JSON object in the text
        brace_match = re.search(r"\{.*\}", raw, re.DOTALL)
        if brace_match:
            return json.loads(brace_match.group())
        raise ValueError(
            f"Could not parse JSON from LLM response: {raw[:200]}"
        ) from None


# ---------------------------------------------------------------------------
# Main analysis function
# ---------------------------------------------------------------------------


async def analyze_market(
    config: AgentConfig,
    market: Market,
    news_context: str = "",
) -> TradeSignal:
    """
    Analyze a market using the LLM and return a TradeSignal.

    Parameters
    ----------
    config : AgentConfig
    market : Market
    news_context : str
        Optional pre-fetched news/context string to include.

    Returns
    -------
    TradeSignal
    """
    user_prompt = _build_user_prompt(market, news_context)

    logger.info("Analyzing market: %s", market.question[:80])
    raw_response = await call_llm(config, SYSTEM_PROMPT, user_prompt)
    logger.debug("LLM response: %s", raw_response[:300])

    parsed = _parse_llm_response(raw_response)

    # Extract fields with defaults
    your_prob = float(parsed.get("your_probability", 0.5))
    mkt_price = float(parsed.get("market_price", market.yes_price))
    rec_str = parsed.get("recommendation", "SKIP").upper()
    conf_str = parsed.get("confidence", "low").lower()

    # Map to enums
    try:
        recommendation = Recommendation(rec_str)
    except ValueError:
        recommendation = Recommendation.SKIP

    try:
        confidence = Confidence(conf_str)
    except ValueError:
        confidence = Confidence.LOW

    # Compute Kelly sizing
    kelly = compute_kelly(
        your_probability=your_prob,
        market_price=mkt_price,
        bankroll=config.trading.bankroll,
        fraction=config.trading.kelly_fraction,
        max_position_pct=config.trading.max_position_size,
        min_edge=config.trading.min_edge,
    )

    # Override recommendation if Kelly says no trade
    if kelly.suggested_size == 0:
        recommendation = Recommendation.SKIP

    return TradeSignal(
        market=market,
        recommendation=recommendation,
        your_probability=your_prob,
        market_price=mkt_price,
        edge=round(your_prob - mkt_price, 4),
        confidence=confidence,
        kelly_fraction=kelly.kelly_fraction,
        suggested_size=kelly.suggested_size,
        reasoning=parsed.get("reasoning", ""),
        key_factors=parsed.get("key_factors", []),
    )
