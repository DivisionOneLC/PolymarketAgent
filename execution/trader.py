"""
Trade execution via the Polymarket CLOB API.

Supports both live trading (via py-clob-client) and dry-run mode.
Live execution wraps the synchronous py-clob-client in asyncio.to_thread.
"""

from __future__ import annotations

import asyncio
import logging

from core.config import AgentConfig
from core.models import Recommendation, TradeResult, TradeSignal

logger = logging.getLogger(__name__)


class Trader:
    """
    Executes trades on Polymarket.

    In dry_run mode, logs what would be traded without submitting orders.
    In live mode, uses py-clob-client to place limit orders.
    """

    def __init__(self, config: AgentConfig):
        self.config = config
        self.dry_run = config.trading.dry_run
        self._clob_client = None

        if not self.dry_run:
            self._init_clob_client()

    def _init_clob_client(self) -> None:
        """Initialize the authenticated CLOB client."""
        try:
            from py_clob_client.client import ClobClient

            self._clob_client = ClobClient(
                self.config.polymarket.clob_api_url,
                key=self.config.polymarket.private_key,
                chain_id=self.config.polymarket.chain_id,
                signature_type=self.config.polymarket.signature_type,
                funder=self.config.polymarket.funder_address or None,
            )

            # Derive API credentials
            self._clob_client.set_api_creds(
                self._clob_client.create_or_derive_api_creds()
            )
            logger.info("CLOB client initialized successfully")

        except ImportError:
            logger.error(
                "py-clob-client not installed. Run: pip install py-clob-client"
            )
            raise
        except Exception as e:
            logger.error("Failed to initialize CLOB client: %s", e)
            raise

    async def execute(self, signal: TradeSignal) -> TradeResult:
        """
        Execute a trade based on the signal (async).

        Returns a TradeResult with order details or dry-run info.
        """
        if signal.recommendation == Recommendation.SKIP:
            return TradeResult(
                signal=signal,
                status="skipped",
                dry_run=self.dry_run,
            )

        if signal.suggested_size <= 0:
            return TradeResult(
                signal=signal,
                status="skipped",
                error="Suggested size is zero",
                dry_run=self.dry_run,
            )

        # Determine which token to buy and at what price
        if signal.recommendation == Recommendation.BUY_YES:
            token_id = signal.market.yes_token_id
            price = signal.market.yes_price
            side = "YES"
        else:  # BUY_NO
            token_id = signal.market.no_token_id
            price = signal.market.no_price
            side = "NO"

        if not token_id:
            return TradeResult(
                signal=signal,
                status="error",
                error=f"No token ID found for {side} side",
                dry_run=self.dry_run,
            )

        # Calculate size in shares (size_usd / price)
        if price <= 0:
            return TradeResult(
                signal=signal,
                status="error",
                error="Price is zero",
                dry_run=self.dry_run,
            )

        size_shares = signal.suggested_size / price

        if self.dry_run:
            return self._dry_run_execute(signal, token_id, price, size_shares, side)
        else:
            # Wrap synchronous CLOB client calls in a thread
            return await asyncio.to_thread(
                self._live_execute, signal, token_id, price, size_shares, side
            )

    def _dry_run_execute(
        self,
        signal: TradeSignal,
        token_id: str,
        price: float,
        size_shares: float,
        side: str,
    ) -> TradeResult:
        """Simulate a trade without placing an order."""
        logger.info(
            "[DRY RUN] Would BUY %s: %.2f shares @ $%.4f ($%.2f) | Market: %s",
            side,
            size_shares,
            price,
            signal.suggested_size,
            signal.market.question[:60],
        )

        return TradeResult(
            signal=signal,
            order_id="DRY_RUN",
            status="simulated",
            fill_price=price,
            fill_size=size_shares,
            dry_run=True,
        )

    def _live_execute(
        self,
        signal: TradeSignal,
        token_id: str,
        price: float,
        size_shares: float,
        side: str,
    ) -> TradeResult:
        """Place a real order via the CLOB client (synchronous, called from thread)."""
        if not self._clob_client:
            return TradeResult(
                signal=signal,
                status="error",
                error="CLOB client not initialized",
                dry_run=False,
            )

        try:
            from py_clob_client.order_builder.constants import BUY

            # Build and sign the order
            order_args = {
                "token_id": token_id,
                "price": round(price, 2),
                "size": round(size_shares, 2),
                "side": BUY,
            }

            logger.info(
                "Placing order: BUY %s %.2f shares @ $%.4f",
                side,
                size_shares,
                price,
            )

            signed_order = self._clob_client.create_and_post_order(order_args)

            order_id = ""
            status = "submitted"

            if isinstance(signed_order, dict):
                order_id = signed_order.get("orderID", signed_order.get("id", ""))
                status = signed_order.get("status", "submitted")
            elif hasattr(signed_order, "order_id"):
                order_id = signed_order.order_id

            logger.info("Order placed: %s (status: %s)", order_id, status)

            return TradeResult(
                signal=signal,
                order_id=str(order_id),
                status=status,
                fill_price=price,
                fill_size=size_shares,
                dry_run=False,
            )

        except Exception as e:
            logger.error("Order execution failed: %s", e)
            return TradeResult(
                signal=signal,
                status="error",
                error=str(e),
                dry_run=False,
            )

    async def check_order_status(self, order_id: str) -> dict | None:
        """Check the status of an order (async, wraps sync client)."""
        if self.dry_run or not self._clob_client:
            return None

        def _check() -> dict | None:
            try:
                return self._clob_client.get_order(order_id)
            except Exception as e:
                logger.warning("Failed to check order %s: %s", order_id, e)
                return None

        return await asyncio.to_thread(_check)

    async def get_positions(self) -> list[dict]:
        """Fetch current open positions (live mode only, async)."""
        if self.dry_run or not self._clob_client:
            return []

        def _fetch() -> list[dict]:
            try:
                return self._clob_client.get_orders() or []
            except Exception as e:
                logger.warning("Failed to fetch positions: %s", e)
                return []

        return await asyncio.to_thread(_fetch)

    async def cancel_all(self) -> bool:
        """Cancel all open orders (live mode only, async)."""
        if self.dry_run or not self._clob_client:
            return False

        def _cancel() -> bool:
            try:
                self._clob_client.cancel_all()
                logger.info("All open orders cancelled")
                return True
            except Exception as e:
                logger.error("Failed to cancel orders: %s", e)
                return False

        return await asyncio.to_thread(_cancel)
