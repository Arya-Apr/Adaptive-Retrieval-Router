"""Inference for the LoRA-fine-tuned gate (trained by training/train_gate.py).

A small causal LM with a 3-way multi-label head: sigmoid outputs are the activation probabilities of (sdk, live, synthesis), so unlike the
prompted gate its scores are trained probabilities and the thresholds in `select_experts` apply to them directly.
"""
import json
import os
import threading
from pathlib import Path

from .types import EXPERTS

os.environ.setdefault("USE_HUB_KERNELS", "NO")  # transformers would otherwise fetch remote kernels

PROMPT = "Route this message about the Azure Python SDK to experts.\nMessage: {query}"
MAX_LENGTH = 96


def targets_for(experts: list[str]) -> list[float]:
    """Training target for a gold expert set, in EXPERTS order."""
    return [1.0 if e in experts else 0.0 for e in EXPERTS]


class FineTunedScorer:
    def __init__(self, adapter_dir: str | Path, device: str | None = None):
        self.adapter_dir = Path(adapter_dir)
        self.device = device
        self._model = self._tok = None
        self._lock = threading.RLock()

    @staticmethod
    def available(adapter_dir: str | Path) -> bool:
        return (Path(adapter_dir) / "gate_config.json").exists()

    def identity(self) -> str:
        """Changes whenever the adapter's config or weights change (used in cache keys)."""
        import hashlib
        h = hashlib.sha256((self.adapter_dir / "gate_config.json").read_bytes())
        for weights in sorted(self.adapter_dir.glob("adapter_model.*")):
            st = weights.stat()
            h.update(f"{weights.name}:{st.st_size}:{int(st.st_mtime)}".encode())
        return h.hexdigest()[:12]

    def _load(self):
        if self._model is None:
            with self._lock:
                if self._model is None:
                    import torch
                    from peft import PeftModel
                    from transformers import AutoModelForSequenceClassification, AutoTokenizer
                    cfg = json.loads((self.adapter_dir / "gate_config.json").read_text())
                    device = self.device or ("cuda" if torch.cuda.is_available() else "cpu")
                    tok = AutoTokenizer.from_pretrained(cfg["base"])
                    if tok.pad_token is None:
                        tok.pad_token = tok.eos_token
                    base = AutoModelForSequenceClassification.from_pretrained(
                        cfg["base"], num_labels=len(EXPERTS), problem_type="multi_label_classification",
                        dtype=torch.bfloat16 if device == "cuda" else torch.float32)
                    base.config.pad_token_id = tok.pad_token_id
                    model = PeftModel.from_pretrained(base, str(self.adapter_dir)).to(device).eval()
                    self._tok, self._model, self._device = tok, model, device
        return self._tok, self._model

    def score(self, query: str) -> dict[str, float]:
        import torch
        tok, model = self._load()
        with self._lock, torch.no_grad():
            batch = tok(PROMPT.format(query=query), return_tensors="pt", truncation=True, max_length=MAX_LENGTH).to(self._device)
            with torch.autocast(self._device, dtype=torch.bfloat16, enabled=self._device == "cuda"):
                logits = model(**batch).logits
            probs = torch.sigmoid(logits.float())[0].tolist()
        return {e: round(p, 4) for e, p in zip(EXPERTS, probs)}
