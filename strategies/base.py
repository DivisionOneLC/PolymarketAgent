"""
Base strategy protocol for Polymarket trading strategies.

All strategies implement this interface for consistent integration
with the agent orchestrator.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable


@dataclass
class StrategySignal:
    """Output from a strategy evaluation."""

    strategy_name: str
    market_condition_id: str
    token_id: str
    side: str  # "YES" or "NO"
    confidence: float  # 0.0 - 1.0
    suggested_size_pct: float  # fraction of bankroll (0.0 - 1.0)
    reasoning: str
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.side not in ("YES", "NO"):
            raise ValueError(f"side must be 'YES' or 'NO', got '{self.side}'")
        self.confidence = max(0.0, min(1.0, self.confidence))
        self.suggested_size_pct = max(0.0, min(1.0, self.suggested_size_pct))


@runtime_checkable
class Strategy(Protocol):
    """Protocol that all trading strategies must implement."""

    name: str

    async def initialize(self) -> None:
        """Set up any resources the strategy needs (connections, state, etc.)."""
        ...

    async def evaluate(self, **kwargs: Any) -> list[StrategySignal]:
        """
        Evaluate current market conditions and return trade signals.

        Each strategy defines its own keyword arguments (e.g. markets,
        symbols) but always returns a list of StrategySignal.
        """
        ...

    async def shutdown(self) -> None:
        """Release resources held by the strategy."""
        ...
