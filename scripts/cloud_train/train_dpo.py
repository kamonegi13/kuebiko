#!/usr/bin/env python3
"""Gemma 4 26B-A4B DPO + SFT LoRA trainer for RunPod H200 (dpos3-compatible).

Features:
- Exact prompt parity with train_lora.py (no empty thought block, LOSS_CHUNK=512, softcapping)
- Optional --init-adapter to merge an SFT LoRA adapter (e.g. runs/n21b_sft/out/adapter) on-pod
  using merge_adapter.py's stochastic bf16 rounding before computing reference logprobs
- Reference logprobs precomputed once (zero duplicate reference model VRAM)
- Memory-exact decoupled backward (chosen and rejected graphs never coexist -> 1x SFT peak VRAM)
- Loss: -logsigmoid(beta * ((logp_c - ref_c) - (logp_r - ref_r))) + sft_weight * (-logp_c / len_c)
- Output: adapter/, metrics.jsonl, DONE.json (same contract as train_lora.py)
"""

from __future__ import annotations

import argparse
import gc
import json
import math
import random
import shutil
import sys
import time
from pathlib import Path
from typing import Any

import torch
from torch.nn import functional

# Ensure sibling imports work under any cwd/invocation path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from merge_adapter import merge as merge_adapter_weights  # noqa: E402
from train_lora import LOSS_CHUNK, _chunk_ce, build_peft, encode, load_examples, lr_at  # noqa: E402


def encode_pair(
    tok: Any, row: dict[str, Any], max_seq: int
) -> tuple[list[int], list[int], int] | None:
    """Encode a DPO pair into (chosen_ids, rejected_ids, completion_start)."""
    base_msgs = [m for m in row["messages"] if m["role"] != "assistant"]
    chosen = str(row.get("chosen") or "")
    rejected = str(row.get("rejected") or "")
    if not chosen.strip() or not rejected.strip() or chosen == rejected:
        return None
    c_enc = encode(tok, [*base_msgs, {"role": "assistant", "content": chosen}], max_seq)
    r_enc = encode(tok, [*base_msgs, {"role": "assistant", "content": rejected}], max_seq)
    if c_enc is None or r_enc is None:
        return None
    c_ids, c_start = c_enc
    r_ids, r_start = r_enc
    if c_start != r_start or c_ids[:c_start] != r_ids[:r_start]:
        return None
    return c_ids, r_ids, c_start


def sequence_nll_sum(model: Any, ids: list[int], start: int, device: str) -> torch.Tensor:
    """Sum of token NLLs (= -sum logprob) over completion tokens [start, len)."""
    from torch.utils.checkpoint import checkpoint

    cg = model.get_base_model() if hasattr(model, "get_base_model") else model
    input_ids = torch.tensor([ids], device=device)
    hidden = cg.model(input_ids=input_ids, use_cache=False, return_dict=True).last_hidden_state
    h = hidden[0, start - 1 : len(ids) - 1]
    targets = input_ids[0, start:]
    total = h.new_zeros((), dtype=torch.float32)
    for i in range(0, len(targets), LOSS_CHUNK):
        total = total + checkpoint(
            _chunk_ce, cg, h[i : i + LOSS_CHUNK], targets[i : i + LOSS_CHUNK], use_reentrant=False
        )
    return total


def dpo_sft_coeffs(
    *,
    logp_c: float,
    logp_r: float,
    ref_c: float,
    ref_r: float,
    len_c: int,
    beta: float,
    sft_weight: float,
) -> tuple[float, float, float, float, float, float]:
    """Return (dL/d_nll_c, dL/d_nll_r, dpo_loss, sft_loss, margin, acc)."""
    margin = beta * ((logp_c - ref_c) - (logp_r - ref_r))
    dpo_loss = -float(functional.logsigmoid(torch.tensor(margin, dtype=torch.float64)).item())
    sft_loss = -logp_c / max(1, len_c)
    sig_neg = float(torch.sigmoid(torch.tensor(-margin, dtype=torch.float64)).item())
    # logp = -nll -> dL/d_nll_c = +beta*sig(-m) + sft_w/len_c, dL/d_nll_r = -beta*sig(-m)
    w_nll_c = beta * sig_neg + sft_weight / max(1, len_c)
    w_nll_r = -beta * sig_neg
    acc = 1.0 if margin > 0.0 else 0.0
    return w_nll_c, w_nll_r, dpo_loss, sft_loss, margin, acc


def _resolve_init_model(args: argparse.Namespace) -> tuple[Path | str, Path | None]:
    if not args.init_adapter:
        return args.model, None
    from huggingface_hub import snapshot_download

    base_dir = Path(snapshot_download(args.model, ignore_patterns=["*.gguf"]))
    tmp_dir = args.out / "_init_merged_tmp"
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir)
    n = merge_adapter_weights(base_dir, args.init_adapter, tmp_dir, rounding="stochastic")
    print(json.dumps({"merged_init_adapter": str(args.init_adapter), "weights": n}), flush=True)
    return tmp_dir, tmp_dir


def _precompute_refs(
    model: Any, pairs: list[tuple[list[int], list[int], int]], device: str
) -> list[tuple[float, float]]:
    model.eval()
    refs: list[tuple[float, float]] = []
    t0 = time.time()
    with torch.no_grad():
        for i, (c_ids, r_ids, start) in enumerate(pairs, 1):
            rc = -sequence_nll_sum(model, c_ids, start, device).item()
            rr = -sequence_nll_sum(model, r_ids, start, device).item()
            refs.append((rc, rr))
            if i % 50 == 0 or i == len(pairs):
                print(
                    json.dumps(
                        {"ref_done": i, "total": len(pairs), "s": round(time.time() - t0, 1)}
                    ),
                    flush=True,
                )
    return refs


def _eval_valid(
    model: Any,
    valid: list[tuple[list[int], list[int], int]],
    valid_refs: list[tuple[float, float]],
    *,
    device: str,
    beta: float,
    sft_weight: float,
) -> dict[str, float]:
    model.eval()
    dpos, sfts, accs, margins = [], [], [], []
    with torch.no_grad():
        for (c_ids, r_ids, start), (rc, rr) in zip(valid, valid_refs, strict=True):
            lc = -sequence_nll_sum(model, c_ids, start, device).item()
            lr = -sequence_nll_sum(model, r_ids, start, device).item()
            _, _, dpo_l, sft_l, margin, acc = dpo_sft_coeffs(
                logp_c=lc,
                logp_r=lr,
                ref_c=rc,
                ref_r=rr,
                len_c=len(c_ids) - start,
                beta=beta,
                sft_weight=sft_weight,
            )
            dpos.append(dpo_l)
            sfts.append(sft_l)
            margins.append(margin)
            accs.append(acc)
    model.train()
    n = max(1, len(dpos))
    return {
        "valid_dpo_loss": round(sum(dpos) / n, 5),
        "valid_sft_loss": round(sum(sfts) / n, 5),
        "valid_margin": round(sum(margins) / n, 4),
        "valid_acc": round(sum(accs) / n, 4),
    }


def _train_step(
    model: Any,
    batch: list[tuple[tuple[list[int], list[int], int], tuple[float, float]]],
    *,
    device: str,
    beta: float,
    sft_weight: float,
) -> tuple[float, float, float, float, int]:
    accum = len(batch)
    dpos, sfts, margins, accs = [], [], [], []
    tokens = 0
    for (c_ids, r_ids, start), (rc, rr) in batch:
        with torch.no_grad():
            lc = -sequence_nll_sum(model, c_ids, start, device).item()
            lr = -sequence_nll_sum(model, r_ids, start, device).item()
        w_c, w_r, dpo_l, sft_l, margin, acc = dpo_sft_coeffs(
            logp_c=lc,
            logp_r=lr,
            ref_c=rc,
            ref_r=rr,
            len_c=len(c_ids) - start,
            beta=beta,
            sft_weight=sft_weight,
        )
        # Exact decoupled backward: peak VRAM stays at 1x sequence
        (sequence_nll_sum(model, c_ids, start, device) * (w_c / accum)).backward()
        (sequence_nll_sum(model, r_ids, start, device) * (w_r / accum)).backward()
        dpos.append(dpo_l)
        sfts.append(sft_l)
        margins.append(margin)
        accs.append(acc)
        tokens += len(c_ids) + len(r_ids)
    n = max(1, len(dpos))
    return sum(dpos) / n, sum(sfts) / n, sum(margins) / n, sum(accs) / n, tokens


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--model", default="google/gemma-4-26B-A4B-it")
    ap.add_argument("--init-adapter", type=Path, default=None, help="SFT adapter to merge first")
    ap.add_argument("--data", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--rank", type=int, default=16)
    ap.add_argument("--scale", type=float, default=2.0)
    ap.add_argument("--num-layers", type=int, default=30)
    ap.add_argument("--total-layers", type=int, default=30)
    ap.add_argument("--router", action="store_true")
    ap.add_argument("--beta", type=float, default=0.1)
    ap.add_argument("--sft-weight", type=float, default=1.0)
    ap.add_argument("--lr", type=float, default=1e-5)
    ap.add_argument("--lr-end", type=float, default=1e-6)
    ap.add_argument("--warmup", type=int, default=20)
    ap.add_argument("--accum", type=int, default=4)
    ap.add_argument("--epochs", type=float, default=3.0)
    ap.add_argument("--max-seq", type=int, default=18500)
    ap.add_argument("--max-updates", type=int, default=0)
    ap.add_argument("--save-every", type=int, default=100)
    ap.add_argument("--eval-every", type=int, default=0, help="0 = evaluate at end of each epoch")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--dtype", default="bfloat16")
    ap.add_argument("--model-config", type=Path, default=None)
    args = ap.parse_args()

    from transformers import AutoConfig, AutoModelForImageTextToText, AutoTokenizer

    random.seed(args.seed)
    torch.manual_seed(args.seed)
    args.out.mkdir(parents=True, exist_ok=True)
    dtype = getattr(torch, args.dtype)

    tok = AutoTokenizer.from_pretrained(args.model)
    train = [
        e
        for e in (
            encode_pair(tok, r, args.max_seq) for r in load_examples(args.data / "train.jsonl")
        )
        if e
    ]
    valid_path = args.data / "valid.jsonl"
    valid = (
        [e for e in (encode_pair(tok, r, args.max_seq) for r in load_examples(valid_path)) if e]
        if valid_path.exists()
        else []
    )
    print(json.dumps({"train_pairs": len(train), "valid_pairs": len(valid)}), flush=True)
    if not train:
        raise SystemExit("DPO train pairs == 0 after encode_pair")

    model_src, tmp_dir = _resolve_init_model(args)
    if args.model_config:
        cfg = AutoConfig.from_pretrained(args.model_config)
        model = AutoModelForImageTextToText.from_config(cfg, dtype=dtype).to(args.device)
    else:
        model = AutoModelForImageTextToText.from_pretrained(
            str(model_src), dtype=dtype, device_map=args.device
        )
    if tmp_dir and tmp_dir.exists():
        shutil.rmtree(tmp_dir, ignore_errors=True)
    model.config.use_cache = False

    # Precompute reference logprobs on initial SFT policy (zero extra model copy!)
    train_refs = _precompute_refs(model, train, args.device)
    valid_refs = _precompute_refs(model, valid, args.device) if valid else []
    gc.collect()

    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    model.enable_input_require_grads()
    model = build_peft(model, args)
    trainable = sum(p.numel() for p in model.parameters() if p.requires_grad)
    print(json.dumps({"trainable_params": trainable}), flush=True)

    order: list[int] = []
    for ep in range(math.ceil(args.epochs)):
        idx = list(range(len(train)))
        random.Random(args.seed + ep).shuffle(idx)
        order += idx
    order = order[: int(len(train) * args.epochs)]
    total_updates = len(order) // args.accum
    if args.max_updates:
        total_updates = min(total_updates, args.max_updates)
    updates_per_epoch = max(1, len(train) // args.accum)
    eval_every = args.eval_every or updates_per_epoch
    print(json.dumps({"updates": total_updates, "eval_every": eval_every}), flush=True)

    params = [p for p in model.parameters() if p.requires_grad]
    opt = torch.optim.AdamW(params, lr=args.lr, weight_decay=0.0)
    model.train()
    t0 = time.time()
    seen_tokens = 0
    metrics = (args.out / "metrics.jsonl").open("a", encoding="utf-8")
    for u in range(total_updates):
        lr_now = lr_at(u, lr=args.lr, lr_end=args.lr_end, warmup=args.warmup, total=total_updates)
        for g in opt.param_groups:
            g["lr"] = lr_now
        batch = [
            (train[order[u * args.accum + k]], train_refs[order[u * args.accum + k]])
            for k in range(args.accum)
        ]
        dpo_l, sft_l, margin, acc, b_toks = _train_step(
            model, batch, device=args.device, beta=args.beta, sft_weight=args.sft_weight
        )
        seen_tokens += b_toks
        torch.nn.utils.clip_grad_norm_(params, 1.0)
        opt.step()
        opt.zero_grad(set_to_none=True)
        rec: dict[str, Any] = {
            "update": u + 1,
            "dpo_loss": round(dpo_l, 5),
            "sft_loss": round(sft_l, 5),
            "margin": round(margin, 4),
            "acc": round(acc, 4),
            "lr": lr_now,
            "tok_per_s": round(seen_tokens / max(1e-6, time.time() - t0), 1),
            "elapsed_s": round(time.time() - t0, 1),
        }
        if args.device.startswith("cuda"):
            rec["peak_mem_gb"] = round(torch.cuda.max_memory_allocated() / 1e9, 1)
        if valid and ((u + 1) % eval_every == 0 or u + 1 == total_updates):
            rec.update(
                _eval_valid(
                    model,
                    valid,
                    valid_refs,
                    device=args.device,
                    beta=args.beta,
                    sft_weight=args.sft_weight,
                )
            )
        metrics.write(json.dumps(rec) + "\n")
        metrics.flush()
        if (u + 1) % 10 == 0 or u == 0 or "valid_dpo_loss" in rec:
            print(json.dumps(rec), flush=True)
        if args.save_every and (u + 1) % args.save_every == 0:
            model.save_pretrained(args.out / "adapter-last")

    model.save_pretrained(args.out / "adapter")
    done = {
        "status": "done",
        "updates": total_updates,
        "seconds": round(time.time() - t0, 1),
        "tokens": seen_tokens,
        "trainable_params": trainable,
        "args": {k: str(v) for k, v in vars(args).items()},
    }
    (args.out / "DONE.json").write_text(json.dumps(done, ensure_ascii=False, indent=1))
    print(json.dumps(done), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
