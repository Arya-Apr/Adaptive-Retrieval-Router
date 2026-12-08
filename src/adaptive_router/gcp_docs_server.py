"""Atlas GCP docs: an MCP server that searches and reads Google Cloud's public documentation.

Why it exists: Google's own server (developerknowledge.googleapis.com/mcp) answers 403 until the API is enabled in a billing-linked Cloud
project. The documentation itself is public, so this server reads it directly from cloud.google.com, politely:

  * search_documents(query, product="", limit=8)   find pages. Google's site search is rendered by JavaScript, so instead each product's
                                                    navigation (its table of contents) is read and the page titles and addresses are ranked
                                                    against the query. The top pages also get a one-paragraph summary from their text.
  * get_document(url)                              the page as Markdown (every docs page is served as `<page>.md`)
  * list_products(query="")                        the ~170 Google Cloud products that have documentation

Good-citizen rules, all enforced in code (see tests/test_gcp_docs_server.py):
  * only https pages on cloud.google.com / docs.cloud.google.com are ever requested; redirects are followed by hand and only to those hosts
  * robots.txt is read and obeyed (longest matching rule wins, as Google documents it)
  * at most 4 requests at a time, an honest User-Agent, every response cached in memory (navigation 6 h, pages 1 h)
  * responses are size-capped; nothing is executed, only text is read

Run it on its own:  python -m adaptive_router.gcp_docs_server                 (stdio, for an MCP client such as Claude Desktop)
                    python -m adaptive_router.gcp_docs_server --http 8765     (streamable HTTP at http://127.0.0.1:8765/mcp)
Atlas itself uses it in-process, with no network hop between Atlas and the server.
"""
import argparse
import asyncio
import html
import logging
import math
import re
import time
from typing import Any, Awaitable, Callable
from urllib.parse import urljoin, urlsplit

from mcp.server.fastmcp import FastMCP

logging.getLogger("httpx").setLevel(logging.WARNING)  # one INFO line per page fetch is noise

SERVER_VERSION = "gcp-docs-2"  # part of Atlas's answer-cache key: bump it when search or ranking changes
BASE = "https://docs.cloud.google.com"  # the canonical host: cloud.google.com/<page> answers with a redirect here, so asking here halves the traffic
HOSTS = ("cloud.google.com", "docs.cloud.google.com")
USER_AGENT = "AtlasGcpDocs/1.0 (documentation search tool; obeys robots.txt; cached; +https://github.com/Arya-Apr/Adaptive-Retrieval-Router)"
NAV_TTL_S, PAGE_TTL_S, ROBOTS_TTL_S = 6 * 3600, 3600, 24 * 3600
MAX_BYTES = 5_000_000  # a response larger than this is refused
MAX_DOC_CHARS = 60_000  # get_document truncates here (and says so)
FALLBACK_DISALLOW = ("/console", "/landing/", "/walkthroughs/", "/log")  # used only if robots.txt cannot be read

# Roots on the catalogue page that are language reference trees or too generic to be a product match on their own.
# Products whose documentation lives outside a plain /<slug>/docs folder, so the catalogue regex misses them.
EXTRA_PRODUCTS = {"vertex-ai", "firestore"}
# Vertex AI was renamed and its landing page is a hub; its old guide URLs redirect to the new documentation tree, which has the full table of contents.
SEED_GUIDE = {"vertex-ai": "/vertex-ai/docs/start/introduction-unified-platform"}
NOT_PRODUCTS = {"cpp", "java", "go", "dotnet", "python", "nodejs", "php", "ruby", "apis", "code", "hub", "marketplace", "billing"}
AMBIGUOUS = {"run", "build", "deploy", "batch", "identity", "domains", "endpoints", "gemini", "firewall", "logging", "compute", "storage", "sql", "dns", "cdn", "iam", "kms"} | NOT_PRODUCTS
# What people call a service  ->  the product's documentation folder. Slugs that are not in the live catalogue are ignored.
ALIASES: list[tuple[str, str]] = [
    (r"pub ?/? ?sub", "pubsub"), (r"cloud storage|gcs|buckets?", "storage"), (r"big ?query", "bigquery"), (r"cloud functions?", "functions"),
    (r"cloud run", "run"), (r"\bgke\b|kubernetes engine|google kubernetes", "kubernetes-engine"), (r"compute engine|\bgce\b", "compute"),
    (r"cloud sql", "sql"), (r"spanner", "spanner"), (r"firestore", "firestore"), (r"big ?table", "bigtable"), (r"secret manager", "secret-manager"),
    (r"vertex", "vertex-ai"), (r"cloud monitoring|stackdriver", "monitoring"), (r"cloud logging", "logging"), (r"cloud dns", "dns"),
    (r"cloud cdn", "cdn"), (r"cloud workflows?|\bworkflows\b", "workflows"), (r"\biam\b", "iam"), (r"cloud tasks", "tasks"),
    (r"app engine", "appengine"), (r"dataflow", "dataflow"), (r"dataproc", "dataproc"), (r"memorystore", "memorystore"), (r"eventarc", "eventarc"),
    (r"cloud kms|key management", "kms"), (r"load balanc", "load-balancing"), (r"artifact registry", "artifact-registry"),
    (r"cloud build", "build"), (r"cloud deploy", "deploy"), (r"composer", "composer"), (r"cloud scheduler|scheduler", "scheduler"),
    (r"cloud armor", "armor"), (r"alloydb", "alloydb"), (r"datastore", "datastore"), (r"apigee", "apigee"), (r"api gateway", "api-gateway"),
]
SYNONYMS = {"send": ["publish"], "receive": ["pull", "subscribe"], "message": ["publish"], "upload": ["write"],
            "download": ["read"], "make": ["create"], "delete": ["remove"], "rotate": ["rotation"], "autoscale": ["autoscaling"], "run": ["deploy"],
            "permission": ["access control", "iam"], "secret": ["secrets"], "schedule": ["cron"], "retry": ["retries"]}
SYNONYM_STEMS: dict[str, list[str]] = {}  # SYNONYMS keyed by stem, filled below once stem() exists
POPULAR = ["compute", "storage", "run", "kubernetes-engine", "iam", "sql"]  # searched when a query names no product
STOP = set("a an and are as at be by can do does for from how i in is it my of on or that the this to use using what when where which why with you your "
           "google cloud gcp service services guide docs documentation tutorial quickstart "
           "equivalent alternative similar compare comparison versus vs difference different between explain tell show please".split())


def stem(w: str) -> str:
    """A crude stem, applied identically to queries and titles so that only consistency matters: policies/policy, schedules/schedule,
    creating/created/create, signed/signing/sign all meet."""
    if w in ("postgres", "postgresql"):
        return "postgres"
    if len(w) > 5 and w.endswith("ies"):
        w = w[:-3] + "y"
    elif w.endswith(("sses", "shes", "ches", "xes", "zes")):
        w = w[:-2]
    elif len(w) > 6 and w.endswith("ing"):
        w = w[:-3]
    elif len(w) > 5 and w.endswith("ed"):
        w = w[:-2]
    elif len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")):
        w = w[:-1]
    if len(w) > 4 and w.endswith("e"):
        w = w[:-1]
    return w


SYNONYM_STEMS.update({stem(k): v for k, v in SYNONYMS.items()})


def tokens(text: str) -> list[str]:
    """Lower-case stemmed words, stop words removed."""
    return [stem(w) for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOP]


# ------------------------------------------------------------------------------------------------------------------- safe fetching
def normalize_page_url(url: str) -> str:
    """The one place that decides what may be fetched. Raises ValueError for anything that is not a plain https docs page."""
    if not isinstance(url, str) or len(url) > 400:
        raise ValueError("a page address is required")
    u = urlsplit(url.strip())
    if u.scheme != "https" or u.hostname not in HOSTS or u.username or u.password or (u.port not in (None, 443)):
        raise ValueError("only https pages on cloud.google.com or docs.cloud.google.com can be read")
    path = re.sub(r"/{2,}", "/", u.path)
    if ".." in path.split("/") or not path.startswith("/"):
        raise ValueError("that path is not allowed")
    path = path.removesuffix(".md").rstrip("/") or "/"
    return f"{BASE}{path}"


class Robots:
    """robots.txt for `User-agent: *`: Allow/Disallow with `*` and `$`, the longest matching rule wins (an Allow wins a tie)."""

    def __init__(self, text: str | None):
        self.rules: list[tuple[bool, re.Pattern, int]] = []
        if text is None:
            for p in FALLBACK_DISALLOW:
                self._add(False, p)
            return
        applies = False
        seen_rule = False
        for raw in text.splitlines():
            line = raw.split("#", 1)[0].strip()
            if ":" not in line:
                continue
            key, _, value = (s.strip() for s in line.partition(":"))
            key = key.lower()
            if key == "user-agent":
                if seen_rule:
                    applies, seen_rule = False, False
                applies = applies or value == "*"
            elif key in ("allow", "disallow"):
                seen_rule = True
                if applies and value:
                    self._add(key == "allow", value)

    def _add(self, allow: bool, pattern: str) -> None:
        rx = re.escape(pattern).replace(r"\*", ".*")
        rx = rx[:-2] + "$" if rx.endswith(r"\$") else rx
        self.rules.append((allow, re.compile(rx), len(pattern)))

    def allowed(self, path: str) -> bool:
        best: tuple[int, bool] | None = None
        for allow, rx, length in self.rules:
            if rx.match(path) and (best is None or length > best[0] or (length == best[0] and allow)):
                best = (length, allow)
        return True if best is None else best[1]


Getter = Callable[[str], Awaitable[tuple[int, str, str]]]  # url -> (status, final url, text)


async def http_get(url: str) -> tuple[int, str, str]:
    """GET with manual redirects (max 4, only to the docs hosts) and a size cap."""
    import httpx
    async with httpx.AsyncClient(headers={"User-Agent": USER_AGENT, "Accept": "text/html,*/*;q=0.5"}, timeout=20, follow_redirects=False) as c:
        for _ in range(5):
            r = await c.get(url)
            if r.status_code in (301, 302, 303, 307, 308) and (loc := r.headers.get("location")):
                url = urljoin(url, loc)
                u = urlsplit(url)
                if u.scheme != "https" or u.hostname not in HOSTS:
                    raise ValueError("redirected away from the documentation hosts")
                continue
            if len(r.content) > MAX_BYTES:
                raise ValueError("response too large")
            return r.status_code, url, r.text
    raise ValueError("too many redirects")


class GcpDocsIndex:
    def __init__(self, getter: Getter | None = None, clock: Callable[[], float] = time.monotonic):
        self._get = getter or http_get
        self._clock = clock
        self._cache: dict[str, tuple[float, Any]] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._sem = asyncio.Semaphore(4)
        self.requests = 0  # real network fetches, for tests and for the curious

    # ---- cached, polite fetching --------------------------------------------------------------------------------------------
    async def _cached(self, key: str, ttl: float, make: Callable[[], Awaitable[Any]]) -> Any:
        hit = self._cache.get(key)
        if hit and hit[0] > self._clock():
            return hit[1]
        async with self._locks.setdefault(key, asyncio.Lock()):  # concurrent callers share one fetch
            hit = self._cache.get(key)
            if hit and hit[0] > self._clock():
                return hit[1]
            value = await make()
            self._cache[key] = (self._clock() + ttl, value)
            return value

    async def _fetch(self, url: str) -> tuple[int, str, str]:
        async with self._sem:
            self.requests += 1
            return await self._get(url)

    async def _robots(self) -> Robots:
        async def make():
            try:
                status, _, text = await self._fetch(f"{BASE}/robots.txt")
                return Robots(text if status == 200 else None)
            except Exception:
                return Robots(None)
        return await self._cached("robots", ROBOTS_TTL_S, make)

    async def _page(self, canonical: str, suffix: str = "") -> tuple[int, str]:
        """Fetch one allowed page (or its `.md`), obeying robots.txt. Failures are not cached."""
        path = urlsplit(canonical).path
        if not (await self._robots()).allowed(path):
            raise ValueError("robots.txt asks crawlers not to fetch that page")

        async def make():
            status, final, text = await self._fetch(canonical + suffix)
            if status >= 500:
                raise ValueError(f"the documentation site answered {status}")
            if suffix == ".md" and text.lstrip()[:15].lower().startswith(("<!doctype", "<html")):
                return 404, ""  # a landing page has no Markdown twin: the site answers with HTML, which is not a page we can read
            return status, text
        return await self._cached(f"page:{canonical}{suffix}", PAGE_TTL_S, make)

    # ---- products -----------------------------------------------------------------------------------------------------------
    async def products(self) -> list[str]:
        async def make():
            status, _, text = await self._fetch(f"{BASE}/docs")
            if status != 200:
                raise ValueError(f"the product catalogue answered {status}")
            slugs = sorted(set(re.findall(r'href="(?:https://(?:docs\.)?cloud\.google\.com)?/([a-z0-9][a-z0-9-]*)/docs(?:/overview)?/?"', text)))
            if not slugs:
                raise ValueError("the product catalogue could not be read")
            return sorted({s for s in slugs if s not in NOT_PRODUCTS} | EXTRA_PRODUCTS)
        return await self._cached("products", NAV_TTL_S, make)

    async def list_products(self, query: str = "") -> list[dict]:
        slugs = await self.products()
        q = set(tokens(query))
        rows = [{"product": s, "name": s.replace("-", " "), "docs": f"{BASE}/{s}/docs"} for s in slugs]
        return [r for r in rows if not q or q & set(tokens(r["name"]))]

    async def resolve_products(self, query: str, product: str = "", limit: int = 3) -> tuple[list[str], str, bool]:
        """Which product folders to read for this query, the query with the product's own name removed, and whether a product was actually named."""
        slugs = set(await self.products())
        if product:
            p = product.strip().lower().replace(" ", "-")
            if p not in slugs:
                raise ValueError(f"unknown product '{product}': call list_products to see the choices")
            return [p], query, True
        found: list[str] = []
        rest = query
        low = query.lower()
        for pattern, slug in ALIASES:
            if slug in slugs and slug not in found and (m := re.search(pattern, low)):
                found.append(slug)
                rest = re.sub(pattern, " ", rest, flags=re.I)
        qtoks = set(re.findall(r"[a-z0-9]+", low))
        for s in sorted(slugs - set(found)):
            parts = s.split("-")
            if s not in AMBIGUOUS and all(p in qtoks for p in parts):
                found.append(s)
        return (found[:limit] or POPULAR_AVAILABLE(slugs)), rest, bool(found)

    # ---- navigation ---------------------------------------------------------------------------------------------------------
    NAV_SKIP_TITLES = {"guides", "reference", "samples", "resources", "support", "contact us", "filter", "overview"}

    @staticmethod
    def _anchors(html_text: str) -> list[tuple[str, str]]:
        """(path, visible title) of every root-relative link in the page's `devsite-book-nav` block."""
        m = re.search(r"<devsite-book-nav.*?</devsite-book-nav>", html_text, re.S)
        if not m:
            return []
        out = []
        for href, label in re.findall(r'<a[^>]*\bhref="(/[^"#?]*)"[^>]*>(.*?)</a>', m.group(0), re.S):
            out.append((re.sub(r"/{2,}", "/", href).rstrip("/") or "/", " ".join(html.unescape(re.sub(r"<[^>]+>", " ", label)).split())))
        return out

    @classmethod
    def _toc_links(cls, html_text: str, final_url: str) -> list[dict]:
        """The anchors that stay inside the product's own folder (the site-wide product menu is dropped), tab links removed."""
        seg = urlsplit(final_url).path.strip("/").split("/", 1)[0]
        out, seen = [], set()
        for path, title in cls._anchors(html_text):
            if (not path.startswith(f"/{seg}/") or not title or len(title) > 160 or path in seen or title.lower() in cls.NAV_SKIP_TITLES
                    or re.search(r"\.(png|jpe?g|svg|gif|pdf|zip|xml|json|css|js)$", path)):
                continue
            seen.add(path)
            out.append({"title": title, "url": BASE + path, "path": path})
        return out

    async def _toc_from(self, path: str, depth: int = 0) -> list[dict]:
        """The table of contents reachable from one page: its own if it has one, else (up to two levels) via its "Guides" tab."""
        status, final, text = await self._fetch(BASE + path)
        if status != 200:
            return []
        toc = self._toc_links(text, final)
        if len(toc) >= 8 or depth >= 2:
            return toc
        seg = urlsplit(final).path.strip("/").split("/", 1)[0]
        here = urlsplit(final).path.rstrip("/")
        guide = next((g for g, title in self._anchors(text) if title.lower() == "guides" and g.startswith(f"/{seg}/") and g != here), None)
        if guide:
            deeper = await self._toc_from(guide, depth + 1)
            merged = {e["path"]: e for e in deeper}
            for e in toc:
                merged.setdefault(e["path"], e)
            return list(merged.values())
        return toc

    async def navigation(self, product: str) -> list[dict]:
        """Every page the product's table of contents links to: [{title, url, path}], in the order the site lists them.
        A landing page (`/<product>/docs`) carries only the site-wide menu and a few tab links; the real table of contents is on a guide page,
        which the landing page's "Guides" tab points at. A hub (Cloud SQL: MySQL / PostgreSQL / SQL Server) has no such tab, so its own
        top-level links are followed instead and merged."""
        async def make():
            if product in SEED_GUIDE:
                out = await self._toc_from(SEED_GUIDE[product])
            else:
                status, final, text = await self._fetch(f"{BASE}/{product}/docs")
                if status != 200:
                    raise ValueError(f"{product} documentation answered {status}")
                seg = urlsplit(final).path.strip("/").split("/", 1)[0]
                landing = {e["path"]: e for e in self._toc_links(text, final)}
                guide = next((g for g, title in self._anchors(text) if title.lower() == "guides" and g.startswith(f"/{seg}/")), None)
                candidates = [guide] if guide else []
                if not guide or len(landing) < 8:
                    skip = re.compile(r"/(apis|samples|resources|release-notes|pricing|quotas|support|reference)(/|$)|\.md")
                    body = [b.rstrip("/") for b in dict.fromkeys(re.findall(r'href="(/%s/[^"#?]+)"' % re.escape(seg), text)) if not skip.search(b)]
                    own = urlsplit(final).path.rstrip("/")
                    candidates += [b for b in sorted(body, key=lambda b: b.count("/")) if b not in candidates and b != own][:4]
                merged = dict(landing)
                for toc in await asyncio.gather(*(self._toc_from(c, 1) for c in candidates)):
                    for e in toc:
                        merged.setdefault(e["path"], e)
                out = list(merged.values())
            if not out:
                raise ValueError(f"no pages found in the {product} navigation")
            return out
        return await self._cached(f"nav:{product}", NAV_TTL_S, make)

    # ---- search -------------------------------------------------------------------------------------------------------------
    @staticmethod
    def rank(entries: list[dict], query: str) -> list[tuple[float, dict]]:
        q = tokens(query)
        if not q or not entries:
            return []
        weight = {t: 1.0 for t in q}
        for t in list(weight):  # what people say -> what Google's page titles say; a literal match always counts more
            for syn in SYNONYM_STEMS.get(t, ()):
                for st in tokens(syn):
                    weight.setdefault(st, 0.6)
        prepared = [(e, set(tokens(e["title"])), set(tokens(e["path"].replace("-", " ").replace("_", " ").replace("/", " "))), tokens(e["title"])) for e in entries]
        n = len(prepared)
        df = {t: sum(1 for _, tt, pt, _ in prepared if t in tt or t in pt) for t in weight}
        idf = {t: math.log(1 + n / (1 + df[t])) for t in df}
        bigrams = {(a, b) for a, b in zip(q, q[1:])}
        scored = []
        for order, (e, tt, pt, seq) in enumerate(prepared):
            s = sum(weight[t] * idf[t] * (3.0 if t in tt else 2.0 if t in pt else 0.0) for t in weight)
            if s <= 0:
                continue
            s += sum(1.5 * min(idf[a], idf[b]) for a, b in zip(seq, seq[1:]) if (a, b) in bigrams)  # the words appear next to each other in the title
            s /= max(len(seq), 1) ** 0.3  # concise titles beat long ones that merely contain the words
            if "/lite/" in e["path"]:
                s *= 0.4  # Pub/Sub Lite and similar retired sibling products should not outrank the current one
            scored.append((s - order * 1e-6, e))  # stable: earlier navigation entries first
        scored.sort(key=lambda x: -x[0])
        return scored

    async def search(self, query: str, product: str = "", limit: int = 8, snippets: bool = True) -> dict:
        query = " ".join(str(query).split())[:300]
        if not query:
            raise ValueError("a query is required")
        limit = max(1, min(int(limit), 15))
        slugs, rest, named = await self.resolve_products(query, product)
        navs = await asyncio.gather(*(self.navigation(s) for s in slugs), return_exceptions=True)
        if all(isinstance(n, BaseException) for n in navs):
            raise ValueError(f"could not read the documentation index: {navs[0]}")
        pool = []
        for slug, nav in zip(slugs, navs):
            if isinstance(nav, BaseException):
                continue
            ranked = self.rank(nav, rest) if tokens(rest) else []
            if not ranked:  # the words left after removing the product's name matched no title: try the whole question
                ranked = self.rank(nav, query)
            if not ranked and named:  # "what is the Secret Manager equivalent?": the product's own first pages (its overview) are the answer
                ranked = [(0.2 / (1 + i), e) for i, e in enumerate(nav[:3])]
            pool += [(s / (1 + 0.15 * slugs.index(slug)), slug, e) for s, e in ranked[:limit]]  # products named first count a little more
        pool.sort(key=lambda x: -x[0])
        top = pool[:limit]
        rows = [{"title": e["title"], "url": e["url"], "product": slug, "snippet": "", "score": round(s, 3)} for s, slug, e in top]
        if snippets and rows:
            texts = await asyncio.gather(*(self._summary(r["url"]) for r in rows[:3]), return_exceptions=True)
            for r, t in zip(rows[:3], texts):
                if isinstance(t, str):
                    r["snippet"] = t
        return {"query": query, "products": slugs, "results": rows}

    async def _summary(self, url: str) -> str:
        status, text = await self._page(url, ".md")
        return first_paragraph(text) if status == 200 else ""

    # ---- read a page --------------------------------------------------------------------------------------------------------
    async def document(self, url: str) -> dict:
        canonical = normalize_page_url(url)
        status, text = await self._page(canonical, ".md")
        if status == 404:
            raise ValueError("no such documentation page, or it has no readable Markdown version")
        if status != 200 or not text.strip():
            raise ValueError(f"the page could not be read (status {status})")
        title = (re.search(r"^#\s+(.+)$", text, re.M) or [None, ""])[1].strip() or canonical.rsplit("/", 1)[-1].replace("-", " ").title()
        truncated = len(text) > MAX_DOC_CHARS
        return {"url": canonical, "title": title, "content": text[:MAX_DOC_CHARS], "truncated": truncated}


def POPULAR_AVAILABLE(slugs: set[str]) -> list[str]:
    return [s for s in POPULAR if s in slugs]


def first_paragraph(markdown: str, limit: int = 320) -> str:
    """The first real sentence-bearing paragraph: skips headings, admonitions, tables, code and bare links."""
    para: list[str] = []
    in_code = False
    for line in markdown.splitlines() + [""]:
        s = line.strip()
        if s.startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        if not s or s.startswith(("#", ">", "|", "[!", "![", "- [", "<")):
            if para:
                text = " ".join(para)
                if len(text) >= 40:
                    return re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)[:limit]
                para = []
            continue
        para.append(s)
    return ""


# ------------------------------------------------------------------------------------------------------------------- the MCP server
def build_server(index: GcpDocsIndex | None = None, **settings: Any) -> FastMCP:
    idx = index or GcpDocsIndex()
    mcp = FastMCP("atlas-gcp-docs", instructions=(
        "Search and read Google Cloud's public documentation. Start with search_documents (name the product in the query, or pass product), "
        "then call get_document with a result's url to read the full page as Markdown. Only cloud.google.com documentation is reachable."), **settings)

    @mcp.tool()
    async def search_documents(query: str, product: str = "", limit: int = 8) -> dict[str, Any]:
        """Find Google Cloud documentation pages. `product` is optional (a docs folder such as "pubsub" or "kubernetes-engine"; see list_products);
        without it the product is guessed from the query. Returns results [{title, url, product, snippet}]."""
        return await idx.search(query, product, limit)

    @mcp.tool()
    async def get_document(url: str) -> dict[str, Any]:
        """Read one Google Cloud documentation page (an https://cloud.google.com/... address) as Markdown."""
        return await idx.document(url)

    @mcp.tool()
    async def list_products(query: str = "") -> dict[str, Any]:
        """List Google Cloud products that have documentation, optionally filtered by words in the name."""
        return {"products": await idx.list_products(query)}

    return mcp


def main() -> None:
    ap = argparse.ArgumentParser(description="Atlas GCP docs MCP server")
    ap.add_argument("--http", type=int, metavar="PORT", help="serve streamable HTTP on 127.0.0.1:PORT/mcp instead of stdio")
    args = ap.parse_args()
    if args.http:
        build_server(port=args.http, host="127.0.0.1").run(transport="streamable-http")
    else:
        build_server().run()


if __name__ == "__main__":
    main()
