"""Qdrant-backed dense index.

Collections are immutable and versioned by content: the collection name embeds a fingerprint of
(embedding model + every indexed document). A changed corpus or model therefore yields a *new*
collection, an unchanged one is reused without re-embedding, and superseded collections are dropped.
That is the invalidation rule — there is no separate "is the index stale?" state to get wrong.

Two deployment modes share one client API:
  * embedded (default): QdrantClient(path=...). No service, but the storage folder is locked to one process.
  * server: set QDRANT_URL (docker-compose ships a `qdrant` service). Many processes may share it.
"""
import hashlib
import logging
import uuid
from dataclasses import dataclass

import numpy as np
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams

log = logging.getLogger(__name__)
SCHEMA = "v1"


@dataclass(frozen=True)
class Doc:
    """One indexed API symbol. `id` is the citation URL, which the catalog guarantees is unique."""
    id: str
    symbol: str
    body: str
    package: str
    version: str
    name_terms: str

    @property
    def embed_text(self) -> str:
        return f"{self.symbol}\n{self.name_terms}\n{self.body}"


def fingerprint(model_name: str, docs: list[Doc]) -> str:
    h = hashlib.sha256(f"{SCHEMA}|{model_name}".encode())
    for d in docs:
        h.update(f"\x00{d.id}\x00{d.embed_text}".encode())
    return h.hexdigest()


class VectorStore:
    def __init__(self, url: str = "", path: str = ".arr/qdrant", collection: str = "azure_sdk"):
        self.base = collection
        self.mode = "server" if url else "embedded"
        self.client = QdrantClient(url=url) if url else QdrantClient(path=path)
        self.collection: str | None = None

    def close(self) -> None:
        self.client.close()

    def ensure_index(self, model_name: str, docs: list[Doc], embed) -> tuple[str, bool]:
        """Make the collection for this exact (model, corpus) current. Returns (name, rebuilt)."""
        name = f"{self.base}_{fingerprint(model_name, docs)[:12]}"
        rebuilt = False
        if not self.client.collection_exists(name):
            vectors = embed([d.embed_text for d in docs])
            self.client.create_collection(name, vectors_config=VectorParams(size=int(vectors.shape[1]), distance=Distance.COSINE))
            self.client.upsert(name, points=[
                PointStruct(id=str(uuid.uuid5(uuid.NAMESPACE_URL, d.id)), vector=vec.tolist(),
                            payload={"doc_id": d.id, "symbol": d.symbol, "package": d.package})
                for d, vec in zip(docs, vectors)], wait=True)
            rebuilt = True
        for existing in self.client.get_collections().collections:
            if existing.name.startswith(self.base + "_") and existing.name != name:
                self.client.delete_collection(existing.name)
                log.info("dropped superseded collection %s", existing.name)
        self.collection = name
        return name, rebuilt

    def search(self, vector: np.ndarray, limit: int) -> list[tuple[str, float]]:
        """Nearest documents as (doc_id, cosine similarity), best first."""
        if self.collection is None:
            raise RuntimeError("vector index not built")
        hits = self.client.query_points(self.collection, query=vector.tolist(), limit=limit, with_payload=["doc_id"]).points
        return [(h.payload["doc_id"], float(h.score)) for h in hits]

    def count(self) -> int:
        return self.client.count(self.collection, exact=True).count if self.collection else 0
