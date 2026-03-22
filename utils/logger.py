"""
Logging, trade journal, and output formatting utilities.

Supports both human-readable and JSON-structured log formats,
with optional log file rotation.
"""

from __future__ import annotations

import json
import logging
import sys
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

from rich.console import Console
from rich.table import Table

console = Console()


# ---------------------------------------------------------------------------
# JSON structured log formatter
# ---------------------------------------------------------------------------


class JSONFormatter(logging.Formatter):
    """Formats log records as single-line JSON objects."""

    def format(self, record: logging.LogRecord) -> str:
        log_entry = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info and record.exc_info[1]:
            log_entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(log_entry)


# ---------------------------------------------------------------------------
# Setup
# ---------------------------------------------------------------------------


def setup_logging(
    level: str = "INFO",
    log_file: str | None = None,
    json_format: bool = False,
    max_bytes: int = 10 * 1024 * 1024,  # 10 MB
    backup_count: int = 5,
) -> None:
    """Configure logging with optional JSON formatting and file rotation.

    Parameters
    ----------
    level : str
        Log level name (DEBUG, INFO, WARNING, ERROR, CRITICAL).
    log_file : str | None
        If set, also log to this file with rotation.
    json_format : bool
        If True, use JSON-structured log format for file output.
    max_bytes : int
        Maximum log file size before rotation (default 10 MB).
    backup_count : int
        Number of rotated log files to keep (default 5).
    """
    log_level = getattr(logging, level.upper(), logging.INFO)

    # Console handler (always human-readable)
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(
        logging.Formatter(
            "%(asctime)s | %(name)-20s | %(levelname)-7s | %(message)s",
            datefmt="%H:%M:%S",
        )
    )

    handlers: list[logging.Handler] = [console_handler]

    # File handler with rotation
    if log_file:
        file_handler = RotatingFileHandler(
            log_file,
            maxBytes=max_bytes,
            backupCount=backup_count,
        )
        if json_format:
            file_handler.setFormatter(JSONFormatter())
        else:
            file_handler.setFormatter(
                logging.Formatter(
                    "%(asctime)s | %(name)s | %(levelname)s | %(message)s",
                    datefmt="%Y-%m-%d %H:%M:%S",
                )
            )
        handlers.append(file_handler)

    logging.basicConfig(
        level=log_level,
        handlers=handlers,
        force=True,
    )


# ---------------------------------------------------------------------------
# Trade Journal
# ---------------------------------------------------------------------------


class TradeJournal:
    """Logs all trade signals and executions to a JSON-lines file."""

    def __init__(self, path: str = "trade_journal.jsonl"):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def log_signal(self, signal_dict: dict) -> None:
        """Append a trade signal to the journal."""
        entry = {
            "type": "signal",
            "timestamp": datetime.now(UTC).isoformat(),
            **signal_dict,
        }
        with open(self.path, "a") as f:
            f.write(json.dumps(entry) + "\n")

    def log_execution(self, result_dict: dict) -> None:
        """Append a trade execution result to the journal."""
        entry = {
            "type": "execution",
            "timestamp": datetime.now(UTC).isoformat(),
            **result_dict,
        }
        with open(self.path, "a") as f:
            f.write(json.dumps(entry) + "\n")

    def get_history(self, limit: int = 50) -> list[dict]:
        """Read the last N journal entries."""
        if not self.path.exists():
            return []
        lines = self.path.read_text().strip().split("\n")
        entries: list[dict] = []
        for line in lines[-limit:]:
            try:
                entries.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return entries


# ---------------------------------------------------------------------------
# Pretty printing
# ---------------------------------------------------------------------------


def print_signal_table(signals: list[dict]) -> None:
    """Pretty-print trade signals as a rich table."""
    table = Table(title="Trade Signals", show_lines=True)
    table.add_column("Market", style="cyan", max_width=50)
    table.add_column("Rec", style="bold")
    table.add_column("Your P", justify="right")
    table.add_column("Mkt P", justify="right")
    table.add_column("Edge", justify="right")
    table.add_column("Conf", justify="center")
    table.add_column("Size $", justify="right")

    for s in signals:
        rec = s.get("recommendation", "SKIP")
        rec_style = {
            "BUY_YES": "green",
            "BUY_NO": "red",
            "SKIP": "dim",
        }.get(rec, "white")

        edge = s.get("edge", 0)
        edge_str = f"{edge:+.2%}"

        table.add_row(
            s.get("market_question", "?")[:50],
            f"[{rec_style}]{rec}[/{rec_style}]",
            f"{s.get('your_probability', 0):.2%}",
            f"{s.get('market_price', 0):.2%}",
            edge_str,
            s.get("confidence", "?"),
            f"${s.get('suggested_size_usd', 0):.2f}",
        )

    console.print(table)
