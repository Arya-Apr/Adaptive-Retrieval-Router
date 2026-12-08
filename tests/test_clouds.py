"""Multi-cloud: provider detection, the smart router, the three documentation clients (parsed from realistic server payloads), the hub's
failure handling, and the live-docs expert when it consults several clouds."""
import json
from types import SimpleNamespace

import pytest

from adaptive_router.agents.experts import LiveDocsExpert
from adaptive_router.agents.llm import DownLLM
from adaptive_router.agents.orchestrator import Orchestrator
from adaptive_router.docs import AwsDocs, DocsClient, DocsHub, DocsUnavailable, GoogleDocs, LearnDocs
from adaptive_router.models import SearchResult
from adaptive_router.nlp import adjust_gate, reset_focus, set_focus, understand
from adaptive_router.providers import detect, host_allowed
from adaptive_router.router import CloudRouter
from helpers import ScriptedLLM, say


def text_result(payload, structured=None):
    return SimpleNamespace(content=[SimpleNamespace(type="text", text=payload if isinstance(payload, str) else json.dumps(payload))],
                           isError=False, structuredContent=structured)


# ---- detection ------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("query,expected", [
    ("How do I enable versioning on an S3 bucket?", ["aws"]),
    ("Why does boto3 raise ClientError on put_object", ["aws"]),
    ("How do I create a BigQuery dataset with gcloud?", ["gcp"]),
    ("Run a query on Vertex AI", ["gcp"]),
    ("Create an Azure Function with a timer trigger", ["azure"]),
    ("What does BlobServiceClient.get_container_client return?", ["azure"]),
    ("What is a CDN?", []),
    ("How do I use Google Sheets formulas?", []),  # "google" alone is a hint, not a cloud
])
def test_one_cloud_is_recognised_from_names_services_and_code(query, expected):
    assert understand(query).providers == expected


def test_several_clouds_are_all_recognised_strongest_first():
    assert set(understand("Compare S3 with Azure Blob Storage").providers) == {"aws", "azure"}
    assert set(understand("Cloud Run vs AWS Lambda vs Azure Functions").providers) == {"aws", "azure", "gcp"}


def test_cross_cloud_wording_is_flagged():
    u = understand("What is the AWS equivalent of Azure Key Vault?")
    assert u.cross_cloud and set(u.providers) == {"aws", "azure"}
    assert not understand("How do I enable versioning on an S3 bucket?").cross_cloud


def test_a_service_only_one_cloud_has_does_not_collide_with_another():
    assert understand("learn about Azure AI Search").topics == ["Azure AI Search"]
    assert understand("Amazon Bedrock quickstart").topics == ["Amazon Bedrock"]
    assert detect("") == {} and detect(None) == {}  # never raises


def test_documentation_hosts_are_checked_strictly():
    assert host_allowed("https://docs.aws.amazon.com/x", ("docs.aws.amazon.com",))
    assert not host_allowed("http://docs.aws.amazon.com/x", ("docs.aws.amazon.com",))
    assert not host_allowed("https://docs.aws.amazon.com.evil.example/x", ("docs.aws.amazon.com",))
    assert not host_allowed("https://evil.example/docs.aws.amazon.com", ("docs.aws.amazon.com",))


# ---- the smart router ---------------------------------------------------------------------------------------------------------------
class StubHub:
    """Just enough of DocsHub for the router: which clouds are usable, and why not."""
    def __init__(self, unavailable=()):
        self.down = dict(unavailable)
        self.health = {p: SimpleNamespace(ewma_ms=None) for p in ("azure", "aws", "gcp")}

    def available(self, pid):
        return pid not in self.down

    def why_unavailable(self, pid):
        return self.down.get(pid, "")

    def identity(self):
        return "stub:" + ",".join(sorted(self.down))


def plan(query, hub=None, forced=None):
    return CloudRouter(hub or StubHub()).route(understand(query), forced)


def test_one_named_cloud_gets_only_that_clouds_docs_and_no_sdk_expert_unless_it_is_azure():
    r = plan("How do I enable versioning on an S3 bucket?")
    assert (r.mode, r.search_ids, r.sdk_applicable) == ("single", ["aws"], False)
    r = plan("Create an Azure Function with a timer trigger")
    assert (r.mode, r.search_ids, r.sdk_applicable) == ("single", ["azure"], True)


def test_two_named_clouds_are_compared():
    r = plan("Compare S3 with Azure Blob Storage")
    assert r.mode == "compare" and set(r.search_ids) == {"aws", "azure"} and not r.sdk_applicable
    assert all(p.reasons for p in r.providers)  # every choice says why


def test_no_cloud_named_consults_every_available_cloud():
    r = plan("What is a CDN?")
    assert r.mode == "all" and set(r.search_ids) == {"azure", "aws", "gcp"}


def test_a_cross_cloud_question_consults_all_even_though_clouds_were_named():
    r = plan("What is the AWS equivalent of Azure Key Vault?")
    assert r.mode == "all" and set(r.search_ids) == {"azure", "aws", "gcp"}


def test_clouds_that_cannot_answer_are_skipped_with_a_note_when_none_was_named():
    r = plan("What is a CDN?", StubHub({"gcp": "needs an API key"}))
    assert set(r.search_ids) == {"azure", "aws"} and r.notes == ["Google Cloud: needs an API key"] and not r.warnings


def test_a_named_cloud_is_never_dropped_or_swapped_even_when_it_cannot_answer():
    r = plan("How do I create a BigQuery dataset?", StubHub({"gcp": "needs an API key"}))
    assert r.mode == "single" and r.search_ids == ["gcp"]  # the docs expert reports the real reason; it does not answer from Azure


def test_if_nothing_is_healthy_every_cloud_is_tried_so_the_failure_is_visible():
    r = plan("What is a CDN?", StubHub({"azure": "down", "aws": "down", "gcp": "down"}))
    assert set(r.search_ids) == {"azure", "aws", "gcp"}


def test_the_users_choice_overrides_detection_and_ignores_junk():
    r = plan("Create an Azure Function", forced=["gcp", "bogus", "gcp"])
    assert r.mode == "chosen" and r.search_ids == ["gcp"] and "you selected it" in r.providers[0].reasons


def test_routing_without_a_docs_hub_still_works():
    assert CloudRouter(None).route(understand("S3 bucket versioning")).search_ids == ["aws"]


def test_the_sdk_expert_is_taken_out_of_the_plan_for_non_azure_questions():
    u = understand("How do I enable versioning on an S3 bucket?")
    u.route = CloudRouter(StubHub()).route(u).as_dict()
    sel, note = adjust_gate(["sdk", "live"], ["sdk", "live"], u)
    assert sel == ["live"] and "only covers Azure" in note
    assert adjust_gate(["live"], ["live"], u) == (["live"], "")
    assert adjust_gate([], [], u)[0] == ["live"]  # a real AWS question never ends in small talk or the SDK index


def test_azure_routing_is_unchanged_by_the_router():
    u = understand("What does BlobServiceClient.get_container_client return?")
    u.route = CloudRouter(StubHub()).route(u).as_dict()
    assert adjust_gate([], [], u)[0] == ["sdk"]


# ---- documentation clients: parsing real payload shapes -----------------------------------------------------------------------------
def test_aws_search_results_are_parsed_ranked_by_usefulness_and_foreign_hosts_dropped():
    payload = {"content": {"result": [
        {"rank_order": 1, "url": "https://aws.amazon.com/blogs/storage/a-blog/", "title": "A blog", "context": "blog text"},
        {"rank_order": 2, "url": "https://docs.aws.amazon.com/code-library/latest/ug/s3_examples.html", "title": "S3 examples", "context": "code"},
        {"rank_order": 3, "url": "https://docs.aws.amazon.com/AmazonS3/latest/userguide/Versioning.html", "title": "Versioning", "context": "Keeping multiple variants"},
        {"rank_order": 4, "url": "https://evil.example/docs.aws.amazon.com/x", "title": "Evil", "context": "x"}]}}
    hits = AwsDocs(None)._parse_search(text_result(payload), "enable S3 versioning")
    assert [h.title for h in hits] == ["Versioning", "S3 examples", "A blog"]
    assert hits[0].source == "aws-docs" and hits[0].metadata["provider"] == "aws" and hits[0].score == 1.0


def test_aws_code_questions_promote_reference_pages():
    payload = {"content": {"result": [
        {"url": "https://docs.aws.amazon.com/AmazonS3/latest/userguide/Welcome.html", "title": "Guide", "context": "g"},
        {"url": "https://docs.aws.amazon.com/boto3/latest/reference/services/s3/client/put_object.html", "title": "put_object", "context": "r"}]}}
    assert AwsDocs(None)._parse_search(text_result(payload), "boto3 put_object")[0].title == "Guide"  # equal tier: server order kept
    assert AwsDocs._tier("https://docs.aws.amazon.com/code-library/x", "put_object") == 0
    assert AwsDocs._tier("https://docs.aws.amazon.com/code-library/x", "what is versioning") == 2


def test_aws_page_text_loses_its_table_of_contents():
    page = {"content": {"result": [{"status": "SUCCESS", "content": "Table of Contents:\n- Intro (char 0-10)\n\n# Intro\n\nReal text."}]}}
    assert AwsDocs(None)._parse_fetch(text_result(page)) == "# Intro\n\nReal text."
    with pytest.raises(ValueError):
        AwsDocs(None)._parse_fetch(text_result({"content": {"result": [{"status": "ERROR"}]}}))


def test_aws_requests_use_the_documented_argument_names():
    tool, args = AwsDocs(None)._search_call("s3 versioning")
    assert tool == "aws___search_documentation" and args["search_phrase"] == "s3 versioning"
    tool, args = AwsDocs(None)._fetch_call("https://docs.aws.amazon.com/x")
    assert tool == "aws___read_documentation" and args["requests"][0]["url"] == "https://docs.aws.amazon.com/x"


def test_aws_topic_follows_the_questions_intent():
    token = set_focus(understand("why does my Lambda function time out?"))
    try:
        assert AwsDocs(None)._search_call("lambda timeout")[1]["topics"] == ["troubleshooting"]
    finally:
        reset_focus(token)
    assert "topics" not in AwsDocs(None)._search_call("lambda timeout")[1]


def test_google_search_chunks_become_one_hit_per_page_cloud_docs_first():
    payload = {"results": [
        {"parent": "documents/firebase.google.com/docs/firestore/query-data", "content": "## Firestore queries\nQuery data"},
        {"parent": "documents/cloud.google.com/bigquery/docs/partitioned-tables", "content": "# Introduction to partitioned tables\nA partitioned table is divided"},
        {"parent": "documents/cloud.google.com/bigquery/docs/partitioned-tables", "content": "More about partitions"},
        {"parent": "documents/evil.example/x", "content": "no"}]}
    hits = GoogleDocs(None, api_key="k")._parse_search(text_result(payload), "partitioning")
    assert [h.url for h in hits] == ["https://cloud.google.com/bigquery/docs/partitioned-tables", "https://firebase.google.com/docs/firestore/query-data"]
    assert hits[0].title == "Introduction to partitioned tables" and "divided" in hits[0].snippet and hits[0].source == "google-cloud-docs"


def test_google_search_also_reads_structured_content_and_uri_fields():
    structured = {"results": [{"uri": "https://cloud.google.com/run/docs/overview", "content": "# Cloud Run overview\nRuns containers"}]}
    hits = GoogleDocs(None, api_key="k")._parse_search(text_result("ignored", structured), "cloud run")
    assert hits[0].title == "Cloud Run overview"


def test_google_requests_and_fetch_naming():
    g = GoogleDocs(None, api_key="k")
    assert g._search_call("partitioned tables")[1]["query"] == "Google Cloud partitioned tables"  # anchored to the cloud corpus
    assert g._search_call("BigQuery on Google Cloud")[1]["query"] == "BigQuery on Google Cloud"
    assert g._fetch_call("https://cloud.google.com/bigquery/docs/partitioned-tables#x") == ("get_documents", {"names": ["documents/cloud.google.com/bigquery/docs/partitioned-tables"]})
    assert g.headers() == {"X-Goog-Api-Key": "k"} and GoogleDocs(None, api_key="").headers() is None


def test_an_unrecognised_search_payload_is_an_error_not_an_empty_answer():
    with pytest.raises(ValueError):
        AwsDocs(None)._parse_search(text_result({"content": {"result": [{"url": "https://evil.example/x", "title": "t"}]}}), "q")


async def test_google_without_a_key_fails_fast_with_instructions_and_never_calls_the_network():
    g = GoogleDocs(None, api_key="")
    with pytest.raises(DocsUnavailable, match="GOOGLE_DEVELOPER_KNOWLEDGE_API_KEY"):
        await g.search("bigquery", ["google-cloud-docs"], "u")
    assert await g.search("bigquery", ["microsoft-learn"], "u") == []  # not its source: nothing to do, not an error


async def test_pages_are_fetched_only_from_the_clients_own_hosts():
    with pytest.raises(ValueError):
        await AwsDocs(None).fetch("https://learn.microsoft.com/azure/x")
    with pytest.raises(ValueError):
        await LearnDocs(None).fetch("https://docs.aws.amazon.com/x")


# ---- the hub ------------------------------------------------------------------------------------------------------------------------
class Fake(DocsClient):
    """A documentation client whose 'server' is a Python function."""
    def __init__(self, provider, fail=False, configured=True):
        super().__init__(None)
        self.provider, self.fail, self._configured, self.calls = provider, fail, configured, []
        self.endpoint = f"https://fake/{provider}"

    def configured(self):
        return self._configured

    def not_configured_reason(self):
        return f"{self.provider} needs a key"

    async def _search_remote(self, query):
        self.calls.append(("search", query))
        if self.fail:
            raise DocsUnavailable(f"{self.info.docs_label} could not be reached")
        host = self.info.hosts[0]
        return [self._hit(f"https://{host}/{self.provider}/doc{i}", f"{self.provider} doc {i}", f"{self.provider} snippet {i}", i - 1, "t") for i in (1, 2, 3)]

    async def _fetch_remote(self, url):
        self.calls.append(("fetch", url))
        if self.fail:
            raise DocsUnavailable("page could not be fetched")
        return f"Full page from {url}. The limit is 5 PiB."


def fake_hub(**kw):
    return DocsHub({p: Fake(p, **kw.get(p, {})) for p in ("azure", "aws", "gcp")})


async def test_hub_searches_only_the_requested_clouds_and_fetches_by_host():
    hub = fake_hub()
    hits = await hub.search("q", ["aws-docs", "microsoft-learn"], "u")
    assert {h.source for h in hits} == {"aws-docs", "microsoft-learn"} and not hub.clients["gcp"].calls
    assert "aws" in (await hub.fetch("https://docs.aws.amazon.com/aws/doc1"))
    with pytest.raises(ValueError):
        await hub.fetch("https://evil.example/x")


async def test_hub_returns_what_it_can_when_one_cloud_fails_and_raises_only_when_all_do():
    hub = fake_hub(aws={"fail": True})
    assert {h.source for h in await hub.search("q", ["aws-docs", "microsoft-learn"], "u")} == {"microsoft-learn"}
    with pytest.raises(DocsUnavailable):
        await hub.search("q", ["aws-docs"], "u")


async def test_a_flaky_cloud_trips_a_circuit_breaker_but_a_missing_key_does_not():
    hub = fake_hub(aws={"fail": True}, gcp={"configured": False})
    for _ in range(3):
        with pytest.raises(DocsUnavailable):
            await hub.search("q", ["aws-docs"], "u")
    assert not hub.available("aws") and "3 times" in hub.why_unavailable("aws")
    for _ in range(5):
        with pytest.raises(DocsUnavailable):
            await hub.search("q", ["google-cloud-docs"], "u")
    assert hub.health["gcp"].failed == 0 and not hub.available("gcp") and "needs a key" in hub.why_unavailable("gcp")
    status = {s["id"]: s for s in hub.status()}
    assert status["azure"]["available"] and not status["aws"]["healthy"] and not status["gcp"]["configured"]


async def test_adding_the_google_key_changes_the_answer_cache_identity():
    assert fake_hub().identity() != fake_hub(gcp={"configured": False}).identity()


# ---- the live-docs expert consulting several clouds -----------------------------------------------------------------------------
def routed(query, hub, forced=None):
    u = understand(query)
    u.route = CloudRouter(hub).route(u, forced).as_dict()
    return u


async def test_a_question_about_aws_reads_aws_docs_only():
    hub = fake_hub()
    token = set_focus(routed("How do I enable versioning on an S3 bucket?", hub))
    try:
        out = await LiveDocsExpert(ScriptedLLM(say("Versioning is enabled per bucket [1].")), hub, fast=True).run("How do I enable versioning on an S3 bucket?")
    finally:
        reset_focus(token)
    assert {c.source for c in out.citations} == {"aws-docs"} and not hub.clients["azure"].calls and not hub.clients["gcp"].calls
    assert out.status == "ok" and not out.warnings


async def test_a_comparison_reads_a_page_from_each_cloud_and_asks_the_model_once():
    hub = fake_hub()
    llm = ScriptedLLM(say("S3 does X [1]; Blob Storage does Y [4]; they differ in Z."))
    token = set_focus(routed("Compare S3 with Azure Blob Storage", hub))
    try:
        out = await LiveDocsExpert(llm, hub, fast=True).run("Compare S3 with Azure Blob Storage")
    finally:
        reset_focus(token)
    fetches = [c for p in hub.clients.values() for c in p.calls if c[0] == "fetch"]
    assert len(fetches) == 2 and out.usage.llm_calls == 1
    prompt = llm.requests[0]["messages"][1]["content"]
    assert "(AWS)" in prompt and "(Azure)" in prompt
    assert "EACH cloud" in llm.requests[0]["messages"][0]["content"]
    assert {c.source for c in out.citations} <= {"aws-docs", "microsoft-learn"}


async def test_if_one_of_two_clouds_fails_the_answer_still_arrives_with_a_warning_naming_it():
    hub = fake_hub(aws={"fail": True})
    token = set_focus(routed("Compare S3 with Azure Blob Storage", hub))
    try:
        out = await LiveDocsExpert(ScriptedLLM(say("Blob Storage does Y [1].")), hub, fast=True).run("Compare S3 with Azure Blob Storage")
    finally:
        reset_focus(token)
    assert out.usable and any(w.startswith("AWS:") for w in out.warnings)


async def test_a_google_question_without_a_key_says_so_instead_of_answering_from_azure():
    hub = fake_hub(gcp={"configured": False})
    token = set_focus(routed("How do I create a BigQuery dataset?", hub))
    try:
        out = await LiveDocsExpert(ScriptedLLM(say("x")), hub, fast=True).run("How do I create a BigQuery dataset?")
    finally:
        reset_focus(token)
    assert out.status == "error" and "needs a key" in out.warnings[0] and not hub.clients["azure"].calls


async def test_without_a_router_the_expert_still_answers_from_azure_as_before():
    hub = fake_hub()
    out = await LiveDocsExpert(ScriptedLLM(say("ok [1]")), hub, fast=True).run("what is the limit?")
    assert {c.source for c in out.citations} == {"microsoft-learn"}


# ---- orchestrator -------------------------------------------------------------------------------------------------------------------
def test_the_answer_cache_identity_includes_the_router_state():
    from adaptive_router.main import orchestrator
    before = orchestrator.pipeline_id()
    saved = orchestrator.cloud_router
    try:
        orchestrator.cloud_router = CloudRouter(StubHub({"gcp": "no key"}))
        assert orchestrator.pipeline_id() != before
    finally:
        orchestrator.cloud_router = saved


async def test_a_failed_aws_answer_never_falls_back_to_azure_sdk_entries():
    class NoRetriever:
        index_id = "x"
        def retrieve(self, *a):  # would return Azure entries if it were called
            raise AssertionError("the Azure SDK index must not be consulted for an AWS question")
    orch = Orchestrator.__new__(Orchestrator)
    orch.retriever = NoRetriever()
    u = routed("How do I enable versioning on an S3 bucket?", StubHub())
    text, cites, extra = await orch._fallback("s3 versioning", u)
    assert text == "" and cites == [] and "AWS" in extra[0]


# ---- HTTP API -----------------------------------------------------------------------------------------------------------------------
def test_health_reports_each_documentation_source_and_ask_accepts_a_cloud_choice():
    from fastapi.testclient import TestClient
    from adaptive_router.main import app
    with TestClient(app) as client:
        docs = {d["id"]: d for d in client.get("/health").json()["docs"]}
        assert set(docs) == {"azure", "aws", "gcp"} and docs["azure"]["configured"] and docs["aws"]["configured"]
        assert client.post("/v1/ask", json={"query": "S3 versioning", "user_id": "u", "providers": ["nope"]}).status_code == 422


# ---- per-cloud query scoping and the no-answer message -----------------------------------------------------------------------------------
def test_a_comparison_asks_each_cloud_about_its_own_product():
    from adaptive_router.providers import scope_query
    u = understand("Compare S3 with Azure Blob Storage")
    ask = {pid: scope_query(u.search_query, pid, u.topics, u.cross_cloud, True) for pid in ("azure", "aws")}
    assert ask == {"azure": "Azure Blob Storage overview features", "aws": "Amazon S3 overview features"}
    assert scope_query("versioning", "aws", [], False, False) == "versioning"  # one cloud: untouched


def test_a_three_way_comparison_leaks_no_other_cloud_into_a_search():
    from adaptive_router.providers import scope_query
    u = understand("Compare Amazon S3 with Azure Blob Storage and Google Cloud Storage for storing files")
    ask = {pid: scope_query(u.search_query, pid, u.topics, u.cross_cloud, True) for pid in ("azure", "aws", "gcp")}
    assert ask == {"azure": "Azure Blob Storage storing files", "aws": "Amazon S3 storing files", "gcp": "Cloud Storage storing files"}
    assert not any("google" in q.lower() for pid, q in ask.items() if pid != "gcp")


def test_an_equivalent_question_keeps_the_other_clouds_term_and_adds_the_cloud_name():
    from adaptive_router.providers import scope_query
    u = understand("What is the AWS equivalent of Azure Key Vault?")
    assert scope_query(u.search_query, "gcp", u.topics, u.cross_cloud, True).startswith("Google Cloud ")
    assert "Key Vault" in scope_query(u.search_query, "gcp", u.topics, u.cross_cloud, True)


async def test_an_unanswerable_google_question_returns_an_explanation_not_a_blank_answer():
    from adaptive_router.agents.gating import Gate
    from adaptive_router.catalog import Catalog
    hub = fake_hub(gcp={"configured": False})
    retr = SimpleNamespace(index_id="x", retrieve=lambda *a: (_ for _ in ()).throw(AssertionError("must not be used")))
    experts = {"live": LiveDocsExpert(DownLLM(), hub, use_llm=False)}
    orch = Orchestrator(Gate(ScriptedLLM(say('{"sdk": 0, "live": 0.9, "synthesis": 0}'))), experts, retr, cloud_router=CloudRouter(hub))
    r = await orch.ask("How do I create a BigQuery dataset?", "u")
    assert r.degraded and r.answer and "needs a key" in r.answer and r.citations == []
