"""
Portfolio and position tracking with SQLite persistence.

Tracks open positions, P&L, and portfolio state across agent restarts.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path

import aiosqlite

from core.models import PortfolioSnapshot, Position

logger = logging.getLogger(__name__)

_CREATE_POSITIONS = """
CREATE TABLE IF NOT EXISTS positions (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    market_condition_id TEXT    NOT NULL,
    token_id            TEXT    NOT NULL,
    side                TEXT    NOT NULL CHECK (side IN ('YES', 'NO')),
    entry_price         REAL    NOT NULL,
    size                REAL    NOT NULL,
    current_price       REAL    NOT NULL,
    status              TEXT    NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'closed')),
    exit_price          REAL,
    realized_pnl        REAL,
    question            TEXT    NOT NULL DEFAULT '',
    opened_at           TEXT    NOT NULL,
    closed_at           TEXT
);
"""

_CREATE_SNAPSHOTS = """
CREATE TABLE IF NOT EXISTS portfolio_snapshots (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp       TEXT    NOT NULL,
    total_value     REAL    NOT NULL,
    cash_available  REAL    NOT NULL,
    total_pnl       REAL    NOT NULL,
    num_positions   INTEGER NOT NULL
);
"""


class PortfolioManager:
    """Async portfolio tracker backed by SQLite."""

    def __init__(self, db_path: str = "data/portfolio.db") -> None:
        self.db_path = db_path
        self._db: aiosqlite.Connection | None = None

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def initialize(self) -> None:
        """Create the database file and tables if they don't already exist."""
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._db = await aiosqlite.connect(self.db_path)
        self._db.row_factory = aiosqlite.Row
        await self._db.execute("PRAGMA journal_mode=WAL;")
        await self._db.execute(_CREATE_POSITIONS)
        await self._db.execute(_CREATE_SNAPSHOTS)
        await self._db.commit()
        logger.info("Portfolio database initialised at %s", self.db_path)

    async def close(self) -> None:
        """Close the underlying database connection."""
        if self._db is not None:
            await self._db.close()
            self._db = None

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    @property
    def _conn(self) -> aiosqlite.Connection:
        if self._db is None:
            raise RuntimeError(
                "PortfolioManager is not initialised – call initialize() first"
            )
        return self._db

    @staticmethod
    def _row_to_position(row: aiosqlite.Row) -> Position:
        return Position(
            id=row["id"],
            token_id=row["token_id"],
            market_condition_id=row["market_condition_id"],
            side=row["side"],
            entry_price=row["entry_price"],
            size=row["size"],
            current_price=row["current_price"],
            status=row["status"],
            question=row["question"],
            opened_at=row["opened_at"],
        )

    # ------------------------------------------------------------------
    # Position CRUD
    # ------------------------------------------------------------------

    async def open_position(
        self,
        market_condition_id: str,
        token_id: str,
        side: str,
        entry_price: float,
        size: float,
        question: str = "",
    ) -> int:
        """Record a new open position.  Returns the new position id."""
        now = datetime.now(UTC).isoformat()
        cursor = await self._conn.execute(
            """
            INSERT INTO positions
                (market_condition_id, token_id, side, entry_price, size,
                 current_price, status, question, opened_at)
            VALUES (?, ?, ?, ?, ?, ?, 'open', ?, ?)
            """,
            (market_condition_id, token_id, side, entry_price, size,
             entry_price, question, now),
        )
        await self._conn.commit()
        position_id = cursor.lastrowid
        logger.info(
            "Opened position %d: %s %s @ %.4f x %.2f (%s)",
            position_id, side, token_id, entry_price, size, question[:60],
        )
        return position_id  # type: ignore[return-value]

    async def close_position(self, position_id: int, exit_price: float) -> float:
        """Mark a position as closed and compute realised P&L.

        Returns the realised P&L for the position.
        """
        row = await (
            await self._conn.execute(
                "SELECT * FROM positions WHERE id = ?", (position_id,)
            )
        ).fetchone()

        if row is None:
            raise ValueError(f"Position {position_id} not found")
        if row["status"] == "closed":
            raise ValueError(f"Position {position_id} is already closed")

        side = row["side"]
        entry = row["entry_price"]
        size = row["size"]

        realized_pnl = (exit_price - entry) * size if side == "YES" else (entry - exit_price) * size

        now = datetime.now(UTC).isoformat()
        await self._conn.execute(
            """
            UPDATE positions
               SET status       = 'closed',
                   exit_price   = ?,
                   realized_pnl = ?,
                   current_price = ?,
                   closed_at    = ?
             WHERE id = ?
            """,
            (exit_price, realized_pnl, exit_price, now, position_id),
        )
        await self._conn.commit()
        logger.info(
            "Closed position %d @ %.4f  P&L: %.4f",
            position_id, exit_price, realized_pnl,
        )
        return realized_pnl

    async def update_price(self, token_id: str, current_price: float) -> int:
        """Update the mark price for every open position holding *token_id*.

        Returns the number of rows updated.
        """
        cursor = await self._conn.execute(
            """
            UPDATE positions
               SET current_price = ?
             WHERE token_id = ? AND status = 'open'
            """,
            (current_price, token_id),
        )
        await self._conn.commit()
        return cursor.rowcount

    # ------------------------------------------------------------------
    # Queries
    # ------------------------------------------------------------------

    async def get_open_positions(self) -> list[Position]:
        """Return all currently open positions."""
        cursor = await self._conn.execute(
            "SELECT * FROM positions WHERE status = 'open' ORDER BY opened_at DESC"
        )
        rows = await cursor.fetchall()
        return [self._row_to_position(r) for r in rows]

    async def get_all_positions(self) -> list[Position]:
        """Return every position (open and closed)."""
        cursor = await self._conn.execute(
            "SELECT * FROM positions ORDER BY opened_at DESC"
        )
        rows = await cursor.fetchall()
        return [self._row_to_position(r) for r in rows]

    async def get_total_exposure(self) -> float:
        """Sum of market values across all open positions."""
        cursor = await self._conn.execute(
            "SELECT COALESCE(SUM(current_price * size), 0) FROM positions WHERE status = 'open'"
        )
        row = await cursor.fetchone()
        return float(row[0])  # type: ignore[index]

    async def get_realized_pnl(self) -> float:
        """Cumulative realised P&L from all closed positions."""
        cursor = await self._conn.execute(
            "SELECT COALESCE(SUM(realized_pnl), 0) FROM positions WHERE status = 'closed'"
        )
        row = await cursor.fetchone()
        return float(row[0])  # type: ignore[index]

    async def get_position_by_id(self, position_id: int) -> Position | None:
        """Fetch a single position by its id."""
        row = await (
            await self._conn.execute(
                "SELECT * FROM positions WHERE id = ?", (position_id,)
            )
        ).fetchone()
        if row is None:
            return None
        return self._row_to_position(row)

    async def get_positions_for_market(
        self, market_condition_id: str
    ) -> list[Position]:
        """Return all open positions for a given market."""
        cursor = await self._conn.execute(
            "SELECT * FROM positions WHERE market_condition_id = ? AND status = 'open'",
            (market_condition_id,),
        )
        rows = await cursor.fetchall()
        return [self._row_to_position(r) for r in rows]

    # ------------------------------------------------------------------
    # Snapshots
    # ------------------------------------------------------------------

    async def get_portfolio_snapshot(
        self, cash_available: float = 0.0
    ) -> PortfolioSnapshot:
        """Build and persist a point-in-time snapshot of the portfolio."""
        positions = await self.get_open_positions()
        total_value = sum(p.market_value for p in positions)
        total_pnl = sum(p.unrealized_pnl for p in positions)
        total_pnl += await self.get_realized_pnl()

        now = datetime.now(UTC).isoformat()
        await self._conn.execute(
            """
            INSERT INTO portfolio_snapshots
                (timestamp, total_value, cash_available, total_pnl, num_positions)
            VALUES (?, ?, ?, ?, ?)
            """,
            (now, total_value, cash_available, total_pnl, len(positions)),
        )
        await self._conn.commit()

        return PortfolioSnapshot(
            positions=positions,
            total_value=total_value,
            total_pnl=total_pnl,
            cash_available=cash_available,
            timestamp=now,
        )
