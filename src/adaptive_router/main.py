import asyncio
import hmac
import logging
import uuid
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, Header, HTTPException, Response
from pydantic import BaseModel
from redis import Redis
from redis.asyncio import Redis as AsyncRedis

from .agents.experts import LiveDocsExpert, SDKExpert, SynthesisExpert
from .agents.gating import Gate
from .agents.llm import OllamaLLM
from .agents.orchestrator import Orchestrator
from .agents.types import AskRequest, AskResponse
from .cache import RouteCache
from .caching import AnswerCache, AsyncCache, LocalCache, Stats, SyncCache
from .catalog import Catalog
from .config import settings
from .docs import DocsHub
from .router import CloudRouter
from .agents.comparator import ComparatorAgent
from . import metrics as prom  # not `metrics`: that name is the /v1/metrics handler below
from .models import SearchRequest, SearchResponse
from .retrieval import HybridRetriever
from .routing import AzureRouter, cache_key
from .services import PermissionChecker
from .tracing import TraceStore
from .workflow import build_workflow

log = logging.getLogger("atlas")
cache_stats = Stats()
_timeouts = dict(socket_connect_timeout=.3, socket_timeout=.3)  # a slow Redis must never slow a request: fail open instead
# Every cache layer has an in-process L1 (works with no Redis at all) in front of the optional shared Redis L2.
_async_redis = AsyncRedis.from_url(settings.redis_url, **_timeouts) if settings.redis_url else None
retrieval_cache = SyncCache(Redis.from_url(settings.redis_url, **_timeouts) if settings.redis_url else None, settings.cache_namespace, cache_stats,
                            LocalCache(settings.cache_local_items))
gate_cache = AsyncCache(_async_redis, settings.cache_namespace, cache_stats, LocalCache(settings.cache_local_items))
answer_cache = AnswerCache(AsyncCache(_async_redis, settings.cache_namespace, cache_stats, LocalCache(settings.cache_local_items)))
learn_cache = AsyncCache(_async_redis, settings.cache_namespace, cache_stats, LocalCache(settings.cache_local_items))
traces = TraceStore(path=settings.trace_file)

catalog = Catalog()
retriever = HybridRetriever(catalog, cache=retrieval_cache)
learn = DocsHub.from_settings(learn_cache)  # Microsoft Learn + AWS Knowledge MCP servers, and Atlas's own GCP docs MCP server
cloud_router = CloudRouter(learn)
llm = OllamaLLM()
orchestrator = Orchestrator(
    Gate.from_settings(llm, cache=gate_cache),
    {"sdk": SDKExpert(llm, retriever, use_llm=settings.agents_use_llm, fast=settings.agents_fast_path),
     "live": LiveDocsExpert(llm, learn, use_llm=settings.agents_use_llm, fast=settings.agents_fast_path),
     "synthesis": SynthesisExpert(llm, use_llm=settings.agents_use_llm, fast=settings.agents_fast_path)},
    retriever, answers=answer_cache, cloud_router=cloud_router,
    comparator=ComparatorAgent(llm, learn, use_llm=settings.agents_use_llm))


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.stopping = False
    app.state.entries = await asyncio.to_thread(catalog.build)
    app.state.retrieval = await asyncio.to_thread(retriever.build)
    app.state.gate_cache_purged = await orchestrator.gate.purge_stale_cache()
    yield
    app.state.stopping = True  # /readyz turns 503 first so a load balancer stops sending traffic while in-flight requests finish
    retriever.close()
    if route_cache.redis:
        await route_cache.redis.aclose()
    if _async_redis:
        await _async_redis.aclose()


app = FastAPI(title="Adaptive Retrieval Router", version="0.4.0", lifespan=lifespan)
app.add_middleware(prom.MetricsMiddleware)
workflow = build_workflow(AzureRouter(), retriever, learn, PermissionChecker())
route_cache = RouteCache()
prom.registry.register(prom.AppCollector(
    caches={name: (lambda n=name: cache_stats.as_dict().get(n, {})) for name in ("retrieval", "gate", "answer", "learn")} | {"route": lambda: route_cache.stats.as_dict().get("route", {})},
    sources=learn.status, probes={"redis": prom.redis_probe(settings.redis_url), "qdrant": prom.qdrant_probe(settings.qdrant_url)}))


def _gate_name() -> str:
    return "finetuned" if orchestrator.gate.scorer else "llm" if orchestrator.gate.use_llm else "heuristic"


@app.get("/livez")
async def livez():
    """Liveness: the process answers. No dependency checks on purpose: restarting the API cannot fix Redis, so a dependency outage must not kill it."""
    return {"status": "alive"}


@app.get("/readyz")
async def readyz():
    """Readiness: the SDK index and the retrieval models are loaded, so a request can be served. 503 until then (and while shutting down)."""
    if not getattr(app.state, "retrieval", None) or getattr(app.state, "stopping", False):
        raise HTTPException(503, "not ready: the index is still loading" if not getattr(app.state, "stopping", False) else "shutting down")
    return {"status": "ready", "indexed_entries": app.state.entries}


@app.get("/health")
async def health():
    return {"status": "ok", "indexed_entries": app.state.entries, "retrieval": {"strategy": retriever.strategy, **app.state.retrieval},
            "agents": {"llm": llm.model if settings.agents_use_llm else None, "gate": _gate_name()},
            "docs": learn.status(),
            "cache": {"enabled": retrieval_cache.enabled, "redis": retrieval_cache.client is not None, "fast_path": settings.agents_fast_path}}


@app.get("/metrics")
def prometheus_metrics():
    """Prometheus text format. A sync handler: scraping may probe Redis/Qdrant, which must not block the event loop."""
    return Response(prom.render(), media_type="text/plain; version=0.0.4; charset=utf-8")


@app.post("/v1/search", response_model=SearchResponse)
async def search(request: SearchRequest):
    key = "cloud-v1:" + cache_key(request.query)
    cached = await route_cache.get(key)
    inputs = {"query": request.query, "user_id": request.user_id}
    if cached:
        inputs["decision"] = cached.model_copy(update={"query": request.query})
    state = await workflow.ainvoke(inputs)
    decision = state["decision"]
    if not cached:
        await route_cache.set(key, decision)
    return SearchResponse(request_id=str(uuid.uuid4()), decision=decision,
                          cache_hit=cached is not None, warnings=state["warnings"], retrieval_confidence=state["retrieval_confidence"], results=state["results"])


@app.post("/v1/ask", response_model=AskResponse)
async def ask(request: AskRequest):
    """Gate -> activated experts -> judge. Always answers: expert failures degrade the response instead of failing it."""
    response = await orchestrator.ask(request.query, request.user_id, request.providers, request.compare)
    try:
        traces.record(response, request.query)
    except Exception:  # observability must never turn a good answer into an error
        log.exception("trace recording failed")
    return response


@app.get("/v1/traces")
async def recent_traces(limit: int = 50):
    return traces.recent(max(1, min(limit, 500)))


@app.get("/v1/traces/{request_id}")
async def one_trace(request_id: str):
    trace = traces.get(request_id)
    if trace is None:
        raise HTTPException(404, "trace not found (the buffer keeps the most recent 500)")
    return trace


@app.get("/v1/metrics")
async def metrics():
    return {"traces": traces.summary(), "cache": cache_stats.as_dict(), "gate": _gate_name(), "retrieval_index": retriever.index_id,
            "cache_enabled": retrieval_cache.enabled, "redis": retrieval_cache.client is not None,
            "l1_entries": {"retrieval": len(retrieval_cache.local), "gate": len(gate_cache.local), "answer": len(answer_cache.cache.local),
                           "learn": len(learn_cache.local)}, "pipeline": orchestrator.pipeline_id()}


class Invalidate(BaseModel):
    scope: Literal["retrieval", "gate", "answer", "learn", "all"]


@app.post("/v1/cache/invalidate")
async def invalidate_cache(body: Invalidate, x_admin_token: str = Header(default="")):
    """Explicit invalidation. Disabled unless ADMIN_TOKEN is configured; there is no other authentication in this service."""
    if not settings.admin_token or not hmac.compare_digest(x_admin_token, settings.admin_token):
        raise HTTPException(403, "cache invalidation is disabled or the admin token is wrong")
    removed = {}
    if body.scope in ("retrieval", "all"):
        removed["retrieval"] = await asyncio.to_thread(retrieval_cache.invalidate, "ret")
    if body.scope in ("gate", "all"):
        removed["gate"] = await gate_cache.invalidate("gate")
    if body.scope in ("answer", "all"):
        removed["answer"] = await answer_cache.cache.invalidate("answer")
    if body.scope in ("learn", "all"):
        removed["learn"] = await learn_cache.invalidate("learn")
    return {"removed": removed}
