# Runbook

One section per alert (the headings are the anchors the alert annotations link to). Commands assume the compose stack (`API` = `http://localhost:8000`, or
8100 if you set `API_PORT`); for Kubernetes replace `docker compose logs api` with `kubectl -n atlas logs deploy/api` and `curl $API` with a port-forward.
What actually happened when each failure was injected is in `docs/DRILL.md`.

Useful everywhere:

```sh
curl -s $API/health | python -m json.tool          # index, retrieval strategy, and every documentation source (healthy? failed count? note)
curl -s $API/v1/traces?limit=20                    # the last requests: stages, degraded, warnings count (traces hold a query hash, not the text)
curl -s $API/metrics | grep -E '^atlas_(upstream|degraded|in_flight)'
docker compose ps                                  # health of api, web, redis, qdrant
```

## AtlasHighErrorRate

**Meaning.** More than 5% of requests returned 5xx for 5 minutes. Atlas is built to degrade instead of failing, so this is a bug or a crash, not normal.

**Confirm.** Dashboard: *Error rate* and *Request rate* panels (which endpoint?). `curl -s $API/metrics | grep 'status="5'` shows the endpoint and code.
`docker compose logs api --tail 200 | grep -i -B2 -A15 traceback` finds the exception. `docker inspect -f '{{.State.OOMKilled}} {{.RestartCount}}' <api container>`
tells you whether it is being killed for memory (limit 3 Gi on Kubernetes; the peak measured was 2.5 Gi).

**Likely causes.** A code bug in a handler (the traceback names it); out-of-memory under many concurrent searches; a bad deploy.

**Mitigate.** If it started with a deploy, roll back (`kubectl -n atlas rollout undo deploy/api`, or redeploy the previous image). If it is memory, lower search
concurrency or raise the limit (measure first). Restarting buys time but fixes nothing.

**Verify.** The 5xx ratio returns to 0 on the dashboard and the alert resolves after the 5-minute window empties.

## AtlasAskLatencyHigh

**Meaning.** `/v1/ask` p95 has been above 30 s for 10 minutes. The measured baseline is 24.6 s with one client, so this means slower than the system's best case, or overload.

**Confirm.** *`/v1/ask` latency* panel, then *Stage time (p95)*: which stage grew? `experts` and `gate` are mostly model time. *In-flight requests* rising while the request rate stays flat means
queueing behind the model. `curl -s localhost:11434/api/ps` shows whether Ollama has the model loaded (a cold load adds many seconds) and `nvidia-smi` whether the GPU is busy
with something else. `curl -s $API/health` shows `agents.gate`: `llm` (prompted, slow) instead of `finetuned` (about 60 ms) means the LoRA adapter is not mounted.

**Likely causes.** Too many concurrent asks for one model (it serialises: see the capacity note below); the model was unloaded and is cold; another process is using the GPU;
the gate fell back to the prompted model; the model server is overloaded.

**Mitigate.** Shed or slow the load. Make sure the model is warm (`OLLAMA_KEEP_ALIVE` is 30 m by default). Mount the LoRA adapter so the gate stops costing seconds
(`python -m adaptive_router.fetch_adapter`). Beyond that you need a faster model or more model capacity; more API replicas do not help (the API is not the bottleneck).

**Verify.** p95 back under 30 s on the dashboard; the alert needs the 5-minute window to clear.

### Capacity (from `loadtest/results.json`, local qwen3 model on a laptop GPU)

| Scenario | Concurrency | Throughput | p50 | p95 |
|---|---|---|---|---|
| ask, cold | 1 | 0.10 req/s | 7.3 s | 24.6 s |
| ask, cold | 4 | 0.17 req/s | 21.3 s | 24.5 s (8 requests) |
| ask, warm caches | 4 | 0.16 req/s | 22.5 s | 36.6 s (16 requests) |
| `/v1/search` (no model) | 16 | 8.6 req/s | 1.5 s | 3.7 s |

One replica stayed inside the 30 s target at **one** concurrent question and was at or over it at **four**. Going from 1 to 4 clients raised throughput only from 0.10 to 0.17 req/s
while p50 tripled: the requests queue behind one model. The bottleneck is the local LLM, not retrieval: 91% of expert time in the load run was model time
(597 s of 656 s), and the search endpoint, which makes no model call, handled 50 times the request rate. So the sustainable load for this setup is roughly **10 questions a minute**, and
adding API replicas would not raise it. The samples are small (6 to 16 requests per scenario), so treat these as orders of magnitude. A later run through the
container image, which uses the prompted gate, measured cold p95 48.8 s at concurrency 1 (see `docs/DRILL.md`), which is why the gate matters.

## AtlasDegradedRatioHigh

**Meaning.** More than 20% of answers were degraded (a source or the model was unavailable) for 10 minutes. The baseline in the load test was 6%.

**Confirm.** *Degraded response ratio* panel. Then find the cause: the *Upstream up* panel (is a source or Redis down? that alert usually fires too), and the warnings on
recent answers: `curl -s $API/v1/traces?limit=50` (the `degraded` and `warnings` fields), or ask a question and read `warnings` in the response. `LLM unavailable (ConnectError ...)` means the model
server cannot be reached; `<source> failed N times in a row` means a documentation source. `curl -s $API/health | python -m json.tool` lists each source's `note`.

**Likely causes.** The model server (Ollama) is down or unreachable (`OLLAMA_BASE_URL`); a documentation source is down; a deployment that has **no model by design** (100% degraded, this alert is then expected: silence it for that environment).

**Mitigate.** Restore the model server or the source. Degraded answers are still useful (sources, no prose), so this is a quality alert, not an outage.

**Verify.** The ratio falls on the dashboard. Degraded answers are never cached, so recovery is immediate once the dependency is back.

## AtlasUpstreamDown

**Meaning.** `atlas_upstream_up{source=...}` has been 0 for 5 minutes. `source` is `azure`, `aws`, `gcp` (a documentation source), `redis` or `qdrant`.

**Confirm.** *Upstream up* panel names the source. `curl -s $API/health` shows the source's `failed`, `healthy` and `note` (which includes the last error).
For Redis: `docker compose ps redis`; for Qdrant: `curl -s localhost:6333/readyz` from the host (compose does not publish it; use `docker compose exec qdrant bash` or the container health). For a documentation source, try its
site from the same network (`docker compose exec api python -c "import urllib.request; print(urllib.request.urlopen('https://cloud.google.com', timeout=10).status)"`).

**What happens meanwhile (observed in the drill, `docs/DRILL.md`).**
Redis down: requests keep working, served by the in-process caches and computed fresh, with the shared cache lost. A blocked documentation source: questions that need it degrade
and say so; other clouds are unaffected. Qdrant down: dense retrieval is skipped and keyword search answers, with a "vector index unavailable" warning (covered by a test).

**Likely causes.** The dependency crashed or was restarted; a network or DNS problem; the provider's site is down or blocking; a proxy or firewall change.

**Mitigate.** Restart the dependency (`docker compose start redis`), fix the network, or wait for the provider. Nothing in Atlas needs to be restarted: sources recover on their next successful call.

**Verify.** The gauge returns to 1. A documentation source only changes when a question uses it, so send one that needs it (for example a Google Cloud question for `gcp`).

## AtlasTargetDown

**Meaning.** Prometheus could not scrape the API for a minute. The API may be down, not responding, or unreachable.

**Confirm.** `docker compose ps api` (is it running? healthy?), `curl -s -o /dev/null -w '%{http_code}\n' $API/livez`, `curl -s $API/readyz` (503 while loading or stopping),
`docker compose logs api --tail 100`, `docker inspect -f '{{.State.OOMKilled}} {{.RestartCount}} {{.State.ExitCode}}' <container>`. In Prometheus: Status > Targets shows the scrape error.

**Likely causes.** A crash or restart loop (OOM, startup failure such as a model download that cannot complete); still starting (the first start downloads about 150 MB); a network problem between Prometheus and the API.

**Mitigate.** If it is starting, wait (`/readyz` turns 200). If it is crash-looping, read the logs for the first error. If it is OOM-killed, raise the memory limit after measuring. Redis, Qdrant or the model being down does **not** make the API unreachable, so look at the API itself.

**Verify.** The target is `UP` in Prometheus and `/readyz` returns 200.
