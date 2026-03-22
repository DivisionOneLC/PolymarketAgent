#!/usr/bin/env python3
"""
Polymarket Autonomous Trading Agent -- CLI Entry Point.

Usage:
    python main.py scan               # One-shot market scan
    python main.py scan --limit 5     # Scan top 5 markets
    python main.py run                # Continuous trading loop
    python main.py arb                # Latency arbitrage monitor
    python main.py analyze <CID>      # Analyze a specific market
    python main.py journal            # View recent trade journal
"""

from __future__ import annotations

import asyncio
import sys

import click
from rich.console import Console

from core.config import AgentConfig
from utils.logger import TradeJournal, print_signal_table, setup_logging

console = Console()


def _load_config() -> AgentConfig:
    """Load and validate configuration."""
    config = AgentConfig()
    errors = config.validate()
    if errors:
        console.print("[red bold]Configuration errors:[/red bold]")
        for err in errors:
            console.print(f"  * {err}")
        console.print("\nCopy .env.example to .env and fill in your credentials.")
        sys.exit(1)
    return config


@click.group()
@click.option("--log-level", default="INFO", help="Logging level")
@click.option("--log-file", default=None, help="Log to file")
@click.option("--log-json", is_flag=True, help="Use JSON-structured log format")
def cli(log_level: str, log_file: str | None, log_json: bool):
    """Polymarket Autonomous Trading Agent"""
    setup_logging(log_level, log_file, json_format=log_json)


@cli.command()
@click.option("--limit", default=10, help="Number of markets to scan")
@click.option("--min-volume", default=1000.0, help="Minimum 24h volume ($)")
@click.option("--min-liquidity", default=500.0, help="Minimum liquidity ($)")
@click.option(
    "--no-execute", is_flag=True, help="Analysis only, don't execute trades"
)
def scan(limit: int, min_volume: float, min_liquidity: float, no_execute: bool):
    """Run a one-shot market scan and optionally trade."""
    config = _load_config()

    async def _run() -> None:
        from agent import PolymarketAgent

        agent = PolymarketAgent(config)
        try:
            await agent.run_scan(
                limit=limit,
                min_volume=min_volume,
                min_liquidity=min_liquidity,
                execute=not no_execute,
            )
        finally:
            await agent.close()

    asyncio.run(_run())


@cli.command()
@click.option("--interval", default=30, help="Minutes between scans")
@click.option("--limit", default=10, help="Markets per scan")
def run(interval: int, limit: int):
    """Run the agent in continuous mode."""
    config = _load_config()

    async def _run() -> None:
        from agent import PolymarketAgent

        agent = PolymarketAgent(config)
        try:
            await agent.run_continuous(
                interval_minutes=interval, markets_per_scan=limit
            )
        finally:
            await agent.close()

    asyncio.run(_run())


@cli.command()
@click.argument("condition_id")
def analyze(condition_id: str):
    """Analyze a specific market by condition ID."""
    config = _load_config()

    async def _run() -> None:
        from agent import PolymarketAgent
        from core.market_data import GammaClient

        gamma = GammaClient(config.polymarket)
        try:
            market = await gamma.get_market(condition_id)
        finally:
            await gamma.close()

        if not market:
            console.print(f"[red]Market not found: {condition_id}[/red]")
            sys.exit(1)

        console.print(f"\n[bold]Market:[/bold] {market.question}")
        console.print(f"YES: {market.yes_price:.2%} | NO: {market.no_price:.2%}")
        console.print(
            f"Volume: ${market.volume:,.0f} | Liquidity: ${market.liquidity:,.0f}\n"
        )

        agent = PolymarketAgent(config)
        try:
            signal = await agent.analyze_single(market)
        finally:
            await agent.close()

        print_signal_table([signal.to_dict()])
        console.print(f"\n[bold]Reasoning:[/bold] {signal.reasoning}")
        console.print(f"[bold]Key factors:[/bold] {', '.join(signal.key_factors)}")

    asyncio.run(_run())


@cli.command()
@click.option("--symbols", default="BTC,ETH,SOL", help="Comma-separated symbols")
@click.option("--threshold", default=0.4, help="Momentum threshold (%%)")
@click.option("--interval", default=15, help="Poll interval (seconds)")
def arb(symbols: str, threshold: float, interval: int):
    """Run the latency arbitrage monitor for crypto markets."""
    from strategies.latency_arb import LatencyArbStrategy

    strategy = LatencyArbStrategy(
        momentum_threshold=threshold / 100,
        poll_interval=interval,
    )

    symbol_list = [s.strip().upper() for s in symbols.split(",")]

    console.print("\n[bold]Latency Arb Monitor[/bold]")
    console.print(f"Symbols: {', '.join(symbol_list)}")
    console.print(f"Threshold: {threshold}%")
    console.print(f"Polling every {interval}s")
    console.print("Press Ctrl+C to stop\n")

    def on_signals(signals):
        for s in signals:
            color = "green" if s.direction == "UP" else "red"
            console.print(
                f"[bold {color}]"
                f"{s.symbol} {s.direction} {s.price_change_pct:+.4f}% "
                f"@ ${s.exchange_price:,.2f} "
                f"(confidence: {s.confidence:.2f})"
                f"[/bold {color}]"
            )

    try:
        strategy.run_loop(symbols=symbol_list, callback=on_signals)
    except KeyboardInterrupt:
        console.print("\n[yellow]Monitor stopped[/yellow]")


@cli.command()
@click.option("--limit", default=20, help="Number of recent entries")
def journal(limit: int):
    """View recent trade journal entries."""
    tj = TradeJournal()
    entries = tj.get_history(limit=limit)

    if not entries:
        console.print("[dim]No journal entries found[/dim]")
        return

    signals = [e for e in entries if e.get("type") == "signal"]
    executions = [e for e in entries if e.get("type") == "execution"]

    console.print(f"\n[bold]Trade Journal[/bold] (last {len(entries)} entries)")
    console.print(f"  Signals: {len(signals)}")
    console.print(f"  Executions: {len(executions)}")

    if signals:
        print_signal_table(signals[-10:])


if __name__ == "__main__":
    cli()
