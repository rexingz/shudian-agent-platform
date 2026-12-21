# -*- coding: utf-8 -*-
"""小规模 QLoRA 验证训练脚本（Qwen2.5-Coder-1.5B-Instruct + 课程 SFT 数据）。

显存预算（RTX 5060 Laptop 8GB）：
  - 4bit NF4 基座（1.5B ≈ 0.9GB）+ LoRA（r=16）+ 梯度检查点 + 逐样本动态长度（batch=1）
  - 最长样本约 4.6k tokens；若 8GB 吃紧可把 --max-len 降到 4096 并配合 --drop-overlong。

用法：
  python training/train_qlora.py --epochs 5 --grad-accum 2
  python training/train_qlora.py --smoke          # 2 条样本、1 个优化步，快速验证链路
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# 低负载：限制 CPU 线程，避免训练时把 CPU 打满（本机曾因并发负载过高异常）
os.environ.setdefault("OMP_NUM_THREADS", "4")
os.environ.setdefault("MKL_NUM_THREADS", "4")
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

import torch  # noqa: E402
import torch.nn.functional as F  # noqa: E402
from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training  # noqa: E402
from transformers import (AutoModelForCausalLM, AutoTokenizer,  # noqa: E402
                          BitsAndBytesConfig, get_cosine_schedule_with_warmup)

torch.set_num_threads(4)

TARGET_MODULES = ["q_proj", "k_proj", "v_proj", "o_proj",
                  "gate_proj", "up_proj", "down_proj"]


def load_samples(path: Path, limit: int | None = None) -> list[dict]:
    rows = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    return rows[:limit] if limit else rows


def build_examples(tokenizer, samples: list[dict], max_len: int,
                   drop_overlong: bool = False) -> list[dict]:
    """把 messages 转成 (input_ids, labels)：只在 assistant 段计算 loss。"""
    out = []
    dropped = 0
    for s in samples:
        msgs = s["messages"]
        full = tokenizer.apply_chat_template(msgs, tokenize=True, add_generation_prompt=False)
        prompt = tokenizer.apply_chat_template(msgs[:2], tokenize=True, add_generation_prompt=True)
        if full[:len(prompt)] != prompt:
            raise RuntimeError(f"chat template 前缀不一致: {s['meta']['id']}")
        labels = [-100] * len(prompt) + full[len(prompt):]
        if len(full) > max_len:
            if drop_overlong:
                dropped += 1
                continue
            # 截断时优先截掉提示开头，尽量保住 assistant 完整输出
            over = len(full) - max_len
            cut = min(over, len(prompt))
            full = full[cut:]
            labels = labels[cut:]
        out.append({"input_ids": full, "labels": labels, "meta": s["meta"]})
    if dropped:
        print(f"[warn] 丢弃超长样本 {dropped} 条（>{max_len} tokens）", flush=True)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=r"D:\models\Qwen2.5-Coder-1.5B-Instruct")
    ap.add_argument("--data", default=str(ROOT / "training" / "data" / "sft_train.jsonl"))
    ap.add_argument("--out", default=str(ROOT / "training" / "outputs" / "adapter_1.5b"))
    ap.add_argument("--log", default=str(ROOT / "training" / "outputs" / "loss_log.jsonl"))
    ap.add_argument("--epochs", type=int, default=5)
    ap.add_argument("--lr", type=float, default=2e-4)
    ap.add_argument("--max-len", type=int, default=4864,
                    help="单条样本最大 token 数；显存峰值主要由它决定（batch 固定=1；4864→~4.2GB，2048→~3.0GB）")
    ap.add_argument("--grad-accum", type=int, default=2,
                    help="梯度累积步数（micro-batch 固定=1，已是最小；只影响优化步数/有效 batch，不降低峰值显存）")
    ap.add_argument("--lora-r", type=int, default=16)
    ap.add_argument("--lora-alpha", type=int, default=32)
    ap.add_argument("--lora-dropout", type=float, default=0.05)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--drop-overlong", action="store_true")
    ap.add_argument("--loss-mode", choices=["hidden", "logits"], default="hidden",
                    help="hidden: 取 hidden states 后分块 lm_head + checkpoint（省显存，推荐）；"
                         "logits: 旧做法（全量 logits，显存峰值高）")
    ap.add_argument("--loss-chunk", type=int, default=512,
                    help="分块计算交叉熵（降低显存峰值；0 表示整段一次算）")
    ap.add_argument("--mem-fraction", type=float, default=0.62,
                    help="本进程显存上限占整卡比例（0=不限）；超限时抛 CUDA OOM 而不是让 WDDM 超卖换页")
    ap.add_argument("--smoke", action="store_true", help="2 条样本、1 个优化步，验证链路")
    ap.add_argument("--no-4bit", action="store_true", help="用 bf16 LoRA（1.5B 在 8GB 也放得下，仅作回退）")
    args = ap.parse_args()

    if args.smoke:
        # 冒烟不覆盖正式训练的 loss_log.jsonl（曾因写同一路径把 56 步曲线覆盖成 2 行）
        args.log = str(Path(args.log).with_name("smoke_loss_log.jsonl"))
    random.seed(args.seed)
    torch.manual_seed(args.seed)
    os.makedirs(os.path.dirname(args.log), exist_ok=True)

    samples = load_samples(Path(args.data), limit=2 if args.smoke else None)
    tokenizer = AutoTokenizer.from_pretrained(args.model, trust_remote_code=False)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token
    examples = build_examples(tokenizer, samples, args.max_len,
                              drop_overlong=args.drop_overlong and not args.smoke)
    lens = [len(e["input_ids"]) for e in examples]
    print(f"samples={len(examples)} tokens: min={min(lens)} median={sorted(lens)[len(lens)//2]} "
          f"max={max(lens)} | max_len={args.max_len}", flush=True)

    if args.mem_fraction and args.mem_fraction > 0:
        torch.cuda.set_per_process_memory_fraction(args.mem_fraction)
        total_vram = torch.cuda.get_device_properties(0).total_memory
        print(f"process VRAM cap: {args.mem_fraction:.2f} x {total_vram/1e9:.2f}GB = "
              f"{args.mem_fraction*total_vram/1e9:.2f}GB（超限抛 OOM，避免 WDDM 超卖）", flush=True)
    if args.no_4bit:
        model = AutoModelForCausalLM.from_pretrained(
            args.model, torch_dtype=torch.bfloat16, device_map={"": 0},
            low_cpu_mem_usage=True)
    else:
        bnb = BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_compute_dtype=torch.bfloat16,
            bnb_4bit_use_double_quant=True,
        )
        model = AutoModelForCausalLM.from_pretrained(
            args.model, quantization_config=bnb, torch_dtype=torch.bfloat16,
            device_map={"": 0}, low_cpu_mem_usage=True)
        model = prepare_model_for_kbit_training(model, use_gradient_checkpointing=True)
    model.config.use_cache = False
    lora = LoraConfig(r=args.lora_r, lora_alpha=args.lora_alpha,
                      lora_dropout=args.lora_dropout, bias="none",
                      task_type="CAUSAL_LM", target_modules=TARGET_MODULES)
    model = get_peft_model(model, lora)
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    model.enable_input_require_grads()
    model.train()
    trainable = [p for p in model.parameters() if p.requires_grad]
    n_train = sum(p.numel() for p in trainable)
    n_all = sum(p.numel() for p in model.parameters())
    print(f"trainable params: {n_train/1e6:.2f}M / {n_all/1e6:.2f}M "
          f"({100*n_train/n_all:.2f}%)", flush=True)
    # hidden 模式：绕过全量 logits，直接取 hidden states 后分块过 lm_head + checkpoint
    base_model = model
    if hasattr(getattr(model, "base_model", None), "model"):
        base_model = model.base_model.model
    lm_head = getattr(base_model, "lm_head", None)
    vocab_size = int(getattr(lm_head, "out_features", 0) or 0)
    if args.loss_mode == "hidden" and (lm_head is None or vocab_size <= 0):
        print("[warn] 找不到 lm_head，回退到 logits 模式", flush=True)
        args.loss_mode = "logits"
    free_b, total_b = torch.cuda.mem_get_info()
    print(f"loss_mode={args.loss_mode} base={type(base_model).__name__} "
          f"lm_head={type(lm_head).__name__} vocab={vocab_size}", flush=True)
    print(f"GPU mem after load: free={free_b/1e9:.2f}GB total={total_b/1e9:.2f}GB "
          f"alloc={torch.cuda.memory_allocated()/1e9:.2f}GB loss_mode={args.loss_mode}", flush=True)

    epochs = 1 if args.smoke else args.epochs
    grad_accum = 1 if args.smoke else args.grad_accum
    opt_steps = max(1, math.ceil(len(examples) * epochs / grad_accum))
    opt = torch.optim.AdamW(trainable, lr=args.lr, weight_decay=0.0, betas=(0.9, 0.95))
    sched = get_cosine_schedule_with_warmup(
        opt, num_warmup_steps=max(1, int(opt_steps * 0.06)), num_training_steps=opt_steps)
    print(f"epochs={epochs} grad_accum={grad_accum} optimizer_steps={opt_steps} lr={args.lr}", flush=True)

    log_path = Path(args.log)
    log_f = open(log_path, "w", encoding="utf-8")
    t0 = time.time()
    micro = 0
    step = 0
    loss_acc = 0.0
    n_acc = 0
    history = []
    order = list(range(len(examples)))
    for epoch in range(1, epochs + 1):
        random.shuffle(order)
        for idx in order:
            ex = examples[idx]
            x = torch.tensor([ex["input_ids"]], dtype=torch.long, device="cuda")
            y = torch.tensor([ex["labels"]], dtype=torch.long, device="cuda")
            if args.loss_mode == "hidden":
                # 省显存：只取 hidden states（[1,seq,H] 很小），lm_head 按块 + checkpoint 重算，
                # 不再物化 [1,seq,vocab] 全量 logits，也不把 fp32 分块图留到 backward。
                # 注意：batch=1 且无 padding，刻意不传 attention_mask（全 1 的 2D mask 会让
                # transformers 构造 4D additive mask，导致 SDPA 退回 math 路径、显存随 seq² 暴涨：
                # 实测 seq=4627 峰值 6.8GB→4.0GB、free 0→2.4GB）。
                hidden = base_model.model(
                    input_ids=x, use_cache=False, return_dict=True,
                ).last_hidden_state
                if not hidden.requires_grad:
                    hidden.requires_grad_(True)
                h_shift = hidden[:, :-1, :]
                y_shift = y[:, 1:]
                seq_len = y_shift.size(1)
                chunk = args.loss_chunk or seq_len

                def _chunk_ce(hc, yc):
                    lg = lm_head(hc).float().reshape(-1, vocab_size)
                    return F.cross_entropy(lg, yc.reshape(-1), ignore_index=-100,
                                           reduction="sum")

                loss_sum = None
                n_tok = 0
                for a in range(0, seq_len, chunk):
                    b = min(a + chunk, seq_len)
                    yc = y_shift[:, a:b]
                    ce = torch.utils.checkpoint.checkpoint(
                        _chunk_ce, h_shift[:, a:b, :], yc, use_reentrant=False)
                    loss_sum = ce if loss_sum is None else loss_sum + ce
                    n_tok += int((yc != -100).sum())
                loss = loss_sum / max(n_tok, 1)
                del hidden, h_shift
            else:
                out = model(input_ids=x, use_cache=False)
                logits = out.logits  # [1, seq, vocab] bf16
                del out
                if args.loss_chunk and args.loss_chunk > 0:
                    # 旧做法：分块交叉熵（fp32 分块仍保留到 backward，显存峰值高）
                    shift_logits = logits[:, :-1, :]
                    shift_labels = y[:, 1:]
                    seq_len = shift_labels.size(1)
                    loss_sum = None
                    n_tok = 0
                    for a in range(0, seq_len, args.loss_chunk):
                        b = min(a + args.loss_chunk, seq_len)
                        lb = shift_labels[:, a:b].reshape(-1)
                        lg = shift_logits[:, a:b, :].float().reshape(-1, shift_logits.size(-1))
                        ce = F.cross_entropy(lg, lb, ignore_index=-100, reduction="sum")
                        loss_sum = ce if loss_sum is None else loss_sum + ce
                        n_tok += int((lb != -100).sum())
                        del lg
                    loss = loss_sum / max(n_tok, 1)
                    del shift_logits
                else:
                    loss = F.cross_entropy(
                        logits[:, :-1, :].float().reshape(-1, logits.size(-1)),
                        y[:, 1:].reshape(-1), ignore_index=-100)
                del logits
            (loss / grad_accum).backward()
            micro += 1
            loss_acc += float(loss.detach())
            n_acc += 1
            if micro % grad_accum == 0 or micro == len(examples) * epochs:
                torch.nn.utils.clip_grad_norm_(trainable, 1.0)
                opt.step()
                sched.step()
                opt.zero_grad(set_to_none=True)
                step += 1
                lr_now = sched.get_last_lr()[0]
                avg_loss = loss_acc / max(n_acc, 1)
                rec = {
                    "step": step, "epoch": epoch, "micro": micro,
                    "loss": round(avg_loss, 4),
                    "lr": round(lr_now, 8),
                    "elapsed_s": round(time.time() - t0, 1),
                    "peak_vram_gb": round(torch.cuda.max_memory_allocated() / 1e9, 2),
                    "free_vram_gb": round(torch.cuda.mem_get_info()[0] / 1e9, 2),
                }
                history.append(rec)
                log_f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                log_f.flush()
                print(f"  epoch {epoch} step {step}/{opt_steps} micro {micro}/{len(examples)*epochs} "
                      f"loss {avg_loss:.4f} lr {lr_now:.2e} peak {rec['peak_vram_gb']}GB "
                      f"free {rec['free_vram_gb']}GB t {rec['elapsed_s']}s", flush=True)
                loss_acc = 0.0
                n_acc = 0
    log_f.close()
    if args.smoke:
        print("[smoke] 链路验证成功（未保存 adapter）", flush=True)
        return 0

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(str(out_dir))
    tokenizer.save_pretrained(str(out_dir))
    cfg = {
        "base_model": args.model, "data": args.data, "epochs": epochs,
        "lr": args.lr, "max_len": args.max_len, "grad_accum": grad_accum,
        "lora_r": args.lora_r, "lora_alpha": args.lora_alpha,
        "lora_dropout": args.lora_dropout, "target_modules": TARGET_MODULES,
        "loss_mode": args.loss_mode, "loss_chunk": args.loss_chunk,
        "seed": args.seed, "smoke": args.smoke, "n_samples": len(examples),
        "n_trainable": n_train, "n_params": n_all, "optimizer_steps": opt_steps,
        "final_loss": history[-1]["loss"] if history else None,
        "elapsed_s": round(time.time() - t0, 1),
    }
    (out_dir / "train_config.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=2),
                                               encoding="utf-8")
    print(f"adapter saved: {out_dir} | final_loss={cfg['final_loss']} | {cfg['elapsed_s']}s",
          flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
