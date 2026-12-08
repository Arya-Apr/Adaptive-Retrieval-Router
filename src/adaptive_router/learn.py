import asyncio
import hashlib
import json
from urllib.parse import urlparse

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from .caching import AsyncCache, query_hash
from .config import settings
from .models import SearchResult

ENDPOINT = "https://learn.microsoft.com/api/mcp"
TOOL = "microsoft_docs_search"
FETCH_TOOL = "microsoft_docs_fetch"


class LearnUnavailable(Exception):
    pass


class Learn:
    """Microsoft Learn over MCP. Each uncached call opens a fresh MCP session over the internet (1 to 3 s), so results are cached:
    searches for CACHE_LEARN_TTL_S and pages for CACHE_PAGE_TTL_S. Failures are never cached."""

    def __init__(self, cache: AsyncCache | None = None):
        self.cache = cache

    async def search(self, query: str, sources: list[str], user_id: str):
        if "microsoft-learn" not in sources:
            return []
        key = self.cache.key("learn", "search", query_hash(query)) if self.cache and self.cache.enabled else None
        if key and (hit := await self.cache.get("learn", key)) is not None:
            return [SearchResult(**h) for h in hit["hits"]]
        hits = await self._search_remote(query)
        if key and hits:
            await self.cache.set("learn", key, {"hits": [h.model_dump() for h in hits]}, settings.cache_learn_ttl_s)
        return hits

    async def _search_remote(self, query: str):
        try:
            async with asyncio.timeout(18), streamablehttp_client(ENDPOINT) as (reader, writer, _):
                async with ClientSession(reader, writer) as session:
                    await session.initialize()
                    result = await session.call_tool(TOOL, {"query": query})  # a missing tool comes back as isError: no list_tools round trip
                    if result.isError:
                        raise ValueError("Search failed")
                    rows = []
                    for part in result.content:
                        if part.type == "text":
                            payload = json.loads(part.text)
                            rows.extend(payload if isinstance(payload, list) else payload.get("results", [payload]))
                    hits = []
                    for row in rows[:10]:
                        url = row.get("contentUrl") or row.get("url", "")
                        if urlparse(url).hostname == "learn.microsoft.com" and url.startswith("https://"):
                            hits.append(SearchResult(document_id=url, url=url, title=row["title"], snippet=row.get("content","")[:480],
                                source="microsoft-learn", score=1/(len(hits)+1), retrieval_method="mcp", metadata={"tool": TOOL}))
                    if rows and not hits:
                        raise ValueError("Unrecognized citation format")
                    return hits
        except Exception as exc:
            raise LearnUnavailable from exc

    async def fetch(self, url: str) -> str:
        """Fetch one Microsoft Learn page as markdown. Only https://learn.microsoft.com URLs are ever requested."""
        parsed = urlparse(url)
        if parsed.scheme != "https" or parsed.hostname != "learn.microsoft.com":
            raise ValueError("only https://learn.microsoft.com pages can be fetched")
        key = self.cache.key("learn", "page", hashlib.sha256(url.encode()).hexdigest()[:32]) if self.cache and self.cache.enabled else None
        if key and (hit := await self.cache.get("learn", key)) is not None:
            return hit["text"]
        text = await self._fetch_remote(url)
        if key and text.strip():
            await self.cache.set("learn", key, {"text": text}, settings.cache_page_ttl_s)
        return text

    async def _fetch_remote(self, url: str) -> str:
        try:
            async with asyncio.timeout(25), streamablehttp_client(ENDPOINT) as (reader, writer, _):
                async with ClientSession(reader, writer) as session:
                    await session.initialize()
                    result = await session.call_tool(FETCH_TOOL, {"url": url})
                    if result.isError:
                        raise ValueError("Fetch failed")
                    return "\n".join(part.text for part in result.content if part.type == "text")
        except Exception as exc:
            raise LearnUnavailable from exc
