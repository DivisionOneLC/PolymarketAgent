"""
WebSocket client for real-time Polymarket CLOB price updates.

Maintains a persistent connection with automatic reconnection
and heartbeat monitoring.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any

import websockets
from websockets.asyncio.client import ClientConnection

logger = logging.getLogger(__name__)

# Type alias for the user-supplied price callback.
PriceCallback = Callable[[str, float], Awaitable[None] | None]


class PriceFeedWS:
    """Async WebSocket client for Polymarket price feeds.

    Usage::

        ws = PriceFeedWS()
        await ws.connect()
        await ws.subscribe(["token_abc", "token_def"])
        await ws.listen(my_callback)   # blocks until disconnect / cancel
    """

    # Reconnection tuning
    _BASE_BACKOFF: float = 1.0
    _MAX_BACKOFF: float = 60.0
    _HEARTBEAT_INTERVAL: float = 30.0

    def __init__(
        self,
        url: str = "wss://ws-subscriptions-clob.polymarket.com/ws/market",
    ) -> None:
        self.url = url

        self._ws: ClientConnection | None = None
        self._subscriptions: set[str] = set()
        self._connected: bool = False
        self._running: bool = False
        self._heartbeat_task: asyncio.Task[None] | None = None
        self._reconnect_attempts: int = 0

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def connected(self) -> bool:
        return self._connected

    @property
    def subscriptions(self) -> frozenset[str]:
        return frozenset(self._subscriptions)

    # ------------------------------------------------------------------
    # Connection lifecycle
    # ------------------------------------------------------------------

    async def connect(self) -> None:
        """Establish the WebSocket connection."""
        if self._connected:
            logger.debug("Already connected – skipping")
            return
        try:
            self._ws = await websockets.connect(
                self.url,
                ping_interval=None,  # we handle heartbeats ourselves
                close_timeout=5,
            )
            self._connected = True
            self._reconnect_attempts = 0
            self._start_heartbeat()
            logger.info("WebSocket connected to %s", self.url)
        except Exception:
            self._connected = False
            logger.exception("WebSocket connection failed")
            raise

    async def disconnect(self) -> None:
        """Gracefully close the connection."""
        self._running = False
        self._stop_heartbeat()
        if self._ws is not None:
            with contextlib.suppress(Exception):
                await self._ws.close()
        self._ws = None
        self._connected = False
        logger.info("WebSocket disconnected")

    # ------------------------------------------------------------------
    # Subscriptions
    # ------------------------------------------------------------------

    async def subscribe(self, token_ids: list[str]) -> None:
        """Subscribe to price updates for the given token ids."""
        if not self._connected or self._ws is None:
            raise RuntimeError("WebSocket is not connected")

        for tid in token_ids:
            if tid in self._subscriptions:
                continue
            msg = json.dumps({
                "type": "subscribe",
                "market": tid,
                "channel": "price",
            })
            await self._ws.send(msg)
            self._subscriptions.add(tid)
            logger.debug("Subscribed to %s", tid)

    async def unsubscribe(self, token_ids: list[str]) -> None:
        """Unsubscribe from price updates for the given token ids."""
        if not self._connected or self._ws is None:
            raise RuntimeError("WebSocket is not connected")

        for tid in token_ids:
            if tid not in self._subscriptions:
                continue
            msg = json.dumps({
                "type": "unsubscribe",
                "market": tid,
                "channel": "price",
            })
            await self._ws.send(msg)
            self._subscriptions.discard(tid)
            logger.debug("Unsubscribed from %s", tid)

    async def _resubscribe(self) -> None:
        """Re-subscribe to all previously tracked tokens after reconnect."""
        if not self._subscriptions:
            return
        tokens = list(self._subscriptions)
        self._subscriptions.clear()
        await self.subscribe(tokens)
        logger.info("Re-subscribed to %d tokens", len(tokens))

    # ------------------------------------------------------------------
    # Listening
    # ------------------------------------------------------------------

    async def listen(self, callback: PriceCallback) -> None:
        """Block and dispatch price updates to *callback* until stopped.

        On disconnection the client will attempt to reconnect with
        exponential backoff and re-subscribe to all prior tokens.

        Parameters
        ----------
        callback:
            A callable ``(token_id: str, price: float) -> None | Awaitable[None]``
            invoked for every price update.
        """
        self._running = True

        while self._running:
            try:
                if not self._connected:
                    await self._reconnect()

                assert self._ws is not None
                async for raw_message in self._ws:
                    if not self._running:
                        break
                    await self._handle_message(raw_message, callback)

            except websockets.ConnectionClosed as exc:
                logger.warning("WebSocket closed: %s", exc)
                self._connected = False
                self._stop_heartbeat()
                if self._running:
                    await self._reconnect()

            except asyncio.CancelledError:
                logger.info("Listen loop cancelled")
                self._running = False
                break

            except Exception:
                logger.exception("Unexpected error in listen loop")
                self._connected = False
                self._stop_heartbeat()
                if self._running:
                    await self._reconnect()

        await self.disconnect()

    async def _handle_message(
        self, raw: str | bytes, callback: PriceCallback
    ) -> None:
        """Parse a single incoming message and invoke the callback."""
        try:
            data: dict[str, Any] = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            logger.debug("Ignoring non-JSON message: %s", str(raw)[:120])
            return

        # Polymarket sends different message shapes.  We look for a price
        # field on anything that references a market / token.
        token_id = data.get("market") or data.get("asset_id") or data.get("token_id")
        price = data.get("price")

        if token_id is None or price is None:
            # Could be an ack, heartbeat, or error frame – log at debug level.
            logger.debug("Non-price message: %s", data)
            return

        try:
            price_f = float(price)
        except (ValueError, TypeError):
            return

        result = callback(token_id, price_f)
        if asyncio.iscoroutine(result) or asyncio.isfuture(result):
            await result

    # ------------------------------------------------------------------
    # Reconnection
    # ------------------------------------------------------------------

    async def _reconnect(self) -> None:
        """Reconnect with exponential backoff and re-subscribe."""
        while self._running and not self._connected:
            delay = min(
                self._BASE_BACKOFF * (2 ** self._reconnect_attempts),
                self._MAX_BACKOFF,
            )
            self._reconnect_attempts += 1
            logger.info(
                "Reconnecting in %.1fs (attempt %d)…",
                delay, self._reconnect_attempts,
            )
            await asyncio.sleep(delay)
            try:
                await self.connect()
                await self._resubscribe()
            except Exception:
                logger.warning("Reconnection attempt %d failed", self._reconnect_attempts)

    # ------------------------------------------------------------------
    # Heartbeat
    # ------------------------------------------------------------------

    def _start_heartbeat(self) -> None:
        self._stop_heartbeat()
        self._heartbeat_task = asyncio.create_task(self._heartbeat_loop())

    def _stop_heartbeat(self) -> None:
        if self._heartbeat_task is not None:
            self._heartbeat_task.cancel()
            self._heartbeat_task = None

    async def _heartbeat_loop(self) -> None:
        """Send periodic pings to keep the connection alive."""
        try:
            while self._connected and self._ws is not None:
                await asyncio.sleep(self._HEARTBEAT_INTERVAL)
                try:
                    pong = await self._ws.ping()
                    await asyncio.wait_for(pong, timeout=10)
                    logger.debug("Heartbeat OK")
                except Exception:
                    logger.warning("Heartbeat failed – connection may be stale")
                    self._connected = False
                    break
        except asyncio.CancelledError:
            pass
