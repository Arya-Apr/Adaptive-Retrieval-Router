"""Cross-encoder reranker. Scores (query, document) pairs jointly, which a bi-encoder cannot."""
import threading


class Reranker:
    def __init__(self, model_name: str, device: str | None = None, max_length: int = 512):
        self.model_name = model_name
        self.device = device
        self.max_length = max_length
        self._model = None
        self._lock = threading.RLock()

    @property
    def model(self):
        if self._model is None:
            with self._lock:
                if self._model is None:
                    from sentence_transformers import CrossEncoder
                    self._model = CrossEncoder(self.model_name, device=self.device, max_length=self.max_length)
        return self._model

    def score(self, query: str, documents: list[str], batch_size: int = 32) -> list[float]:
        """Raw relevance logits, higher is better. Only the ordering is meaningful across queries."""
        if not documents:
            return []
        with self._lock:
            return [float(x) for x in self.model.predict([(query, d) for d in documents], batch_size=batch_size,
                                                          show_progress_bar=False)]
