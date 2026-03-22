# Polymarket Agent

## Quick start
pip install -e ".[dev]"
cp .env.example .env  # fill in API keys

## Commands
python main.py scan --limit 5 --no-execute  # dry run scan
python main.py run --interval 30            # continuous mode
python main.py analyze <condition_id>       # single market
python main.py arb                          # latency arb monitor
pytest                                      # run tests
ruff check .                                # lint
mypy .                                      # type check

## Architecture
- core/ — market data, LLM analysis, Kelly sizing, config
- strategies/ — trading strategies (latency arb, mean reversion, event-driven)
- execution/ — order execution via CLOB API
- monitoring/ — dashboard, alerts, health checks
- tests/ — pytest test suite

## Key patterns
- Async throughout (httpx, aiosqlite, async LLM clients)
- Strategy protocol in strategies/base.py
- Risk checks run before every trade execution
- Portfolio state persisted in SQLite (data/portfolio.db)
- All trading defaults to DRY_RUN=true

## Environment variables
See .env.example for all configuration options.
