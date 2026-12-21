# -*- coding: utf-8 -*-
"""把 LoRA adapter 合并回基座并导出 safetensors 目录（供 Ollama `FROM <目录>` 导入）。

用法：
  python training/merge_adapter.py \
      --base D:\\models\\Qwen2.5-Coder-1.5B-Instruct \
      --adapter training/outputs/adapter_1.5b \
      --out D:\\models\\Qwen2.5-Coder-1.5B-Instruct-ft

说明：
- QLoRA 训练出的 adapter 是普通 LoRA 权重，可加载到 bf16 基座上合并（量化误差可忽略）；
- 1.5B 直接放 GPU（约 3GB bf16）合并；合并后保存 safetensors + config + tokenizer；
- 合并完会做一次快速加载/生成自检。
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=r"D:\models\Qwen2.5-Coder-1.5B-Instruct")
    ap.add_argument("--adapter", default=str(ROOT / "training" / "outputs" / "adapter_1.5b"))
    ap.add_argument("--out", default=r"D:\models\Qwen2.5-Coder-1.5B-Instruct-ft")
    ap.add_argument("--device", default="cuda", choices=["cuda", "cpu"])
    ap.add_argument("--skip-smoke", action="store_true")
    args = ap.parse_args()

    base_dir, adapter_dir, out_dir = Path(args.base), Path(args.adapter), Path(args.out)
    if not adapter_dir.is_dir():
        print(f"ERROR: adapter 不存在: {adapter_dir}")
        return 1
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"loading base ({args.device}, bf16): {base_dir}", flush=True)
    model = AutoModelForCausalLM.from_pretrained(
        str(base_dir), torch_dtype=torch.bfloat16,
        device_map={"": 0} if args.device == "cuda" else {"": "cpu"},
        low_cpu_mem_usage=True)
    print("loading adapter + merging ...", flush=True)
    model = PeftModel.from_pretrained(model, str(adapter_dir))
    model = model.merge_and_unload()
    model.eval()
    model.save_pretrained(str(out_dir), safe_serialization=True)
    tokenizer = AutoTokenizer.from_pretrained(str(base_dir), trust_remote_code=False)
    tokenizer.save_pretrained(str(out_dir))
    for extra in ("generation_config.json", "tokenizer_config.json", "vocab.json", "merges.txt"):
        src = base_dir / extra
        if src.exists() and not (out_dir / extra).exists():
            shutil.copy2(src, out_dir / extra)
    meta = {"base": str(base_dir), "adapter": str(adapter_dir), "out": str(out_dir),
            "device": args.device, "dtype": "bfloat16"}
    (out_dir / "merge_info.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2),
                                             encoding="utf-8")
    print("merged saved:", out_dir, flush=True)
    sizes = sum(p.stat().st_size for p in out_dir.glob("*.safetensors"))
    print(f"safetensors total: {sizes/1e9:.2f} GB", flush=True)

    if not args.skip_smoke:
        print("smoke test (chat template + generate) ...", flush=True)
        tok = AutoTokenizer.from_pretrained(str(out_dir))
        msgs = [{"role": "system", "content": "你是数电实验助手。"},
                {"role": "user", "content": "用一句话说明全加器的 sum 和 cout 公式。"}]
        text = tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)
        ids = tok(text, return_tensors="pt").to(model.device)
        with torch.no_grad():
            out = model.generate(**ids, max_new_tokens=80, do_sample=False,
                                 pad_token_id=tok.eos_token_id)
        print("OUT:", tok.decode(out[0][ids["input_ids"].shape[1]:], skip_special_tokens=True)[:300],
              flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
