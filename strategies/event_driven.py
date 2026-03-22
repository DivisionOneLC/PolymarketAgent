"""
Event-driven strategy for prediction markets.

Monitors markets approaching resolution deadlines and analyzes
whether current prices reflect the likely outcome based on
available evidence.  Markets near expiry with strong directional
evidence are more likely to resolve cleanly, so confidence
increases as the deadline approaches.
"""

from __future__ import annotations

import logging
import re
from datetime import UTC, datetime
from typing import Any

from core.models import Market
from strategies.base import StrategySignal

logger = logging.getLogger(__name__)

# Common date formats found in Polymarket end_date fields
_DATE_FORMATS = [
    "%Y-%m-%dT%H:%M:%S.%fZ",
    "%Y-%m-%dT%H:%M:%SZ",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d",
]

# Keywords whose presence near a price extreme hint at high-confidence outcome
_STRONG_YES_KEYWORDS = [
    "confirmed", "passed", "approved", "signed", "enacted",
    "completed", "launched", "achieved", "reached", "won",
    "elected", "ratified", "adopted", "verified",
]
_STRONG_NO_KEYWORDS = [
    "rejected", "denied", "failed", "vetoed", "postponed",
    "cancelled", "canceled", "withdrawn", "abandoned", "blocked",
    "defeated", "dismissed",
]


def _parse_end_date(raw: str) -> datetime | None:
    """Try multiple date formats and return a timezone-aware datetime."""
    if not raw:
        return None
    for fmt in _DATE_FORMATS:
        try:
            dt = datetime.strptime(raw.strip(), fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            return dt
        except ValueError:
            continue
    # Last resort: try to extract a date-like substring
    match = re.search(r"\d{4}-\d{2}-\d{2}", raw)
    if match:
        try:
            dt = datetime.strptime(match.group(), "%Y-%m-%d")
            return dt.replace(tzinfo=UTC)
        except ValueError:
            pass
    return None


def _days_until(end: datetime) -> float:
    """Positive float of days from now until *end*."""
    now = datetime.now(UTC)
    delta = end - now
    return max(delta.total_seconds() / 86400.0, 0.0)


def _keyword_score(text: str) -> tuple[float, str]:
    """
    Score text for directional keyword evidence.

    Returns (score, direction) where score is in [0, 1] and
    direction is "YES", "NO", or "NEUTRAL".
    """
    text_lower = text.lower()

    yes_hits = sum(1 for kw in _STRONG_YES_KEYWORDS if kw in text_lower)
    no_hits = sum(1 for kw in _STRONG_NO_KEYWORDS if kw in text_lower)

    total = yes_hits + no_hits
    if total == 0:
        return 0.0, "NEUTRAL"

    if yes_hits > no_hits:
        return min(yes_hits / 3.0, 1.0), "YES"
    elif no_hits > yes_hits:
        return min(no_hits / 3.0, 1.0), "NO"
    return 0.0, "NEUTRAL"


class EventDrivenStrategy:
    """
    Targets markets approaching their resolution deadline.

    The strategy looks for two conditions:

    1. The market resolves within ``days_to_resolution`` days.
    2. The current price is not yet at an extreme (i.e. market hasn't
       fully priced in the outcome).

    A time-decay factor boosts confidence as the deadline nears —
    a market 1 day from resolution that still hasn't moved to 0.90+
    is a higher-confidence opportunity than one 7 days out.

    Keyword evidence from the market description/question is used to
    infer the likely direction.

    Implements the Strategy protocol.
    """

    name: str = "event_driven"

    def __init__(
        self,
        days_to_resolution: float = 7.0,
        price_extreme_threshold: float = 0.90,
        min_evidence_score: float = 0.3,
        max_position_pct: float = 0.10,
    ) -> None:
        self.days_to_resolution = days_to_resolution
        self.price_extreme_threshold = price_extreme_threshold
        self.min_evidence_score = min_evidence_score
        self.max_position_pct = max_position_pct

    # ------------------------------------------------------------------
    # Strategy protocol
    # ------------------------------------------------------------------

    async def initialize(self) -> None:
        logger.info(
            "EventDrivenStrategy initialized "
            "(days_window=%.1f, extreme_thresh=%.2f)",
            self.days_to_resolution,
            self.price_extreme_threshold,
        )

    async def evaluate(self, **kwargs: Any) -> list[StrategySignal]:
        """
        Evaluate markets for event-driven opportunities.

        Keyword args
        ------------
        markets : list[Market]
            Markets to evaluate.
        days_to_resolution : float | None
            Override the default resolution window.
        """
        markets: list[Market] = kwargs.get("markets", [])
        window = kwargs.get("days_to_resolution", self.days_to_resolution)

        signals: list[StrategySignal] = []
        for market in markets:
            sig = self._evaluate_market(market, window)
            if sig is not None:
                signals.append(sig)

        return signals

    async def shutdown(self) -> None:
        logger.info("EventDrivenStrategy shut down")

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _evaluate_market(
        self, market: Market, window: float,
    ) -> StrategySignal | None:
        if market.closed or not market.active:
            return None

        # --- Time filter ---
        end_dt = _parse_end_date(market.end_date)
        if end_dt is None:
            return None

        days_left = _days_until(end_dt)
        if days_left > window or days_left <= 0:
            return None

        # --- Price filter: skip markets already at extreme ---
        yes_price = market.yes_price
        if yes_price <= 0.0 or yes_price >= 1.0:
            return None
        too_high = yes_price >= self.price_extreme_threshold
        too_low = yes_price <= (1.0 - self.price_extreme_threshold)
        if too_high or too_low:
            # Market already reflects strong conviction — no edge
            return None

        # --- Evidence scoring ---
        combined_text = f"{market.question} {market.description}"
        evidence_score, direction = _keyword_score(combined_text)

        if direction == "NEUTRAL" or evidence_score < self.min_evidence_score:
            return None

        # --- Time decay factor ---
        # As days_left decreases from window toward 0, decay goes from ~0.3 to 1.0
        time_factor = 1.0 - days_left / window * 0.7 if window > 0 else 1.0
        time_factor = max(0.3, min(1.0, time_factor))

        # --- Mispricing magnitude ---
        # How far is the current price from the expected direction?
        if direction == "YES":
            mispricing = max(self.price_extreme_threshold - yes_price, 0.0)
            side = "YES"
            token_id = market.yes_token_id
        else:
            no_price = market.no_price
            mispricing = max(self.price_extreme_threshold - no_price, 0.0)
            side = "NO"
            token_id = market.no_token_id

        if mispricing <= 0.0:
            return None

        # --- Confidence ---
        # Combine evidence strength, time factor, and mispricing magnitude
        confidence = (
            0.40 * evidence_score
            + 0.35 * time_factor
            + 0.25 * min(mispricing / 0.30, 1.0)
        )
        confidence = max(0.0, min(1.0, confidence))

        # Size proportional to confidence
        size_pct = min(confidence * self.max_position_pct, self.max_position_pct)

        return StrategySignal(
            strategy_name=self.name,
            market_condition_id=market.condition_id,
            token_id=token_id,
            side=side,
            confidence=round(confidence, 4),
            suggested_size_pct=round(size_pct, 4),
            reasoning=(
                f"Market resolves in {days_left:.1f} days. "
                f"Evidence suggests {direction} "
                f"(keyword_score={evidence_score:.2f}). "
                f"Current YES price {yes_price:.4f} has not reached "
                f"extreme ({self.price_extreme_threshold}). "
                f"Time decay factor {time_factor:.2f}."
            ),
            metadata={
                "days_remaining": round(days_left, 2),
                "time_factor": round(time_factor, 4),
                "evidence_score": round(evidence_score, 4),
                "evidence_direction": direction,
                "mispricing": round(mispricing, 4),
                "yes_price": yes_price,
                "end_date": market.end_date,
            },
        )
