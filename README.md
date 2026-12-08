# Adaptive Retrieval Router

Azure Python developers often need to answer two different questions in the same search: what their installed SDK supports and what Microsoft recommends today. Atlas uses a Next.js interface and a single FastAPI/LangGraph workflow to choose where to look.

| Decision | What the router does | Example query |
|---|---|---|
| `NONE` | Skips retrieval for a recognized greeting or acknowledgement. | “Thanks!” |
| `RAG` | Searches the installed Azure SDK reference index. | “Read container metadata and properties.” |
| `MCP` | Searches current documentation through the public Microsoft Learn MCP server. | “What is the latest Azure storage pricing?” |
| `HYBRID` | Searches both sources and merges up to ten citations. | “Compare my installed identity client with the latest guidance.” |

If Microsoft Learn is unavailable during a hybrid search, Atlas returns the indexed matches with a warning.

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
| `live` | the Microsoft Learn MCP adapter | `search_learn`, `fetch_page` (reads a result page; only result numbers are accepted, never URLs) |
| `synthesis` | comparison queries only; runs after the other two and merges their evidence | `read_evidence` |

3. **Judge.** Deterministic, no model call. It prefers a confident comparison, otherwise shows each expert's answer under its own label; flags low-confidence answers instead of asserting them; discounts overall confidence when an activated expert failed; and renumbers every `[n]` marker into one global citation list, one entry per distinct URL.
4. **Fallbacks.** Each expert runs under a timeout and its exceptions are contained. An expert whose LLM call fails still answers from its tools (`degraded`). A comparison whose live half failed returns the SDK half with a warning. If every expert fails, the closest raw keyword-retrieval entries are returned, labelled as such. The endpoint always answers.

Citations are built only from evidence the tools returned; the model writes `[n]` markers, and a marker that names no real evidence is dropped. Every symbol an SDK answer cites is checked against the installed package, and an unverifiable one is removed. Confidence is computed from that evidence, not self-reported by the model. It is an uncalibrated heuristic: the SDK expert's confidence saturates near 1.0 for any plausible hit, so the live expert's (about 0.7 to 0.95) is currently the more informative number.

The agent LLM is local Ollama (`OLLAMA_MODEL`, default `qwen3:latest`). A request takes roughly 12 to 20 seconds on the development laptop's RTX 4060; the gate is about 0.9 seconds of that. Tests use scripted stand-in models and never need Ollama.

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

Macro-accuracy averages the five classes, because the set is 47% SDK queries. The two gates fail differently. The heuristic gate is near-perfect on SDK queries (0.98) because it defaults to RAG, but gets only half the live-docs queries and 3 of 16 greetings. The LLM gate handles live (0.94), both (1.0) and none (1.0) well, but misreads abstractly worded SDK questions as documentation questions (sdk 0.76) and mistakes comparisons for "needs both" (synthesis 0.59; 1 of 6 on test). On the SDK-heavy test split that makes it *worse* than the heuristic. No prompt tuning was done after seeing errors, so these are first-attempt numbers. Phase 3 replaces this gate with a fine-tuned model trained on the train split. The sparsity is real: on average 1.14 experts are selected and 1.31 run, against 3 if all were always activated. Several `sdk` labels are inherently ambiguous because they are paraphrases that never say "SDK" (for example, "Rule describing how long deleted data is kept").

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

### Reproduce the evaluation

```powershell
.\.venv\Scripts\python evaluation/run.py
.\.venv\Scripts\python -m pytest -q
```

The first run downloads the two models and embeds the corpus (about a minute); later runs reuse both.
