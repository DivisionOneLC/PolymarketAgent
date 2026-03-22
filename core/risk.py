"""
Pre-trade risk management.

Validates trades against position limits, drawdown thresholds,
and exposure constraints before execution.
"""

from __future__ import annotations

import logging

from core.models import RiskCheckResult, TradeSignal
from core.portfolio import PortfolioManager

logger = logging.getLogger(__name__)


class RiskManager:
    """Stateless pre-trade risk gate.

    Every trade signal passes through :meth:`check_trade` before execution.
    The manager evaluates a fixed set of risk checks and returns a composite
    pass/fail verdict together with per-check detail.
    """

    def __init__(
        self,
        max_position_pct: float = 0.25,
        max_total_exposure_pct: float = 0.75,
        max_drawdown_pct: float = 0.20,
        max_positions: int = 10,
        bankroll: float = 100.0,
    ) -> None:
        self.max_position_pct = max_position_pct
        self.max_total_exposure_pct = max_total_exposure_pct
        self.max_drawdown_pct = max_drawdown_pct
        self.max_positions = max_positions
        self.bankroll = bankroll

    async def check_trade(
        self,
        signal: TradeSignal,
        portfolio: PortfolioManager,
    ) -> RiskCheckResult:
        """Run all risk checks and return a composite result.

        Checks
        ------
        1. **position_size** -- proposed size must not exceed
           ``max_position_pct * bankroll``.
        2. **total_exposure** -- total portfolio exposure *after* this trade
           must stay below ``max_total_exposure_pct * bankroll``.
        3. **max_positions** -- the number of open positions must be below the
           configured cap.
        4. **drawdown** -- cumulative realised losses must not have breached
           ``max_drawdown_pct`` of the bankroll.
        5. **positive_size** -- the signal must request a strictly positive
           trade size.
        """
        checks: dict[str, bool] = {}
        reasons: list[str] = []

        # ----- Check 1: Individual position size -------------------------
        max_position_value = self.max_position_pct * self.bankroll
        position_ok = signal.suggested_size <= max_position_value
        checks["position_size"] = position_ok
        if not position_ok:
            reasons.append(
                f"Position size ${signal.suggested_size:.2f} exceeds "
                f"limit ${max_position_value:.2f} "
                f"({self.max_position_pct:.0%} of bankroll)"
            )

        # ----- Check 2: Total exposure after trade -----------------------
        current_exposure = await portfolio.get_total_exposure()
        projected_exposure = current_exposure + signal.suggested_size
        max_exposure = self.max_total_exposure_pct * self.bankroll
        exposure_ok = projected_exposure <= max_exposure
        checks["total_exposure"] = exposure_ok
        if not exposure_ok:
            reasons.append(
                f"Projected exposure ${projected_exposure:.2f} exceeds "
                f"limit ${max_exposure:.2f} "
                f"({self.max_total_exposure_pct:.0%} of bankroll)"
            )

        # ----- Check 3: Maximum number of open positions -----------------
        open_positions = await portfolio.get_open_positions()
        positions_ok = len(open_positions) < self.max_positions
        checks["max_positions"] = positions_ok
        if not positions_ok:
            reasons.append(
                f"Already at position limit ({len(open_positions)}/{self.max_positions})"
            )

        # ----- Check 4: Drawdown -----------------------------------------
        realized_pnl = await portfolio.get_realized_pnl()
        drawdown = -realized_pnl / self.bankroll if realized_pnl < 0 else 0.0
        drawdown_ok = drawdown < self.max_drawdown_pct
        checks["drawdown"] = drawdown_ok
        if not drawdown_ok:
            reasons.append(
                f"Current drawdown {drawdown:.2%} exceeds "
                f"limit {self.max_drawdown_pct:.2%}"
            )

        # ----- Check 5: Positive size ------------------------------------
        size_ok = signal.suggested_size > 0
        checks["positive_size"] = size_ok
        if not size_ok:
            reasons.append("Trade size must be > 0")

        # ----- Composite verdict -----------------------------------------
        passed = all(checks.values())
        reason = "All risk checks passed" if passed else "; ".join(reasons)

        result = RiskCheckResult(passed=passed, reason=reason, checks=checks)

        log_fn = logger.info if passed else logger.warning
        log_fn(
            "Risk check %s for %s ($%.2f): %s",
            "PASSED" if passed else "FAILED",
            signal.market.question[:50],
            signal.suggested_size,
            reason,
        )
        return result
