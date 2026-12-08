# CHECKPOINT — Atlas (Adaptive Retrieval Router) evolution

> Single source of truth for resuming work in a fresh session.
> **Rules:** read this file first; resume from the pointer below instead of re-deriving state from code.
> The log at the bottom is **append-only** — never edit or delete earlier entries.
> Update continuously (not only at phase boundaries).

## ▶ RESUME HERE

**Multi-cloud (Azure + AWS + Google Cloud docs, smart router) was added on the same branch after the frontend polish: see the last log entry. Google Cloud needs the user's API key (`GOOGLE_DEVELOPER_KNOWLEDGE_API_KEY`) and has not been exercised live.**

**All phases 0-5 are done and pushed. A follow-up round (call it Phase 6: NLP layer, no-500 guarantee, faster answers, frontend rebuild) is on branch `phase-6-nlp-and-speed`, branched from `phase-5-frontend`, NOT merged anywhere.**
There is no further planned work. Possible follow-ups (none started): calibrate SDK expert confidence (saturates ~0.998); the gate sends some SDK-style questions
("How do I upload a blob with the Python SDK?") to the live expert only; automated frontend tests; confirm `.github/workflows/regression.yml` on GitHub; update
`evaluation/` to score the NLP layer's intent detection and routing overrides on the 228 routing cases (not done: only unit-tested on hand-written cases).
Run it: backend `REDIS_URL=redis://localhost:6379/0 QDRANT_URL=http://localhost:6333 uvicorn adaptive_router.main:app --app-dir src --port 8000`
(containers `atlas-redis`, `atlas-qdrant` are mine; needs Ollama; Redis and Qdrant are optional: without them it uses embedded Qdrant and the in-process cache),
frontend `cd frontend && npm run build && npx next start -p 3000` (do NOT rebuild while `next start` runs: it breaks the server; stop it first). Tests: `pytest` (203).
Regression gate: `python evaluation/run.py [--skip-llm]` then `python evaluation/check_regression.py` (passed after the Phase 6 changes: 41 ok, 3 skipped under --skip-llm).

Project in one paragraph: FastAPI + LangGraph backend (`src/adaptive_router/`), Next.js frontend
(`frontend/`), SQLite FTS5 index (256 entries) over the installed `azure-identity` and
`azure-storage-blob` public symbols, a live MCP adapter to Microsoft Learn, and a hand-labeled eval
(`evaluation/cases.json`, 28 routing queries, 12 with a target symbol). Run the baseline with
`.\.venv\Scripts\python evaluation/run.py` and `.\.venv\Scripts\python -m pytest -q`.

## Phase table

| Phase | Name | Status | Branch | Finished at commit |
|---|---|---|---|---|
| 0 | Checkpoint file | done | `phase-1-vector-db` (same commit) | see Phase 1 |
| 1 | Vector DB + hybrid retrieval + reranking | done | `phase-1-vector-db` | 38c4420 |
| 2 | Multi-agent orchestration (expert MoE layer) | done | `phase-2-orchestration` | 8ea600f |
| 3 | Fine-tuning (gating LoRA + embedding tuning) | done | `phase-3-finetuning` | 2f075a3 |
| 4 | Production ML (tracing, Redis cache, regression gate, load test) | done | `phase-4-production` | 374caa6 |
| 5 | Frontend overhaul | done | `phase-5-frontend` | 91077d2 |

Branches are **stacked** (phase N branches from phase N-1) so each phase's diff is reviewable on its own.
Commit/push policy (from the user): after each phase run full tests + eval; commit + push to the phase
branch automatically **only if green and no eval regression vs the last committed baseline**. Otherwise do
not commit/push; fix it or stop and report the blocker (logged here).

## Baseline numbers (master @ cbe8c4c) — the regression reference

| Metric | Value |
|---|---|
| Routing correct (28 queries) | 24/28 (85.7%) — always-RAG baseline 12/28 |
| Target symbol in top 5 (12 queries) | 9/12 (75.0%) — title-only BM25: 7/12 |
| MRR@10 (12 queries) | 0.438 — title-only BM25: 0.383 |
| Tests | 5 passed |

## Environment facts (verified 2026-12-07)

- Windows 11, PowerShell + Git Bash. Python 3.12.4 in `.venv` (managed with `uv`), Node 24.
- GPU: NVIDIA GeForce RTX 4060 Laptop, 8 GB VRAM, CUDA driver present. **Phase 3: ask the user to confirm
  what compute they want to use before training** (instruction was explicit: do not assume).
- Docker CLI installed but **the Docker Desktop daemon is NOT running** (npipe not found). No Redis binary, no `gh` CLI.
  Anything needing a container must either use an embedded/native alternative or ask the user to start Docker Desktop.
- Git remote `origin` = github.com/Arya-Apr/Adaptive-Retrieval-Router. Read access works; push auth is untested.
- The README's DB statement: active backend is SQLite; `db/init.sql` is the older unused pgvector schema.

## Phase 1 result (eval @ phase-1-vector-db) — compare against the baseline above

| Metric | Baseline (master) | Phase 1 default `hybrid_rerank` |
|---|---|---|
| Routing correct (28) | 24/28 | 24/28 (unchanged, router untouched) |
| Frozen 12: recall@5 / MRR@10 | 9/12 / 0.438 | 11/12 / 0.660 |
| Expanded 108: recall@5 / MRR@10 | 0.815 / 0.680 (bm25) | 0.898 / 0.802 |
| Mean retrieval latency | 3.5 ms | 576.6 ms (CPU cross-encoder); `hybrid` is 18.1 ms |
| Tests | 5 | 20 |

Per strategy (expanded 108, MRR@10): bm25 .680, dense .712, hybrid .764, hybrid_rerank .802. Hybrid>BM25 is significant
(paired bootstrap CI +0.037..+0.135); rerank>hybrid is NOT (CI -0.018..+0.099). Test split (n=21) cannot separate the
strategies. Full tables: README + `evaluation/results.json`.

## Known weaknesses of the starting point (honest notes)

- Eval is tiny: 12 retrieval queries means one query flips hit@5 by 8 points. A/B conclusions on n=12 are weak.
  `evaluation/cases.json` is therefore **kept frozen** as the regression baseline, and an expanded set is added
  alongside it (needed anyway for Phase 3 train/val/test splits).
- The expanded retrieval set (`evaluation/retrieval_cases.json`, 108 queries) was written by the assistant from the docstrings
  and the same assistant built the retriever: development set, not independent evidence. Routing has no expanded set yet
  (Phase 2/3 need one: expert-selection labels and gating train/val/test).
- Qdrant runs **embedded** (single-process folder lock). Server mode (`QDRANT_URL`, docker-compose `qdrant` service) is
  configured but UNTESTED: Docker daemon was down, and running the downloaded server binary was blocked by the permission
  classifier, so it was not used.
- `merge_top_ten` in `services.py` sorts by raw `score` (1/rank per source), i.e. it is not true RRF across a weighted pair
  of retrievers; README calls it reciprocal-rank merge.

## Log (append-only)

### 2026-12-07 23:45 — Phase 0 — checkpoint created
- Attempted: read README + all source/tests/eval; reproduced baseline; surveyed environment.
- Result: baseline reproduces exactly (see table above); `pytest` 5 passed; `evaluation/run.py` output identical to committed results.json (clean git tree).
- Bugs: none. Env constraints recorded above (Docker daemon down, no Redis, no gh).
- NEXT: create branch `phase-1-vector-db`; pick vector DB + embedding model; install deps.

### 2026-12-07 23:50 — Phase 1 — design decisions
- Vector DB: Qdrant (embedded mode) over pgvector: no service needed, same API for server mode, no Postgres+extension on Windows. Embedding: `BAAI/bge-small-en-v1.5` (local, 384-d, queries stay on-machine, reproducible). Reranker: `cross-encoder/ms-marco-MiniLM-L-6-v2`. RRF k=60, pool 20.
- Collections are named by a content hash of (model, docs) → automatic invalidation, old collections dropped.
- Frozen `evaluation/cases.json` untouched; new `evaluation/retrieval_cases.json` (108 queries, multi-target, split 65/22/21).

### 2026-12-08 00:20 — Phase 1 — bugs found and resolved
- BUG (resolved): `Embedder.embed_documents`/`Reranker.score` held a non-reentrant `Lock` and then read `self.model`, which takes the same lock → deadlock on cold start (hung the first smoke test and first eval for 10 min each). Fix: `RLock`. Found with `faulthandler.dump_traceback_later`. The smoke test only passed earlier because the models were loaded first.
- BUG (resolved, test-only): wrong expectation in `test_fusion` (my arithmetic); code was right.
- Blocked (not a bug): downloading + running the Qdrant server binary was denied by the permission classifier; killing a PID by number was denied. Removed the downloaded zip; used `TaskStop` for my own background task.

### 2026-12-08 00:35 — Phase 1 — verification
- `pytest -q`: 20 passed. `evaluation/run.py`: legacy summary identical to baseline (24/28, 9/12, 0.438, 7/12, 0.383); per-strategy numbers in the table above.
- Regression gate: routing 24/28 = baseline; bm25 numbers = baseline; shipped strategy better on every retrieval metric except latency. PASS → committing and pushing `phase-1-vector-db`.
- NEXT: confirm push succeeded, record commit hash in the phase table, then start Phase 2 (see RESUME HERE).

### 2026-12-08 00:45 — Phase 1 — shipped
- Committed `38c4420` and pushed to `origin/phase-1-vector-db` (push auth works). Phase table updated.
- STOPPED before Phase 2: it needs a user decision on which LLM powers the expert agents (none is configured in this repo).
- NEXT: get that answer, then `git checkout -b phase-2-orchestration` from `phase-1-vector-db`.

### 2026-12-08 00:50 — USER DECISIONS (durable)
- Agent LLM for Phase 2 expert loops: **local Ollama** (user choice). Model default in .env.example is llama3.2:3b (weak at tool use: design loops with constrained/JSON output + a deterministic stub for tests).
- Phase 3 compute: **local RTX 4060 Laptop 8 GB** approved (install a CUDA PyTorch build then; current .venv torch is CPU-only 2.15.0).

### 2026-12-08 01:30 — Phase 2 — built (branch `phase-2-orchestration`, from phase-1)
- New: `src/adaptive_router/agents/` = `types.py`, `llm.py` (OllamaLLM / StubLLM / DownLLM), `loop.py` (bounded tool loop), `sdk_tools.py` (inspect installed SDK), `experts.py` (SDKExpert, LiveDocsExpert, SynthesisExpert), `gating.py` (LLMGate + HeuristicGate + `select_experts`), `judge.py` (deterministic aggregator), `orchestrator.py` (LangGraph gate -> experts -> synthesis -> judge). `Learn.fetch()` added (https://learn.microsoft.com only). New endpoint `POST /v1/ask`; `/v1/search` unchanged.
- New eval data: `evaluation/routing_cases.json` (228 cases: frozen 28 with expert labels I added + 108 sdk reused from retrieval set + 92 new; splits train 120 / val 41 / test 39 / frozen 28). `evaluation/expert_eval.py` computes expert-selection accuracy; `run.py --skip-llm` skips the Ollama gate (carries over the previous LLM numbers). Gate scores are cached in `.arr/gate-cache.json`, keyed by model + prompt + query.
- LLM = local Ollama `qwen3:latest` (user decision). Real end-to-end runs worked (12-20 s per /v1/ask, gate ~0.9 s).

### 2026-12-08 02:10 — Phase 2 — bugs found and how they were resolved
- RESOLVED: the Live expert never called `fetch_page` on its own (qwen3 answered from search snippets). Fix: prompt says MUST + if the loop ends without a fetch the expert fetches the top result and summarizes the real page (step `fetch_page`/`summarize_page`).
- RESOLVED: few-shot gate example "hello" equalled a frozen test case (caught by `test_few_shot_examples_do_not_leak_evaluation_queries`). Replaced; LLM-gate eval re-run on the clean prompt (numbers below are post-fix).
- RESOLVED: synthesis fallback remapped `[n]` against a whitespace-normalized copy of the upstream answer (would not match). Now remaps first, then composes. Empty-model-text now falls back to deterministic mode in SDK/Live experts.
- RESOLVED: tooling gotcha - writing `\n` through a `python - <<EOF` heredoc produced real newlines inside string literals three times (syntax errors); use the Edit/Write tools for code containing `\n`.
- OPEN (documented, not fixed): SDK expert confidence saturates ~0.998 (sigmoid of rerank logit), so it is uninformative; needs calibration (e.g. Platt scaling on train-split top-hit correctness). Candidate for Phase 3/4.
- OPEN (documented): LLM gate confuses `synthesis` with `{sdk,live}` (0.59 all, 1/6 on test) and sends abstract SDK paraphrases to `live` (sdk 0.76). Deliberately NOT prompt-tuned after seeing val/test errors (would contaminate test). Phase 3 fine-tune is the fix.
- OPEN: measured retrieval latency is load-dependent (hybrid_rerank mean 560 ms idle vs 1278 ms while Ollama was busy).

### 2026-12-08 02:25 — Phase 2 — verification
- `pytest -q`: 66 passed (was 20). `evaluation/run.py`: routing_correct 24/28, full_rank 9/12 & MRR 0.438, title 7/12 & 0.383 (= baseline); retrieval table identical to Phase 1 (hybrid_rerank frozen 11/12 MRR .660; expanded 108 recall@5 .898 MRR .802).
- Expert selection (exact set match / route-equiv):
  | gate | frozen 28 | val 41 | test 39 | all 228 macro |
  |---|---|---|---|---|
  | heuristic (old router mapped) | 0.857 (24/28) | 0.732 | 0.846 | 0.666 |
  | LLM qwen3 | 0.893 (25/28; route-equiv 27/28) | 0.878 | 0.692 | 0.858 |
  Mean experts selected 1.14, executed 1.31 (of 3).
- Regression gate: routing and retrieval unchanged; new metric beats old router on frozen and macro, loses on SDK-heavy test exact (flagged in README). PASS -> committing/pushing `phase-2-orchestration`.
- NEXT: record the commit hash in the table, then start Phase 3 (see RESUME HERE).

### 2026-12-08 02:35 — Phase 2 — shipped
- Committed 8ea600f, pushed to origin/phase-2-orchestration. Phase table updated.
- NEXT: Phase 3 (see RESUME HERE). No open user questions: LLM=Ollama and compute=RTX 4060 are both decided.

### 2026-12-08 03:40 — Phase 3 — built (branch `phase-3-finetuning`, from phase-2)
- Env: installed CUDA torch `2.15.0+cu132` (+ peft 0.22, accelerate 1.16) into `.venv`; unloaded Ollama (`ollama stop qwen3:latest`) so training had the 8 GB. Side effect: sentence-transformers now uses the GPU -> hybrid_rerank retrieval 560 ms -> 68 ms, hybrid 18 -> 9 ms (retrieval metrics unchanged).
- Gate: `training/train_gate.py` (grid then final). Qwen/Qwen3-0.6B + LoRA r16 (all linear) + 3-way sigmoid head, BCE with pos_weight, 120 train examples, 8 epochs, lr 2e-4. Config chosen on val (3 seeds x 3 configs; 161 s total); final = 5 seeds (97 s), seed chosen on val; test + frozen evaluated once for every seed. Results `training/results/gate_grid.json`, `gate_final.json`. Weights `models/gate-lora` (git-ignored).
- Runtime: `src/adaptive_router/agents/finetuned_gate.py` (FineTunedScorer), `Gate(scorer=...)`, `Gate.from_settings`, settings `GATE_BACKEND=auto|finetuned|llm|heuristic`, `GATE_ADAPTER_PATH`. Fallback chain finetuned -> prompted LLM -> heuristic. `/health` reports the active gate.
- Embedder: `training/train_embedder.py` (search then final). 73 train pairs; variants pairs / +pseudo-queries / +hard negatives; chosen on val dense MRR: hard negatives. Results `training/results/embedder_search.json`, `embedder_final.json`. Tuned model `models/bge-small-atlas`, NOT made default (see results).
- Also: SDK expert now warns + x0.7 confidence when a cited symbol is deprecated in the installed SDK (found in a real run: it recommended `download_to_stream`).

### 2026-12-08 03:55 — Phase 3 — bugs found and how they were resolved
- RESOLVED: transformers 5 auto-downloads "hub kernels" (liger-kernels) for Qwen3 and crashes without `triton` (Windows). Set `USE_HUB_KERNELS=NO` in training scripts and the inference module (also avoids executing downloaded remote code).
- RESOLVED: dtype mismatch (fp32 trainable head vs bf16 hidden states) in eval/inference outside autocast -> wrapped in `torch.autocast`.
- RESOLVED: sentence-transformers 6 `tokenize()` output has a non-tensor entry -> only move tensors to the device.
- RESOLVED: `test_ask_endpoint_end_to_end_with_the_llm_offline` became environment-dependent once an adapter existed (auto picked the fine-tuned gate); the test now pins `orchestrator.gate.scorer = None`.
- OPEN/INFO: the fine-tuned gate's "all 228" row includes its training data (1.000 on train): never quote it; quote val/test/frozen.
- OPEN/INFO: gain over the prompted gate is on same-author test (0.908 vs 0.692); on the independent frozen 28 it is level (0.886 +- 0.027 vs 0.893). Seed variance is large with 120 examples.

### 2026-12-08 04:10 — Phase 3 — verification
- `pytest -q`: 71 passed (was 66). `evaluation/run.py --skip-llm` (LLM-gate numbers carried over from the Phase 2 run on the same prompt): routing 24/28, retrieval table identical to Phase 1/2, heuristic + LLM gate numbers identical, plus the finetuned gate rows. Shipped default retrieval unchanged (hybrid_rerank, bge-small).
- Before -> after (gate, exact set match; mean +- std over 5 seeds): test 39: 0.692 -> 0.908 +- 0.048 (chosen seed 38/39); frozen 28: 0.893 (25/28) -> 0.886 +- 0.027 (chosen seed 26/28); latency 900 ms -> 59 ms; non-train `synthesis` 8/16 -> 14/16.
- Before -> after (embedder, dense MRR@10): frozen_12 0.669 -> 0.753, test 0.743 -> 0.728, all 108 0.712 -> 0.765; hybrid_rerank (default) all 108 0.802 -> 0.804, frozen 0.660 -> 0.660: no effect on the shipped pipeline.
- Regression gate: no metric of the previous phases regressed (routing 24/28, retrieval, heuristic/LLM gates identical). PASS -> committing/pushing `phase-3-finetuning`.
- NEXT: record hash in the table, then start Phase 4 (see RESUME HERE).

### 2026-12-08 04:20 — Phase 3 — shipped
- Committed 2f075a3, pushed to origin/phase-3-finetuning. Phase table updated.
- NEXT: Phase 4 (see RESUME HERE). Redis needs a server: ask the user to start Docker Desktop or install one; use fakeredis meanwhile.

### 2026-12-08 05:40 — Phase 4 — production ML
- Environment change: user started Docker Desktop mid-session, so Phase 4 was verified against **real Redis 7.4.12** and a **real Qdrant server** (container `atlas-qdrant`), which also closes the Phase 1 "Qdrant server mode untested" gap: the server built the index (`rebuilt: true`, 10 s) and served all load-test retrieval. fakeredis is used as well (fast, deterministic logic tests); the cache tests are parametrised over fakeredis and real Redis.
- Built: `tracing.py` (trace per /v1/ask: gate, experts, per-stage ms via new `AskResponse.timings_ms`, model-vs-tool ms, tokens, cost; hash of query not text; JSON log line + ring buffer + optional JSONL; `/v1/traces`, `/v1/traces/{id}`, `/v1/metrics`), `caching.py` + retriever/gate integration (identity-keyed entries: index id = hash(embedder + corpus); gate id = hash(adapter or model+prompt); purge of old identities at startup; admin-token-guarded `/v1/cache/invalidate`; never caches degraded or fallback results; fails open with 300 ms Redis timeouts), `evaluation/check_regression.py` (44 metrics, tolerance 0-0.005, SKIPPED never counted as pass, `--strict`, `--update-baseline`), `.github/workflows/regression.yml`, `loadtest/run.py`.
- Tests: 91 passed (71 earlier + 20 new: cache hit/miss/key separation/invalidation by corpus or embedder change/degraded not cached/fail-open for both layers, gate identity, thresholds applied after cache, trace contents/privacy/cost, ring buffer + file, endpoints + admin guard, regression gate fails on a drop in each of 3 metric families and does not pass stale or missing metrics). Real-Redis variants ran (no skips).
- Eval (full run incl. Ollama + LoRA gates): all 41 metrics of the committed Phase 3 results unchanged, 0 regressed (checked against a baseline built from `phase-3-finetuning:evaluation/results.json`, not against a baseline I had just regenerated). Baseline file now holds 44 metrics.
- Previous numbers kept: routing 24/28; frozen hit@5 9/12 (original) / 11/12 (hybrid_rerank); expanded MRR@10 bm25 .680, hybrid .764, hybrid_rerank .802; gate frozen heuristic 24/28, LLM 25/28, LoRA 26/28 (test 0.908).
- Load test (RTX 4060, Ollama qwen3, real Redis/Qdrant; `loadtest/results.json`): /v1/ask c=1 p50 7.3 s p95 24.6 s 0.10 rps; c=4 p50 21.3 s 0.17 rps; warm c=4 p50 22.5 s; /v1/search c=16 8.6 rps. **Bottleneck: Ollama expert model loops: 91% of expert time (597 s model vs 59 s tools over 33 requests, 132 LLM calls); experts stage p50 17.0 s of 18.4 s; gate 58 ms; judge <1 ms.** Concurrency 1->4 gave only 1.7x (Ollama serialises).
- Caching result, stated honestly: retrieval 99 ms -> 0.32 ms (300x) and 16/16 gate hits warm, but end-to-end /v1/ask latency unchanged (cached layers are ~150 ms of ~18 s; expert loops uncached; expert-rewritten search queries differ run to run so retrieval hit rate was 13/26). Cache helps /v1/search-style traffic and GPU load, not agent latency.
- Bugs/notes: writing README via `pathlib.read_text()` needs `encoding="utf-8"` on Windows (cp1252 default); the first embedded-vs-server retrieval call had an 11.7 s cold-start (model load) outlier, excluded from warm stats. 2 of 33 load-test requests were degraded (expert/LLM issues under load, see `degraded` in traces).
- Stopped my own load-test uvicorn (pid by port 8765). Containers atlas-redis/atlas-qdrant left running.
- Regression gate: PASS. Committing/pushing `phase-4-production`.
- NEXT: record hash in the table, then Phase 5.


### 2026-12-08 05:55 — Phase 4 — shipped
- Committed 374caa6, pushed to origin/phase-4-production. Phase table updated.
- NEXT: Phase 5 (see RESUME HERE).

### 2026-12-08 07:10 — Phase 5 — frontend overhaul
- Rebuilt `frontend/` from scratch (old single-page search deleted): `app/page.js` (state, abort/cancel, health chips, focus management), `app/components/{lib,Gate,ExpertCard,Latency,Results}.js`, `app/style.css`, `app/icon.svg`, `next.config.mjs` rewrites (`/api/ask|search|health|traces/:id`). No new dependencies. Surfaces: answer + inline citation anchors + overall confidence, gate method/scores/thresholds/cached, per-expert status/mode/confidence/latency/citations/steps (model vs tool ms), stage latency breakdown, tokens/cost from the trace, retrieval strategy + gate + model from /health, degraded/low-confidence/no-LLM labelling. Classic /v1/search kept as a second mode.
- Verification: `npm run build` OK. Drove the production build in headless Chrome via playwright-core (installed in the session scratchpad, not in the repo) against the real backend+Redis+Qdrant+Ollama: small talk (0 experts, focus on heading), comparison (3 expert cards, 3 sources, 10 citation links, trace facts shown, anchor jump #g-1), keyboard-opened step log, Ctrl+Enter classic search (5 hits), 390px mobile + dark + reduced motion with no horizontal overflow, 0 console errors (after adding icon.svg, which fixed a favicon 404).
- Bugs: (1) expert/gate cards stretched to the tallest sibling -> `align-items:start`. (2) I ran `npm run build` while `next start` was serving, which made the server 500 until restarted: rebuild only with the server stopped. (3) First screenshot looked like a missing Synthesis card; it was mid-entrance-animation (confirmed all 3 at opacity 1 afterwards).
- Not done / honest limits: no automated frontend tests; no streaming so loading shows elapsed time only; checked in Chrome only; screen-reader behaviour was reasoned about (roles, live region, labels) and not tested with a real screen reader; colour contrast chosen to be AA but not measured with a tool.
- Backend tests (91) unchanged and still pass; no model or eval code changed in this phase, so eval metrics are unaffected (regression gate on committed results: PASS). Committing/pushing `phase-5-frontend`.


### 2026-12-08 07:25 — Phase 5 — shipped
- Committed 91077d2, pushed to origin/phase-5-frontend. Phase table updated. All phases complete.

### 2026-12-08 — Phase 6 (follow-up round, branch `phase-6-nlp-and-speed`) — NLP layer, no-500, speed, frontend rebuild
- Trigger: the user got "The router answered with an error (500)" in the UI for "I want to learn about Azure AI, which document should I refer first?". Root cause: the Next.js rewrite proxy's default 30 s timeout ("Failed to proxy ... socket hang up" in the frontend log); the backend was healthy and answered the same question with HTTP 200. Fix: `experimental.proxyTimeout` 120000 in `frontend/next.config.mjs`. Separately the answer was poor (searched just "Azure AI", recommended a Q&A forum thread).
- Built: `nlp.py` (cleaning, typo repair, intent, topics/symbols, query rewrite, routing safety net `adjust_gate`, `rank_learn_results`, ContextVar focus), orchestrator integration + `understanding` and `gate.adjusted` on the response, `ask()` deadline + catch-all (`ASK_TIMEOUT_S`), experts use the focus. Result: the failing question now returns the official Learn training path "Get started with AI applications and agents on Azure".
- Speed: fast path (one model call per expert), `LocalCache` L1 + Redis L2, circuit breaker, `AnswerCache` with pipeline-identity keys and single-flight, Learn search/page cache (and one fewer MCP round trip), Ollama `keep_alive`/`num_predict`. Measured (`loadtest/compare-loop.json` vs `compare-fast.json`, 6 questions, uncached): median 10052 -> 6222 ms, mean 11497 -> 6607 ms, comparison 18686 -> 9829 ms, model calls 3 -> 1 per expert; repeats 1 ms.
- Frontend rebuilt (MUI 9, Framer Motion, Recharts): see README "Frontend". Bugs found by driving it in Chrome: MUI 9 ignores system props (`flexWrap`, `rowGap`, `fontFamily`, ...) so 41 usages were moved into `sx`; CSS grid `1fr` columns overflowed at 390 px (use `minmax(0,1fr)`); long Chip labels do not wrap; a missing icon name (`DeleteOutline`). Rebuilding under a running `next start` breaks it (happened 4 times).
- Backend bugs fixed along the way: cached answers re-counted the original run's tokens/model time in `/v1/metrics` (now 0, tested); two tests became order-dependent once the L1 cache existed (they now clear it explicitly).
- Tests: 154 pass (was 91): `test_nlp.py` (29), `test_speed.py` (19), +14 orchestrator/production. Retrieval regression gate: PASS (41 ok, 0 regressed, 3 skipped: LLM-gate numbers not re-measured under --skip-llm).
- Not verified / limits: the NLP intent detector was only checked on hand-written cases, not on the 228-case routing set; the fast path was compared on 6 questions only (answer quality judged by reading two answers, not by an eval); `GATE`-level decisions unchanged; frontend has no automated tests and was only run in Chrome; screen-reader behaviour reasoned, not tested.

### 2026-12-08 (later) — Phase 6 frontend polish: status pill, "How it works" page, composer, motion
- Asked by the user: they disliked the five header chips (`online`, `retrieval: hybrid + rerank`, `gate: finetuned`, `fast path`, `cache: L1+Redis`); wanted a web page explaining what each means and how it is used, "off" boxes (the text box) fixed, smoother animations.
- Done: header chips replaced by one `StatusPill` linking to new route `/system` (`frontend/app/system/page.js`, `components/system/{SystemGuide,Demos,Journey}.js`, content in `lib/guide.js`, which also holds a JS port of `select_experts`). Tabs are now real links (`/`, `/?tab=dashboard`, `/system`). Composer rebuilt as one surface (no floating label), sliding `Segmented` control, Enter sends / Shift+Enter newline.
- ROOT CAUSE of the "off" boxes: `theme.shape.borderRadius` was 16 and MUI multiplies the sx number by it, so `borderRadius: 4` meant 64 px and narrow boxes became ovals. Theme unit is now 4 (so 4 = 16 px) with explicit radii on Paper/Button/Alert/Dialog/Accordion/AppBar. MUI 9 also ignores `alignItems`/`justifyContent` as Stack props (13 usages moved into `sx`); that is why the Routing percentages sat beside the names instead of at the right edge.
- Bugs found by testing in Chrome and fixed: (1) cache demo crashed the whole page when switching from a 7-step scenario to a 3-step one (`sc.steps[step]` undefined for one render); demos now sit in an ErrorBoundary too. (2) Hydration error #418 in reduced-motion mode: framer's `useReducedMotion` is true on the first client render but false on the server; `useReduce()` in `components/motion.js` reports false until mounted and components keep identical initial markup. (3) Chip (a div) inside Typography (a p) caused #418. (4) Segmented control wider than a phone (now scrolls). (5) Hero orbs used a CSS blur filter on moving layers and were clipped by a hard edge; now radial gradients with the page clipped at the edge.
- Smoothness: one ease-out curve (`EASE`), spring-smoothed scroll parallax and progress bar, real count-up numbers, tab cross-fade, working-to-result handoff, dashboard charts animate on first load only (the 5 s refresh used to replay them). Measured scroll frame times in headless Chrome: median 6.1 ms, about 0 to 0.5% of frames over 33 ms on both pages (an earlier 5% reading was machine noise: re-sampled 6 times, baseline 0.08%).
- Not verified: only Chrome; real-GPU smoothness (headless uses software rendering); the English of the System page was not reviewed by anyone else; no automated frontend tests.

### 2026-12-08 (even later) — Multi-cloud docs and the smart router
- Asked by the user: also use AWS and GCP documentation MCP servers (build a robust one only where none exists), then change "Azure-only questions" to questions about every cloud; then "make a smart router".
- Finding: both AWS and Google publish official docs MCP servers, so nothing was built. AWS Knowledge MCP (public, verified live: search and read work). Google Developer Knowledge MCP (handshake and tool list verified; calls return 403 without an API key, so its result parsing was written from the docs and tested on sample payloads only).
- Built: `providers.py` (registry, service catalogue, evidence-based detection, `scope_query`), `docs.py` (`LearnDocs`/`AwsDocs`/`GoogleDocs` + `DocsHub` with per-source health and a circuit breaker; `learn.py` is now a shim so old imports keep working), `router.py` (`CloudRouter`: single / compare / all / chosen), `LiveDocsExpert` consults several clouds in parallel (one model call over the best page of each), `adjust_gate` keeps the Azure-only SDK expert out of other clouds' questions, `_fallback` refuses to answer an AWS question from Azure SDK entries, `AskRequest.providers`, `/health.docs`, answer-cache key includes the router/hub state and the user's cloud choice. NLP_VERSION is now `nlp-2+providers-1`.
- Frontend: hero/copy, an Auto/Azure/AWS/Google Cloud picker under the question box, a "Clouds" row in the understanding panel (decision + reasons + skipped clouds), a Clouds section with live source status and a router demo on `/system`, provider-aware source labels.
- Bugs found: (1) my patch script turned `\b` into backspace characters inside a regex (the tool layer collapses a doubled backslash): caught by a new test, fixed, all files scanned. (2) first version dropped an unavailable named cloud from the search list, which would have answered a Google question from Azure docs: now a named cloud is always tried and its real failure reported. (3) AWS search returns code-example catalogs and blogs first for many how-to questions: results are tiered by URL and AWS's own `topics` filter is chosen from the question's intent. (4) a comparison searched each cloud with the other cloud's product names: now each cloud is asked about its own product.
- Tests: 203 pass (was 154): `test_clouds.py` (49) covers detection, routing modes, the three clients' parsing, hub health and breaker, multi-cloud expert behaviour, the no-fallback rule, the API. The retrieval regression gate still passes (41 ok, 0 regressed, 3 skipped). One earlier full run had 3 failures in `test_speed.py` that did not recur in five later full runs (cause not found; they passed alone and in later full runs).
- Verified live through the real stack: an S3 question reads only AWS docs; "Compare S3 with Azure Blob Storage" reads one page from each; "What is a CDN?" consults Azure and AWS and skips Google with a note; a BigQuery question explains that the Google key is missing. Driven in headless Chrome: picker, Clouds row, no-key message, System page section, no horizontal overflow at 390 px, no console errors.
- Not done / honest limits: Google Cloud answers are untested against the real server; no SDK index for boto3 or google-cloud (those answers are docs-only); open "what is the equivalent of..." questions are only as good as each docs search (one real answer drifted onto an unrelated AWS service); the gate model was trained on Azure questions only and was not retrained (the router, not the gate, handles other clouds); a pre-existing dark-to-light first-paint flash for light-preferring browsers was noticed and left alone.
