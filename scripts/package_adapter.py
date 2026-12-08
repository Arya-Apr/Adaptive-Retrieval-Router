"""Package models/gate-lora for publishing (Hugging Face or a GitHub release). Writes release/ (git-ignored):

  release/atlas-gate-lora/            the three adapter files + a generated model card (README.md) + SHA256SUMS
  release/atlas-gate-lora-v1.zip      the same, zipped, for a release asset; its SHA-256 is printed

The model card is generated from the committed result files (training/results/gate_final.json and evaluation/results.json), so the numbers on
it are the repository's numbers, not retyped ones. It does NOT choose a licence: add a `license:` line to the card's header yourself.
Nothing is uploaded; the exact commands to publish are printed at the end.
"""
import hashlib
import json
import shutil
import statistics
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC, OUT = ROOT / "models" / "gate-lora", ROOT / "release"
FILES = ("adapter_config.json", "adapter_model.safetensors", "gate_config.json")
VERSION = "v1"


def pct(x: float) -> str:
    return f"{x:.3f}"


def card() -> str:
    final = json.loads((ROOT / "training" / "results" / "gate_final.json").read_text(encoding="utf-8"))
    ev = json.loads((ROOT / "evaluation" / "results.json").read_text(encoding="utf-8"))["expert_selection"]
    seeds = final["seeds"]
    chosen = str(final["chosen_seed"])
    mean = {s: statistics.mean(seeds[k][s]["exact"] for k in seeds) for s in ("val", "test", "frozen")}
    lo = {s: min(seeds[k][s]["exact"] for k in seeds) for s in ("val", "test", "frozen")}
    hi = {s: max(seeds[k][s]["exact"] for k in seeds) for s in ("val", "test", "frozen")}
    ch = {s: seeds[chosen][s]["exact"] for s in ("val", "test", "frozen")}
    prompted = {"test": ev["llm"]["expanded_test"]["exact"], "frozen": ev["llm"]["frozen_28"]["exact"], "val": ev["llm"]["expanded_val"]["exact"]}
    cfg = final["cfg"]
    return f"""---
base_model: Qwen/Qwen3-0.6B
library_name: peft
pipeline_tag: text-classification
tags:
- lora
- peft
- routing
- multi-label-classification
---

# Atlas gate: a LoRA adapter that decides which experts should answer a question

This is the "gate" of [Atlas](https://github.com/Arya-Apr/Adaptive-Retrieval-Router), a retrieval router for cloud documentation questions.
Given a question it outputs three independent probabilities, the chance that each of three experts should be activated:
`sdk` (an index of the installed Azure SDK), `live` (current official documentation) and `synthesis` (compare the two).
It is `Qwen/Qwen3-0.6B` with a LoRA adapter (r={cfg['r']}, all linear layers) and a 3-way sigmoid head, trained with binary cross-entropy so the
outputs are real activation probabilities and the thresholds Atlas applies (0.3 and 0.5) mean something.

It is a small routing component, not a general model. Do not use it for anything except this decision.

## Use it

```
git clone https://github.com/Arya-Apr/Adaptive-Retrieval-Router && cd Adaptive-Retrieval-Router
pip install -e ".[train]" torch
python -m adaptive_router.fetch_adapter --repo <this repository>     # installs into models/gate-lora
uvicorn adaptive_router.main:app --app-dir src                      # GATE_BACKEND=auto uses the adapter when it exists
```

Or load it yourself (the exact prompt matters; it is the one used in training):

```python
import torch
from peft import PeftModel
from transformers import AutoModelForSequenceClassification, AutoTokenizer
tok = AutoTokenizer.from_pretrained("Qwen/Qwen3-0.6B"); tok.pad_token = tok.pad_token or tok.eos_token
base = AutoModelForSequenceClassification.from_pretrained("Qwen/Qwen3-0.6B", num_labels=3, problem_type="multi_label_classification")
base.config.pad_token_id = tok.pad_token_id
model = PeftModel.from_pretrained(base, "<path to this adapter>").eval()
prompt = "Route this message about the Azure Python SDK to experts.\\nMessage: {{query}}"
with torch.no_grad():
    p = torch.sigmoid(model(**tok(prompt.format(query="How do I upload a blob?"), return_tensors="pt")).logits)[0]
print(dict(zip(["sdk", "live", "synthesis"], p.tolist())))
```

## Training

* **Data:** 120 training questions, 41 validation, 39 test, plus 28 developer-written "frozen" questions that were never trained on.
  Gold labels say which experts should handle each question. **The 200 non-frozen questions were written by an AI assistant (the same one that
  helped build the system), from the indexed documentation. They share a style.**
* **Selection:** learning rate, rank and epochs were chosen on validation (3 seeds per configuration); the seed was chosen on validation;
  test and frozen were each evaluated once per seed. Settings: r={cfg['r']}, lr={cfg['lr']}, {cfg['epochs']} epochs, 5 seeds, seed {chosen} released.
* **Compute:** one consumer GPU (8 GB), under three minutes for the whole grid.

## Results (exact match of the selected expert set)

| Split | Questions | This adapter, released seed | This adapter, mean of 5 seeds (range) | Prompted Qwen3 (via Ollama) |
|---|---|---|---|---|
| Frozen (developer-written) | 28 | {pct(ch['frozen'])} | {pct(mean['frozen'])} ({pct(lo['frozen'])} to {pct(hi['frozen'])}) | {pct(prompted['frozen'])} |
| Validation | 41 | {pct(ch['val'])} | {pct(mean['val'])} ({pct(lo['val'])} to {pct(hi['val'])}) | {pct(prompted['val'])} |
| Test (same author as training) | 39 | {pct(ch['test'])} | {pct(mean['test'])} ({pct(lo['test'])} to {pct(hi['test'])}) | {pct(prompted['test'])} |

Speed: about {ev['finetuned_ms_per_query']:.0f} ms per question, roughly 15 times faster than the prompted 8B-class model it replaces.

## Read this before trusting it

* **The gain over the prompted model is on the split written in the training data's own style.** On the 28 independently written frozen
  questions the adapter is level with the prompted model (mean {pct(mean['frozen'])} against {pct(prompted['frozen'])}), so there is no evidence here that it
  generalises better to someone else's phrasing. Its measurable gain is on comparison questions it is trained for, and speed.
* **Seed-to-seed spread is large** with 120 training examples (test {pct(lo['test'])} to {pct(hi['test'])}). Quote the mean, not the best seed.
* **Azure-era prompt.** The training prompt says "about the Azure Python SDK". Atlas later gained AWS and Google Cloud support, whose
  questions are outside this adapter's training; Atlas covers that with deterministic routing rules around the gate, not with this model.
* English only, tiny training set, three labels. Not evaluated for safety, bias or anything outside routing.

## Files

`adapter_model.safetensors` ({(SRC / 'adapter_model.safetensors').stat().st_size / 1e6:.0f} MB), `adapter_config.json`, `gate_config.json` (base model, hyper-parameters, expert order).
Checksums are in `SHA256SUMS`. The base model `Qwen/Qwen3-0.6B` is downloaded from its own repository and has its own licence.
"""


def main() -> None:
    missing = [f for f in FILES if not (SRC / f).is_file()]
    if missing:
        sys.exit(f"models/gate-lora is incomplete (missing {missing}). Train it with `python training/train_gate.py final`.")
    folder = OUT / "atlas-gate-lora"
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    for f in FILES:
        shutil.copy2(SRC / f, folder / f)
    (folder / "README.md").write_text(card(), encoding="utf-8")
    sums = "".join(f"{hashlib.sha256((folder / f).read_bytes()).hexdigest()}  {f}\n" for f in (*FILES, "README.md"))
    (folder / "SHA256SUMS").write_text(sums, encoding="utf-8")
    archive = OUT / f"atlas-gate-lora-{VERSION}.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for f in (*FILES, "README.md", "SHA256SUMS"):
            z.write(folder / f, f)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    print(f"wrote {folder}\nwrote {archive} ({archive.stat().st_size / 1e6:.1f} MB)\nsha256 {digest}\n")
    print("To publish (needs your account; nothing was uploaded):")
    print("  Hugging Face:  huggingface-cli login && huggingface-cli upload <you>/atlas-gate-lora release/atlas-gate-lora .")
    print(f"  GitHub:        gh release create gate-lora-{VERSION} release/atlas-gate-lora-{VERSION}.zip --title 'Atlas gate LoRA {VERSION}' --notes-file release/atlas-gate-lora/README.md")
    print(f"  then users run: python -m adaptive_router.fetch_adapter --url <asset url> --sha256 {digest}")
    print("Add a `license:` line to the card header before publishing (this script does not choose one).")


if __name__ == "__main__":
    main()
