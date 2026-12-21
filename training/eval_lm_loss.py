# -*- coding: utf-8 -*-
"""对比基座与微调模型在「训练内 / 留出」样本上的 assistant-token 交叉熵（LM loss）。

用法（建议先停掉 Ollama 里的 1.5B 释放显存）：
  ollama stop qwen2.5-coder:1.5b
  python training/eval_lm_loss.py

说明：
- 训练内样本：从 training/data/sft_train.jsonl 取 4 条代表（exp4/exp5/exp8/修改 full_adder）；
- 留出样本：exp6 动态扫描（demo code6 全套文件）与 uart 发送器（golden 设计 + 确定性 TB/qsf），
  两者都不在训练集里；
- 对每条样本构造与训练相同格式的 (prompt, assistant)，只对 assistant tokens 计 CE；
- 输出 training/eval/lm_loss.json 与 Markdown 片段。
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "training"))

import torch  # noqa: E402
import torch.nn.functional as F  # noqa: E402
from transformers import AutoModelForCausalLM, AutoTokenizer  # noqa: E402

from deai import config, prompt, scaffold, tbgen  # noqa: E402
from deai.agent import Engineer  # noqa: E402
import build_dataset as bd  # noqa: E402

TRAIN_IDS = ["gen_exp4_v0", "gen_exp5_v1", "gen_exp8_v0", "edit_full_adder_en_v0"]
HELDOUT_IDS = ["exp6", "uart"]


def build_heldout(pins_ctx: str) -> list[dict]:
    out = []
    # exp6：demo code6 全套（不参与训练）
    f6 = bd._from_demo("6", ["W4C4_2025112497_exp6.v", "W4C4_2025112497_exp6_1.v",
                             "W4C4_2025112497_exp6_2.v", "W4C4_2025112497_exp6_3.v",
                             "W4C4_2025112497_exp6_test.v"],
                       "W4C4_2025112497_exp6.qsf")
    top6 = "W4C4_2025000000_exp6"
    out.append({"id": "heldout_exp6", "top": top6,
                "messages": [
                    {"role": "system", "content": bd.SYS_PROMPT},
                    {"role": "user", "content": prompt.generation_prompt(bd.EVAL_REQ["exp6"], top6, pins_ctx)},
                    {"role": "assistant", "content": bd._bundle(f6)},
                ]})
    # uart：golden 设计 + 平台脚手架生成的 TB/qsf（不参与训练）
    cfg = config.load()
    design = bd._read(ROOT / "tests" / "ref_design" / "uart" / "uart_tx_9600.v")
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        (d / "uart_tx_9600.v").write_text(design, encoding="utf-8")
        scaffold.write_project(d, "uart_tx_9600", ["uart_tx_9600.v"], cfg.pins,
                               cfg.get("eda.family"), cfg.get("eda.device"))
        tbgen.write_testbench(d, "uart_tx_9600")
        files = {p.name: p.read_text(encoding="utf-8") for p in d.glob("*.v")}
        q = d / "uart_tx_9600.qsf"
        if q.exists():
            files["uart_tx_9600.qsf"] = q.read_text(encoding="utf-8")
    out.append({"id": "heldout_uart", "top": "uart_tx_9600",
                "messages": [
                    {"role": "system", "content": bd.SYS_PROMPT},
                    {"role": "user", "content": prompt.generation_prompt(bd.EVAL_REQ["uart"], "uart_tx_9600", pins_ctx)},
                    {"role": "assistant", "content": bd._bundle(files)},
                ]})
    return out


def eval_samples(model_dir: str, tokenizer, samples: list[dict], max_len: int) -> dict:
    print(f"\nloading {model_dir} (bf16) ...", flush=True)
    model = AutoModelForCausalLM.from_pretrained(
        model_dir, torch_dtype=torch.bfloat16, device_map={"": 0}, low_cpu_mem_usage=True)
    model.eval()
    lm_head = model.lm_head
    vocab = int(lm_head.out_features)
    res = {}
    for s in samples:
        sid = s.get("id") or s["meta"]["id"]
        msgs = s["messages"]
        full = tokenizer.apply_chat_template(msgs, tokenize=True, add_generation_prompt=False)
        prm = tokenizer.apply_chat_template(msgs[:2], tokenize=True, add_generation_prompt=True)
        labels = [-100] * len(prm) + full[len(prm):]
        if len(full) > max_len:
            over = len(full) - max_len
            cut = min(over, len(prm))
            full, labels = full[cut:], labels[cut:]
        x = torch.tensor([full], dtype=torch.long, device="cuda")
        y = torch.tensor([labels], dtype=torch.long, device="cuda")
        # 省显存：不传 attention_mask（batch=1 无 padding）；hidden + 分块 lm_head 计 CE
        with torch.no_grad():
            hidden = model.model(input_ids=x, use_cache=False,
                                 return_dict=True).last_hidden_state
            h = hidden[:, :-1, :]
            ys = y[:, 1:]
            total, n = 0.0, 0
            for a in range(0, ys.size(1), 512):
                b = min(a + 512, ys.size(1))
                yc = ys[:, a:b]
                lg = lm_head(h[:, a:b, :]).float().reshape(-1, vocab)
                total += float(F.cross_entropy(lg, yc.reshape(-1), ignore_index=-100,
                                               reduction="sum"))
                n += int((yc != -100).sum())
        res[sid] = round(total / max(n, 1), 4)
        print(f"  {sid}: loss={res[sid]} (n_tokens={len(full)}, answer_tokens={n})", flush=True)
        del hidden, h
    del model
    torch.cuda.empty_cache()
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=r"D:\models\Qwen2.5-Coder-1.5B-Instruct")
    ap.add_argument("--ft", default=r"D:\models\Qwen2.5-Coder-1.5B-Instruct-ft")
    ap.add_argument("--max-len", type=int, default=4864)
    ap.add_argument("--out", default=str(ROOT / "training" / "eval" / "lm_loss.json"))
    args = ap.parse_args()

    cfg = config.load()
    eng = Engineer(cfg, None, None, None)
    pins_ctx = eng._pins_context()
    train_all = {s["meta"]["id"]: s for s in
                 [json.loads(l) for l in (ROOT / "training" / "data" / "sft_train.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]}
    samples = [train_all[i] for i in TRAIN_IDS] + build_heldout(pins_ctx)
    tokenizer = AutoTokenizer.from_pretrained(args.base, trust_remote_code=False)
    base = eval_samples(args.base, tokenizer, samples, args.max_len)
    ft = eval_samples(args.ft, tokenizer, samples, args.max_len)
    payload = {"base": base, "ft": ft}
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n=== LM loss（assistant tokens, 越低越好）===")
    for kind, ids in (("train", TRAIN_IDS), ("heldout", HELDOUT_IDS)):
        b = sum(base[i] for i in ids) / len(ids)
        f = sum(ft[i] for i in ids) / len(ids)
        print(f"{kind:8s} base={b:.4f}  ft={f:.4f}  delta={f-b:+.4f}")
    print("saved:", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
