"""
News and context gathering for market analysis.

Primary: Brave Search API (if BRAVE_SEARCH_API_KEY is set).
Fallback: DuckDuckGo Instant Answer API (free, no key needed).

Both use httpx async clients.
"""

from __future__ import annotations

import logging

import httpx

logger = logging.getLogger(__name__)


async def _search_brave(
    query: str,
    api_key: str,
    num_results: int = 5,
) -> list[dict[str, str]]:
    """Search via Brave Search API (requires API key)."""
    results: list[dict[str, str]] = []

    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(
                "https://api.search.brave.com/res/v1/web/search",
                headers={
                    "Accept": "application/json",
                    "Accept-Encoding": "gzip",
                    "X-Subscription-Token": api_key,
                },
                params={
                    "q": query,
                    "count": num_results,
                    "text_decorations": "false",
                    "search_lang": "en",
                },
                timeout=15.0,
            )
            resp.raise_for_status()
            data = resp.json()

            for item in data.get("web", {}).get("results", [])[:num_results]:
                results.append(
                    {
                        "title": item.get("title", ""),
                        "url": item.get("url", ""),
                        "snippet": (item.get("description", "") or "")[:500],
                    }
                )

    except Exception as e:
        logger.warning("Brave search failed for '%s': %s", query, e)

    return results


async def _search_duckduckgo(
    query: str,
    num_results: int = 5,
) -> list[dict[str, str]]:
    """Search via DuckDuckGo Instant Answer API (free, no key)."""
    results: list[dict[str, str]] = []

    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(
                "https://api.duckduckgo.com/",
                params={
                    "q": query,
                    "format": "json",
                    "no_html": "1",
                    "skip_disambig": "1",
                },
                timeout=10.0,
            )
            resp.raise_for_status()
            data = resp.json()

            # Abstract
            if data.get("AbstractText"):
                results.append(
                    {
                        "title": data.get("Heading", "Summary"),
                        "url": data.get("AbstractURL", ""),
                        "snippet": data["AbstractText"][:500],
                    }
                )

            # Related topics
            for topic in data.get("RelatedTopics", [])[:num_results]:
                if isinstance(topic, dict) and topic.get("Text"):
                    results.append(
                        {
                            "title": topic.get("Text", "")[:100],
                            "url": topic.get("FirstURL", ""),
                            "snippet": topic.get("Text", "")[:300],
                        }
                    )

    except Exception as e:
        logger.warning("DuckDuckGo search failed for '%s': %s", query, e)

    return results[:num_results]


async def search_web(
    query: str,
    brave_api_key: str | None = None,
    num_results: int = 5,
) -> list[dict[str, str]]:
    """Search the web, preferring Brave if an API key is available."""
    if brave_api_key:
        results = await _search_brave(query, brave_api_key, num_results)
        if results:
            return results
        # Fall through to DDG if Brave returned nothing
        logger.info("Brave returned no results, falling back to DuckDuckGo")

    return await _search_duckduckgo(query, num_results)


async def gather_news_context(
    market_question: str,
    brave_api_key: str | None = None,
    max_chars: int = 2000,
) -> str:
    """
    Gather relevant news context for a market question.

    Runs web searches and formats results into a context string
    suitable for including in the LLM prompt.
    """
    # Create focused search queries
    queries = [
        market_question,
        f"{market_question} latest news 2026",
    ]

    all_results: list[dict[str, str]] = []
    seen_urls: set[str] = set()

    for q in queries:
        for result in await search_web(q, brave_api_key=brave_api_key, num_results=3):
            url = result.get("url", "")
            if url not in seen_urls:
                seen_urls.add(url)
                all_results.append(result)

    if not all_results:
        return "No recent news found. Recommend SKIP if you lack sufficient context."

    # Format results
    parts: list[str] = []
    total_chars = 0
    for i, r in enumerate(all_results, 1):
        entry = f"[{i}] {r['title']}\n    {r['snippet']}\n    Source: {r['url']}"
        if total_chars + len(entry) > max_chars:
            break
        parts.append(entry)
        total_chars += len(entry)

    return "\n\n".join(parts)
