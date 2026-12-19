# Adaptive Retrieval Router

[![ci](https://github.com/Arya-Apr/Adaptive-Retrieval-Router/actions/workflows/ci.yml/badge.svg)](https://github.com/Arya-Apr/Adaptive-Retrieval-Router/actions/workflows/ci.yml)

![Atlas answering three questions: a cited how-to answer, a two-cloud comparison, and a refusal for a service that does not exist](docs/demo.gif)

*An automated walkthrough (`scripts/make_demo.py`): the responses are real, the typing is scripted, and the seconds spent waiting for the model are cut.*

**Try it with one command** (needs Docker; about 3 GB of images, a few minutes the first time):

```
docker compose up --build        # then open http://localhost:3000
```

It starts the API, the web app, Redis and Qdrant. The written answers come from a local [Ollama](https://ollama.com) model on your machine (`ollama pull qwen3`, found at `host.docker.internal:11434`; change it with `OLLAMA_BASE_URL`). **Without Ollama it still starts and works in a labelled degraded mode:** retrieval and sources, no written answer. Ports are `WEB_PORT` / `API_PORT` (3000 / 8000). CI runs this exact path with no model (`scripts/smoke_compose.sh`). Not hosted anywhere yet: `docs/DEPLOY.md` explains the options and why the model is the expensive part.

Atlas answers cloud questions about **Azure, AWS and Google Cloud** from each provider's own current documentation, and for Azure also from the Python SDK installed on this machine. A Next.js interface and a FastAPI/LangGraph backend decide where to look: a smart router picks the cloud(s), a gate picks the experts, and every answer cites what was actually read.

| Decision | What the router does | Example query |
|---|---|---|
| `NONE` | Skips retrieval for a recognized greeting or acknowledgement. | “Thanks!” |
| `RAG` | Searches the installed Azure SDK reference index. | “Read container metadata and properties.” |
| `MCP` | Searches current documentation through the public Microsoft Learn MCP server. | “What is the latest Azure storage pricing?” |
| `HYBRID` | Searches both sources and merges up to ten citations. | “Compare my installed identity client with the latest guidance.” |

If a documentation source is unavailable during a hybrid search, Atlas returns the indexed matches with a warning.

## Clouds and the smart router

Each cloud is read through a documentation **MCP server**. Azure and AWS publish their own; Google's official one needs credentials that are not always obtainable, so Atlas ships its own for Google Cloud (below):

| Cloud | Server | Access |
|---|---|---|
| Azure | Microsoft Learn MCP, `https://learn.microsoft.com/api/mcp` | public |
| AWS | AWS Knowledge MCP, `https://knowledge-mcp.global.api.aws` | public, no AWS account |
| Google Cloud | **Atlas GCP docs MCP server** (`src/adaptive_router/gcp_docs_server.py`), runs inside Atlas | public documentation, no key |

The router (`src/adaptive_router/router.py`, with detection in `providers.py`) works from evidence in the wording (a cloud name, a service only one cloud has such as S3 or BigQuery, a code name such as `boto3` or `gcloud`) and from the live health of each source:

- **one cloud** clearly meant -> only its docs are read;
- **two or more named** -> each is read, each searched for its own product ("Compare S3 with Azure Blob Storage" asks AWS about S3 and Azure about Blob Storage), and the answer compares them;
- **none named, or an "equivalent / alternative" question** -> every available cloud is consulted; clouds that cannot answer are skipped with a note;
- **chosen in the UI** (Auto / Azure / AWS / Google Cloud chips, or `"providers": ["aws"]` in `POST /v1/ask`) -> exactly those, overriding the wording. A named or chosen cloud is never silently swapped for another: if it cannot answer, the answer says why.

Limits to know: the installed-SDK expert and the offline fallback only cover Azure packages, so AWS and Google Cloud answers are live-documentation only (indexing boto3 and google-cloud references would be a separate piece of work). Answer quality for those clouds is bounded by each server's search; AWS in particular sometimes ranks a CLI code-example page above the user guide.

### The Atlas GCP docs MCP server

Google's own server (`developerknowledge.googleapis.com/mcp`) answers `403 Permission denied` until its API is enabled in a Cloud project, so Atlas has its own MCP server that reads Google Cloud's **public** documentation. It speaks real MCP and works with any MCP client, not only Atlas.

| Tool | What it does |
|---|---|
| `search_documents(query, product="", limit=8)` | finds pages. Google's site search is rendered by JavaScript, so the server reads each product's table of contents (about 170 products) and ranks page titles and addresses against the query (stemming, a small synonym table such as send to publish, concise titles first). The top results also get a one-paragraph summary taken from the page. |
| `get_document(url)` | the page as Markdown (every docs page is served as `<page>.md`), capped at 60,000 characters and flagged if cut |
| `list_products(query="")` | the product folders that have documentation |

Run it on its own: `python -m adaptive_router.gcp_docs_server` (stdio, for Claude Desktop and similar) or `... --http 8765` (streamable HTTP at `http://127.0.0.1:8765/mcp`). Atlas uses it in-process over an in-memory MCP transport by default; set `GCP_DOCS_ENDPOINT` to use a separately running one. `GCP_DOCS_BACKEND=official` switches back to Google's server (then `GOOGLE_DEVELOPER_KNOWLEDGE_API_KEY` is used, keep it in `secrets/.env`).

It is a good citizen, and each rule is enforced in code and tested: only `https` pages on `cloud.google.com` / `docs.cloud.google.com` are ever requested (redirects followed by hand and only to those hosts); `robots.txt` is read and obeyed; at most 4 requests at a time with an honest User-Agent; everything is cached in memory (tables of contents 6 h, pages 1 h) and failures are never cached.

Limits to know: it ranks page titles, not page text, so a question whose words never appear in a title can miss the best page; a cold product costs several requests to Google (2 to 8 s the first time, then cached); the layout of Google's pages is scraped, so a site redesign would need a parser update (the tests use a fake copy of that layout and would not notice, the live behaviour is what to re-check); and it covers `docs.cloud.google.com` only, not Firebase, Android or other Google developer sites.

## The comparator agent: the same job on other clouds

Ask about Amazon SQS and, besides the answer, you get one card each for **Azure Service Bus** and **Google Pub/Sub**: the equivalent service, a short how-to written from that cloud's own documentation, and its own sources (`src/adaptive_router/agents/comparator.py`).

- **Which service is the equivalent** comes from a hand-made map of about 20 kinds of service (queues, object storage, functions, NoSQL, Kubernetes, secrets, data warehouse, ML, monitoring, DNS and so on, in `providers.py`). Notes on where a match is not one-to-one are marked as curated, not as documentation.
- **When it runs:** automatically for how-to, learning, lookup and comparison questions about one cloud (or no cloud) whose service is in the map; never for small talk, troubleshooting, "what's new" or code-reference questions. The *Show the other clouds* control (Auto / Always / Never), or `"compare": true | false` in `POST /v1/ask`, overrides it.
- **Cost:** the cards run in parallel with the main answer, so the wall time grows by roughly one extra model call, not three times; but it does add one model call, one documentation search and one page fetch per card. In a local measurement (two cards) a comparison added about 1.5 to 2 s to a 6 to 8 s answer.
- **A card never breaks the answer:** a failing, slow or unconfigured cloud gets a card that says so, and the main answer is unaffected. Only fully successful comparisons are cached.
- **Limits:** equivalents are rarely identical; each card is one search, one page and one model call, so it can be partial. Google Cloud cards are written from real Google documentation through the Atlas GCP docs server, whose search is title-based (see its limits above).

## Run locally

Use Python 3.12, uv, and Node 24. From the repository root in PowerShell:

```powershell
uv venv --python 3.12
uv pip install --python .venv/Scripts/python.exe -e '.[dev]'
.\.venv\Scripts\python -m uvicorn adaptive_router.main:app --port 8000
```

In a second terminal:

```powershell
cd frontend
npm ci
npm run build
npm run start -- --hostname 127.0.0.1 --port 3000
```

Open http://127.0.0.1:3000. Try **Compare Python upload_blob with current Azure storage guidance**. The source labels distinguish installed SDK symbols from live citations. Live and hybrid searches send the query text to Microsoft's public endpoint. Use public technical questions. Local searches work offline once the embedding and reranker models have been downloaded (first start fetches about 200 MB from Hugging Face). Set `REDIS_URL` to enable route caching. The default local launch requires no database service.

## Query understanding (NLP layer) and speed

**NLP layer** (`src/adaptive_router/nlp.py`, deterministic, no model call, never raises). Before routing, a question is cleaned, typos in Azure vocabulary are repaired (`stoarge` -> `storage`), an intent is detected (learn, compare, troubleshoot, latest, how-to, reference, small talk), Azure services and code symbols are extracted, and the question is rewritten into a focused search query ("I want to learn about Azure AI, which document should I refer first?" -> `Azure AI documentation overview get started`). It is used three ways: a routing safety net (a real question can no longer fall through to the small-talk reply, and a learning question always reaches the live-docs expert; the response reports any override in `gate.adjusted`), a retrieval focus for the experts (passed through a `ContextVar`, so no expert signature changed), and source ranking (for learning questions, official training/overview pages outrank forum threads). The result is returned as `understanding` on `/v1/ask`.

**Never an HTTP 500 from `/v1/ask`.** The orchestrator has a hard deadline (`ASK_TIMEOUT_S`, default 90) and a catch-all: a crash, a timeout or odd input returns a degraded answer (raw keyword retrieval, or a plain "please try again") with a warning, and exception text is not leaked. Trace recording failures are contained too.

**Speed.** Measured on a fixed 6-question set against the local model (`loadtest/compare.py`, uncached): median 10.1 s -> 6.2 s, the comparison question 18.7 s -> 9.8 s, model calls per expert 3 to 5 -> 1. Repeats are answered in about 1 ms.
- **Fast path** (`AGENTS_FAST_PATH`, default on): experts search and verify deterministically, then make one token-capped model call, instead of letting the model drive a multi-call tool loop. Set it to `false` to restore the loops. Trade-off: the live expert reads the top-ranked page instead of the model choosing among results.
- **Two-tier caches**: an in-process L1 (LRU + TTL) in front of Redis for retrieval, gate decisions, whole answers and Microsoft Learn searches/pages. Caching works with no Redis at all, and a circuit breaker stops a dead Redis from adding its timeout to every request.
- **Answer cache**: keyed by a pipeline identity (index, gate, model, prompts, NLP version, fast path), so changing any of them makes old answers unreachable. Only complete, confident, undegraded answers are cached (1 h if they used live docs, 24 h if SDK-only). Identical concurrent questions share one computation (single-flight).
- Ollama `keep_alive` keeps the model resident between requests.

## Frontend

`frontend/` is a Next.js 16 app built with Material UI 9 (theme, layout, accessibility), Framer Motion (scroll-driven motion) and Recharts. Three pages, each a real URL (`/`, `/?tab=dashboard`, `/system`):

**Ask.** A parallax hero, then a composer (one surface with a sliding Ask the experts / Classic search switch, scrolling example chips, Enter to send, Shift+Enter for a new line, Ctrl+K to focus, cancel). The result reveals as you scroll, with a sticky scroll-spy section nav:
- **Answer**: animated confidence gauge, `[n]` citation chips (hover previews the source, click jumps to and highlights it in Sources), copy with sources, JSON export, thumbs feedback, "instant, cached N s ago" badge, and follow-up suggestions derived from the detected topics.
- **Understanding**: the NLP layer's intent, topics, code symbols, rewritten search query, typo fixes and any routing override.
- **Routing and timing**: gate scores with the 30% / 50% activation thresholds (click an active expert to jump to its card), a clickable stage waterfall (Recharts), model-vs-tool time per expert, tokens and cost from the trace.
- **Experts**: accordion per expert with status, confidence, sources and a step log with per-step timings.
- **Sources**: filter by source, sort by relevance, expandable snippets.

**How it works** (`/system`). Replaces the row of status chips the header used to show (`online`, `retrieval: hybrid + rerank`, `gate: finetuned`, `fast path`, `cache: L1+Redis`), which were jargon with no explanation. The header now has one status dot (online / connecting / offline) that links here. The page shows the live value of each of those five settings from `/health`, then explains each: what it means, how it is used while a question is answered, what the alternative values mean, and where to see it in the app. Each has an interactive demo: the retrieval stages per strategy next to the measured MRR, a gate simulator that runs the real activation rule (30% / 50%, ported from `select_experts`), the tool-loop vs fast-path timings, and a stepper that follows a request through L1, Redis and compute (new question, repeat, after a restart, Redis down). A seven-step tour of one question and a glossary complete it. Numbers on the page come from this README's measurements; the page says where a sample was small.

**Dashboard.** Live (5 s refresh) KPIs and charts from `/v1/metrics` (stage p50/p95, expert activations, cache hit rate per layer, which gate decided) plus a clickable table of recent traces with a JSON inspector.

Also: persisted history drawer (pin, remove, re-run; stored in this browser only), light/dark theme, error boundary around the result views, abortable requests with a client timeout and retry for reads, a status dot, and `prefers-reduced-motion` support (scroll and entrance animations are disabled). The Next.js rewrite proxy timeout is raised to 120 s: its 30 s default turned slow but successful answers into HTTP 500s. Set `ROUTER_API_URL` if the API is not on `127.0.0.1:8000`.

Verified by `npm run build` and by driving the production build in headless Chrome (`playwright-core`) against the real backend, Redis, Qdrant and Ollama: ask, citation click, expert expand, cache hit on repeat, follow-ups, history, dashboard, every System-page demo and the tab/status links, dark mode, 390 px mobile width with no horizontal overflow, reduced-motion mode, and no console errors. Scroll frame times were sampled in headless Chrome (software rendering): a median of 6 ms with nearly no frames over 33 ms on both pages. There are no automated frontend tests, and it was only checked in Chrome.

## SQL and retrieval

On startup, the API rebuilds a SQLite FTS5 index from the installed Azure Identity and Blob Storage packages. Each entry contains its API symbol, docstring, package version and Microsoft Learn citation. One transaction replaces the index and validates row count and citation uniqueness before commit. Parameterized MATCH queries use stemming, weighted BM25 ranking and SQL snippet extraction. The earlier PostgreSQL/pgvector schema remains in `db/init.sql` but is not used.

The same entries are also embedded and stored in **Qdrant**, and `retrieval_strategy` selects how a query is answered:

| Strategy | What runs |
|---|---|
| `bm25` | SQLite FTS5 only (the original path) |
| `dense` | Qdrant nearest-neighbour search over `BAAI/bge-small-en-v1.5` embeddings |
| `hybrid` | BM25 top 20 and dense top 20, merged with reciprocal rank fusion (k=60) |
| `hybrid_rerank` (default) | the merged top 20, re-scored by the `cross-encoder/ms-marco-MiniLM-L-6-v2` cross-encoder; the top 5 are returned |

Design choices:

- **Qdrant over pgvector.** For a local, single-developer project Qdrant runs embedded in the API process (`QdrantClient(path=...)`) with no service to start, and the identical client API talks to a Qdrant server when `QDRANT_URL` is set. pgvector would need a Postgres server with the extension installed, and gives joins and ACLs this corpus does not need. The trade-off: embedded mode locks its storage folder to one process (the evaluation uses its own folder, `.arr/qdrant-eval`), and server mode is configured in `docker-compose.yml` but has not been exercised in this repository's tests.
- **Local open embedding model over an API.** The corpus is 256 short documents, so a 33M-parameter model embeds it in seconds on CPU, queries never leave the machine, results are reproducible, and there is no key or per-call cost. bge-small's 384 dimensions match the unused schema in `db/init.sql`.
- **Index invalidation.** Collection names embed a hash of the embedding model and every indexed document. A changed SDK version or model creates a new collection; an unchanged one is reused without re-embedding; superseded collections are deleted.
- **Graceful degradation.** If the vector index or the reranker fails, the request is answered by the next-best strategy and the response carries a warning rather than an error.

The live adapter initializes an MCP session, discovers the search tool and accepts HTTPS citations from learn.microsoft.com. Within each source, results retain their native rank. The merge uses reciprocal rank to interleave results and deduplicates by URL. The confidence field is a heuristic. All sources contain public documentation.

## Multi-agent orchestration (`POST /v1/ask`)

`/v1/ask` replaces the single routing classifier with a sparse mixture of expert agents. `/v1/search` is unchanged.

1. **Gate.** An LLM scores three experts from 0 to 1 and activates the top one, or the top two when the runner-up scores at least 0.5. If nothing reaches 0.3 (a greeting) no expert runs. If the LLM is unreachable or returns garbage, a heuristic gate (the original regex router plus a comparison cue) takes over and the response says so.
2. **Experts**, each with its own tool-use loop (at most 4 model calls):

| Expert | Owns | Tools |
|---|---|---|
| `sdk` | the Phase 1 hybrid + rerank retrieval | `search_sdk`, `inspect_sdk` (resolves a symbol in the *installed* package and returns its real signature) |
| `live` | the documentation adapters (Microsoft Learn, AWS Knowledge, the Atlas GCP docs server) chosen by the router | `search_learn`, `fetch_page` (reads a result page; only result numbers are accepted, never URLs) |
| `synthesis` | comparison queries only; runs after the other two and merges their evidence | `read_evidence` |

3. **Judge.** Deterministic, no model call. It prefers a confident comparison, otherwise shows each expert's answer under its own label; flags low-confidence answers instead of asserting them; discounts overall confidence when an activated expert failed; and renumbers every `[n]` marker into one global citation list, one entry per distinct URL.
4. **Fallbacks.** Each expert runs under a timeout and its exceptions are contained. An expert whose LLM call fails still answers from its tools (`degraded`). A comparison whose live half failed returns the SDK half with a warning. If every expert fails, the closest raw keyword-retrieval entries are returned, labelled as such. The endpoint always answers.

Citations are built only from evidence the tools returned; the model writes `[n]` markers, and a marker that names no real evidence is dropped. Every symbol an SDK answer cites is checked against the installed package, and an unverifiable one is removed. Confidence is computed from that evidence, not self-reported by the model. It is an uncalibrated heuristic: the SDK expert's confidence saturates near 1.0 for any plausible hit, so the live expert's (about 0.7 to 0.95) is currently the more informative number.

The agent LLM is local Ollama (`OLLAMA_MODEL`, default `qwen3:latest`). A request takes roughly 12 to 20 seconds on the development laptop's RTX 4060; the gate is about 0.9 seconds of that. Tests use scripted stand-in models and never need Ollama.

## Production behaviour: tracing, caching, regression gate, load test

**Tracing.** Every `/v1/ask` produces one trace: gate method and scores, experts activated, wall time per stage (`gate`, `experts`, `synthesis`, `judge`, `total`), model time vs tool time per expert, LLM calls and tokens, and a cost estimate (`$0` for local Ollama; set `COST_PER_1K_*_TOKENS` to price a hosted model). Each trace goes to the `atlas.trace` logger as one JSON line, to a 500-entry ring buffer (`GET /v1/traces`, `/v1/traces/{request_id}`), and optionally to `TRACE_FILE`. Traces store a hash of the query, never its text, unless `TRACE_LOG_QUERIES=true`. `GET /v1/metrics` aggregates them (p50/p95 per stage, gate methods, expert activations, tokens, cache hit rates).

**Caching (Redis, `REDIS_URL`; unset = no cache).** Two layers, both keyed by the identity of what produced the value, so a stale entry cannot be served:

| Layer | Key contains | Changes when |
|---|---|---|
| retrieval | index id (hash of embedding model + every indexed document), reranker, strategy, k, pool, RRF k, normalised query | the SDK package, the embedder or any retrieval parameter changes |
| gate | gate id (hash of adapter config + weights, or prompted model + prompt), normalised query | the LoRA adapter is retrained or the gate prompt/model changes |

Raw gate scores are cached and thresholds are applied after the lookup, so retuning thresholds needs no invalidation. Old-identity entries are unreachable and are purged at startup; `POST /v1/cache/invalidate {"scope": "retrieval|gate|all"}` (header `X-Admin-Token`, disabled unless `ADMIN_TOKEN` is set) is the explicit hammer. Degraded results and fallback gate decisions are never cached, a TTL bounds anything else, and every Redis error is counted and swallowed (the cache fails open; Redis timeouts are 300 ms).

**Regression gate.** `python evaluation/check_regression.py` compares `evaluation/results.json` with `evaluation/baseline.json` (44 metrics: original routing and hit@5/MRR, recall@5 and MRR@10 for every strategy and split, expert-selection accuracy for each gate) and exits 1 on any drop. Metrics that were not re-measured are reported `SKIPPED`, never passed; `--strict` fails on them. `--update-baseline` accepts new numbers deliberately. `.github/workflows/regression.yml` runs it in CI (the workflow itself has not been run on GitHub).

**Load test** (`loadtest/run.py`; RTX 4060 laptop, real Redis 7.4, real Qdrant server, Ollama `qwen3:latest`, fine-tuned gate; raw numbers in `loadtest/results.json`):

| Scenario | n | clients | throughput | p50 | p95 |
|---|---|---|---|---|---|
| `/v1/ask`, cold caches | 8 | 1 | 0.10 req/s | 7.3 s | 24.6 s |
| `/v1/ask`, cold caches | 8 | 4 | 0.17 req/s | 21.3 s | 24.5 s |
| `/v1/ask`, same queries again (warm) | 16 | 4 | 0.16 req/s | 22.5 s | 36.6 s |
| `/v1/search`, warm | 100 | 16 | 8.6 req/s | 1.5 s | 3.7 s |

**The bottleneck is the local LLM, not retrieval, the gate or Redis.** Across 33 `/v1/ask` traces the experts stage had p50 17.0 s of an 18.4 s total; the gate was 58 ms (p50) and the judge under 1 ms. Inside the experts, model calls took 597 s against 59 s in tools (91% / 9%); the 33 requests made 132 LLM calls and 71.7k prompt + 7.7k completion tokens. Synthesis (a second model pass) adds about 7 s when it runs. Going from 1 to 4 clients raised throughput only 1.7x because Ollama serialises generation on one GPU; the extra latency is queueing.

**What caching bought.** Retrieval, measured directly: 99 ms cold (GPU) vs 0.32 ms warm, about 300x. The gate: 16/16 warm lookups hit. But end-to-end `/v1/ask` latency did not move (warm p50 22.5 s vs cold 21.3 s, within noise), because the cached layers are about 150 ms of an 18 s request and the expert model loops are not cached. Retrieval hit rate in the warm `/v1/ask` run was only 13/26: the expert model rewrites its search queries differently from run to run, so the cache key differs. Caching therefore protects `/v1/search`-style traffic and the GPU's retrieval throughput (cold retrieval saturates near 14 queries/s on this GPU), not agent latency. Cutting `/v1/ask` latency needs fewer or cheaper model calls (a smaller expert model, a cached final answer keyed by gate + evidence, or skipping the loop when retrieval confidence is high), not more cache. Two of 33 requests were degraded.

## Observability and operations

Prometheus metrics at `/metrics`, `/livez` and `/readyz` probes, a provisioned Grafana dashboard, five alerts with a runbook, a small Kubernetes deployment, and a recorded incident drill.

![The Atlas Grafana dashboard after a load test](docs/img/dashboard.png)

```
docker compose --profile observability up --build     # adds Prometheus :9090 and Grafana :3001; plain `docker compose up` is unchanged
```

| | |
|---|---|
| `docs/OBSERVABILITY.md` | what is measured and why, label rules, alert thresholds and their justification, what was deliberately left out |
| `docs/RUNBOOK.md` | per alert: symptoms, how to confirm, likely causes, mitigation, verification; plus a capacity note (the local model is the bottleneck, not retrieval) |
| `docs/DRILL.md` | a real failure drill (Redis stopped, one documentation source blocked, overload): what fired, when, and what did not work |
| `k8s/README.md` | kustomize manifests for kind, probes, measured resource requests, what is and is not tested |
| `ops/` | Prometheus config, alert rules with `promtool` unit tests, Grafana provisioning |

**Limits, stated plainly:** single node, one API replica tested, `kind` is not production, no Alertmanager (alerts are visible but nothing is notified), no tracing backend or log aggregation,
and latency is dominated by the local language model. The alert thresholds come from one laptop and one model.

## Evaluation results

Two query sets are used. The **frozen set** is the developer-authored benchmark: 28 hand-labeled routing queries, 12 of which name a target SDK symbol in the 256-entry index. It is never edited, so numbers stay comparable across phases. The **expanded set** (`evaluation/retrieval_cases.json`) adds 108 symbol-lookup queries, authored by the assistant from the indexed docstrings (mostly paraphrases that avoid the symbol's own words), with every target checked against the index. Where several symbols are equally correct (for example `BlobClient.delete_blob` and `ContainerClient.delete_blob`), any of them counts. It is split 65/22/21 into train/val/test with a fixed seed for later fine-tuning work. Because the author of the expanded set also wrote the retrieval system, treat it as a development set, not independent evidence.

Metrics: *recall@5* is the share of queries with an acceptable target in the top 5. *MRR@10* gives a first-place target 1 point, second place ½, and a target outside the top ten zero.

### Routing (unchanged by the retrieval work)

| Metric | Queries | Atlas | Baseline |
|---|---:|---:|---|
| Correct routing decision | 28 | 24/28 (85.7%) | 12/28 (42.9%), always choose RAG |

### Expert selection (Phase 2)

`evaluation/routing_cases.json` labels every query with the experts that should handle it (`sdk`, `live`, `both` = `{sdk, live}` without a comparison, `synthesis` for comparisons, `none`). The 28 frozen queries keep the developer's routes (I added the expert labels; the six HYBRID queries were split into four comparisons and two non-comparisons). The remaining 200 are train/val/test cases: the 108 SDK-lookup queries plus 92 written for the other classes. A case is correct only if the gate's *selected set* equals the gold set. *Route-equiv.* maps a selection back to NONE/RAG/MCP/HYBRID so it can be compared with the old router's 24/28.

| Gate | Frozen 28 exact | Frozen 28 route-equiv. | Val 41 exact | Test 39 exact | All 228 macro-accuracy | Experts selected |
|---|---:|---:|---:|---:|---:|---:|
| Heuristic (the old router, mapped) | 24/28 (0.857) | 24/28 | 0.732 | 0.846 | 0.666 | 1.07 |
| LLM-prompted (`qwen3:latest`) | 25/28 (0.893) | 27/28 | 0.878 | 0.692 | 0.858 | 1.14 |
| **LoRA fine-tuned (Phase 3)**, 5-seed mean ± std | 0.886 ± 0.027 | n/a | 0.951 (chosen seed; used for selection) | **0.908 ± 0.048** | not comparable: includes its training data | 1.04 |

Macro-accuracy averages the five classes, because the set is 47% SDK queries. The two gates fail differently. The heuristic gate is near-perfect on SDK queries (0.98) because it defaults to RAG, but gets only half the live-docs queries and 3 of 16 greetings. The LLM gate handles live (0.94), both (1.0) and none (1.0) well, but misreads abstractly worded SDK questions as documentation questions (sdk 0.76) and mistakes comparisons for "needs both" (synthesis 0.59; 1 of 6 on test). On the SDK-heavy test split that makes it *worse* than the heuristic. No prompt tuning was done after seeing errors, so these are first-attempt numbers. Phase 3 replaces this gate with a fine-tuned model trained on the train split. The sparsity is real: on average 1.14 experts are selected and 1.31 run, against 3 if all were always activated. Several `sdk` labels are inherently ambiguous because they are paraphrases that never say "SDK" (for example, "Rule describing how long deleted data is kept").

### Fine-tuning (Phase 3)

Reproduce with `python training/train_gate.py grid` then `final`, and `python training/train_embedder.py search` then `final`. Training uses the local GPU (RTX 4060, 8 GB; the whole gate grid takes under 3 minutes). Weights are written to `models/` (git-ignored); per-seed and per-variant results are committed in `training/results/`. The API picks the fine-tuned gate automatically when `models/gate-lora` exists (`GATE_BACKEND=auto`), and otherwise keeps using the prompted gate.

**Use the fine-tuned gate without retraining.** `python scripts/package_adapter.py` builds the release files (the three adapter files, a model card generated from the committed results, checksums, a zip) into `release/`; publishing needs your Hugging Face or GitHub account, and the script prints the exact commands. Anyone can then install it with `python -m adaptive_router.fetch_adapter --repo <user>/atlas-gate-lora` (or `--url <release asset> --sha256 <hash>`, which refuses a download without a matching checksum). **The adapter is not published yet**, so that command has nothing to download until it is. The base model, `Qwen/Qwen3-0.6B`, downloads from Hugging Face the first time the gate runs.

**Gate.** `Qwen/Qwen3-0.6B` with a LoRA adapter (r=16, all linear layers) and a 3-way sigmoid head, trained on the 120 `train` queries to predict which experts to activate. Because the head is trained with binary cross-entropy, its outputs are real activation probabilities, so the 0.3 and 0.5 thresholds apply to them directly. The learning rate, rank and epoch count were chosen on `val` (3 seeds per configuration), the seed was chosen on `val`, and `test` and the frozen 28 were each evaluated once, for every seed.

| Gate | Test 39: exact | Frozen 28: exact | Latency per query |
|---|---:|---:|---:|
| Heuristic | 0.846 | 0.857 (24/28) | under 1 ms |
| Prompted `qwen3:latest` (before) | 0.692 | 0.893 (25/28) | about 900 ms |
| LoRA fine-tuned (after), mean ± std over 5 seeds | **0.908 ± 0.048** | 0.886 ± 0.027 | 59 ms |
| LoRA fine-tuned, the seed chosen on val | 38/39 (0.974) | 26/28 (0.929) | 59 ms |

Read this honestly. The gain is on the expanded test split, which was written by the same author as the training data and so shares its style. On the 28 independently written frozen queries the fine-tuned gate is level with the prompted one (0.886 vs 0.893 on average; the chosen seed is one query better), so there is no evidence it generalizes better to a different author's phrasing. What it does fix is the prompted gate's weak class: on the comparison queries the model never trained on (frozen, val and test, 16 in all), `synthesis` goes from 8 correct to 14, and the gate is about 15 times faster. Seed-to-seed spread is large with 120 training examples (test exact 0.846 to 0.974, frozen 0.857 to 0.929), which is why the mean is reported next to the chosen seed.

**Embedding model.** `bge-small-en-v1.5` was tuned contrastively (in-batch negatives plus one mined hard negative per pair, correct answers for other queries masked out) on the 73 query-to-symbol pairs of the expanded set's train split. Three variants were compared on `val`: eval pairs only (dense MRR 0.855), plus hard negatives (0.861, chosen), and plus pseudo-queries mined from docstrings (0.815, worse). Best epoch was 1 in nearly every run: with so few pairs the model overfits at once.

| Retrieval (MRR@10 / recall@5) | Frozen 12 | Test 21 | All 108 |
|---|---:|---:|---:|
| `dense`, base | 0.669 / 1.000 | 0.743 / 0.810 | 0.712 / 0.861 |
| `dense`, tuned | 0.753 / 1.000 | 0.728 / 0.857 | 0.765 / 0.889 |
| `hybrid`, base | 0.644 / 0.833 | 0.849 / 0.952 | 0.764 / 0.907 |
| `hybrid`, tuned | 0.652 / 0.833 | 0.811 / 0.952 | 0.782 / 0.907 |
| `hybrid_rerank` (default), base | 0.660 / 0.917 | 0.844 / 0.905 | 0.802 / 0.898 |
| `hybrid_rerank` (default), tuned | 0.660 / 0.917 | 0.848 / 0.905 | 0.804 / 0.898 |

The tuned model helps dense-only retrieval on the frozen set, but not on test (MRR 0.743 to 0.728), and it makes no measurable difference to the default `hybrid_rerank` pipeline, because the cross-encoder reorders the candidates either way. The default embedding model therefore stays `bge-small-en-v1.5`; the tuned model is an opt-in (`EMBEDDING_MODEL=models/bge-small-atlas`, and the Qdrant collection rebuilds itself). With 73 pairs the whole effect is within noise.

**Latency side effect.** Installing the CUDA build of PyTorch moved the embedder and cross-encoder onto the GPU with no code change: `hybrid_rerank` fell from 560 ms to 68 ms per query on the same machine (`hybrid`: 18 ms to 9 ms).

### Retrieval by strategy

| Strategy | Frozen 12: recall@5 | Frozen 12: MRR@10 | Expanded 108: recall@5 | Expanded 108: MRR@10 | Mean latency |
|---|---:|---:|---:|---:|---:|
| title-only BM25 (original baseline) | 7/12 | 0.383 | 0.602 | 0.406 | n/a |
| `bm25` (**Atlas before Phase 1**) | 9/12 | 0.438 | 0.815 | 0.680 | 3.5 ms |
| `dense` | 12/12 | 0.669 | 0.861 | 0.712 | 18.6 ms |
| `hybrid` | 10/12 | 0.644 | 0.907 | 0.764 | 18.1 ms |
| `hybrid_rerank` (**default**) | 11/12 | 0.660 | 0.898 | 0.802 | 576.6 ms (CPU) |

What the paired bootstrap on per-query reciprocal rank says (95% confidence intervals):

- Hybrid beats BM25: +0.084 MRR on the expanded set (CI 0.037 to 0.135) and +0.206 on the frozen 12 (CI 0.079 to 0.352).
- Reranking over hybrid is **not** shown to help: +0.039 MRR on the expanded set (CI −0.018 to +0.099), +0.016 on the frozen 12, and it lost one recall@5 query. It costs about 30 times the latency on CPU. It remains the default because it has the best MRR on aggregate and is the intended architecture; set `RETRIEVAL_STRATEGY=hybrid` to trade that for speed.
- The 21-query test split cannot distinguish BM25, hybrid and rerank (all within ±0.01 MRR); only hybrid over dense-only is clear there.

Both retrieval baselines use the same tokenizer. The title-only baseline searches symbol names, including split CamelCase names. The [per-query results](evaluation/results.json) record each route prediction and the rank of every strategy for every query.

### Where it failed

- **Release freshness.** “Are there new features in the November release?” went to `RAG`. The router missed the reference to a dated release and skipped the expected live lookup.
- **Two-source comparison.** “Compare DefaultAzureCredential with the newest authentication guidance” went to `MCP`. The freshness cue triggered live search, but the class name alone did not trigger the SDK lookup needed for `HYBRID`.
- **Method ranking (partly fixed).** “Download a blob into a stream” routed correctly, but BM25 missed `BlobClient.download_blob` in the top ten. Dense retrieval ranks it 5th, hybrid 9th, and hybrid with reranking 2nd.
- **Vocabulary the model has not learned.** Still missed by every strategy in the top 5: “Exchange an incoming user token…” (`OnBehalfOfCredential`), “Stop a blob from being changed or deleted for a retention period” (`BlobClient.set_immutability_policy`), and “How can I see a blob's size and last modified time without downloading it?” (`BlobClient.get_blob_properties`). The reranker also pushed `ObjectReplicationPolicy` from first place to seventh on “Rules that replicate a blob to another account”.

### Independent end-to-end evaluation, and whether answers are supported by their sources

The gate's gain above is on same-style data, and the 108-query set was AI-written. `evaluation/independent/` is the start of a better test: 40 fresh questions asked of the running system (Azure, AWS and Google Cloud, plus comparisons, troubleshooting and three questions about services that do not exist), scoring the whole answer, not retrieval alone. See `evaluation/independent/README.md` for the rules and how to add your own.

**All 40 questions were written by the AI assistant that helped build Atlas, before the first run, and not changed after seeing results.** That makes them fresh, not independent. The report has a separate `author: human` row that is empty until a person adds questions, and that row is the number worth quoting.

Results of the first full run (`evaluation/independent/last_run.json`; 95% Wilson intervals, which are wide at n=40):

| Measure | Result |
|---|---|
| Router consulted the right clouds | 36/36 (90% to 100%) |
| A cited source from the expected place | 34/36 = 94% (82% to 98%) |
| Answer contains the expected facts | 29/37 = 78% (63% to 89%) |
| Unanswerable question: said so, invented nothing | 2/3 (21% to 94%) |
| Wrongly refused a question it could have answered | 1/37 |
| Cited sentences supported by the page they cite | 40/51 = 78% (65% to 88%) |
| Answers with no unsupported cited sentence | 27/37 = 73% (57% to 85%) |
| Latency, uncached | p50 8.5 s, p95 16.4 s (qwen3 on a laptop GPU) |

**The "supported by source" check** (`src/adaptive_router/groundedness.py`) is deterministic: a sentence with a `[n]` marker passes when every backticked code name, every number and at least 55% of its content words appear in page `[n]`'s text. It catches invented method names, invented numbers and off-topic sentences. It cannot read meaning (a sentence that reverses the page's meaning with the same words passes, and a fair paraphrase can fail; a test pins that limit), so "supported" means "has a source behind it", not "is true". It also counts 75 factual sentences that carry no citation at all, which it cannot check.

**What the run found, read by hand, not rounded away:**

- Real wrong answers: Azure Functions' consumption-plan timeout *can* be raised (the answer said it cannot); Pub/Sub's message limit is 10 MB (the answer said about 1 MB); a BigQuery question was answered without mentioning partitioning; an auto-delete question missed lifecycle management. The support check flagged two of those four, and was silent on the others because the cited page did contain the words used.
- Retrieval misses: "Does Firestore support transactions?" and "How do I connect to Cloud SQL from Cloud Run?" cited unrelated pages, and the first one honestly said the page did not answer it.
- One invented-service question (`no-03`, "the AWS Lambda feature that delivers events to the past") was answered as if it were real, using ordinary SQS permission text. The refusal check initially missed one correct refusal ("the page does not mention ...") and I widened its wording after reading the answer, so the 2/3 is slightly generous to the system; the miss in `no-03` is a real failure.
- Routing was right on every question that has an expected cloud. That is the part of the system that held up.

### Reproduce the evaluation

```powershell
.\.venv\Scripts\python evaluation/run.py
.\.venv\Scripts\python -m pytest -q
```

The first run downloads the two models and embeds the corpus (about a minute); later runs reuse both.
