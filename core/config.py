"""
Configuration management for the Polymarket trading agent.

Uses Pydantic for validation. Loads settings from environment variables
with sensible defaults.
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, model_validator


def _load_env() -> None:
    """Load .env from project root."""
    env_path = Path(__file__).resolve().parent.parent / ".env"
    load_dotenv(env_path)


_load_env()


def _env(key: str, default: str = "") -> str:
    """Read an environment variable with a default."""
    return os.getenv(key, default)


class PolymarketConfig(BaseModel):
    """Polymarket API connection settings."""

    model_config = {"frozen": True}

    private_key: str = ""
    chain_id: int = 137
    signature_type: int = 0
    funder_address: str = ""
    clob_api_url: str = "https://clob.polymarket.com"
    gamma_api_url: str = "https://gamma-api.polymarket.com"
    ws_url: str = "wss://ws-subscriptions-clob.polymarket.com/ws/market"

    @model_validator(mode="before")
    @classmethod
    def from_env(cls, values: dict) -> dict:
        if isinstance(values, dict) and not any(values.values()):
            # Only populate from env if all values are empty/default
            pass
        # Always allow env vars to fill in blanks
        defaults = {
            "private_key": _env("POLYMARKET_PRIVATE_KEY"),
            "chain_id": int(_env("CHAIN_ID", "137")),
            "signature_type": int(_env("SIGNATURE_TYPE", "0")),
            "funder_address": _env("FUNDER_ADDRESS"),
            "clob_api_url": _env("CLOB_API_URL", "https://clob.polymarket.com"),
            "gamma_api_url": _env("GAMMA_API_URL", "https://gamma-api.polymarket.com"),
            "ws_url": _env(
                "WS_URL", "wss://ws-subscriptions-clob.polymarket.com/ws/market"
            ),
        }
        if isinstance(values, dict):
            for k, v in defaults.items():
                if k not in values or not values[k]:
                    values[k] = v
            return values
        return defaults


class TradingConfig(BaseModel):
    """Trading parameters and risk management."""

    model_config = {"frozen": True}

    bankroll: float = 100.0
    max_position_size: float = 0.25
    min_edge: float = 0.05
    kelly_fraction: float = 0.25
    dry_run: bool = True

    @model_validator(mode="before")
    @classmethod
    def from_env(cls, values: dict) -> dict:
        defaults = {
            "bankroll": float(_env("BANKROLL", "100.0")),
            "max_position_size": float(_env("MAX_POSITION_SIZE", "0.25")),
            "min_edge": float(_env("MIN_EDGE", "0.05")),
            "kelly_fraction": float(_env("KELLY_FRACTION", "0.25")),
            "dry_run": _env("DRY_RUN", "true").lower() == "true",
        }
        if isinstance(values, dict):
            for k, v in defaults.items():
                if k not in values or values[k] is None:
                    values[k] = v
            return values
        return defaults


class LLMConfig(BaseModel):
    """LLM provider settings."""

    model_config = {"frozen": True}

    provider: str = "anthropic"
    model: str = "claude-sonnet-4-20250514"
    anthropic_api_key: str = ""
    openai_api_key: str = ""

    @model_validator(mode="before")
    @classmethod
    def from_env(cls, values: dict) -> dict:
        defaults = {
            "provider": _env("LLM_PROVIDER", "anthropic"),
            "model": _env("LLM_MODEL", "claude-sonnet-4-20250514"),
            "anthropic_api_key": _env("ANTHROPIC_API_KEY"),
            "openai_api_key": _env("OPENAI_API_KEY"),
        }
        if isinstance(values, dict):
            for k, v in defaults.items():
                if k not in values or not values[k]:
                    values[k] = v
            return values
        return defaults


class AgentConfig(BaseModel):
    """Top-level configuration container."""

    model_config = {"frozen": True}

    polymarket: PolymarketConfig = PolymarketConfig()
    trading: TradingConfig = TradingConfig()
    llm: LLMConfig = LLMConfig()
    brave_search_api_key: str = ""

    @model_validator(mode="before")
    @classmethod
    def from_env(cls, values: dict) -> dict:
        if isinstance(values, dict):
            if "brave_search_api_key" not in values or not values["brave_search_api_key"]:
                values["brave_search_api_key"] = _env("BRAVE_SEARCH_API_KEY")
            # Ensure nested configs are initialized even if not provided
            for field in ("polymarket", "trading", "llm"):
                if field not in values or values[field] is None:
                    values[field] = {}
            return values
        return {"brave_search_api_key": _env("BRAVE_SEARCH_API_KEY")}

    def validate(self) -> list[str]:
        """Return a list of configuration errors (empty means valid).

        This method is used by the CLI to show human-readable errors
        before the agent starts.
        """
        errors: list[str] = []
        if not self.polymarket.private_key:
            errors.append("POLYMARKET_PRIVATE_KEY is required")
        if self.llm.provider == "anthropic" and not self.llm.anthropic_api_key:
            errors.append("ANTHROPIC_API_KEY is required when using Anthropic")
        if self.llm.provider == "openai" and not self.llm.openai_api_key:
            errors.append("OPENAI_API_KEY is required when using OpenAI")
        if self.trading.bankroll <= 0:
            errors.append("BANKROLL must be positive")
        if not (0 < self.trading.max_position_size <= 1):
            errors.append("MAX_POSITION_SIZE must be between 0 and 1")
        if not (0 < self.trading.kelly_fraction <= 1):
            errors.append("KELLY_FRACTION must be between 0 and 1")
        if self.trading.min_edge < 0:
            errors.append("MIN_EDGE must be non-negative")
        return errors
