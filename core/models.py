"""
Data models for markets, trades, positions, and agent recommendations.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


class Side(StrEnum):
    BUY = "BUY"
    SELL = "SELL"


class Recommendation(StrEnum):
    BUY_YES = "BUY_YES"
    BUY_NO = "BUY_NO"
    SKIP = "SKIP"


class Confidence(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


@dataclass
class Market:
    """A Polymarket prediction market."""

    condition_id: str
    question: str
    description: str
    outcomes: list[str]
    outcome_prices: list[float]
    token_ids: list[str]
    volume: float = 0.0
    liquidity: float = 0.0
    end_date: str = ""
    category: str = ""
    active: bool = True
    closed: bool = False
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def yes_price(self) -> float:
        """Current YES price (probability)."""
        if self.outcome_prices:
            return self.outcome_prices[0]
        return 0.0

    @property
    def no_price(self) -> float:
        """Current NO price."""
        if len(self.outcome_prices) > 1:
            return self.outcome_prices[1]
        return 1.0 - self.yes_price

    @property
    def yes_token_id(self) -> str:
        if self.token_ids:
            return self.token_ids[0]
        return ""

    @property
    def no_token_id(self) -> str:
        if len(self.token_ids) > 1:
            return self.token_ids[1]
        return ""


@dataclass
class TradeSignal:
    """Output from the analysis pipeline: a recommended trade."""

    market: Market
    recommendation: Recommendation
    your_probability: float
    market_price: float
    edge: float
    confidence: Confidence
    kelly_fraction: float
    suggested_size: float
    reasoning: str
    key_factors: list[str] = field(default_factory=list)
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))

    def to_dict(self) -> dict[str, Any]:
        return {
            "market_question": self.market.question,
            "recommendation": self.recommendation.value,
            "your_probability": round(self.your_probability, 4),
            "market_price": round(self.market_price, 4),
            "edge": round(self.edge, 4),
            "confidence": self.confidence.value,
            "kelly_fraction": round(self.kelly_fraction, 4),
            "suggested_size_usd": round(self.suggested_size, 2),
            "reasoning": self.reasoning,
            "key_factors": self.key_factors,
            "timestamp": self.timestamp.isoformat(),
        }


@dataclass
class TradeResult:
    """Result of an executed trade."""

    signal: TradeSignal
    order_id: str = ""
    status: str = "pending"
    fill_price: float = 0.0
    fill_size: float = 0.0
    error: str = ""
    dry_run: bool = True
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass
class Position:
    """A single market position (open or closed), persisted in SQLite."""

    id: int
    token_id: str
    market_condition_id: str
    side: str  # "YES" or "NO"
    entry_price: float
    size: float
    current_price: float
    status: str  # "open" or "closed"
    question: str
    opened_at: str

    @property
    def unrealized_pnl(self) -> float:
        """Calculate unrealized profit/loss.

        For a YES position: PnL = size * (current_price - entry_price)
        For a NO position:  PnL = size * (entry_price - current_price)
        """
        if self.side == "YES":
            return (self.current_price - self.entry_price) * self.size
        return (self.entry_price - self.current_price) * self.size

    @property
    def market_value(self) -> float:
        """Current market value of the position."""
        return self.current_price * self.size


@dataclass
class PortfolioSnapshot:
    """Point-in-time snapshot of the entire portfolio."""

    positions: list[Position]
    total_value: float
    total_pnl: float
    cash_available: float
    timestamp: str


@dataclass
class RiskCheckResult:
    """Result of pre-trade risk validation."""

    passed: bool
    reason: str
    checks: dict[str, bool]
