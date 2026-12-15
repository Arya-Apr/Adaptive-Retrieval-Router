"""Documentation sources, one MCP client per cloud, behind a hub that also tracks how each source is doing.

  * Azure  -> Microsoft Learn MCP server          https://learn.microsoft.com/api/mcp                    (public)
  * AWS    -> AWS Knowledge MCP server            https://knowledge-mcp.global.api.aws                   (public, no account)
  * Google -> Atlas GCP docs MCP server           gcp_docs_server.py, in-process                          (public docs, no key)
              (or, with GCP_DOCS_BACKEND=official, Google's Developer Knowledge MCP server, which needs the API enabled and a key)

Azure and AWS use the providers' own official servers. Google's official server answers 403 until its API is enabled in a billing-linked
Cloud project, so Atlas ships its own (gcp_docs_server.py) that reads Google's public documentation, and keeps the official one as an option.

Every client has the same contract: `search(query, sources, user_id) -> [SearchResult]` and `fetch(url) -> str`. Each uncached call opens a
fresh MCP session over the internet (1 to 3 s), so results are cached (searches CACHE_LEARN_TTL_S, pages CACHE_PAGE_TTL_S) and failures are
never cached. Only https URLs on the provider's own documentation hosts are ever returned or fetched.
"""
import asyncio
import hashlib
import json
import re
import time
from contextlib import asynccontextmanager
from urllib.parse import urlparse

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from .caching import AsyncCache, query_hash
from .config import settings
from .gcp_docs_server import SERVER_VERSION
from .models import SearchResult
from .providers import PROVIDERS, host_allowed


class DocsUnavailable(Exception):
    """A documentation source could not be reached or is not configured. `str(exc)` is safe to show to a user."""


class DocsClient:
    provider = ""
    endpoint = ""
    version = ""  # part of the answer-cache key for sources whose search logic ships with Atlas
    search_timeout, fetch_timeout = 18, 25
    max_hits = 10

    def __init__(self, cache: AsyncCache | None = None):
        self.cache = cache
        self._tools: dict[str, str] = {}  # logical tool name -> the name the server actually uses (resolved lazily)

    # ---- identity ------------------------------------------------------------------------------------------------------------
    @property
    def info(self):
        return PROVIDERS[self.provider]

    @property
    def source(self) -> str:
        return self.info.docs_source

    def configured(self) -> bool:
        return True

    def headers(self) -> dict | None:
        return None

    def not_configured_reason(self) -> str:
        return ""

    # ---- public contract -----------------------------------------------------------------------------------------------------
    async def search(self, query: str, sources: list[str], user_id: str = "") -> list[SearchResult]:
        if self.source not in sources:
            return []
        if not self.configured():
            raise DocsUnavailable(self.not_configured_reason())
        key = self.cache.key("learn", self.provider, self.version or "v0", "search", query_hash(query)) if self.cache and self.cache.enabled else None
        if key and (hit := await self.cache.get("learn", key)) is not None:
            return [SearchResult(**h) for h in hit["hits"]]
        hits = await self._search_remote(query)
        if key and hits:
            await self.cache.set("learn", key, {"hits": [h.model_dump() for h in hits]}, settings.cache_learn_ttl_s)
        return hits

    async def fetch(self, url: str) -> str:
        if not host_allowed(url, self.info.hosts):
            raise ValueError(f"only https pages on {', '.join(self.info.hosts)} can be fetched")
        if not self.configured():
            raise DocsUnavailable(self.not_configured_reason())
        key = self.cache.key("learn", self.provider, self.version or "v0", "page", hashlib.sha256(url.encode()).hexdigest()[:32]) if self.cache and self.cache.enabled else None
        if key and (hit := await self.cache.get("learn", key)) is not None:
            return hit["text"]
        text = await self._fetch_remote(url)
        if key and text.strip():
            await self.cache.set("learn", key, {"text": text}, settings.cache_page_ttl_s)
        return text

    # ---- MCP plumbing --------------------------------------------------------------------------------------------------------
    @asynccontextmanager
    async def _open(self):
        """A fresh, initialized MCP session with the provider's server."""
        async with streamablehttp_client(self.endpoint, headers=self.headers()) as (reader, writer, _):
            async with ClientSession(reader, writer) as session:
                await session.initialize()
                yield session

    async def _call(self, tool: str, args: dict, timeout: float):
        """One tool call on a fresh session. If the server renamed the tool, resolve the new name once and retry."""
        async with asyncio.timeout(timeout), self._open() as session:
            name = self._tools.get(tool, tool)
            result = await session.call_tool(name, args)
            if result.isError and tool not in self._tools:
                listed = await session.list_tools()
                match = next((t.name for t in listed.tools if t.name == tool or t.name.endswith(tool.split("___")[-1])), None)
                if match and match != name:
                    self._tools[tool] = match
                    result = await session.call_tool(match, args)
            if result.isError:
                raise ValueError(f"{tool} failed")
            return result

    @staticmethod
    def _text(result) -> str:
        return "\n".join(p.text for p in result.content if p.type == "text")

    async def _search_remote(self, query: str) -> list[SearchResult]:
        try:
            result = await self._call(*self._search_call(query), self.search_timeout)
            return self._parse_search(result, query)
        except DocsUnavailable:
            raise
        except Exception as exc:
            raise DocsUnavailable(f"{self.info.docs_label} could not be reached") from exc

    async def _fetch_remote(self, url: str) -> str:
        try:
            result = await self._call(*self._fetch_call(url), self.fetch_timeout)
            return self._parse_fetch(result)
        except DocsUnavailable:
            raise
        except Exception as exc:
            raise DocsUnavailable(f"{self.info.docs_label} page could not be fetched") from exc

    def _hit(self, url: str, title: str, snippet: str, rank: int, tool: str) -> SearchResult:
        return SearchResult(document_id=url, url=url, title=title.strip() or url, snippet=" ".join(snippet.split())[:480], source=self.source,
                            score=1 / (rank + 1), retrieval_method="mcp", metadata={"tool": tool, "provider": self.provider})

    def _finish(self, rows: list[SearchResult], saw_rows: bool) -> list[SearchResult]:
        if saw_rows and not rows:
            raise ValueError("Unrecognized citation format")
        return rows[:self.max_hits]


# ------------------------------------------------------------------------------------------------------------------- Azure
class LearnDocs(DocsClient):
    """Microsoft Learn."""
    provider = "azure"
    endpoint = "https://learn.microsoft.com/api/mcp"
    TOOL, FETCH_TOOL = "microsoft_docs_search", "microsoft_docs_fetch"

    def _search_call(self, query):
        return self.TOOL, {"query": query}

    def _parse_search(self, result, query=""):
        rows = []
        for part in result.content:
            if part.type == "text":
                payload = json.loads(part.text)
                rows.extend(payload if isinstance(payload, list) else payload.get("results", [payload]))
        hits = []
        for row in rows[:self.max_hits]:
            url = row.get("contentUrl") or row.get("url", "")
            if host_allowed(url, self.info.hosts):
                hits.append(self._hit(url, row["title"], row.get("content", ""), len(hits), self.TOOL))
        return self._finish(hits, bool(rows))

    def _fetch_call(self, url):
        return self.FETCH_TOOL, {"url": url}

    def _parse_fetch(self, result):
        return self._text(result)


# ------------------------------------------------------------------------------------------------------------------- AWS
class AwsDocs(DocsClient):
    """AWS Knowledge MCP server (documentation, blogs, What's New, regional availability). Public: no AWS account needed."""
    provider = "aws"
    endpoint = "https://knowledge-mcp.global.api.aws"
    TOOL, FETCH_TOOL = "aws___search_documentation", "aws___read_documentation"
    PAGE_CHARS = 12000

    def _search_call(self, query):
        from .nlp import current_focus  # the question's intent picks AWS's own topic filter (it recommends exactly one)
        topic = {"troubleshoot": "troubleshooting", "latest": "current_awareness", "reference": "reference_documentation"}.get(
            current_focus().intent if current_focus() else "")
        args = {"search_phrase": query, "limit": self.max_hits}
        if topic:
            args["topics"] = [topic]
        return self.TOOL, args

    @staticmethod
    def _result_list(result) -> list[dict]:
        text = DocsClient._text(result)
        payload = json.loads(text)
        inner = payload.get("content", payload)
        rows = inner.get("result", inner) if isinstance(inner, dict) else inner
        return rows if isinstance(rows, list) else []

    def _parse_search(self, result, query=""):
        rows = self._result_list(result)
        hits = []
        for row in rows:
            url = row.get("url", "")
            if host_allowed(url, self.info.hosts):
                hits.append(self._hit(url, row.get("title", ""), row.get("context", ""), len(hits), self.TOOL))
        hits.sort(key=lambda h: self._tier(h.url, query))  # stable: the server's order is kept within a tier
        hits = [h.model_copy(update={"score": 1 / (i + 1)}) for i, h in enumerate(hits)]
        return self._finish(hits, bool(rows))

    CODE_Q = re.compile(r"\b(boto3|botocore|sdk|cli|api|python|java|javascript|node|go|rust|[a-z]+_[a-z_]+|[A-Z][a-z]+[A-Z]\w+)\b")

    @classmethod
    def _tier(cls, url: str, query: str) -> int:
        """AWS search spans guides, SDK/CLI references, blogs and re:Post. A how-to or concept question is best served by the guide
        (tier 0); references and code-example catalogs come next, blogs and forum threads last. A code question promotes the references."""
        code = bool(cls.CODE_Q.search(query))
        if re.search(r"/about-aws/whats-new/|repost\.aws/knowledge-center/", url):  # AWS's own announcements and troubleshooting articles
            return 0
        if re.search(r"/blogs?/|repost\.aws|/whitepapers/|/prescriptive-guidance/", url):  # blogs, community questions
            return 3
        reference = re.search(r"/code-library/|/cli/|_code_examples|/sdk-for-|/APIReference/|/reference/|_example_|/cloudformation-resource", url)
        if reference:
            return 0 if code else 2
        return 0 if re.search(r"docs\.aws\.amazon\.com", url) else 1

    def _fetch_call(self, url):
        return self.FETCH_TOOL, {"requests": [{"url": url, "max_length": self.PAGE_CHARS}]}

    def _parse_fetch(self, result):
        rows = self._result_list(result)
        if not rows or rows[0].get("status") not in (None, "SUCCESS"):
            raise ValueError("fetch failed")
        text = rows[0].get("content", "")
        if text.startswith("Table of Contents:"):  # a page outline with character offsets: useless to a reader and it eats the page budget
            _, _, text = text.partition("\n\n")
        return text


# ------------------------------------------------------------------------------------------------------------------- Google Cloud
class GoogleDocs(DocsClient):
    """Google Developer Knowledge MCP server (Google Cloud, Firebase, Gemini API and other Google developer docs).
    The server requires credentials; an API key is sent in the X-Goog-Api-Key header (GOOGLE_DEVELOPER_KNOWLEDGE_API_KEY)."""
    provider = "gcp"
    endpoint = "https://developerknowledge.googleapis.com/mcp"
    TOOL, FETCH_TOOL = "search_documents", "get_documents"
    CLOUD_FIRST = ("cloud.google.com", "docs.cloud.google.com")

    def __init__(self, cache: AsyncCache | None = None, api_key: str | None = None):
        super().__init__(cache)
        self.api_key = settings.google_developer_knowledge_api_key if api_key is None else api_key

    def configured(self) -> bool:
        return bool(self.api_key)

    def not_configured_reason(self) -> str:
        return "Google Cloud documentation needs an API key: set GOOGLE_DEVELOPER_KNOWLEDGE_API_KEY (see the README)"

    def headers(self):
        return {"X-Goog-Api-Key": self.api_key} if self.api_key else None

    def _search_call(self, query):
        if not re.search(r"google|gcp|cloud", query, re.I):  # the corpus also holds Android, Firebase, Flutter...: anchor to the cloud
            query = f"Google Cloud {query}"
        return self.TOOL, {"query": query}

    @staticmethod
    def _payload(result):
        if getattr(result, "structuredContent", None):
            return result.structuredContent
        text = DocsClient._text(result)
        try:
            return json.loads(text)
        except ValueError:
            return text

    def _parse_search(self, result, query=""):
        payload = self._payload(result)
        rows = payload if isinstance(payload, list) else next((payload[k] for k in ("results", "chunks", "documentChunks", "document_chunks") if isinstance(payload, dict) and isinstance(payload.get(k), list)), [])
        grouped: dict[str, dict] = {}  # several chunks of one page become one hit
        for row in rows:
            parent = row.get("parent") or row.get("name") or ""
            url = row.get("uri") or ("https://" + parent.removeprefix("documents/") if parent else "")
            if not host_allowed(url, self.info.hosts):
                continue
            body = row.get("content", "")
            g = grouped.setdefault(url, {"title": "", "text": ""})
            if not g["title"] and (m := re.search(r"^#{1,3}\s+(.+)$", body, re.M)):
                g["title"] = m.group(1).strip()
            g["text"] = (g["text"] + " " + body).strip() if len(g["text"]) < 480 else g["text"]
        hits = []
        for url, g in grouped.items():
            title = g["title"] or urlparse(url).path.rstrip("/").rsplit("/", 1)[-1].replace("-", " ").replace("_", " ").title() or url
            hits.append(self._hit(url, title, re.sub(r"^#{1,6}\s+", "", g["text"], flags=re.M), len(hits), self.TOOL))
        hits.sort(key=lambda h: 0 if urlparse(h.url).hostname in self.CLOUD_FIRST else 1)  # stable: Cloud docs before Firebase, Gemini API...
        hits = [h.model_copy(update={"score": 1 / (i + 1)}) for i, h in enumerate(hits)]
        return self._finish(hits, bool(rows))

    def _fetch_call(self, url):
        u = urlparse(url)
        return self.FETCH_TOOL, {"names": [f"documents/{u.hostname}{u.path}"]}

    def _parse_fetch(self, result):
        payload = self._payload(result)
        if isinstance(payload, str):
            return payload
        docs = payload.get("documents", payload.get("results", [payload])) if isinstance(payload, dict) else payload
        return "\n\n".join(d.get("content", "") for d in docs if isinstance(d, dict))


class GcpDocs(DocsClient):
    """Google Cloud documentation through Atlas's own MCP server (gcp_docs_server.py). By default the server runs inside this process and
    is reached over an in-memory MCP transport (the real protocol, no network hop to the server); GCP_DOCS_ENDPOINT can point at a separately
    running one. The server itself reads cloud.google.com, so a search or page costs real requests to Google on a cold cache, then none."""
    provider = "gcp"
    BUILTIN = "builtin:atlas-gcp-docs"
    TOOL, FETCH_TOOL = "search_documents", "get_document"
    version = SERVER_VERSION
    search_timeout, fetch_timeout = 30, 30  # a cold product index is several requests to Google, then cached for hours

    def __init__(self, cache: AsyncCache | None = None, endpoint: str | None = None, server=None):
        super().__init__(cache)
        self.endpoint = (settings.gcp_docs_endpoint if endpoint is None else endpoint) or self.BUILTIN
        self._server = server  # a FastMCP server; tests pass one backed by a fake network

    @asynccontextmanager
    async def _open(self):
        if self.endpoint != self.BUILTIN:
            async with super()._open() as session:
                yield session
            return
        from mcp.shared.memory import create_connected_server_and_client_session
        from .gcp_docs_server import build_server
        if self._server is None:  # one server (and so one index and one cache) for the life of the process
            self._server = build_server()
        async with create_connected_server_and_client_session(self._server._mcp_server) as session:
            yield session

    def _search_call(self, query):
        return self.TOOL, {"query": query, "limit": self.max_hits}

    def _parse_search(self, result, query=""):
        payload = GoogleDocs._payload(result)
        rows = payload.get("results", []) if isinstance(payload, dict) else []
        hits = []
        for i, row in enumerate(rows):
            url = row.get("url", "")
            if host_allowed(url, self.info.hosts):
                hits.append(self._hit(url, row.get("title", ""), row.get("snippet", ""), i, self.TOOL))
        return self._finish(hits, bool(rows))

    def _fetch_call(self, url):
        return self.FETCH_TOOL, {"url": url}

    def _parse_fetch(self, result):
        payload = GoogleDocs._payload(result)
        return payload.get("content", "") if isinstance(payload, dict) else str(payload)


# ------------------------------------------------------------------------------------------------------------------- the hub
class _Health:
    """Rolling health of one source: a circuit breaker (3 consecutive failures -> skipped for 30 s) and a smoothed latency."""
    FAILS_TO_OPEN, COOLDOWN_S = 3, 30.0

    def __init__(self):
        self.ok = self.failed = self.consecutive = 0
        self.ewma_ms: float | None = None
        self.open_until = 0.0
        self.last_error = ""

    def record(self, ok: bool, ms: float, error: str = "") -> None:
        if ok:
            self.ok += 1
            self.consecutive = 0
            self.ewma_ms = ms if self.ewma_ms is None else 0.7 * self.ewma_ms + 0.3 * ms
        else:
            self.failed += 1
            self.consecutive += 1
            self.last_error = error[:160]
            if self.consecutive >= self.FAILS_TO_OPEN:
                self.open_until = time.monotonic() + self.COOLDOWN_S

    @property
    def healthy(self) -> bool:
        return time.monotonic() >= self.open_until


class DocsHub:
    """All documentation sources. Drop-in for a single client: `search(query, sources, user_id)` dispatches by source label and
    `fetch(url)` by host. It also keeps each source's health, which the smart router uses to decide where to look."""

    def __init__(self, clients: dict[str, DocsClient]):
        self.clients = clients
        self.health = {pid: _Health() for pid in clients}

    @classmethod
    def from_settings(cls, cache: AsyncCache | None = None) -> "DocsHub":
        gcp = GoogleDocs(cache) if settings.gcp_docs_backend == "official" else GcpDocs(cache)
        return cls({"azure": LearnDocs(cache), "aws": AwsDocs(cache), "gcp": gcp})

    def provider_ids(self) -> list[str]:
        return list(self.clients)

    def client_for_source(self, source: str) -> DocsClient | None:
        return next((c for c in self.clients.values() if c.source == source), None)

    def available(self, pid: str) -> bool:
        c = self.clients.get(pid)
        return bool(c and c.configured() and self.health[pid].healthy)

    def why_unavailable(self, pid: str) -> str:
        c = self.clients.get(pid)
        if c is None:
            return "no documentation source for this provider"
        if not c.configured():
            return c.not_configured_reason()
        h = self.health[pid]
        return "" if h.healthy else f"{c.info.docs_label} failed {h.consecutive} times in a row; skipped for a short while ({h.last_error})"

    async def search(self, query: str, sources: list[str], user_id: str = "") -> list[SearchResult]:
        """Search every requested source in parallel. If every one fails, raise; if only some fail, return the rest (the failure is in `health`)."""
        clients = [c for c in self.clients.values() if c.source in sources]
        if not clients:
            return []
        results = await asyncio.gather(*(self._timed(c, c.search(query, [c.source], user_id)) for c in clients), return_exceptions=True)
        hits = [h for r in results if not isinstance(r, BaseException) for h in r]
        errors = [r for r in results if isinstance(r, BaseException)]
        if errors and len(errors) == len(results):
            raise errors[0] if isinstance(errors[0], DocsUnavailable) else DocsUnavailable(str(errors[0]))
        return hits

    async def fetch(self, url: str) -> str:
        for c in self.clients.values():
            if host_allowed(url, c.info.hosts):
                return await self._timed(c, c.fetch(url))
        raise ValueError("that host is not a documentation source")

    async def _timed(self, client: DocsClient, coro):
        started = time.perf_counter()
        try:
            out = await coro
        except DocsUnavailable as exc:
            if client.configured():  # being unconfigured is a setting, not an outage: it does not trip the breaker
                self.health[client.provider].record(False, 0.0, str(exc))
            raise
        except Exception as exc:
            self.health[client.provider].record(False, 0.0, type(exc).__name__)
            raise
        self.health[client.provider].record(True, (time.perf_counter() - started) * 1000)
        return out

    def status(self) -> list[dict]:
        out = []
        for pid, c in self.clients.items():
            h = self.health[pid]
            out.append({"id": pid, "name": c.info.name, "short": c.info.short, "source": c.source, "label": c.info.docs_label, "endpoint": c.endpoint,
                        "configured": c.configured(), "healthy": h.healthy, "available": self.available(pid),
                        "avg_ms": None if h.ewma_ms is None else round(h.ewma_ms), "ok": h.ok, "failed": h.failed, "consecutive": h.consecutive,
                        "note": c.not_configured_reason() if not c.configured() else ("" if h.healthy else self.why_unavailable(pid))})
        return out

    def identity(self) -> str:
        """Part of the answer-cache key: enabling a source (adding the Google key) must not serve answers computed without it."""
        return "|".join(f"{pid}:{c.endpoint}:{int(c.configured())}:{c.version}" for pid, c in sorted(self.clients.items()))
