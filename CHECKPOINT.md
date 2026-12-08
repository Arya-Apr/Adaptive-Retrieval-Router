# CHECKPOINT — Atlas (Adaptive Retrieval Router) evolution

> Single source of truth for resuming work in a fresh session.
> **Rules:** read this file first; resume from the pointer below instead of re-deriving state from code.
> The log at the bottom is **append-only** — never edit or delete earlier entries.
> Update continuously (not only at phase boundaries).

## ▶ RESUME HERE

**Phases 1, 2 and 3 are done and pushed (`phase-1-vector-db`, `phase-2-orchestration`, `phase-3-finetuning`). Phase 4 has not started.**
Next action: `git checkout -b phase-4-production` (branch from `phase-3-finetuning`), then, per the brief:
(a) structured per-request tracing: every `AskResponse` already carries gate method/scores/latency, per-expert `steps`, `latency_ms`, and
`usage` (llm_calls / prompt_tokens / completion_tokens, from Ollama); add a trace record (JSON log line + endpoint) with latency per
stage, which experts activated, token counts and a cost model (local Ollama = 0 $, so also track GPU-seconds or tokens);
(b) Redis caching at the retrieval layer (`HybridRetriever.retrieve`) and the gating layer (`Gate.decide`) with explicit invalidation
(retrieval key must include the Qdrant collection name = content hash of corpus+embedding model, the strategy, k; gate key must include
gate method + adapter config/seed or the prompt hash). NO Redis server exists on this machine and Docker's daemon was down: use `fakeredis`
for tests and ask the user to start Docker Desktop (or install Memurai/Redis) to verify against a real server; `RouteCache` in
`src/adaptive_router/cache.py` is the existing Redis pattern (fails open on RedisError);
(c) regression gate script/CI that fails if routing accuracy, expert-selection accuracy (use frozen_28 + val + test of the CURRENT default gate)
or retrieval metrics drop below the committed baselines in `evaluation/results.json` (note `--skip-llm` carries over LLM-gate numbers);
(d) load/latency test and an honest report of the bottleneck (from the measurements so far it will be the Ollama expert loops, 3-20 s,
not retrieval, 68 ms, nor the fine-tuned gate, 59 ms).
Environment now: `.venv` has CUDA torch 2.15.0+cu132, peft, accelerate; Ollama `qwen3:latest` is installed (I unloaded it from VRAM with
`ollama stop`; it reloads on first request); models live in git-ignored `models/` (gate-lora = chosen adapter; bge-small-atlas = tuned embedder, not default).
Phase 5 (frontend) has no backend dependency and can be done any time; it should surface `/v1/ask` fields (gate scores, experts, per-expert
confidence/citations/latency, strategy, warnings).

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
