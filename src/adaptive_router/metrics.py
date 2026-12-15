"""Prometheus metrics. Everything here is fail-soft: a metrics bug must never fail a request.

Two kinds of series:
  * pushed when something happens: HTTP requests (middleware), and one observation per /v1/ask taken from the SAME trace dict that
    /v1/metrics summarises, so the two views cannot disagree;
  * read at scrape time from state the app already keeps: cache hit/miss counters (caching.Stats), source health (DocsHub), and a cheap
    probe of Redis and Qdrant. Reading beats duplicating counters.

Label rules: only small closed sets (endpoint = the route template, never the URL; stage and cache from fixed lists). Never the query or user.
"""
import logging
import time
from collections.abc import Callable

import httpx
from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, generate_latest
from prometheus_client.core import CounterMetricFamily, GaugeMetricFamily

log = logging.getLogger("atlas.metrics")
registry = CollectorRegistry()

# The model is slow (measured p95 about 25 to 37 s under load, hard ceiling 90 s), so the buckets run well past the usual web defaults.
REQUEST_BUCKETS = (.05, .1, .25, .5, 1, 2.5, 5, 10, 20, 30, 45, 60, 90, 120)
STAGE_BUCKETS = (.005, .025, .1, .5, 1, 2.5, 5, 10, 20, 30, 60)
STAGES = ("total", "gate", "experts", "synthesis", "judge", "cache", "shared_wait")  # the stage names the orchestrator emits
# Probe and scrape endpoints are not user traffic: counting them would drown the request rate and drag the latency percentiles down.
UNMEASURED = {"/metrics", "/livez", "/readyz", "/health"}

REQUESTS = Counter("atlas_requests_total", "HTTP requests by route template and status code.", ["endpoint", "status"], registry=registry)
DURATION = Histogram("atlas_request_duration_seconds", "HTTP request wall time by route template.", ["endpoint"], buckets=REQUEST_BUCKETS, registry=registry)
STAGE = Histogram("atlas_stage_duration_seconds", "Time per pipeline stage of /v1/ask, from the request trace.", ["stage"], buckets=STAGE_BUCKETS, registry=registry)
DEGRADED = Counter("atlas_degraded_responses_total", "/v1/ask answers that were degraded (a source or the model was unavailable).", registry=registry)
LLM_CALLS = Counter("atlas_llm_calls_total", "Model calls made while answering (cache hits make none).", registry=registry)
TOKENS = Counter("atlas_tokens_total", "Model tokens used while answering.", ["kind"], registry=registry)
IN_FLIGHT = Gauge("atlas_in_flight_requests", "Requests being handled right now.", registry=registry)
ASK_REQUESTS = Counter("atlas_ask_requests_total", "/v1/ask answers recorded (the denominator of the degraded ratio).", registry=registry)


def observe_trace(trace: dict) -> None:
    """One /v1/ask. Called from TraceStore.record with the trace it just built."""
    try:
        ASK_REQUESTS.inc()
        if trace.get("degraded"):
            DEGRADED.inc()
        for name, ms in (trace.get("stages_ms") or {}).items():
            STAGE.labels(name if name in STAGES else "other").observe(ms / 1000)
        LLM_CALLS.inc(trace.get("llm_calls", 0))
        TOKENS.labels("prompt").inc(trace.get("prompt_tokens", 0))
        TOKENS.labels("completion").inc(trace.get("completion_tokens", 0))
    except Exception:
        log.exception("could not record trace metrics")


class MetricsMiddleware:
    """Pure ASGI (not BaseHTTPMiddleware) so streaming and cancellation behave. Counts every request, including ones that raise."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        started, status = time.perf_counter(), {"code": 500}  # 500 unless a response start is seen: an exception is a 5xx
        counted = scope["path"] not in UNMEASURED
        if counted:
            IN_FLIGHT.inc()

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            if counted:
                IN_FLIGHT.dec()
                self._finish(scope, status["code"], time.perf_counter() - started)

    @staticmethod
    def _finish(scope, code: int, seconds: float) -> None:
        try:
            route = scope.get("route")
            endpoint = getattr(route, "path", None) or "unmatched"  # a template such as /v1/traces/{request_id}, never a raw URL
            REQUESTS.labels(endpoint, str(code)).inc()
            DURATION.labels(endpoint).observe(seconds)
        except Exception:
            log.exception("could not record request metrics")


class _Probe:
    """Redis / Qdrant reachability, cached for a few seconds so a scrape never costs more than one short check per dependency."""

    def __init__(self, check: Callable[[], bool], ttl: float = 5.0):
        self.check, self.ttl, self.at, self.up, self.failures = check, ttl, 0.0, True, 0

    def state(self) -> tuple[bool, int]:
        if time.monotonic() - self.at >= self.ttl:
            try:
                self.up = bool(self.check())
            except Exception:
                self.up = False
            self.failures += 0 if self.up else 1
            self.at = time.monotonic()
        return self.up, self.failures


def redis_probe(url: str) -> _Probe | None:
    if not url:
        return None
    from redis import Redis
    client = Redis.from_url(url, socket_connect_timeout=.3, socket_timeout=.3)
    return _Probe(client.ping)


def qdrant_probe(url: str) -> _Probe | None:
    if not url:  # embedded mode: no server to be down
        return None
    return _Probe(lambda: httpx.get(url.rstrip("/") + "/readyz", timeout=.5).is_success)


class AppCollector:
    """Reads state the app already keeps, at scrape time."""

    def __init__(self, caches: dict[str, Callable[[], dict]], sources: Callable[[], list[dict]], probes: dict[str, _Probe | None]):
        self.caches, self.sources, self.probes = caches, sources, {k: p for k, p in probes.items() if p}

    def collect(self):
        try:
            yield from self._cache()
            yield from self._upstream()
        except Exception:
            log.exception("could not collect app metrics")

    def _cache(self):
        fam = CounterMetricFamily("atlas_cache_requests", "Cache lookups by cache and result.", labels=["cache", "result"])
        for cache, counts in self.caches.items():
            c = counts()
            for result in ("hit", "miss"):
                fam.add_metric([cache, result], c.get(result, 0))
        yield fam

    def _upstream(self):
        up = GaugeMetricFamily("atlas_upstream_up", "1 if the source is believed reachable. A documentation source is down after 3 failures in a row, until its next success.", labels=["source"])
        errors = CounterMetricFamily("atlas_upstream_errors", "Failed calls to an upstream source.", labels=["source"])
        for s in self.sources():
            if s["configured"]:
                up.add_metric([s["id"]], 1.0 if s["consecutive"] < 3 else 0.0)
                errors.add_metric([s["id"]], s["failed"])
        for name, probe in self.probes.items():
            is_up, failures = probe.state()
            up.add_metric([name], 1.0 if is_up else 0.0)
            errors.add_metric([name], failures)
        yield up
        yield errors


def render() -> bytes:
    return generate_latest(registry)
