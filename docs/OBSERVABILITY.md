# Observability design

What Atlas measures, why, and what was deliberately left out. Everything here is built and tested; the limits are listed at the end.

![The Atlas Grafana dashboard after a load test](img/dashboard.png)

*The provisioned dashboard after `loadtest/run.py` against the compose stack with the real model. The wide latency and the high degraded ratio at the
start are real: that run used the container image, which has no LoRA gate adapter, so the (slow) prompted gate ran.*

## Run it

```
docker compose --profile observability up --build        # the default `docker compose up` is unchanged
# Grafana    http://localhost:3001   (anonymous viewer; admin / $GRAFANA_ADMIN_PASSWORD, default admin; the dashboard is the home page)
# Prometheus http://localhost:9090   (targets, alerts)
# raw        http://localhost:8000/metrics
```

Both are published on 127.0.0.1 only. On Kubernetes see `k8s/README.md`.

## One source of truth

Atlas already recorded a trace per `/v1/ask` (`tracing.py`): stage timings, tokens, model calls, degraded flag. The Prometheus series are fed from **that same
trace dictionary** (`TraceStore.record` calls `metrics.observe_trace`), so `/metrics` and the JSON `/v1/metrics` the dashboard UI uses cannot disagree. The
cache and source-health series are read at scrape time from counters the app already keeps (`caching.Stats`, `DocsHub.status()`), not duplicated. The JSON
endpoints (`/health`, `/v1/metrics`, `/v1/traces`) are unchanged. Recording is fail-soft: an exception inside metrics code is logged and swallowed, and a test
proves a request still succeeds when every metric object is broken.

## The series

| Series | Type | Labels | Answers |
|---|---|---|---|
| `atlas_requests_total` | counter | `endpoint`, `status` | rate and error ratio |
| `atlas_request_duration_seconds` | histogram | `endpoint` | latency percentiles |
| `atlas_stage_duration_seconds` | histogram | `stage` | where `/v1/ask` time goes (gate, experts, synthesis, judge, cache) |
| `atlas_ask_requests_total`, `atlas_degraded_responses_total` | counters | none | degraded ratio |
| `atlas_cache_requests_total` | counter | `cache`, `result` | hit ratio per cache (route, retrieval, gate, answer, learn) |
| `atlas_llm_calls_total`, `atlas_tokens_total` | counters | `kind` (prompt, completion) | model load and cost; cache hits make no calls |
| `atlas_upstream_up`, `atlas_upstream_errors_total` | gauge, counter | `source` (azure, aws, gcp, redis, qdrant) | is each dependency reachable |
| `atlas_in_flight_requests` | gauge | none | queueing behind the model |

**Label rules.** Only small closed sets. `endpoint` is the route *template* (`/v1/traces/{request_id}`), never the URL, and unknown paths collapse to
`unmatched`; `stage` is whitelisted (anything else becomes `other`); `cache` and `source` are fixed lists. Never the query text, user id or request id, so
cardinality is bounded by the code, not by traffic (a test checks that ids never reach a label). Probe and scrape endpoints (`/metrics`, `/livez`,
`/readyz`, `/health`) are excluded from request metrics, otherwise they would swamp the rate and drag the latency percentiles down.

**Histogram buckets** run to 120 s because the model is slow (measured p95 25 to 49 s); the usual web defaults stop at 10 s and would put every answer in the last bucket.

**What "upstream up" means.** A documentation source is 0 after **3 consecutive failed calls** (the same rule as its circuit breaker) and returns to 1 on
its next success. It therefore changes only when there is traffic: with no questions it keeps its last value. Redis and Qdrant are probed (a ping and
`/readyz`, at most once every 5 s per scrape). When `QDRANT_URL` or `REDIS_URL` is empty (in-process modes) there is nothing to be down and no series.

## Alerts and why these thresholds

Rules are in `ops/alerts.yml`, unit-tested with `promtool test rules ops/alerts_test.yml` (each alert has a "fires" and a "stays quiet" case), and each has a
runbook section in `docs/RUNBOOK.md`.

| Alert | Condition | Why |
|---|---|---|
| AtlasHighErrorRate | 5xx share of requests above 5% for 5 min, and at least about 3 requests in 5 min | Atlas degrades instead of failing, so a 5xx is a bug or a crash and 5% is generous. The traffic guard stops one failure on an idle system paging anyone. |
| AtlasAskLatencyHigh | `/v1/ask` p95 above 30 s for 10 min | `loadtest/results.json` measured p95 24.6 s with one client and 36.6 s with four on the local model. 30 s is 20% over the single-client best case. **Specific to a local 8B model**: a hosted model would justify a much lower number. |
| AtlasDegradedRatioHigh | more than 20% of answers degraded for 10 min | the load-test baseline was 2 of 33 (6%); 20% is over three times that. A deployment with no model is 100% degraded by design and will fire this. |
| AtlasUpstreamDown | `atlas_upstream_up == 0` for 5 min | rides out one flaky call and the 30 s circuit-breaker cooldown, but not a real outage. |
| AtlasTargetDown | `up{job="atlas"} == 0` for 1 min | four missed scrapes: crashed, not responding, or unreachable. |

Thresholds come from one laptop and one model. They are a defensible starting point, not tuned on production traffic.

## Health checks

`/livez` answers if the process runs and checks nothing else (restarting the API cannot fix Redis). `/readyz` is 503 until the index and models are loaded and
while shutting down. `/health` is unchanged. Compose uses `/readyz` for the API and orders startup by health; Kubernetes uses `/livez` for liveness,
`/readyz` for readiness and a startup probe.

## Deliberately not done (out of scope unless asked)

OpenTelemetry or any distributed-tracing backend; a service mesh; Helm; Terraform; a Prometheus operator or ServiceMonitors; **Alertmanager** (alerts are
visible in Prometheus and Grafana, but nothing sends a notification); log aggregation (traces are logged as JSON lines to stdout and kept in a 500-entry ring
buffer, nothing collects them); long-term metric storage (2 days of retention locally, an `emptyDir` on Kubernetes); autoscaling; SLO and burn-rate alerts.

## Known limits

Single node, single API replica tested. kind is not production. The local language model dominates latency, so the latency alert measures the model more than
the code. The container image has no LoRA gate adapter, so it uses the slower prompted gate unless you mount one. The upstream gauge is traffic-driven. Metrics
are per process: with several replicas the series must be summed (and `/v1/metrics`, which reads an in-memory buffer, shows only one pod).
