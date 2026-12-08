# CHECKPOINT — Atlas (Adaptive Retrieval Router) evolution

> Single source of truth for resuming work in a fresh session.
> **Rules:** read this file first; resume from the pointer below instead of re-deriving state from code.
> The log at the bottom is **append-only** — never edit or delete earlier entries.
> Update continuously (not only at phase boundaries).

## ▶ RESUME HERE

**Phase 1 is done and committed on `phase-1-vector-db`. Phase 2 has not started.**
Next action: `git checkout -b phase-2-orchestration` (branch from `phase-1-vector-db`), then build the expert-agent layer
described in the Phase 2 brief: a gating step that scores the experts and activates the top-1/top-2, a SDK Expert
(wraps `HybridRetriever` in `src/adaptive_router/retrieval/` + a tool that inspects the installed SDK), a Live Docs Expert
(wraps `learn.py`, can fetch+summarize a page), a Synthesis Expert (comparison queries only), a judge/aggregator with
per-source citations, timeout/error fallbacks, and an expert-selection-accuracy metric in `evaluation/run.py`.
**Open question to settle first:** the experts need an LLM for their reasoning loops, and none is configured
(`.env.example` mentions Ollama but nothing uses it). Ask the user which LLM to use (Claude API key vs local Ollama)
before building the loops. Also: Phase 3 needs a GPU confirmation from the user (an RTX 4060 8 GB is present).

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
| 2 | Multi-agent orchestration (expert MoE layer) | not started | `phase-2-orchestration` | — |
| 3 | Fine-tuning (gating LoRA + embedding tuning) | not started | `phase-3-finetuning` | — |
| 4 | Production ML (tracing, Redis cache, regression gate, load test) | not started | `phase-4-production` | — |
| 5 | Frontend overhaul | not started | `phase-5-frontend` | — |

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
