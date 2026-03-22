"""
Core modules for the Polymarket trading agent.

Exports all public classes and functions for convenient importing.
"""

from core.config import AgentConfig, LLMConfig, PolymarketConfig, TradingConfig
from core.kelly import KellyResult, compute_kelly
from core.models import (
    Confidence,
    Market,
    PortfolioSnapshot,
    Position,
    Recommendation,
    RiskCheckResult,
    Side,
    TradeResult,
    TradeSignal,
)

__all__ = [
    # Config
    "AgentConfig",
    "LLMConfig",
    "PolymarketConfig",
    "TradingConfig",
    # Models
    "Confidence",
    "Market",
    "PortfolioSnapshot",
    "Position",
    "Recommendation",
    "RiskCheckResult",
    "Side",
    "TradeResult",
    "TradeSignal",
    # Kelly
    "KellyResult",
    "compute_kelly",
]
