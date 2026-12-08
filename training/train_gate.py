"""LoRA-fine-tune a small open model to replace the prompted expert gate.

    python training/train_gate.py grid            # choose a config on the VAL split (3 seeds each)
    python training/train_gate.py final           # train the chosen config on 5 seeds, keep the best-on-val, report test + frozen once

Data: evaluation/routing_cases.json. split=="train" trains, "val" picks the config/epoch/seed, "test" and "frozen" (the 28
developer-written queries) are evaluated once at the end and never used for any choice.
"""
import os

os.environ.setdefault("USE_HUB_KERNELS", "NO")  # never download/execute remote kernels (they also need triton)
import json
import random
import statistics
import sys
import time
from pathlib import Path

import torch
from peft import LoraConfig, get_peft_model
from transformers import AutoModelForSequenceClassification, AutoTokenizer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from adaptive_router.agents.finetuned_gate import MAX_LENGTH, PROMPT, targets_for  # noqa: E402
from adaptive_router.agents.gating import select_experts  # noqa: E402
from adaptive_router.agents.types import EXPERTS  # noqa: E402

BASE = "Qwen/Qwen3-0.6B"
OUT = ROOT / "models" / "gate-lora"
RESULTS = ROOT / "training" / "results"
GRID = [dict(r=8, lr=1e-4, epochs=8), dict(r=16, lr=2e-4, epochs=8), dict(r=16, lr=1e-4, epochs=12)]
DEVICE = "cuda" if torch.cuda.is_available() else "cpu"


def load(split: str) -> list[dict]:
    return [c for c in json.loads((ROOT / "evaluation" / "routing_cases.json").read_text()) if c["split"] == split]


def metrics(model, tok, cases: list[dict]) -> dict:
    """Exact-set accuracy through the real selection rule, plus macro accuracy over the five gold classes."""
    model.eval()
    hits: dict[str, list[bool]] = {}
    with torch.no_grad():
        for i in range(0, len(cases), 32):
            chunk = cases[i:i + 32]
            batch = tok([PROMPT.format(query=c["query"]) for c in chunk], return_tensors="pt", padding=True, truncation=True,
                        max_length=MAX_LENGTH).to(DEVICE)
            with torch.autocast(DEVICE, dtype=torch.bfloat16, enabled=DEVICE == "cuda"):
                logits = model(**batch).logits
            probs = torch.sigmoid(logits.float()).cpu().tolist()
            for c, p in zip(chunk, probs):
                chosen = select_experts(dict(zip(EXPERTS, p)))
                hits.setdefault(c["label"], []).append(set(chosen) == set(c["experts"]))
    flat = [h for v in hits.values() for h in v]
    per_class = {k: round(sum(v) / len(v), 3) for k, v in hits.items()}
    return dict(n=len(flat), exact=round(sum(flat) / len(flat), 3), correct=sum(flat), macro=round(sum(per_class.values()) / len(per_class), 3),
                per_class=per_class)


def build(cfg: dict, seed: int):
    random.seed(seed); torch.manual_seed(seed); torch.cuda.manual_seed_all(seed)
    tok = AutoTokenizer.from_pretrained(BASE)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    base = AutoModelForSequenceClassification.from_pretrained(BASE, num_labels=len(EXPERTS), problem_type="multi_label_classification",
                                                              dtype=torch.bfloat16)
    base.config.pad_token_id = tok.pad_token_id
    lora = LoraConfig(task_type="SEQ_CLS", r=cfg["r"], lora_alpha=2 * cfg["r"], lora_dropout=0.1,
                      target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"])
    model = get_peft_model(base, lora).to(DEVICE)
    for p in model.parameters():  # trainable params (adapters + head) in fp32; the frozen base stays bf16
        if p.requires_grad:
            p.data = p.data.float()
    return tok, model


def train_one(cfg: dict, seed: int, train: list[dict], val: list[dict], save_to: Path | None = None, bs: int = 16) -> dict:
    tok, model = build(cfg, seed)
    y = torch.tensor([targets_for(c["experts"]) for c in train])
    pos = y.sum(0).clamp(min=1)
    pos_weight = ((len(train) - pos) / pos).clamp(max=6.0).to(DEVICE)  # offset the rarer live/synthesis activations
    opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=cfg["lr"], weight_decay=0.01)
    steps = cfg["epochs"] * ((len(train) + bs - 1) // bs)
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda s: min(1.0, (s + 1) / max(1, steps // 10)) * max(0.0, 1 - s / steps))
    lossf = torch.nn.BCEWithLogitsLoss(pos_weight=pos_weight)
    rng = random.Random(seed)
    best, history = None, []
    for epoch in range(1, cfg["epochs"] + 1):
        model.train()
        order = list(range(len(train))); rng.shuffle(order)
        total = 0.0
        for i in range(0, len(order), bs):
            idx = order[i:i + bs]
            batch = tok([PROMPT.format(query=train[j]["query"]) for j in idx], return_tensors="pt", padding=True, truncation=True,
                        max_length=MAX_LENGTH).to(DEVICE)
            with torch.autocast(DEVICE, dtype=torch.bfloat16):
                logits = model(**batch).logits
            loss = lossf(logits.float(), y[idx].to(DEVICE))
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step(); sched.step(); opt.zero_grad()
            total += loss.item() * len(idx)
        m = metrics(model, tok, val)
        history.append(dict(epoch=epoch, train_loss=round(total / len(train), 4), val_exact=m["exact"], val_macro=m["macro"]))
        if best is None or (m["macro"], m["exact"]) > (best["val_macro"], best["val_exact"]):
            best = dict(epoch=epoch, val_exact=m["exact"], val_macro=m["macro"], val_per_class=m["per_class"])
            if save_to is not None:
                save_to.mkdir(parents=True, exist_ok=True)
                model.save_pretrained(str(save_to))
                (save_to / "gate_config.json").write_text(json.dumps(dict(base=BASE, **cfg, seed=seed, epoch=epoch, experts=list(EXPERTS)), indent=1))
    result = dict(cfg=cfg, seed=seed, best=best, history=history)
    del model, opt
    torch.cuda.empty_cache()
    return result


def grid():
    train, val = load("train"), load("val")
    rows = []
    for cfg in GRID:
        runs = [train_one(cfg, s, train, val) for s in (0, 1, 2)]
        scores = [r["best"]["val_macro"] for r in runs]
        exact = [r["best"]["val_exact"] for r in runs]
        rows.append(dict(cfg=cfg, val_macro_mean=round(statistics.mean(scores), 3), val_macro_std=round(statistics.pstdev(scores), 3),
                         val_exact_mean=round(statistics.mean(exact), 3), runs=runs))
        print(cfg, "val macro", rows[-1]["val_macro_mean"], "+-", rows[-1]["val_macro_std"], "exact", rows[-1]["val_exact_mean"], flush=True)
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "gate_grid.json").write_text(json.dumps(dict(base=BASE, train_n=len(train), val_n=len(val), grid=rows), indent=1))
    print("best config:", max(rows, key=lambda r: (r["val_macro_mean"], r["val_exact_mean"]))["cfg"])


def final():
    grid_result = json.loads((RESULTS / "gate_grid.json").read_text())
    cfg = max(grid_result["grid"], key=lambda r: (r["val_macro_mean"], r["val_exact_mean"]))["cfg"]
    train, val = load("train"), load("val")
    runs = []
    for seed in range(5):
        runs.append(train_one(cfg, seed, train, val, save_to=OUT.parent / f"gate-seed{seed}"))
        print("seed", seed, runs[-1]["best"], flush=True)
    chosen = max(range(5), key=lambda s: (runs[s]["best"]["val_macro"], runs[s]["best"]["val_exact"]))  # chosen on VAL only
    report = dict(base=BASE, cfg=cfg, train_n=len(train), val_n=len(val), chosen_seed=chosen,
                  val_per_seed=[r["best"]["val_macro"] for r in runs], seeds={})
    for seed in range(5):  # the one and only look at test / frozen, for every seed so variance is visible
        d = OUT.parent / f"gate-seed{seed}"
        tok = AutoTokenizer.from_pretrained(BASE)
        if tok.pad_token is None:
            tok.pad_token = tok.eos_token
        from peft import PeftModel
        base = AutoModelForSequenceClassification.from_pretrained(BASE, num_labels=len(EXPERTS), problem_type="multi_label_classification", dtype=torch.bfloat16)
        base.config.pad_token_id = tok.pad_token_id
        model = PeftModel.from_pretrained(base, str(d)).to(DEVICE)
        report["seeds"][seed] = dict(val=metrics(model, tok, val), test=metrics(model, tok, load("test")), frozen=metrics(model, tok, load("frozen")))
        del model; torch.cuda.empty_cache()
    for key in ("test", "frozen"):
        ex = [report["seeds"][s][key]["exact"] for s in range(5)]
        mc = [report["seeds"][s][key]["macro"] for s in range(5)]
        report[f"{key}_exact_mean_std"] = [round(statistics.mean(ex), 3), round(statistics.pstdev(ex), 3)]
        report[f"{key}_macro_mean_std"] = [round(statistics.mean(mc), 3), round(statistics.pstdev(mc), 3)]
    import shutil
    if OUT.exists():
        shutil.rmtree(OUT)
    shutil.copytree(OUT.parent / f"gate-seed{chosen}", OUT)
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "gate_final.json").write_text(json.dumps(report, indent=1))
    print(json.dumps({k: v for k, v in report.items() if k != "seeds"}, indent=1))
    print("chosen seed", chosen, "->", report["seeds"][chosen])


if __name__ == "__main__":
    t = time.time()
    {"grid": grid, "final": final}[sys.argv[1]]()
    print(f"done in {time.time() - t:.0f}s")
