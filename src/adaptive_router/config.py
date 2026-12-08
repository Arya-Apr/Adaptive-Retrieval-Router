from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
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
    gate_timeout_s: float = 20.0
    expert_timeout_s: float = 60.0
    # --- production (Phase 4) ---
    cache_retrieval_ttl_s: int = 3600
    cache_gate_ttl_s: int = 86400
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
