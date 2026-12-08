"""The comparator agent: when it runs, which clouds get cards, what a card contains, and that no card problem can touch the main answer."""
import asyncio
import json
from types import SimpleNamespace

import pytest

from adaptive_router.agents.comparator import ComparatorAgent
from adaptive_router.agents.experts import LiveDocsExpert
from adaptive_router.agents.gating import Gate
from adaptive_router.agents.llm import DownLLM
from adaptive_router.agents.orchestrator import Orchestrator
from adaptive_router.nlp import understand
from adaptive_router.providers import CONCEPTS, SERVICES, find_concept
from adaptive_router.router import CloudRouter
from adaptive_router.tracing import build_trace
from helpers import ScriptedLLM, say
from test_clouds import fake_hub

SQS = "How do I send a message to an SQS queue in Python?"


def routed(query, hub, forced=None):
    u = understand(query)
    u.route = CloudRouter(hub).route(u, forced).as_dict()
    return u


def agent(hub, *reply, **kw):
    return ComparatorAgent(ScriptedLLM(*(reply or (say("Use it like this [1]."),))), hub, **kw)


# ---- the concept map ------------------------------------------------------------------------------------------------------------------
def test_every_service_in_the_concept_map_is_one_the_nlp_layer_can_recognise():
    known = {name for _, name, _ in SERVICES}
    assert all(svc in known for c in CONCEPTS for svc in c["services"].values())
    assert all(set(c["services"]) == {"aws", "azure", "gcp"} for c in CONCEPTS)  # a card for every cloud, always


@pytest.mark.parametrize("query,concept", [
    (SQS, "Message queue"), ("What is Azure Blob Storage?", "Object storage"), ("How do I use BigQuery partitions?", "Data warehouse"),
    ("Deploy an app to Cloud Run", "Serverless containers"), ("What is a message queue?", "Message queue"), ("Tell me about Azure Key Vault", "Secrets management"),
])
def test_questions_map_to_the_right_concept(query, concept):
    assert find_concept(understand(query).topics)["label"] == concept


def test_a_question_with_no_known_service_has_no_concept():
    assert find_concept(understand("Why does upload_blob raise ResourceExistsError").topics) is None


# ---- when it runs -------------------------------------------------------------------------------------------------------------------
def test_a_question_about_one_cloud_gets_cards_for_the_other_two():
    p = agent(fake_hub()).plan(routed(SQS, fake_hub()))
    assert p["trigger"] == "auto" and p["concept"] == "Message queue"
    assert p["targets"] == [("azure", "Azure Service Bus"), ("gcp", "Pub/Sub")]  # not AWS: that is what the main answer is about
    assert p["asked"] == [{"provider": "aws", "service": "Amazon SQS"}]
    assert "Queue Storage" in p["notes"]["azure"]


def test_a_cloud_neutral_question_gets_a_card_for_every_cloud():
    p = agent(fake_hub()).plan(routed("What is a message queue?", fake_hub()))
    assert [pid for pid, _ in p["targets"]] == ["azure", "aws", "gcp"] and p["asked"] == []


def test_it_stays_out_of_the_way_when_comparing_makes_no_sense():
    a, hub = agent(fake_hub()), fake_hub()
    assert a.plan(routed("Thanks!", hub)) is None  # small talk
    assert a.plan(routed("Why does my SQS queue return an error?", hub)) is None  # troubleshooting is about one product
    assert a.plan(routed("What's new in Amazon SQS?", hub)) is None  # "latest"
    assert a.plan(routed("Why does upload_blob raise ResourceExistsError", hub)) is None  # no service to line up
    assert a.plan(routed(SQS, hub), compare=False) is None  # the user turned it off
    assert a.plan(routed("Compare Amazon SQS with Azure Service Bus", hub)) is None  # the main answer is already a comparison
    assert a.plan(routed(SQS, hub, forced=["aws"])) is None  # the user narrowed the question on purpose


def test_asking_for_a_comparison_overrides_those_rules_but_still_needs_a_known_service():
    a, hub = agent(fake_hub()), fake_hub()
    forced = a.plan(routed(SQS, hub, forced=["aws"]), compare=True)
    assert forced["trigger"] == "requested" and [pid for pid, _ in forced["targets"]] == ["azure", "gcp"]
    both = a.plan(routed("Compare Amazon SQS with Azure Service Bus", hub), compare=True)
    assert [pid for pid, _ in both["targets"]] == ["azure", "aws", "gcp"]
    unmapped = a.plan(routed("Why does upload_blob raise ResourceExistsError", hub), compare=True)
    assert unmapped["targets"] == [] and "no service mapping" in unmapped["note"]


# ---- the cards ----------------------------------------------------------------------------------------------------------------------
async def run(a, query=SQS, hub=None, compare=None):
    u = routed(query, hub or a.hub)
    return await a.run(query, u, a.plan(u, compare))


async def test_each_card_has_the_equivalent_service_a_grounded_answer_and_its_own_sources():
    hub = fake_hub()
    a = agent(hub, say("Create a Service Bus queue and send with the sender client [1]."))
    cmp = await run(a)
    assert cmp.concept == "Message queue" and cmp.services == {"aws": "Amazon SQS", "azure": "Azure Service Bus", "gcp": "Pub/Sub"}
    assert [c.provider for c in cmp.cards] == ["azure", "gcp"]
    azure = cmp.cards[0]
    assert azure.status == "ok" and azure.service == "Azure Service Bus" and azure.answer.startswith("Create a Service Bus queue")
    assert [c.source for c in azure.citations] == ["microsoft-learn"] and azure.citations[0].id == 1 and azure.confidence >= 0.8
    assert azure.usage.llm_calls == 1 and "Queue Storage" in azure.note and azure.query.startswith("Azure Service Bus")
    assert not hub.clients["aws"].calls  # the cloud the question is about is the main answer's job, not a card's


async def test_a_card_searches_that_clouds_docs_for_that_clouds_own_product():
    hub = fake_hub()
    await run(agent(hub))
    searched = {pid: [q for kind, q in c.calls if kind == "search"] for pid, c in hub.clients.items()}
    assert searched["azure"][0].startswith("Azure Service Bus") and "SQS" not in searched["azure"][0]
    assert searched["gcp"][0].startswith("Pub/Sub") and "SQS" not in searched["gcp"][0]


async def test_a_cloud_without_docs_access_gets_an_explanatory_card_and_no_model_call():
    hub = fake_hub(gcp={"configured": False})
    a = agent(hub)
    cmp = await run(a)
    gcp = next(c for c in cmp.cards if c.provider == "gcp")
    assert gcp.status == "unavailable" and gcp.service == "Pub/Sub" and "needs a key" in gcp.warnings[0] and gcp.answer == ""
    assert next(c for c in cmp.cards if c.provider == "azure").status == "ok"  # the other card is unaffected
    assert len(a.llm.requests) == 1


async def test_one_failing_cloud_does_not_disturb_the_other_card():
    cmp = await run(agent(fake_hub(azure={"fail": True})))
    azure, gcp = cmp.cards
    assert azure.status == "error" and azure.warnings and gcp.status == "ok" and gcp.answer


async def test_a_slow_card_times_out_on_its_own():
    hub = fake_hub()
    original = hub.clients["azure"]._search_remote

    async def slow(query):
        await asyncio.sleep(5)
        return await original(query)
    hub.clients["azure"]._search_remote = slow
    cmp = await run(agent(hub, card_timeout=0.3))
    assert [c.status for c in cmp.cards] == ["timeout", "ok"]


async def test_without_a_model_the_cards_fall_back_to_the_documentation_snippets():
    cmp = await run(ComparatorAgent(DownLLM(), fake_hub(), use_llm=False))
    card = cmp.cards[0]
    assert card.status == "degraded" and card.mode == "deterministic" and "[1]" in card.answer and card.confidence < 0.7


async def test_an_unmapped_comparison_request_explains_itself():
    hub = fake_hub()
    a = agent(hub)
    cmp = await run(a, "Why does upload_blob raise ResourceExistsError", compare=True)
    assert cmp.cards == [] and "no service mapping" in cmp.note


# ---- inside the pipeline ------------------------------------------------------------------------------------------------------------------
def orchestrator(hub, comparator, gate_reply=None):
    gate = Gate(ScriptedLLM(say(gate_reply or json.dumps({"sdk": 0, "live": 0.9, "synthesis": 0}))))
    retr = SimpleNamespace(index_id="x", retrieve=lambda *a: (_ for _ in ()).throw(AssertionError("the Azure SDK index is not for this question")))
    return Orchestrator(gate, {"live": LiveDocsExpert(DownLLM(), hub, use_llm=False)}, retr, cloud_router=CloudRouter(hub), comparator=comparator)


async def test_the_response_carries_the_main_answer_and_the_other_clouds_cards():
    hub = fake_hub()
    r = await orchestrator(hub, agent(hub)).ask(SQS, "u")
    assert r.answer and {c.source for c in r.citations} == {"aws-docs"}  # the main answer is about AWS
    assert [c.provider for c in r.comparison.cards] == ["azure", "gcp"] and r.timings_ms["compare"] > 0
    assert (await orchestrator(hub, agent(hub)).ask(SQS, "u", compare=False)).comparison is None
    assert (await orchestrator(hub, None).ask(SQS, "u")).comparison is None  # no comparator configured: nothing changes


async def test_a_comparator_crash_cannot_touch_the_main_answer():
    hub = fake_hub()
    a = agent(hub)

    async def boom(*args):
        raise RuntimeError("boom")
    a.run = boom
    r = await orchestrator(hub, a).ask(SQS, "u")
    assert r.answer and r.comparison is None
    assert r.degraded == (await orchestrator(hub, None).ask(SQS, "u")).degraded  # same as having no comparator at all


async def test_a_comparison_that_fails_to_plan_is_ignored():
    hub = fake_hub()
    a = agent(hub)
    a.plan = lambda *args: (_ for _ in ()).throw(RuntimeError("boom"))
    assert (await orchestrator(hub, a).ask(SQS, "u")).answer


async def test_only_clean_comparisons_are_cached():
    from adaptive_router.agents.types import CompareCard, Comparison
    hub = fake_hub()
    orch = orchestrator(hub, agent(hub))
    first = await orch.ask(SQS, "u")
    experts = [e.model_copy(update={"status": "ok", "mode": "llm"}) for e in first.experts]  # the stub experts are deterministic; make them clean
    clean = first.model_copy(update={"degraded": False, "warnings": [], "confidence": 0.9, "experts": experts})
    assert all(c.status == "ok" for c in clean.comparison.cards)
    for status, cacheable in (("ok", True), ("unavailable", True), ("timeout", False), ("error", False), ("degraded", False)):
        card = CompareCard(provider="azure", provider_name="Azure", service="s", status=status)
        ttl = orch.cache_ttl(clean.model_copy(update={"comparison": Comparison(concept="x", cards=[card])}))
        assert (ttl is not None) == cacheable, status


def test_the_comparator_is_part_of_the_answer_cache_identity():
    hub = fake_hub()
    assert orchestrator(hub, agent(hub)).pipeline_id() != orchestrator(hub, None).pipeline_id()
    other = agent(hub)
    other.use_llm = False
    assert orchestrator(hub, other).pipeline_id() != orchestrator(hub, agent(hub)).pipeline_id()


async def test_the_cards_model_calls_are_counted_in_the_trace():
    hub = fake_hub()
    r = await orchestrator(hub, agent(hub)).ask(SQS, "u")
    trace = build_trace(r, SQS)
    names = [e["expert"] for e in trace["experts"]]
    assert "compare:azure" in names and "compare:gcp" in names
    assert trace["llm_calls"] == 3  # the gate made one, the main (deterministic) answer none, and each of the two cards one


# ---- API ----------------------------------------------------------------------------------------------------------------------------
def test_the_api_accepts_a_compare_flag_and_rejects_junk():
    from fastapi.testclient import TestClient
    from adaptive_router.main import app
    with TestClient(app) as client:
        assert client.post("/v1/ask", json={"query": "hello there", "user_id": "u", "compare": "maybe"}).status_code == 422
        assert client.post("/v1/ask", json={"query": "Thanks!", "user_id": "u", "compare": False}).status_code == 200
