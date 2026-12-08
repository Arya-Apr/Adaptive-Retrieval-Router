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


settings = Settings()
