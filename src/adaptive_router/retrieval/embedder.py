"""Sentence-embedding wrapper. Loads the model lazily so importing the API stays cheap."""
import threading

import numpy as np

# bge-*-en-v1.5 is trained with an instruction on the *query* side only; documents are embedded as-is.
QUERY_PREFIX = {
    "BAAI/bge-small-en-v1.5": "Represent this sentence for searching relevant passages: ",
    "BAAI/bge-base-en-v1.5": "Represent this sentence for searching relevant passages: ",
}


class Embedder:
    def __init__(self, model_name: str, device: str | None = None):
        self.model_name = model_name
        self.device = device
        self._model = None
        self._lock = threading.RLock()

    @property
    def model(self):
        if self._model is None:
            with self._lock:
                if self._model is None:
                    from sentence_transformers import SentenceTransformer
                    self._model = SentenceTransformer(self.model_name, device=self.device)
        return self._model

    @property
    def dim(self) -> int:
        return int(self.model.get_sentence_embedding_dimension())

    def embed_documents(self, texts: list[str], batch_size: int = 32) -> np.ndarray:
        with self._lock:
            return self.model.encode(texts, batch_size=batch_size, normalize_embeddings=True, convert_to_numpy=True)

    def embed_query(self, query: str) -> np.ndarray:
        prefix = QUERY_PREFIX.get(self.model_name, "")
        with self._lock:
            return self.model.encode(prefix + query, normalize_embeddings=True, convert_to_numpy=True)
