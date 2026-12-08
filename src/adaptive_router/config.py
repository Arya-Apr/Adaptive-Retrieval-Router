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
    gate_none_threshold: float = 0.3  # top gate score below this activates no expert
    gate_second_threshold: float = 0.5  # runner-up expert is also activated at or above this


settings = Settings()
