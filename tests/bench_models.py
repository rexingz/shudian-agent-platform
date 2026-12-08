# -*- coding: utf-8 -*-
"""模型基准：同一实验要求下比较本地模型的代码生成质量（能否通过 Quartus 编译）。

用法:
    python tests/bench_models.py                 # 默认对比 qwen2.5-coder:7b 与 asukachan:latest
    python tests/bench_models.py modelA modelB
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from deai import config, ollama, skills, scaffold, eda, prompt  # noqa: E402
from deai.agent import Engineer, parse_file_bundle, detect_project_name  # noqa: E402
from deai.session import Session  # noqa: E402

REQUIREMENT = (
    "实验4：设计十进制可逆计数器。输入 clk、clr（异步清零，低有效）、en（同步使能）、"
    "load（同步置数，低有效，置为1）、upd（1加计数/0减计数）；输出 Q[3:0] 在 1~10 循环，"
    "CO 为进位/借位（加到10或减到1时输出1）。命名 W4C4_2025000000_exp4，"
    "生成 testbench（clk、异步复位、使能、加减计数、边界10/1）与对应 qsf 引脚约束。"
)


def run_one(cfg, client, lib, model: str) -> dict:
    eng = Engineer(cfg, client, lib)
    name = detect_project_name(REQUIREMENT, lib)
    out_dir = cfg.projects_dir / "bench" / f"{model.replace(':','_').replace('.','_')}_{name}"
    out_dir.mkdir(parents=True, exist_ok=True)
    sys_prompt = prompt.system_prompt(lib.context_text(), lib.index_text(), model, str(out_dir))
    user = prompt.generation_prompt(REQUIREMENT, name, eng._pins_context())
    t0 = time.time()
    text = ""
    stats: dict = {}
    for piece in eng.stream_chat(Session.new(model), user, sys_prompt):
        if piece.get("done"):
            text = piece.get("full", "")
            stats = piece.get("stats", {})
            break
    gen_time = time.time() - t0
    files = parse_file_bundle(text)
    for fname, content in files.items():
        if not Path(fname).is_absolute() and ".." not in Path(fname).parts:
            (out_dir / fname).write_text(content, encoding="utf-8")
    scaffold.write_project(out_dir, name, [f for f in files if f.endswith(".v")],
                           cfg.pins, cfg.get("eda.family"), cfg.get("eda.device"))
    # 平台同款 qsf 清洗（去掉空赋值行），避免模型生成的非法 qsf 影响对比
    qsf = out_dir / f"{name}.qsf"
    if qsf.exists():
        qsf.write_text(Engineer._sanitize_qsf(qsf.read_text(encoding="utf-8", errors="replace")),
                       encoding="utf-8")
    has_tb = any(f.endswith("_test.v") for f in files)
    comp = eda.quartus_compile(out_dir, top=name, timeout=420, flow="map")
    if not comp.get("ok") and any(".qsf" in str(e.get("file", "")) for e in (comp.get("errors") or [])):
        try:
            qsf.unlink()
        except Exception:
            pass
        scaffold.write_project(out_dir, name, [f for f in files if f.endswith(".v")],
                               cfg.pins, cfg.get("eda.family"), cfg.get("eda.device"))
        comp = eda.quartus_compile(out_dir, top=name, timeout=420, flow="map")
    return {
        "model": model,
        "files": list(files),
        "testbench": has_tb,
        "gen_seconds": round(gen_time, 1),
        "gen_chars": len(text),
        "eval_tokens": stats.get("eval_tokens", 0),
        "tok_per_s": round(stats.get("eval_tokens", 0) / (stats.get("eval_ns", 1) / 1e9), 1) if stats.get("eval_ns") else 0,
        "compile_ok": bool(comp.get("ok")),
        "errors": [f"{e.get('file','')}:{e.get('line','')} {e.get('message','')}" for e in (comp.get("errors") or [])][:5],
        "project_dir": str(out_dir),
    }


def main() -> int:
    models = sys.argv[1:] or ["qwen2.5-coder:7b", "asukachan:latest"]
    cfg = config.load()
    client = ollama.OllamaClient(cfg.get("ollama.host"), cfg.get("ollama.exe"),
                                  cfg.get("ollama.models_dir"), auto_start=True,
                                  log_dir=str(ROOT / ".logs"))
    client.ensure_server()
    lib = skills.load(cfg.skills_dir)
    lib.activate("verilog-codegen")
    results = []
    for m in models:
        print(f"\n[bench] === {m} ===", flush=True)
        try:
            r = run_one(cfg, client, lib, m)
        except Exception as e:
            r = {"model": m, "error": f"{type(e).__name__}: {e}"}
        results.append(r)
        print(json.dumps(r, ensure_ascii=False, indent=1), flush=True)
    out = ROOT / "workspace" / "outputs" / "model_bench.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n[bench] saved {out}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
