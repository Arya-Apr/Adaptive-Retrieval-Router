"""Contrastively tune the Phase 1 embedding model on query -> correct-symbol pairs mined from the evaluation set.

    python training/train_embedder.py search     # compare variants on VAL (3 seeds each), tune epochs by val dense MRR
    python training/train_embedder.py final      # train the chosen variant, then evaluate base vs tuned end to end

Training pairs come only from evaluation/retrieval_cases.json split=="train". VAL picks the variant and epoch. TEST and the frozen 12
(developer-written) are reported once at the end. Loss: in-batch-negatives InfoNCE (optionally with one mined hard negative per
pair); a candidate that is a *correct* answer for another query in the batch is masked rather than treated as a negative.
"""
import os

os.environ.setdefault("USE_HUB_KERNELS", "NO")  # never download/execute remote kernels (they also need triton)
import json
import random
import re
import statistics
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import torch
from sentence_transformers import SentenceTransformer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from adaptive_router.catalog import Catalog  # noqa: E402
from adaptive_router.retrieval import HybridRetriever  # noqa: E402
from adaptive_router.retrieval.embedder import QUERY_PREFIX, Embedder  # noqa: E402
from adaptive_router.retrieval.vector_store import Doc, VectorStore  # noqa: E402

BASE = "BAAI/bge-small-en-v1.5"
PREFIX = QUERY_PREFIX[BASE]
OUT = ROOT / "models" / "bge-small-atlas"
RESULTS = ROOT / "training" / "results"
DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
VARIANTS = {"pairs": dict(pseudo=False, hard=False), "pairs+pseudo": dict(pseudo=True, hard=False), "pairs+hardneg": dict(pseudo=False, hard=True)}
EPOCHS, LR, BS, SCALE = 6, 2e-5, 16, 20.0


def cases(split: str | None = None) -> list[dict]:
    allc = json.loads((ROOT / "evaluation" / "retrieval_cases.json").read_text())
    return [c for c in allc if split is None or c["split"] == split]


def frozen12() -> list[dict]:
    rows = json.loads((ROOT / "evaluation" / "cases.json").read_text())
    return [dict(query=q, targets=[t[0]], split="frozen") for _, q, *t in rows if t]


def corpus(catalog: Catalog) -> dict[str, Doc]:
    return {sym: Doc(url, sym, body, pkg, rel, nt) for sym, body, url, pkg, rel, nt in catalog.documents()}


def encode(model: SentenceTransformer, texts: list[str], grad: bool = False) -> torch.Tensor:
    feats = {k: (v.to(DEVICE) if torch.is_tensor(v) else v) for k, v in model.tokenize(texts).items()}
    if grad:
        return model(feats)["sentence_embedding"]
    with torch.no_grad():
        return model(feats)["sentence_embedding"]


def quick_eval(model: SentenceTransformer, docs: dict[str, Doc], eval_cases: list[dict]) -> dict:
    """Dense-only ranking by cosine over all 256 documents (no index): fast enough to run every epoch."""
    model.eval()
    symbols = list(docs)
    d = torch.cat([encode(model, [docs[s].embed_text for s in symbols[i:i + 64]]) for i in range(0, len(symbols), 64)])
    q = torch.cat([encode(model, [PREFIX + c["query"] for c in eval_cases[i:i + 64]]) for i in range(0, len(eval_cases), 64)])
    order = (q @ d.T).argsort(dim=1, descending=True).cpu().numpy()
    ranks = []
    for c, row in zip(eval_cases, order):
        pos = [r + 1 for r, idx in enumerate(row[:10]) if symbols[idx] in c["targets"]]
        ranks.append(min(pos) if pos else None)
    return dict(mrr10=round(sum(1 / r for r in ranks if r) / len(ranks), 4), recall5=round(sum(bool(r and r <= 5) for r in ranks) / len(ranks), 4))


def pseudo_pairs(docs: dict[str, Doc]) -> list[dict]:
    """Queries mined from the corpus itself: a docstring's first sentence, kept only if unique to one symbol."""
    first = {}
    for sym, d in docs.items():
        s = re.split(r"(?<=[.!?])\s", " ".join(d.body.split()), maxsplit=1)[0]
        if 25 <= len(s) <= 220 and ":param" not in s and "deprecated" not in s.lower():
            first.setdefault(s, []).append(sym)
    return [dict(query=s, targets=syms) for s, syms in first.items() if len(syms) == 1]


def train(variant: str, seed: int, docs: dict[str, Doc], save_to: Path | None = None) -> dict:
    random.seed(seed); np.random.seed(seed); torch.manual_seed(seed)
    v = VARIANTS[variant]
    model = SentenceTransformer(BASE, device=DEVICE)
    items = [dict(query=c["query"], targets=c["targets"]) for c in cases("train")]
    if v["pseudo"]:
        items += pseudo_pairs(docs)
    pairs = [dict(query=it["query"], pos=t, targets=set(it["targets"])) for it in items for t in it["targets"] if t in docs]
    if v["hard"]:  # one hard negative per pair: the best-scoring wrong answer under the *base* model, refreshed never (static)
        model.eval()
        symbols = list(docs)
        d = torch.cat([encode(model, [docs[s].embed_text for s in symbols[i:i + 64]]) for i in range(0, len(symbols), 64)])
        for p in pairs:
            sims = (encode(model, [PREFIX + p["query"]]) @ d.T)[0]
            p["neg"] = next(symbols[i] for i in sims.argsort(descending=True).tolist() if symbols[i] not in p["targets"])
    opt = torch.optim.AdamW(model.parameters(), lr=LR, weight_decay=0.01)
    steps = EPOCHS * ((len(pairs) + BS - 1) // BS)
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda s: min(1.0, (s + 1) / max(1, steps // 10)) * max(0.0, 1 - s / steps))
    val = cases("val")
    best, history = None, []
    for epoch in range(1, EPOCHS + 1):
        model.train()
        random.shuffle(pairs)
        for i in range(0, len(pairs), BS):
            batch = pairs[i:i + BS]
            cand = [b["pos"] for b in batch] + [b["neg"] for b in batch if "neg" in b]
            q = encode(model, [PREFIX + b["query"] for b in batch], grad=True)
            d = encode(model, [docs[s].embed_text for s in cand], grad=True)
            logits = SCALE * (q @ d.T)
            mask = torch.zeros_like(logits, dtype=torch.bool)
            for r, b in enumerate(batch):
                for c, sym in enumerate(cand):
                    mask[r, c] = sym in b["targets"] and c != r  # another correct answer is not a negative
            loss = torch.nn.functional.cross_entropy(logits.masked_fill(mask, -1e4), torch.arange(len(batch), device=DEVICE))
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step(); sched.step(); opt.zero_grad()
        m = quick_eval(model, docs, val)
        history.append(dict(epoch=epoch, **m))
        if best is None or (m["mrr10"], m["recall5"]) > (best["mrr10"], best["recall5"]):
            best = dict(epoch=epoch, **m)
            if save_to is not None:
                save_to.mkdir(parents=True, exist_ok=True)
                model.save(str(save_to))
    return dict(variant=variant, seed=seed, pairs=len(pairs), best=best, history=history)


def search():
    catalog = Catalog(); catalog.build()
    docs = corpus(catalog)
    base = quick_eval(SentenceTransformer(BASE, device=DEVICE), docs, cases("val"))
    print("base on val:", base)
    rows = []
    for variant in VARIANTS:
        runs = [train(variant, s, docs) for s in (0, 1, 2)]
        mrr = [r["best"]["mrr10"] for r in runs]
        rows.append(dict(variant=variant, val_mrr_mean=round(statistics.mean(mrr), 4), val_mrr_std=round(statistics.pstdev(mrr), 4),
                         best_epochs=[r["best"]["epoch"] for r in runs], pairs=runs[0]["pairs"], runs=runs))
        print(variant, rows[-1]["val_mrr_mean"], "+-", rows[-1]["val_mrr_std"], "epochs", rows[-1]["best_epochs"], "pairs", rows[-1]["pairs"], flush=True)
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "embedder_search.json").write_text(json.dumps(dict(base_val=base, variants=rows), indent=1))


def pipeline_metrics(embedder_name: str, groups: dict[str, list[dict]]) -> dict:
    """End to end through Qdrant + RRF + cross-encoder, for the three strategies that depend on the embedder."""
    catalog = Catalog()
    catalog.build()
    out = {}
    with tempfile.TemporaryDirectory() as tmp:
        r = HybridRetriever(catalog, embedder=Embedder(embedder_name), store=VectorStore("", tmp, "t"))
        assert r.build()["dense_ready"]
        for strategy in ("dense", "hybrid", "hybrid_rerank"):
            out[strategy] = {}
            for gname, gcases in groups.items():
                ranks = []
                for c in gcases:
                    titles = [h.title for h in r.retrieve(c["query"], strategy, k=10).hits]
                    pos = [titles.index(t) + 1 for t in c["targets"] if t in titles]
                    ranks.append(min(pos) if pos else None)
                n = len(ranks)
                out[strategy][gname] = dict(n=n, recall_at_5=round(sum(bool(x and x <= 5) for x in ranks) / n, 3),
                                            mrr_at_10=round(sum(1 / x for x in ranks if x) / n, 3))
        r.close()
    return out


def final():
    s = json.loads((RESULTS / "embedder_search.json").read_text())
    pick = max(s["variants"], key=lambda v: v["val_mrr_mean"])
    catalog = Catalog(); catalog.build()
    docs = corpus(catalog)
    runs = [train(pick["variant"], seed, docs, save_to=OUT.parent / f"bge-seed{seed}") for seed in range(3)]
    chosen = max(range(3), key=lambda i: runs[i]["best"]["mrr10"])  # by VAL
    import shutil
    if OUT.exists():
        shutil.rmtree(OUT)
    shutil.copytree(OUT.parent / f"bge-seed{chosen}", OUT)
    groups = {"frozen_12": frozen12(), "val": cases("val"), "test": cases("test"), "train": cases("train"), "expanded_all": cases()}
    report = dict(variant=pick["variant"], chosen_seed=chosen, best_epochs=[r["best"]["epoch"] for r in runs],
                  base=pipeline_metrics(BASE, groups), tuned=pipeline_metrics(str(OUT), groups))
    (RESULTS / "embedder_final.json").write_text(json.dumps(report, indent=1))
    for strat in ("dense", "hybrid", "hybrid_rerank"):
        for g in groups:
            b, t = report["base"][strat][g], report["tuned"][strat][g]
            print(f"{strat:14s} {g:13s} n={b['n']:<4d} recall@5 {b['recall_at_5']:.3f} -> {t['recall_at_5']:.3f}   MRR@10 {b['mrr_at_10']:.3f} -> {t['mrr_at_10']:.3f}")


if __name__ == "__main__":
    t = time.time()
    {"search": search, "final": final}[sys.argv[1]]()
    print(f"done in {time.time() - t:.0f}s")
