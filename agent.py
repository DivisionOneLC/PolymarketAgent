"""
Main agent orchestrator.

Ties together market data, LLM analysis, Kelly sizing, and trade execution
into a single async pipeline that can be run as a one-shot scan or continuous loop.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass

from core.analyzer import analyze_market
from core.config import AgentConfig
from core.market_data import CLOBPriceClient, GammaClient
from core.models import Market, Recommendation, TradeResult, TradeSignal
from core.news import gather_news_context
from execution.trader import Trader
from utils.logger import TradeJournal, console, print_signal_table

logger = logging.getLogger(__name__)

# Maximum number of concurrent market analyses
MAX_CONCURRENCY = 5


@dataclass
class AgentStats:
    """Running statistics for the agent."""

    markets_scanned: int = 0
    signals_generated: int = 0
    trades_executed: int = 0
    trades_skipped: int = 0
    total_deployed: float = 0.0
    errors: int = 0


class PolymarketAgent:
    """
    Autonomous trading agent for Polymarket prediction markets.

    Pipeline:
    1. Fetch active markets from Gamma API
    2. Filter to high-volume, liquid markets
    3. Gather news context for each market
    4. Send to LLM for probability estimation
    5. Compute Kelly sizing
    6. Execute trades (or simulate in dry-run)
    """

    def __init__(self, config: AgentConfig):
        self.config = config
        self.gamma = GammaClient(config.polymarket)
        self.clob_prices = CLOBPriceClient(config.polymarket)
        self.trader = Trader(config)
        self.journal = TradeJournal()
        self.stats = AgentStats()

    async def close(self) -> None:
        """Close underlying HTTP clients."""
        await self.gamma.close()
        await self.clob_prices.close()

    async def scan_markets(
        self,
        limit: int = 20,
        min_volume: float = 1000,
        min_liquidity: float = 500,
    ) -> list[Market]:
        """Fetch and filter active markets."""
        logger.info("Fetching active markets...")
        markets = await self.gamma.get_markets(limit=limit * 2)

        # Filter
        filtered = [
            m
            for m in markets
            if m.active
            and not m.closed
            and m.volume >= min_volume
            and m.liquidity >= min_liquidity
            and 0.05 < m.yes_price < 0.95  # Skip near-resolved markets
        ]

        logger.info(
            "Found %d markets, %d pass filters",
            len(markets),
            len(filtered),
        )
        return filtered[:limit]

    async def analyze_single(self, market: Market) -> TradeSignal:
        """Run the full analysis pipeline on a single market."""
        # Step 1: Gather news context
        news = await gather_news_context(
            market.question,
            brave_api_key=self.config.brave_search_api_key or None,
        )

        # Step 2: LLM analysis + Kelly sizing
        signal = await analyze_market(self.config, market, news_context=news)

        self.stats.markets_scanned += 1
        self.stats.signals_generated += 1

        return signal

    async def execute_signal(self, signal: TradeSignal) -> TradeResult:
        """Execute a trade signal and log the result."""
        result = await self.trader.execute(signal)

        # Log to journal
        self.journal.log_signal(signal.to_dict())
        self.journal.log_execution(
            {
                "order_id": result.order_id,
                "status": result.status,
                "fill_price": result.fill_price,
                "fill_size": result.fill_size,
                "dry_run": result.dry_run,
                "error": result.error,
            }
        )

        # Update stats
        if result.status in ("simulated", "submitted", "filled"):
            self.stats.trades_executed += 1
            self.stats.total_deployed += signal.suggested_size
        elif result.status == "skipped":
            self.stats.trades_skipped += 1
        else:
            self.stats.errors += 1

        return result

    async def run_scan(
        self,
        limit: int = 10,
        min_volume: float = 1000,
        min_liquidity: float = 500,
        execute: bool = True,
    ) -> list[TradeSignal]:
        """
        Run a single scan: fetch markets, analyze concurrently, optionally execute.

        Uses asyncio.gather with a semaphore to limit concurrency to MAX_CONCURRENCY.
        Returns all generated signals.
        """
        mode = "DRY RUN" if self.config.trading.dry_run else "LIVE"
        console.print(f"\n[bold]Starting market scan ({mode} mode)[/bold]")
        console.print(f"Bankroll: ${self.config.trading.bankroll:,.2f}")
        console.print(f"Min edge: {self.config.trading.min_edge:.0%}")
        console.print(f"Kelly fraction: {self.config.trading.kelly_fraction:.0%}\n")

        markets = await self.scan_markets(limit, min_volume, min_liquidity)

        if not markets:
            console.print("[yellow]No markets found matching filters[/yellow]")
            return []

        # Analyze markets concurrently with a concurrency limit
        sem = asyncio.Semaphore(MAX_CONCURRENCY)

        async def _analyze_with_limit(idx: int, market: Market) -> TradeSignal | None:
            async with sem:
                console.print(
                    f"[dim]({idx}/{len(markets)})[/dim] Analyzing: {market.question[:70]}..."
                )
                try:
                    return await self.analyze_single(market)
                except Exception as e:
                    logger.error(
                        "Error analyzing market %s: %s", market.condition_id, e
                    )
                    self.stats.errors += 1
                    console.print(f"  -> [red]Error: {e}[/red]")
                    return None

        tasks = [
            _analyze_with_limit(i, market) for i, market in enumerate(markets, 1)
        ]
        results = await asyncio.gather(*tasks)

        signals: list[TradeSignal] = []
        for signal in results:
            if signal is None:
                continue
            signals.append(signal)

            if signal.recommendation != Recommendation.SKIP:
                console.print(
                    f"  -> [green]{signal.recommendation.value}[/green] "
                    f"| Edge: {signal.edge:+.2%} "
                    f"| Size: ${signal.suggested_size:.2f} "
                    f"| {signal.market.question[:50]}"
                )

                if execute:
                    result = await self.execute_signal(signal)
                    if result.error:
                        console.print(f"  -> [red]Error: {result.error}[/red]")
            else:
                console.print(
                    f"  -> [dim]SKIP (edge: {signal.edge:+.2%}) "
                    f"| {signal.market.question[:50]}[/dim]"
                )

        # Print summary
        self._print_summary(signals)

        return signals

    async def run_continuous(
        self,
        interval_minutes: int = 30,
        markets_per_scan: int = 10,
    ) -> None:
        """
        Run the agent in a continuous loop.

        Scans markets every `interval_minutes`, analyzing and trading.
        Uses asyncio.sleep instead of time.sleep.
        """
        console.print(
            f"\n[bold]Starting continuous agent (every {interval_minutes}min)[/bold]"
        )

        scan_count = 0
        while True:
            scan_count += 1
            console.print(f"\n{'=' * 60}")
            console.print(f"[bold]Scan #{scan_count}[/bold]")
            console.print(f"{'=' * 60}")

            try:
                await self.run_scan(limit=markets_per_scan, execute=True)
            except KeyboardInterrupt:
                console.print("\n[yellow]Agent stopped by user[/yellow]")
                break
            except Exception as e:
                logger.error("Scan error: %s", e)
                console.print(f"[red]Scan error: {e}[/red]")

            console.print(f"\nNext scan in {interval_minutes} minutes...")
            try:
                await asyncio.sleep(interval_minutes * 60)
            except asyncio.CancelledError:
                console.print("\n[yellow]Agent stopped[/yellow]")
                break

    def _print_summary(self, signals: list[TradeSignal]) -> None:
        """Print scan summary."""
        tradeable = [s for s in signals if s.recommendation != Recommendation.SKIP]

        if tradeable:
            print_signal_table([s.to_dict() for s in tradeable])

        console.print("\n[bold]Scan Summary[/bold]")
        console.print(f"  Markets scanned: {self.stats.markets_scanned}")
        console.print(f"  Trades executed: {self.stats.trades_executed}")
        console.print(f"  Trades skipped:  {self.stats.trades_skipped}")
        console.print(f"  Total deployed:  ${self.stats.total_deployed:,.2f}")
        console.print(f"  Errors:          {self.stats.errors}")
