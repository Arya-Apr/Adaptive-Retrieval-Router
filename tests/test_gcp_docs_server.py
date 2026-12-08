"""The Atlas GCP docs MCP server and its client: offline, against a fake copy of the parts of Google's site the server reads."""
import asyncio
import re
from pathlib import Path

import httpx
import pytest
from mcp.shared.memory import create_connected_server_and_client_session

from adaptive_router import gcp_docs_server as g
from adaptive_router.config import settings
from adaptive_router.docs import DocsHub, DocsUnavailable, GcpDocs, GoogleDocs

ROOT = Path(__file__).resolve().parent.parent
B = g.BASE


def nav(*links: tuple[str, str], menu: bool = True) -> str:
    """A page with the site-wide product menu plus the given (path, title) links in `devsite-book-nav`."""
    menu_links = '<a href="/python/docs">Python</a><a href="/deploy/docs">Cloud Deploy</a><a href="/">Home</a>' if menu else ""
    own = "".join(f'<a href="{p}" class="x"><span>{t}</span></a>' for p, t in links)
    return f"<html><devsite-book-nav scrollbars>{menu_links}{own}</devsite-book-nav></html>"


CATALOGUE = ('<a href="/pubsub/docs">Pub/Sub</a><a href="https://docs.cloud.google.com/bigquery/docs/overview">BigQuery</a><a href="/sql/docs">Cloud SQL</a>'
             '<a href="/python/docs">Python</a><a href="/secret-manager/docs/">Secret Manager</a><a href="/run/docs">Cloud Run</a><a href="/compute/docs">Compute</a>')
PUBSUB_GUIDE = [("/pubsub/docs/overview", "Product overview"), ("/pubsub/docs/publish-message-overview", "Publish message overview"),
                ("/pubsub/docs/pull", "Pull subscriptions"), ("/pubsub/docs/subscription-message-retention", "Message retention"),
                ("/pubsub/docs/encryption", "Configure message encryption"), ("/pubsub/docs/push", "Push subscriptions"),
                ("/pubsub/docs/access-control", "Access control with IAM"), ("/pubsub/docs/dead-letter-topics", "Dead-letter topics"),
                ("/pubsub/docs/apis", "Reference"), ("/pubsub/docs/overview", "Guides")]
PULL_MD = "# Pull subscriptions\n\n> [!NOTE]\n> **Note:** skip me\n\n```sh\ngcloud pubsub\n```\n\nIn a pull subscription, a subscriber client requests messages from the Pub/Sub server.\n\n## Details\nmore"
SECRET_GUIDE = [("/secret-manager/docs/overview", "Overview of Secret Manager"), ("/secret-manager/docs/secret-rotation", "Create and manage rotation schedules"),
                ("/secret-manager/docs/creating-and-accessing-secrets", "Create a secret"), ("/secret-manager/docs/access-control", "Access control"),
                ("/secret-manager/docs/edit-secrets", "Edit a secret"), ("/secret-manager/docs/delete-secrets", "Delete a secret"),
                ("/secret-manager/docs/versions", "Secret versions"), ("/secret-manager/docs/regional-secrets", "Regional secrets")]


class Fake:
    """url -> (status, final url, text). Records every request; anything unknown is a 404."""

    def __init__(self, pages: dict[str, tuple]):
        self.pages = pages
        self.calls: list[str] = []

    async def __call__(self, url: str):
        self.calls.append(url)
        await asyncio.sleep(0)
        if url in self.pages:
            st, text = self.pages[url][:2]
            return st, url, text
        return 404, url, ""


def site(**extra) -> Fake:
    pages = {
        f"{B}/robots.txt": (200, "User-agent: *\nDisallow: /secret-manager/docs/versions\nDisallow: /*?*authuser=\nAllow: /pubsub/\n"),
        f"{B}/docs": (200, CATALOGUE),
        f"{B}/pubsub/docs": (200, nav(("/pubsub/docs", "Overview"), ("/pubsub/docs/overview", "Guides"), ("/pubsub/docs/apis", "Reference"))),
        f"{B}/pubsub/docs/overview": (200, nav(*PUBSUB_GUIDE)),
        f"{B}/pubsub/docs/pull.md": (200, PULL_MD),
        f"{B}/pubsub/docs/publish-message-overview.md": (200, "To publish a message with Pub/Sub, a publisher application creates and sends messages to a topic.\n"),
        f"{B}/pubsub/docs/encryption.md": (200, "<!doctype html><html>a landing page has no markdown twin</html>"),
        f"{B}/compute/docs": (200, nav(("/compute/docs", "Overview"), ("/compute/docs/overview", "Guides"))),
        f"{B}/compute/docs/overview": (200, nav(*[(f"/compute/docs/{n}", t) for n, t in [("instances", "Create a VM instance"), ("disks", "Persistent disks"), ("images", "Images"), ("ssh", "Connect with SSH"),
                                                                                 ("snapshots", "Snapshots"), ("networks", "Networking"), ("gpus", "GPUs"), ("migrate", "Migrate VMs")]])),
        f"{B}/run/docs": (200, nav(("/run/docs", "Overview"), ("/run/docs/overview", "Guides"))),
        f"{B}/run/docs/overview": (200, nav(*[(f"/run/docs/{n}", t) for n, t in [("deploy", "Deploy a service"), ("env", "Environment variables"), ("jobs", "Run jobs"), ("domains", "Custom domains"),
                                                                           ("scaling", "Autoscaling"), ("secrets", "Use secrets"), ("logs", "Logs"), ("vpc", "VPC access")]])),
        f"{B}/secret-manager/docs": (200, nav(("/secret-manager/docs", "Overview"), ("/secret-manager/docs/overview", "Guides"))),
        f"{B}/secret-manager/docs/overview": (200, nav(*SECRET_GUIDE)),
        f"{B}/secret-manager/docs/secret-rotation.md": (200, "# Rotation\n\nSecret Manager lets you schedule periodic rotations of your secrets.\n"),
    }
    pages.update(extra)
    return Fake(pages)


def index(fake: Fake | None = None) -> tuple[g.GcpDocsIndex, Fake]:
    fake = fake or site()
    return g.GcpDocsIndex(fake), fake


# ------------------------------------------------------------------------------------------------------------------- what may be fetched
@pytest.mark.parametrize("url,canonical", [
    ("https://cloud.google.com/pubsub/docs/pull", f"{B}/pubsub/docs/pull"),
    ("https://docs.cloud.google.com/pubsub/docs/pull/", f"{B}/pubsub/docs/pull"),
    ("https://docs.cloud.google.com/pubsub/docs/pull.md", f"{B}/pubsub/docs/pull"),
    ("https://cloud.google.com/pubsub/docs/pull?hl=de#x", f"{B}/pubsub/docs/pull"),
    ("https://cloud.google.com:443/pubsub//docs/pull", f"{B}/pubsub/docs/pull"),
])
def test_page_addresses_are_normalised(url, canonical):
    assert g.normalize_page_url(url) == canonical


@pytest.mark.parametrize("url", [
    "http://cloud.google.com/x", "https://evil.com/x", "https://cloud.google.com.evil.com/x", "https://evilcloud.google.com/x",
    "https://user@cloud.google.com/x", "https://cloud.google.com:8443/x", "file:///etc/passwd", "ftp://cloud.google.com/x",
    "https://cloud.google.com/../etc", "//cloud.google.com/x", "", "x" * 500, None, 5,
])
def test_anything_that_is_not_a_plain_https_docs_page_is_refused(url):
    with pytest.raises(ValueError):
        g.normalize_page_url(url)


def test_robots_longest_rule_wins_and_wildcards_work():
    r = g.Robots("User-agent: Googlebot\nDisallow: /\n\nUser-agent: *\nDisallow: /*?*authuser=\nDisallow: /cpp/docs/reference/*\nAllow: /cpp/docs/reference/\n"
                 "Allow: /cpp/docs/reference/*/latest/\nDisallow: /walkthroughs/ # trailing comment\nDisallow: /private$\n")
    assert r.allowed("/pubsub/docs/pull")
    assert not r.allowed("/pubsub/docs?x=1&authuser=2")
    assert not r.allowed("/walkthroughs/anything")
    assert not r.allowed("/cpp/docs/reference/video/2.33.0/Class")
    assert r.allowed("/cpp/docs/reference/video/latest/")  # the longer Allow beats the shorter Disallow
    assert not r.allowed("/private") and r.allowed("/private/ok")  # `$` anchors the rule
    assert r.allowed("/googlebot-only")  # the Googlebot group does not apply to us


def test_an_unreadable_robots_file_falls_back_to_conservative_defaults():
    r = g.Robots(None)
    assert not r.allowed("/console/x") and not r.allowed("/walkthroughs/x") and r.allowed("/pubsub/docs/pull")


async def test_pages_robots_disallows_are_never_fetched():
    idx, fake = index()
    with pytest.raises(ValueError, match="robots"):
        await idx.document(f"{B}/secret-manager/docs/versions")
    assert not any("versions" in c for c in fake.calls)


async def test_redirects_are_followed_only_to_the_docs_hosts(monkeypatch):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if request.url.path == "/ok":
            return httpx.Response(301, headers={"location": "https://docs.cloud.google.com/final"})
        if request.url.path == "/final":
            return httpx.Response(200, text="done")
        return httpx.Response(302, headers={"location": "https://evil.example/steal"})

    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    assert await g.http_get("https://cloud.google.com/ok") == (200, "https://docs.cloud.google.com/final", "done")
    with pytest.raises(ValueError, match="redirected away"):
        await g.http_get("https://cloud.google.com/bad")
    assert not any("evil" in u for u in seen)  # the foreign address was never requested


async def test_oversized_responses_are_refused(monkeypatch):
    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"x" * (g.MAX_BYTES + 1))), **kw))
    with pytest.raises(ValueError, match="too large"):
        await g.http_get("https://cloud.google.com/big")


# ------------------------------------------------------------------------------------------------------------------- products and navigation
async def test_products_come_from_the_catalogue_without_language_trees():
    idx, _ = index()
    products = await idx.products()
    assert {"pubsub", "bigquery", "sql", "secret-manager", "run", "compute"} <= set(products)
    assert "python" not in products and {"vertex-ai", "firestore"} <= set(products)  # the odd-folder products are added by hand
    assert [p["product"] for p in await idx.list_products("pub sub")] == []  # "pub"/"sub" are not words in the slug "pubsub"
    assert [p["product"] for p in await idx.list_products("secret")] == ["secret-manager"]


async def test_navigation_keeps_only_the_products_own_pages_and_drops_tabs():
    idx, _ = index()
    entries = await idx.navigation("pubsub")
    paths = [e["path"] for e in entries]
    assert "/pubsub/docs/publish-message-overview" in paths
    assert not any(p.startswith(("/python", "/deploy")) for p in paths)  # the site-wide product menu
    titles = {e["title"].lower() for e in entries}
    assert not titles & {"guides", "reference", "overview"}  # tab links
    assert all(e["url"].startswith(B + "/pubsub/") for e in entries)
    assert len(paths) == len(set(paths))


async def test_a_hub_product_without_a_guides_tab_is_built_from_its_top_level_links():
    sql_flavours = {f"/sql/docs/{f}": nav(*[(f"/sql/docs/{f}/{p}", t) for p, t in [("create-instance", "Create instances"), ("connect", "Connect to an instance"),
                                           ("backups", "Backups"), ("replicas", "Read replicas"), ("flags", "Database flags"), ("users", "Users"),
                                           ("ha", "High availability"), ("clone", "Clone instances")]]) for f in ("mysql", "postgres")}
    fake = site(**{f"{B}/sql/docs": (200, nav(("/sql/docs", "Cloud SQL")) + '<p><a href="/sql/docs/mysql">MySQL</a><a href="/sql/docs/postgres">PostgreSQL</a>'
                                      '<a href="/sql/docs/resources">Resources</a><a href="/sql/docs/release-notes">Notes</a></p>')},
                 **{f"{B}{p}": (200, text) for p, text in sql_flavours.items()})
    idx, calls = index(fake)
    entries = await idx.navigation("sql")
    paths = {e["path"] for e in entries}
    assert {"/sql/docs/mysql/create-instance", "/sql/docs/postgres/create-instance"} <= paths
    assert not any("release-notes" in c or "resources" in c for c in calls.calls)  # tabs are not followed


async def test_a_product_with_no_readable_navigation_raises_a_clear_error():
    idx, _ = index(site(**{f"{B}/run/docs": (200, "<html>no nav here</html>")}))
    with pytest.raises(ValueError, match="no pages found"):
        await idx.navigation("run")


# ------------------------------------------------------------------------------------------------------------------- ranking
def entries(*titles: str) -> list[dict]:
    return [{"title": t, "url": f"{B}/p/docs/{re.sub('[^a-z]+', '-', t.lower())}", "path": f"/p/docs/{re.sub('[^a-z]+', '-', t.lower())}"} for t in titles]


def top(titles: list[str], query: str) -> str:
    ranked = g.GcpDocsIndex.rank(entries(*titles), query)
    return ranked[0][1]["title"] if ranked else ""


def test_everyday_words_find_googles_words():
    pool = ["Message retention", "Publish message overview", "Configure message encryption", "Access control"]
    assert top(pool, "send a message") == "Publish message overview"  # send -> publish
    assert top(["Pull subscriptions", "Topics"], "receive messages") == "Pull subscriptions"


def test_a_general_page_beats_a_specialised_variant_of_it():
    pool = ["Publish messages to a topic with a schema", "Publish messages", "Message retention"]
    assert top(pool, "send a message to a queue") == "Publish messages"


def test_retired_lite_pages_rank_below_the_current_product():
    ranked = g.GcpDocsIndex.rank([{"title": "Publish messages", "url": "u1", "path": "/pubsub/lite/docs/publishing"},
                                  {"title": "Publish messages", "url": "u2", "path": "/pubsub/docs/publisher"}], "publish messages")
    assert [e["url"] for _, e in ranked] == ["u2", "u1"]


def test_a_literal_match_beats_a_synonym():
    assert top(["Publish messages", "Send messages by email"], "send messages") == "Send messages by email"


def test_plurals_and_endings_do_not_matter():
    assert top(["Create alerting policies", "Create a secret"], "alerting policy") == "Create alerting policies"
    assert top(["Rotation schedules", "Create a secret"], "rotating schedule") == "Rotation schedules"
    assert top(["Signed URLs", "Buckets"], "signed url") == "Signed URLs"


def test_two_words_that_appear_together_in_a_title_beat_the_same_words_apart():
    assert top(["Node pools and upgrades", "Pools of node types", "About node pools"], "node pools") in ("Node pools and upgrades", "About node pools")


def test_stop_words_and_unmatched_queries_give_nothing():
    assert g.GcpDocsIndex.rank(entries("Create a secret"), "how do I the of") == []
    assert g.GcpDocsIndex.rank(entries("Create a secret"), "kubernetes") == []
    assert g.GcpDocsIndex.rank([], "anything") == []


def test_postgres_and_postgresql_are_the_same_word():
    assert top(["MySQL backups", "PostgreSQL backups"], "postgres backups") == "PostgreSQL backups"


def test_first_paragraph_skips_admonitions_code_headings_and_short_lines():
    assert g.first_paragraph(PULL_MD) == "In a pull subscription, a subscriber client requests messages from the Pub/Sub server."
    assert g.first_paragraph("# Title\n\nshort\n\n[link](x) and text that is long enough to count as a paragraph here.\n").startswith("link and text")
    assert g.first_paragraph("# only a heading\n```\ncode\n```") == ""
    assert len(g.first_paragraph("word " * 400)) <= 320


# ------------------------------------------------------------------------------------------------------------------- search and read
async def test_search_finds_the_right_pages_and_summarises_the_top_ones():
    idx, _ = index()
    out = await idx.search("Pub/Sub How do I send a message to a queue in Python", limit=3)
    assert out["products"] == ["pubsub"]
    top_hit = out["results"][0]
    assert top_hit["title"] == "Publish message overview" and top_hit["url"] == f"{B}/pubsub/docs/publish-message-overview"
    assert top_hit["snippet"].startswith("To publish a message")
    assert all(r["product"] == "pubsub" for r in out["results"]) and len(out["results"]) <= 3


async def test_html_is_never_used_as_a_summary():
    idx, _ = index()
    out = await idx.search("Pub/Sub message encryption")
    enc = next(r for r in out["results"] if "encryption" in r["url"])
    assert enc["snippet"] == ""


async def test_a_product_can_be_named_or_guessed_and_an_unknown_one_is_an_error():
    idx, _ = index()
    assert (await idx.search("rotation schedules", product="secret-manager"))["results"][0]["title"] == "Create and manage rotation schedules"
    assert (await idx.search("Secret Manager rotate a secret"))["products"] == ["secret-manager"]
    assert (await idx.search("Secret Manager rotate a secret"))["results"][0]["title"] == "Create and manage rotation schedules"
    with pytest.raises(ValueError, match="unknown product"):
        await idx.search("x", product="not-a-product")
    with pytest.raises(ValueError, match="required"):
        await idx.search("   ")


async def test_a_question_with_only_filler_after_the_product_name_returns_its_main_pages():
    idx, _ = index()
    for q in ("Secret Manager What is equivalent ? run 0", "What is the Secret Manager equivalent?", "Secret Manager"):
        out = await idx.search(q, limit=3)
        assert out["products"] == ["secret-manager"] and out["results"], q
        assert out["results"][0]["title"] == "Overview of Secret Manager"  # the first page of its table of contents


async def test_the_main_pages_fallback_is_only_for_a_product_that_was_named():
    idx, _ = index()
    assert (await idx.search("kubernetes zzzz qqqq"))["results"] == []  # nothing named, nothing matched: no invented results


def test_the_server_version_is_part_of_the_hub_identity():
    from adaptive_router.docs import GcpDocs
    assert GcpDocs.version == g.SERVER_VERSION and f":{g.SERVER_VERSION}" in DocsHub({"gcp": GcpDocs(None)}).identity()


async def test_a_query_that_names_no_product_searches_the_popular_ones():
    idx, _ = index()
    out = await idx.search("how do I do something unusual")
    assert out["products"] == [p for p in g.POPULAR if p in await idx.products()] == ["compute", "run", "sql"]  # sql has no pages here: skipped, not fatal


async def test_one_unreadable_product_does_not_stop_the_others():
    idx, _ = index(site(**{f"{B}/pubsub/docs": (500, "")}))
    out = await idx.search("Pub/Sub or Secret Manager: rotation", limit=5)
    assert set(out["products"]) == {"pubsub", "secret-manager"}
    assert out["results"] and all(r["product"] == "secret-manager" for r in out["results"])
    with pytest.raises(ValueError, match="could not read"):
        await index(site(**{f"{B}/pubsub/docs": (500, "")}))[0].search("Pub/Sub publish")


async def test_documents_are_returned_as_markdown_with_a_title_and_truncated_when_huge(monkeypatch):
    big = "# Big page\n\n" + "x" * (g.MAX_DOC_CHARS + 500)
    idx, _ = index(site(**{f"{B}/pubsub/docs/big.md": (200, big)}))
    doc = await idx.document("https://cloud.google.com/pubsub/docs/pull")
    assert doc["title"] == "Pull subscriptions" and doc["url"] == f"{B}/pubsub/docs/pull" and not doc["truncated"] and "pull subscription" in doc["content"]
    huge = await idx.document(f"{B}/pubsub/docs/big")
    assert huge["truncated"] and len(huge["content"]) == g.MAX_DOC_CHARS
    with pytest.raises(ValueError, match="no such"):
        await idx.document(f"{B}/pubsub/docs/missing")
    with pytest.raises(ValueError, match="no readable Markdown"):
        await idx.document(f"{B}/pubsub/docs/encryption")  # HTML where Markdown was expected


async def test_repeated_work_is_served_from_memory_and_failures_are_not_remembered():
    idx, fake = index()
    await idx.search("Pub/Sub publish a message")
    n = len(fake.calls)
    await idx.search("Pub/Sub publish a message")
    await idx.document(f"{B}/pubsub/docs/pull")
    await idx.document(f"{B}/pubsub/docs/pull")
    assert len(fake.calls) - n == 1  # only the one new page
    flaky = site(**{f"{B}/pubsub/docs/flaky.md": (503, "")})
    idx2 = g.GcpDocsIndex(flaky)
    for _ in range(2):
        with pytest.raises(ValueError):
            await idx2.document(f"{B}/pubsub/docs/flaky")
    assert sum(1 for c in flaky.calls if c.endswith("flaky.md")) == 2  # the error was retried, not cached
    flaky.pages[f"{B}/pubsub/docs/flaky.md"] = (200, "# Fixed\n\nback")
    assert (await idx2.document(f"{B}/pubsub/docs/flaky"))["title"] == "Fixed"


async def test_concurrent_searches_share_one_fetch_and_never_exceed_four_requests_at_once():
    active = peak = 0

    class Slow(Fake):
        async def __call__(self, url):
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0.01)
            active -= 1
            return await super().__call__(url)

    fake = site()
    slow = Slow(fake.pages)
    idx = g.GcpDocsIndex(slow)
    await asyncio.gather(*(idx.search("Pub/Sub publish a message") for _ in range(6)))
    assert sum(1 for c in slow.calls if c == f"{B}/pubsub/docs/overview") == 1
    assert peak <= 4


async def test_a_disallowed_page_is_not_summarised_either():
    idx, fake = index(site(**{f"{B}/robots.txt": (200, "User-agent: *\nDisallow: /pubsub/docs/publish-message-overview\n")}))
    out = await idx.search("Pub/Sub publish message")
    hit = next(r for r in out["results"] if r["url"].endswith("publish-message-overview"))
    assert hit["snippet"] == "" and not any(c.endswith("publish-message-overview.md") for c in fake.calls)


# ------------------------------------------------------------------------------------------------------------------- the MCP protocol itself
async def test_the_server_speaks_mcp_with_three_tools():
    idx, _ = index()
    async with create_connected_server_and_client_session(g.build_server(idx)._mcp_server) as client:
        assert {t.name for t in (await client.list_tools()).tools} == {"search_documents", "get_document", "list_products"}
        r = await client.call_tool("search_documents", {"query": "Pub/Sub publish a message", "limit": 2})
        assert not r.isError and r.structuredContent["results"][0]["url"].endswith("publish-message-overview")
        d = await client.call_tool("get_document", {"url": "https://cloud.google.com/pubsub/docs/pull"})
        assert not d.isError and d.structuredContent["title"] == "Pull subscriptions"
        bad = await client.call_tool("get_document", {"url": "https://evil.com/x"})
        assert bad.isError and "cloud.google.com" in bad.content[0].text
        assert (await client.call_tool("list_products", {"query": "run"})).structuredContent["products"][0]["product"] == "run"


# ------------------------------------------------------------------------------------------------------------------- Atlas's client
def client(fake: Fake | None = None) -> GcpDocs:
    idx, _ = index(fake)
    return GcpDocs(None, server=g.build_server(idx))


async def test_the_atlas_client_returns_search_results_with_the_google_source_label():
    hits = await client().search("Google Cloud Pub/Sub How do I send a message to a queue", ["google-cloud-docs"])
    assert hits and hits[0].title == "Publish message overview" and hits[0].source == "google-cloud-docs"
    assert hits[0].url == f"{B}/pubsub/docs/publish-message-overview" and hits[0].snippet.startswith("To publish a message") and hits[0].score == 1.0
    assert await client().search("anything", ["aws-docs"]) == []  # not this client's source


async def test_the_atlas_client_fetches_pages_and_only_from_google_hosts():
    c = client()
    text = await c.fetch("https://cloud.google.com/pubsub/docs/pull")
    assert "pull subscription" in text
    with pytest.raises(ValueError):
        await c.fetch("https://evil.com/pubsub/docs/pull")


async def test_a_failing_server_becomes_a_documentation_outage_not_a_crash():
    c = client(site(**{f"{B}/pubsub/docs": (500, "")}))
    with pytest.raises(DocsUnavailable):
        await c.search("Pub/Sub publish", ["google-cloud-docs"])


async def test_the_atlas_client_works_through_the_hub_and_tracks_health():
    hub = DocsHub({"gcp": client()})
    hits = await hub.search("Pub/Sub publish a message", ["google-cloud-docs"])
    assert hits and hub.available("gcp") and hub.status()[0]["ok"] == 1
    assert "publish" in (await hub.fetch(hits[0].url)).lower()


def test_google_cloud_needs_no_key_by_default_and_the_official_server_is_an_option(monkeypatch):
    monkeypatch.setattr(settings, "gcp_docs_backend", "own")
    own = DocsHub.from_settings(None).clients["gcp"]
    assert isinstance(own, GcpDocs) and own.configured() and own.endpoint == GcpDocs.BUILTIN
    monkeypatch.setattr(settings, "gcp_docs_backend", "official")
    monkeypatch.setattr(settings, "google_developer_knowledge_api_key", "")
    official = DocsHub.from_settings(None).clients["gcp"]
    assert isinstance(official, GoogleDocs) and not official.configured()
    monkeypatch.setattr(settings, "gcp_docs_endpoint", "http://127.0.0.1:8765/mcp")
    assert GcpDocs(None).endpoint == "http://127.0.0.1:8765/mcp"


# ------------------------------------------------------------------------------------------------------------------- secrets stay out of the repository
def test_no_google_api_key_is_in_any_source_file_and_secrets_are_ignored():
    pattern = re.compile("AI" + r"za[0-9A-Za-z_\-]{35}")
    skip = {".venv", "node_modules", ".next", ".git", ".uv-cache", "secrets", "__pycache__", ".arr", ".pytest_cache", "models"}
    offenders = []
    for path in ROOT.rglob("*"):
        if path.is_file() and not skip & set(path.relative_to(ROOT).parts) and path.suffix in {".py", ".js", ".md", ".json", ".yml", ".yaml", ".toml", ".example", ".txt", ".html", ""}:
            try:
                if pattern.search(path.read_text(encoding="utf-8", errors="ignore")):
                    offenders.append(str(path.relative_to(ROOT)))
            except OSError:
                pass
    assert offenders == []
    assert "secrets/" in (ROOT / ".gitignore").read_text().splitlines() and "secrets/" in (ROOT / ".dockerignore").read_text().splitlines()


async def test_cached_search_results_are_not_shared_across_server_versions(monkeypatch):
    """A ranking change must not be hidden by results cached under the old logic."""
    import fakeredis.aioredis
    from adaptive_router.caching import AsyncCache
    cache = AsyncCache(fakeredis.aioredis.FakeRedis())
    idx, fake = index()
    first = GcpDocs(cache, server=g.build_server(idx))
    assert (await first.search("Pub/Sub publish a message", ["google-cloud-docs"]))[0].title == "Publish message overview"
    # the same query again is served from the cache even if the site is gone
    first._server = g.build_server(g.GcpDocsIndex(Fake({})))
    assert (await first.search("Pub/Sub publish a message", ["google-cloud-docs"]))[0].title == "Publish message overview"
    # a new server version looks up afresh (and here the site is gone, so it reports an outage instead of replaying the old answer)
    monkeypatch.setattr(GcpDocs, "version", "gcp-docs-next")
    with pytest.raises(DocsUnavailable):
        await first.search("Pub/Sub publish a message", ["google-cloud-docs"])
