"""
Health check for agent subsystems.

Reports status of API connections, database, and agent loop.
"""

from __future__ import annotations

import logging
from pathlib import Path

import httpx

logger = logging.getLogger(__name__)

# Default timeouts for health-check probes (seconds).
_PROBE_TIMEOUT = 10.0

# Endpoints used for connectivity checks (lightweight GET requests).
_GAMMA_HEALTH_URL = "https://gamma-api.polymarket.com/markets?limit=1"
_CLOB_HEALTH_URL = "https://clob.polymarket.com/time"
_ANTHROPIC_HEALTH_URL = "https://api.anthropic.com/v1/messages"
_OPENAI_HEALTH_URL = "https://api.openai.com/v1/models"


class HealthCheck:
    """
    Async health probes for every subsystem the agent depends on.

    Each ``check_*`` method returns ``True`` when the subsystem is
    reachable and functioning, ``False`` otherwise.  ``full_check``
    runs all probes and returns a summary dict.
    """

    def __init__(self, timeout: float = _PROBE_TIMEOUT) -> None:
        self.timeout = timeout

    # ------------------------------------------------------------------
    # Individual probes
    # ------------------------------------------------------------------

    async def check_gamma_api(self) -> bool:
        """Verify connectivity to the Polymarket Gamma API."""
        return await self._http_get_ok(_GAMMA_HEALTH_URL)

    async def check_clob_api(self) -> bool:
        """Verify connectivity to the Polymarket CLOB API."""
        return await self._http_get_ok(_CLOB_HEALTH_URL)

    async def check_llm_api(self, provider: str, api_key: str) -> bool:
        """
        Verify connectivity to the configured LLM provider.

        For Anthropic the probe is a lightweight POST that will return a
        401/400 if the key is invalid but proves the endpoint is reachable.
        For OpenAI we hit the models listing endpoint.

        Args:
            provider: ``"anthropic"`` or ``"openai"``.
            api_key: The API key to send in the authorization header.
        """
        if provider == "anthropic":
            headers = {
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            }
            # A deliberately minimal request — the API will reject it, but
            # a 4xx proves the endpoint is alive.  A timeout / connection
            # error means the API is down.
            return await self._http_reachable(
                _ANTHROPIC_HEALTH_URL,
                method="POST",
                headers=headers,
                json_body={
                    "model": "claude-sonnet-4-20250514",
                    "max_tokens": 1,
                    "messages": [{"role": "user", "content": "ping"}],
                },
            )
        elif provider == "openai":
            headers = {"Authorization": f"Bearer {api_key}"}
            return await self._http_reachable(
                _OPENAI_HEALTH_URL,
                method="GET",
                headers=headers,
            )
        else:
            logger.warning("Unknown LLM provider for health check: %s", provider)
            return False

    async def check_database(self, db_path: str) -> bool:
        """
        Verify the SQLite database file exists and is readable.

        Performs a lightweight ``SELECT 1`` query via aiosqlite.

        Args:
            db_path: Filesystem path to the SQLite database.
        """
        path = Path(db_path)
        if not path.exists():
            logger.debug("Database file does not exist: %s", db_path)
            return False

        try:
            import aiosqlite

            async with aiosqlite.connect(db_path) as db:
                cursor = await db.execute("SELECT 1")
                row = await cursor.fetchone()
                return row is not None and row[0] == 1
        except Exception as exc:
            logger.warning("Database health check failed (%s): %s", db_path, exc)
            return False

    # ------------------------------------------------------------------
    # Aggregate check
    # ------------------------------------------------------------------

    async def full_check(
        self,
        llm_provider: str = "",
        llm_api_key: str = "",
        db_path: str = "data/portfolio.db",
    ) -> dict[str, bool]:
        """
        Run all health probes and return a summary.

        Returns:
            A dict mapping subsystem name to pass/fail boolean, e.g.::

                {
                    "gamma_api": True,
                    "clob_api": True,
                    "llm_api": False,
                    "database": True,
                }
        """
        results: dict[str, bool] = {}

        results["gamma_api"] = await self.check_gamma_api()
        results["clob_api"] = await self.check_clob_api()

        if llm_provider and llm_api_key:
            results["llm_api"] = await self.check_llm_api(llm_provider, llm_api_key)
        else:
            results["llm_api"] = False

        results["database"] = await self.check_database(db_path)

        passed = sum(v for v in results.values())
        total = len(results)
        logger.info("Health check: %d/%d subsystems healthy", passed, total)

        return results

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    async def _http_get_ok(self, url: str) -> bool:
        """Return True if *url* responds with a 2xx status code."""
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.get(url)
                return resp.is_success
        except Exception as exc:
            logger.debug("Health probe failed for %s: %s", url, exc)
            return False

    async def _http_reachable(
        self,
        url: str,
        *,
        method: str = "GET",
        headers: dict[str, str] | None = None,
        json_body: dict | None = None,
    ) -> bool:
        """
        Return True if the endpoint is reachable (any HTTP response).

        A connection error or timeout counts as unreachable; a 4xx/5xx
        still proves the server is alive.
        """
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                if method.upper() == "POST":
                    await client.post(url, headers=headers, json=json_body)
                else:
                    await client.get(url, headers=headers)
                return True
        except Exception as exc:
            logger.debug("Reachability probe failed for %s: %s", url, exc)
            return False
