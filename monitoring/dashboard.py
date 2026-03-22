"""
Real-time terminal dashboard using Rich Live display.

Shows agent status, open positions, P&L, recent signals,
and system health at a glance.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from rich.console import Console
from rich.layout import Layout
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from core.models import PortfolioSnapshot, Position


@dataclass
class AgentStats:
    """Running statistics for the agent dashboard."""

    markets_scanned: int = 0
    signals_generated: int = 0
    trades_executed: int = 0
    trades_skipped: int = 0
    total_deployed: float = 0.0
    errors: int = 0


class Dashboard:
    """
    Rich terminal dashboard for real-time agent monitoring.

    Uses Rich's Live display to show agent status, positions,
    recent signals, portfolio summary, and system health.
    """

    def __init__(self) -> None:
        self._console = Console()
        self._live: Live | None = None
        self._start_time: float = time.monotonic()
        self._scan_count: int = 0
        self._mode: str = "DRY RUN"
        self._last_scan_time: str = "—"
        self._api_status: str = "[green]OK[/green]"
        self._error_count: int = 0

        # Cached data for rendering
        self._stats = AgentStats()
        self._positions: list[Position] = []
        self._signals: list[dict[str, Any]] = []
        self._portfolio: PortfolioSnapshot | None = None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def update(
        self,
        stats: AgentStats,
        positions: list[Position],
        signals: list[dict[str, Any]],
        portfolio_snapshot: PortfolioSnapshot | None = None,
    ) -> None:
        """Rebuild the layout with fresh data."""
        self._stats = stats
        self._positions = positions
        self._signals = signals[-5:] if signals else []
        self._portfolio = portfolio_snapshot
        self._error_count = stats.errors
        self._scan_count = stats.markets_scanned
        self._last_scan_time = datetime.now(UTC).strftime("%H:%M:%S UTC")

        if self._live is not None:
            self._live.update(self._build_layout())

    def start(self, mode: str = "DRY RUN") -> None:
        """Start the Rich Live display."""
        self._mode = mode
        self._start_time = time.monotonic()
        self._live = Live(
            self._build_layout(),
            console=self._console,
            refresh_per_second=2,
            screen=True,
        )
        self._live.start()

    def stop(self) -> None:
        """Stop the Rich Live display."""
        if self._live is not None:
            self._live.stop()
            self._live = None

    # ------------------------------------------------------------------
    # Layout construction
    # ------------------------------------------------------------------

    def _build_layout(self) -> Layout:
        """Construct the full dashboard layout."""
        layout = Layout()

        layout.split_column(
            Layout(name="header", size=5),
            Layout(name="body"),
            Layout(name="footer", size=7),
        )

        layout["body"].split_row(
            Layout(name="left", ratio=3),
            Layout(name="right", ratio=2),
        )

        layout["left"].split_column(
            Layout(name="positions"),
            Layout(name="signals"),
        )

        layout["right"].split_column(
            Layout(name="portfolio", size=12),
            Layout(name="health"),
        )

        layout["header"].update(self._build_header())
        layout["positions"].update(self._build_positions_panel())
        layout["signals"].update(self._build_signals_panel())
        layout["portfolio"].update(self._build_portfolio_panel())
        layout["health"].update(self._build_health_panel())
        layout["footer"].update(self._build_footer())

        return layout

    # ------------------------------------------------------------------
    # Panel builders
    # ------------------------------------------------------------------

    def _build_header(self) -> Panel:
        """Agent status header."""
        uptime_secs = int(time.monotonic() - self._start_time)
        hours, remainder = divmod(uptime_secs, 3600)
        minutes, seconds = divmod(remainder, 60)
        uptime_str = f"{hours:02d}:{minutes:02d}:{seconds:02d}"

        header_text = Text()
        header_text.append("Polymarket Agent", style="bold cyan")
        header_text.append("  |  Mode: ")
        mode_style = "bold red" if self._mode == "LIVE" else "bold yellow"
        header_text.append(self._mode, style=mode_style)
        header_text.append(f"  |  Uptime: {uptime_str}")
        header_text.append(f"  |  Scans: {self._scan_count}")
        header_text.append(
            f"  |  Trades: {self._stats.trades_executed}"
            f"  |  Errors: {self._stats.errors}"
        )

        return Panel(header_text, title="[bold]Agent Status[/bold]", border_style="cyan")

    def _build_positions_panel(self) -> Panel:
        """Open positions table."""
        table = Table(expand=True, show_edge=False, pad_edge=False)
        table.add_column("Market", style="white", ratio=3, no_wrap=True)
        table.add_column("Side", style="cyan", justify="center")
        table.add_column("Entry", justify="right")
        table.add_column("Current", justify="right")
        table.add_column("P&L", justify="right")
        table.add_column("Size ($)", justify="right")

        if self._positions:
            for pos in self._positions:
                pnl = pos.unrealized_pnl
                pnl_style = "green" if pnl >= 0 else "red"
                pnl_str = f"[{pnl_style}]{pnl:+.2f}[/{pnl_style}]"

                question_display = (
                    pos.question[:45] + "..." if len(pos.question) > 45 else pos.question
                )

                table.add_row(
                    question_display,
                    pos.side,
                    f"{pos.entry_price:.4f}",
                    f"{pos.current_price:.4f}",
                    pnl_str,
                    f"{pos.market_value:.2f}",
                )
        else:
            table.add_row("[dim]No open positions[/dim]", "", "", "", "", "")

        return Panel(table, title="[bold]Open Positions[/bold]", border_style="blue")

    def _build_signals_panel(self) -> Panel:
        """Recent signals table (last 5)."""
        table = Table(expand=True, show_edge=False, pad_edge=False)
        table.add_column("Market", style="white", ratio=3, no_wrap=True)
        table.add_column("Action", justify="center")
        table.add_column("Edge", justify="right")
        table.add_column("Conf.", justify="center")
        table.add_column("Size ($)", justify="right")

        if self._signals:
            for sig in self._signals:
                rec = sig.get("recommendation", "SKIP")
                if rec == "SKIP":
                    rec_style = "dim"
                elif "BUY" in rec:
                    rec_style = "green"
                else:
                    rec_style = "yellow"

                edge = sig.get("edge", 0.0)
                edge_style = "green" if edge > 0 else "red"

                question = sig.get("market_question", "—")
                question_display = question[:45] + "..." if len(question) > 45 else question

                table.add_row(
                    question_display,
                    f"[{rec_style}]{rec}[/{rec_style}]",
                    f"[{edge_style}]{edge:+.2%}[/{edge_style}]",
                    sig.get("confidence", "—"),
                    f"{sig.get('suggested_size_usd', 0.0):.2f}",
                )
        else:
            table.add_row("[dim]No recent signals[/dim]", "", "", "", "")

        return Panel(table, title="[bold]Recent Signals[/bold]", border_style="magenta")

    def _build_portfolio_panel(self) -> Panel:
        """Portfolio summary panel."""
        if self._portfolio:
            total_value = self._portfolio.total_value
            cash = self._portfolio.cash_available
            pnl = self._portfolio.total_pnl
            positions_value = total_value - cash
            exposure_pct = (positions_value / total_value * 100) if total_value > 0 else 0.0

            pnl_style = "green" if pnl >= 0 else "red"

            lines = [
                f"Total Value:   [bold]${total_value:,.2f}[/bold]",
                f"Cash:          ${cash:,.2f}",
                f"P&L:           [{pnl_style}]{pnl:+,.2f}[/{pnl_style}]",
                f"Positions:     {len(self._portfolio.positions)}",
                f"Exposure:      {exposure_pct:.1f}%",
                f"Deployed:      ${self._stats.total_deployed:,.2f}",
            ]
        else:
            lines = [
                "Total Value:   [dim]—[/dim]",
                "Cash:          [dim]—[/dim]",
                "P&L:           [dim]—[/dim]",
                "Positions:     [dim]0[/dim]",
                "Exposure:      [dim]0.0%[/dim]",
                f"Deployed:      ${self._stats.total_deployed:,.2f}",
            ]

        content = "\n".join(lines)
        return Panel(content, title="[bold]Portfolio[/bold]", border_style="green")

    def _build_health_panel(self) -> Panel:
        """System health indicators."""
        lines = [
            f"API Status:    {self._api_status}",
            f"Last Scan:     {self._last_scan_time}",
            f"Error Count:   {self._error_count}",
            f"Signals Gen:   {self._stats.signals_generated}",
            f"Skipped:       {self._stats.trades_skipped}",
        ]
        content = "\n".join(lines)
        return Panel(content, title="[bold]System Health[/bold]", border_style="yellow")

    def _build_footer(self) -> Panel:
        """Footer with controls hint."""
        footer_text = Text()
        footer_text.append("  Ctrl+C", style="bold")
        footer_text.append(" to stop  |  ")
        footer_text.append("Signals: ", style="dim")
        footer_text.append(f"{self._stats.signals_generated}", style="bold")
        footer_text.append("  |  Executed: ", style="dim")
        footer_text.append(f"{self._stats.trades_executed}", style="bold")
        footer_text.append("  |  Deployed: ", style="dim")
        footer_text.append(f"${self._stats.total_deployed:,.2f}", style="bold")

        return Panel(footer_text, border_style="dim")
