# Polymarket Autonomous Trading Agent

An AI-powered trading agent for [Polymarket](https://polymarket.com) prediction markets. Uses LLM-driven analysis (Claude or GPT-4) with fractional Kelly criterion sizing to identify and trade mispriced markets.

## Architecture

```
main.py (CLI)
  └── agent.py (Async Orchestrator)
        ├── core/
        │   ├── config.py         — Pydantic-validated configuration
        │   ├── market_data.py    — Gamma API + CLOB prices (async httpx)
        │   ├── news.py           — Brave Search / DuckDuckGo (async)
        │   ├── analyzer.py       — LLM probability estimation (async)
        │   ├── kelly.py          — Fractional Kelly position sizing
        │   ├── portfolio.py      — Position tracking (SQLite)
        │   ├── risk.py           — Pre-trade risk checks
        │   └── websocket.py      — Live CLOB price feed (WebSocket)
        ├── execution/
        │   └── trader.py         — Order execution (dry-run + live)
        ├── strategies/
        │   ├── base.py           — Strategy protocol
        │   ├── latency_arb.py    — Crypto latency arbitrage
        │   ├── mean_reversion.py — Price mean reversion
        │   └── event_driven.py   — Resolution event trading
        └── monitoring/
            ├── dashboard.py      — Rich terminal dashboard
            ├── alerts.py         — Drawdown & error alerts
            └── health.py         — API health checks
```

## Quick Start

```bash
# 1. Install (requires Python 3.11+)
pip install -e ".[dev]"

# 2. Configure
cp .env.example .env
# Edit .env with your API keys

# 3. Dry-run scan
python main.py scan --limit 5

# 4. Analyze a specific market
python main.py analyze <condition_id>

# 5. Continuous mode
python main.py run --interval 30
```

## Configuration (.env)

| Variable | Required | Description |
|----------|----------|-------------|
| `POLYMARKET_PRIVATE_KEY` | Yes | Ethereum private key (0x prefix) |
| `ANTHROPIC_API_KEY` | Yes* | Claude API key (*or use OpenAI) |
| `OPENAI_API_KEY` | Alt | OpenAI API key (alternative to Anthropic) |
| `LLM_PROVIDER` | No | `anthropic` (default) or `openai` |
| `LLM_MODEL` | No | Model name (default: claude-sonnet-4-20250514) |
| `BRAVE_SEARCH_API_KEY` | No | Brave Search API key for better news |
| `BANKROLL` | No | Trading capital in USD (default: 100) |
| `MIN_EDGE` | No | Minimum edge to trade (default: 0.05 = 5%) |
| `KELLY_FRACTION` | No | Kelly fraction (default: 0.25 = quarter Kelly) |
| `MAX_POSITION_SIZE` | No | Max position as % of bankroll (default: 0.25) |
| `DRY_RUN` | No | `true` (default) or `false` for live trading |

## CLI Commands

```bash
# One-shot market scan
python main.py scan
python main.py scan --limit 20 --min-volume 5000 --no-execute

# Continuous trading loop
python main.py run --interval 15 --limit 10

# Analyze a single market
python main.py analyze 0x1234abcd...

# Crypto latency arbitrage monitor
python main.py arb --symbols BTC,ETH --threshold 0.4

# View trade journal
python main.py journal --limit 50

# Structured JSON logging
python main.py --log-file agent.log --log-json scan
```

## How It Works

### Core Pipeline
1. **Market Discovery** — Fetches active markets from Gamma API, filtered by volume/liquidity
2. **News Gathering** — Brave Search (or DuckDuckGo fallback) for relevant context
3. **LLM Analysis** — Sends market data + news to Claude/GPT-4 for probability estimation
4. **Edge Calculation** — `edge = estimated_probability - market_price`
5. **Kelly Sizing** — `size = (edge / (1 - price)) * kelly_fraction * bankroll`
6. **Risk Checks** — Position limits, exposure caps, drawdown circuit breaker
7. **Execution** — Places limit orders via CLOB API (or simulates in dry-run)

Markets are analyzed concurrently (up to 5 at a time) for throughput.

### Trading Strategies

| Strategy | Description |
|----------|-------------|
| **LLM Analysis** | Core pipeline: news + LLM probability estimation |
| **Latency Arb** | Monitors Binance spot prices for crypto markets, exploits update lag |
| **Mean Reversion** | Fades extreme price moves beyond 2 standard deviations |
| **Event-Driven** | Targets markets near resolution with mispriced outcomes |

### Risk Management
- **Fractional Kelly** (default 25%) prevents over-betting
- **Minimum edge threshold** (default 5%) filters noise
- **Position cap** (default 25% of bankroll) prevents concentration
- **Max exposure** (default 75% of bankroll) limits total risk
- **Max positions** (default 10) prevents over-diversification
- **Drawdown circuit breaker** (default 20%) halts trading after losses
- **Dry-run mode** enabled by default

### Portfolio Tracking
Positions are persisted in SQLite (`data/portfolio.db`). Track P&L, open positions, and exposure across agent restarts.

## Development

```bash
# Run tests
pytest

# Run tests with coverage
pytest --cov=. --cov-report=term-missing

# Lint
ruff check .

# Type check
mypy .
```

## Web Dashboard

A browser-based dashboard is available at the project's GitHub Pages URL. It provides:

- **Market Browser** — Live market data from Polymarket (sortable, searchable, filterable by category)
- **Settings Panel** — Enter and save API keys, trading parameters (stored in browser localStorage only)
- **Portfolio Overview** — View configured parameters and setup checklist
- **Health Monitoring** — Live status of Polymarket API endpoints
- **Export .env** — Download your configuration as a `.env` file for the CLI agent

All credentials stay in your browser — nothing is sent to any server.

## Docker

```bash
# Build
docker build -t polymarket-agent .

# Run
docker compose up -d
```

## Important Disclaimers

- **Start in dry-run mode.** Validate analysis quality before enabling live trading.
- **This is experimental software.** Prediction markets carry risk of total loss.
- **Not financial advice.** You are responsible for your own trading decisions.
- **Private key security.** Never share your `.env` file. Use a dedicated wallet with limited funds.
- **API rate limits apply.** The agent includes delays and rate limiting, but monitor usage.
