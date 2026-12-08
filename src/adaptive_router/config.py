from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "secrets/.env"), extra="ignore")
    app_env: str = "development"
    redis_url: str = ""
    route_cache_ttl_seconds: int = 3600
    mock_mcp_enabled: bool = True
    # --- retrieval (Phase 1) ---
    qdrant_url: str = ""  # e.g. http://localhost:6333; empty = embedded local mode at qdrant_path
    qdrant_path: str = ".arr/qdrant"
    qdrant_collection: str = "azure_sdk"
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    reranker_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    retrieval_strategy: str = "hybrid_rerank"  # bm25 | dense | hybrid | hybrid_rerank
    retrieval_pool: int = 20  # candidates per retriever and size of the merged set sent to the reranker
    retrieval_top_k: int = 5  # results returned to API callers
    # --- agents (Phase 2) ---
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen3:latest"
    agents_use_llm: bool = True  # False = experts answer deterministically from retrieval (no LLM calls)
    gate_backend: str = "auto"  # auto | finetuned | llm | heuristic. auto = the fine-tuned gate if its adapter exists, else llm
    gate_adapter_path: str = "models/gate-lora"
    # Where `python -m adaptive_router.fetch_adapter` gets the published LoRA adapter (set one): a Hugging Face repo id, or a release-asset URL
    # plus the zip's SHA-256 (a URL is refused without it).
    gate_adapter_repo: str = ""
    gate_adapter_url: str = ""
    gate_adapter_sha256: str = ""
    gate_timeout_s: float = 20.0
    expert_timeout_s: float = 60.0
    # --- production (Phase 4) ---
    cache_retrieval_ttl_s: int = 3600
    cache_gate_ttl_s: int = 86400
    cache_answer_ttl_s: int = 3600  # whole answers that used live docs (the docs change)
    cache_answer_sdk_ttl_s: int = 86400  # SDK-only answers (the index id in the key already tracks the installed SDK)
    cache_learn_ttl_s: int = 3600
    cache_page_ttl_s: int = 21600
    cache_local_items: int = 2048  # in-process L1 size; works with no Redis
    agents_fast_path: bool = True  # experts search/fetch deterministically then make ONE model call (instead of a multi-call tool loop)
    ollama_keep_alive: str = "30m"  # keep the model in VRAM between requests: no reload latency after idle
    expert_max_tokens: int = 320  # cap on tokens an expert may generate (answers are 3 to 4 sentences)
    # --- cloud documentation sources (see docs.py). Azure (Microsoft Learn) and AWS (AWS Knowledge) are public MCP servers;
    # Google Cloud docs come from Atlas's own MCP server (gcp_docs_server.py: reads the public docs, no key needed) by default.
    # gcp_docs_backend="official" uses Google's Developer Knowledge MCP server instead, which needs the API enabled and a key.
    gcp_docs_backend: str = "own"  # "own" | "official"
    gcp_docs_endpoint: str = ""  # "own" only: URL of a separately running `python -m adaptive_router.gcp_docs_server --http PORT` (empty = in-process)
    google_developer_knowledge_api_key: str = ""
    router_max_providers: int = 3  # most clouds one question may consult
    cache_namespace: str = "atlas"
    admin_token: str = ""  # empty = the cache-invalidation endpoint is disabled
    trace_file: str = ""  # e.g. .arr/traces.jsonl; empty = log line + in-memory buffer only
    trace_log_queries: bool = False  # traces hold a query hash, never its text, unless this is true
    cost_per_1k_prompt_tokens: float = 0.0  # local Ollama is free; set both to price a hosted model
    cost_per_1k_completion_tokens: float = 0.0
    ask_timeout_s: float = 90.0  # hard ceiling for one /v1/ask: beyond it a degraded answer is returned instead of an error
    gate_none_threshold: float = 0.3  # top gate score below this activates no expert
    gate_second_threshold: float = 0.5  # runner-up expert is also activated at or above this


settings = Settings()
