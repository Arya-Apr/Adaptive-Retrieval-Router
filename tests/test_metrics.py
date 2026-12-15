"""Prometheus metrics: valid output, the counters move, labels stay bounded, and metrics can never fail a request. No model, no Redis."""
import pytest
from fastapi.testclient import TestClient
from prometheus_client.parser import text_string_to_metric_families

from adaptive_router import main, metrics
from adaptive_router.agents.types import AskResponse, GateDecision
from adaptive_router.caching import Stats
from adaptive_router.main import app


def scrape(client) -> dict:
    r = client.get("/metrics")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
    return {(s.name, tuple(sorted(s.labels.items()))): s.value for fam in text_string_to_metric_families(r.text) for s in fam.samples}


def val(samples: dict, name: str, **labels) -> float:
    return samples.get((name, tuple(sorted(labels.items()))), 0.0)


def fake_response(degraded: bool) -> AskResponse:
    return AskResponse(request_id="r", query="q", gate=GateDecision(scores={}, selected=[], executed=[], method="heuristic"), experts=[],
                       answer="ok", confidence=1, citations=[], degraded=degraded, timings_ms={"total": 1200.0, "gate": 30.0, "weird_stage": 5.0})


@pytest.fixture
def client(monkeypatch):
    state = {"degraded": False}

    async def fake_ask(query, user_id, providers=None, compare=None):
        return fake_response(state["degraded"])
    monkeypatch.setattr(main.orchestrator, "ask", fake_ask)
    with TestClient(app) as c:
        c.state = state
        yield c


def test_metrics_endpoint_is_valid_prometheus_text(client):
    text = client.get("/metrics").text
    families = {f.name for f in text_string_to_metric_families(text)}  # raises if the text is not valid exposition format
    for expected in ("atlas_requests", "atlas_request_duration_seconds", "atlas_stage_duration_seconds", "atlas_degraded_responses", "atlas_llm_calls",
                     "atlas_tokens", "atlas_cache_requests", "atlas_upstream_up", "atlas_upstream_errors", "atlas_in_flight_requests"):
        assert expected in families, expected


def test_an_ask_moves_the_request_and_stage_metrics(client):
    before = scrape(client)
    assert client.post("/v1/ask", json={"query": "anything at all", "user_id": "u"}).status_code == 200
    after = scrape(client)
    assert val(after, "atlas_requests_total", endpoint="/v1/ask", status="200") == val(before, "atlas_requests_total", endpoint="/v1/ask", status="200") + 1
    assert val(after, "atlas_request_duration_seconds_count", endpoint="/v1/ask") == val(before, "atlas_request_duration_seconds_count", endpoint="/v1/ask") + 1
    assert val(after, "atlas_stage_duration_seconds_count", stage="total") == val(before, "atlas_stage_duration_seconds_count", stage="total") + 1
    assert val(after, "atlas_stage_duration_seconds_count", stage="other") == val(before, "atlas_stage_duration_seconds_count", stage="other") + 1  # unknown stage names are bucketed
    assert not any(dict(labels).get("stage") == "weird_stage" for _, labels in after)


def test_only_degraded_answers_increment_the_degraded_counter(client):
    before = scrape(client)
    client.post("/v1/ask", json={"query": "anything at all", "user_id": "u"})
    mid = scrape(client)
    client.state["degraded"] = True
    client.post("/v1/ask", json={"query": "anything at all", "user_id": "u"})
    after = scrape(client)
    assert val(mid, "atlas_degraded_responses_total") == val(before, "atlas_degraded_responses_total")
    assert val(after, "atlas_degraded_responses_total") == val(mid, "atlas_degraded_responses_total") + 1
    assert val(after, "atlas_ask_requests_total") == val(before, "atlas_ask_requests_total") + 2


def test_endpoint_label_is_the_route_template_not_the_url(client):
    client.get("/v1/traces/some-request-id-1")
    client.get("/v1/traces/some-request-id-2")
    client.get("/definitely/not/a/route/with/an/id/12345")
    s = scrape(client)
    assert val(s, "atlas_requests_total", endpoint="/v1/traces/{request_id}", status="404") >= 2
    assert val(s, "atlas_requests_total", endpoint="unmatched", status="404") >= 1
    assert not any("some-request-id" in str(labels) or "12345" in str(labels) for _, labels in s)


def test_probe_and_scrape_endpoints_are_not_counted_as_traffic(client):
    before = scrape(client)
    for _ in range(3):
        client.get("/health")
        client.get("/metrics")
    after = scrape(client)
    assert not any(dict(labels).get("endpoint") in ("/metrics", "/health") for _, labels in after)
    assert val(after, "atlas_in_flight_requests") == val(before, "atlas_in_flight_requests")


def test_a_crashing_handler_is_counted_as_a_5xx_and_in_flight_returns_to_zero(monkeypatch):
    async def boom(*a, **k):
        raise RuntimeError("broken")
    monkeypatch.setattr(main.orchestrator, "ask", boom)
    with TestClient(app, raise_server_exceptions=False) as c:
        before = scrape(c)
        assert c.post("/v1/ask", json={"query": "anything at all", "user_id": "u"}).status_code == 500
        after = scrape(c)
    assert val(after, "atlas_requests_total", endpoint="/v1/ask", status="500") == val(before, "atlas_requests_total", endpoint="/v1/ask", status="500") + 1
    assert val(after, "atlas_in_flight_requests") == val(before, "atlas_in_flight_requests")


def test_a_failure_while_recording_metrics_never_fails_the_request(client, monkeypatch):
    class Broken:
        def labels(self, *a, **k):
            raise RuntimeError("metrics broke")
        inc = observe = labels
    for name in ("REQUESTS", "DURATION", "STAGE", "DEGRADED", "ASK_REQUESTS", "TOKENS", "LLM_CALLS"):
        monkeypatch.setattr(metrics, name, Broken())
    r = client.post("/v1/ask", json={"query": "anything at all", "user_id": "u"})
    assert r.status_code == 200 and r.json()["answer"] == "ok"


def test_tokens_and_llm_calls_come_from_the_trace():
    before_llm, before_tok = metrics.LLM_CALLS._value.get(), metrics.TOKENS.labels("prompt")._value.get()
    metrics.observe_trace({"stages_ms": {"total": 10.0}, "llm_calls": 3, "prompt_tokens": 100, "completion_tokens": 20, "degraded": False})
    assert metrics.LLM_CALLS._value.get() == before_llm + 3
    assert metrics.TOKENS.labels("prompt")._value.get() == before_tok + 100


def _collect(collector) -> dict:
    out = {}
    for fam in collector.collect():
        for s in fam.samples:
            out[(s.name, tuple(sorted(s.labels.items())))] = s.value
    return out


def test_source_is_down_after_three_failures_in_a_row_and_unconfigured_sources_are_omitted():
    sources = [dict(id="aws", configured=True, consecutive=3, failed=7), dict(id="azure", configured=True, consecutive=2, failed=2),
               dict(id="gcp", configured=False, consecutive=0, failed=0)]
    out = _collect(metrics.AppCollector({}, lambda: sources, {}))
    assert val(out, "atlas_upstream_up", source="aws") == 0 and val(out, "atlas_upstream_up", source="azure") == 1
    assert val(out, "atlas_upstream_errors_total", source="aws") == 7
    assert not any(dict(labels).get("source") == "gcp" for _, labels in out)


def test_cache_series_read_the_same_counters_as_the_json_metrics():
    stats = Stats()
    stats.counts["gate.hit"], stats.counts["gate.miss"] = 5, 2
    out = _collect(metrics.AppCollector({"gate": lambda: stats.as_dict().get("gate", {})}, lambda: [], {}))
    assert val(out, "atlas_cache_requests_total", cache="gate", result="hit") == 5
    assert val(out, "atlas_cache_requests_total", cache="gate", result="miss") == 2


def test_dependency_probes_report_down_and_cache_the_answer():
    calls = []
    probe = metrics._Probe(lambda: calls.append(1) or False, ttl=60)
    assert probe.state() == (False, 1) and probe.state() == (False, 1) and len(calls) == 1  # one check per ttl, not per scrape
    out = _collect(metrics.AppCollector({}, lambda: [], {"redis": probe, "qdrant": None}))
    assert val(out, "atlas_upstream_up", source="redis") == 0
    assert not any(dict(labels).get("source") == "qdrant" for _, labels in out)  # no URL configured = nothing to report
    assert metrics.redis_probe("redis://127.0.0.1:9").state()[0] is False
    assert metrics.redis_probe("") is None and metrics.qdrant_probe("") is None


def test_route_cache_counts_without_changing_the_json_metrics_shape(client):
    assert "route" not in client.get("/v1/metrics").json()["cache"]
