# -*- coding: utf-8 -*-
"""把合并后的 safetensors 目录导入 Ollama 为本地模型（供平台 /model 使用）。

用法：
  python training/import_ollama.py \
      --src D:\\models\\Qwen2.5-Coder-1.5B-Instruct-ft \
      --name qwen-coder-1.5b-ft

说明：
- Ollama 支持 `FROM <safetensors 目录>` 导入（内部转 GGUF 并量化）；
- 本脚本写 Modelfile（Qwen ChatML 模板 + stop token + num_ctx），调用 `ollama create`；
- 导入后用本机 Ollama /api/chat 做一次冒烟对话。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from deai import config  # noqa: E402

MODELFILE_TMPL = """FROM __SRC__

TEMPLATE \"\"\"{{ if .System }}<|im_start|>system
{{ .System }}<|im_end|>
{{ end }}{{ range .Messages }}<|im_start|>{{ .Role }}
{{ .Content }}<|im_end|>
{{ end }}<|im_start|>assistant
\"\"\"

PARAMETER stop "<|im_end|>"
PARAMETER stop "<|endoftext|>"
PARAMETER num_ctx 8192
PARAMETER temperature 0.2
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=r"D:\models\Qwen2.5-Coder-1.5B-Instruct-ft")
    ap.add_argument("--name", default="qwen-coder-1.5b-ft")
    ap.add_argument("--ollama", default="")
    ap.add_argument("--models-dir", default="")
    args = ap.parse_args()

    cfg = config.load()
    exe = args.ollama or cfg.get("ollama.exe") or "ollama"
    models_dir = args.models_dir or cfg.get("ollama.models_dir") or ""
    src = Path(args.src)
    if not src.is_dir():
        print(f"ERROR: 合并模型目录不存在: {src}")
        return 1
    mf = ROOT / "training" / "outputs" / "Modelfile.ft"
    mf.parent.mkdir(parents=True, exist_ok=True)
    mf.write_text(MODELFILE_TMPL.replace("__SRC__", str(src)), encoding="utf-8")
    print(f"Modelfile -> {mf}", flush=True)
    env = dict(os.environ)
    if models_dir:
        env["OLLAMA_MODELS"] = models_dir
    t0 = time.time()
    print(f"ollama create {args.name} -f {mf}  (首次导入需转换/量化，可能要几分钟) ...", flush=True)
    p = subprocess.run([exe, "create", args.name, "-f", str(mf)], env=env,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    print("returncode:", p.returncode, f"({time.time()-t0:.0f}s)", flush=True)
    print((p.stdout or "")[-800:])
    print((p.stderr or "")[-1500:])
    if p.returncode != 0:
        return p.returncode

    host = cfg.get("ollama.host") or "http://127.0.0.1:11434"
    try:
        tags = requests.get(host + "/api/tags", timeout=20).json()
        names = [m["name"] for m in tags.get("models", [])]
        print("models:", names, flush=True)
        print("imported:", any(n.split(":")[0] == args.name.split(":")[0] for n in names), flush=True)
    except Exception as e:
        print("tags check failed:", e)

    try:
        spec = requests.post(host + "/api/chat", json={
            "model": args.name,
            "messages": [{"role": "user", "content": "用一句话说明全加器的 sum 和 cout 公式。"}],
            "stream": False, "options": {"num_ctx": 2048, "temperature": 0.2},
        }, timeout=180)
        print("chat status:", spec.status_code, flush=True)
        if spec.ok:
            print("chat reply:", spec.json().get("message", {}).get("content", "")[:300], flush=True)
    except Exception as e:
        print("chat smoke failed:", e)
    return 0


if __name__ == "__main__":
    sys.exit(main())
