# -*- coding: utf-8 -*-
"""端到端测试：/agent 全自动流程（生成→Quartus 编译→改错→ModelSim→波形 PNG）。

用法: python tests/test_pipeline.py [模型]
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from deai import config, ollama, skills, agent  # noqa: E402


REQUIREMENT = (
    "实验4：设计十进制可逆计数器。输入 clk、clr（异步清零，低有效）、en（同步使能）、"
    "load（同步置数，低有效，置为1）、upd（1加计数/0减计数）；输出 Q[3:0] 在 1~10 循环，"
    "CO 为进位/借位（加到10或减到1时输出1）。命名 W4C4_2025000000_exp4，"
    "生成 testbench（clk、异步复位、使能、加减计数、边界10/1）与对应 qsf 引脚约束。"
)


def main() -> int:
    model = sys.argv[1] if len(sys.argv) > 1 else None
    cfg = config.load()
    if model:
        cfg.data["model"] = model
    client = ollama.OllamaClient(cfg.get("ollama.host"), cfg.get("ollama.exe"),
                                  cfg.get("ollama.models_dir"), auto_start=True,
                                  log_dir=str(ROOT / ".logs"))
    client.ensure_server()
    lib = skills.load(cfg.skills_dir)
    lib.activate("verilog-codegen")
    eng = agent.Engineer(cfg, client, lib)

    def emit(kind, payload):
        if kind == "token":
            return
        print(f"[{kind}] {str(payload)[:300]}", flush=True)

    res = eng.run_pipeline(REQUIREMENT, emit=emit, full_compile=True)
    out = ROOT / "workspace" / "outputs" / "pipeline_result.json"
    compact = dict(res)
    compact["files"] = list(res.get("files") or {})
    if compact.get("compile"):
        compact["compile"] = {k: v for k, v in res["compile"].items() if k in ("ok", "output_dir")}
        compact["compile"]["errors"] = [str(e.get("message", ""))[:160] for e in (res["compile"].get("errors") or [])][:6]
    if compact.get("sim"):
        compact["sim"] = {k: v for k, v in res["sim"].items() if k in ("ok", "vcd", "wlf", "test_passed")}
    out.write_text(json.dumps(compact, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n==== RESULT ====")
    print(json.dumps(compact, ensure_ascii=False, indent=2))
    wave = (res.get("waveform") or {}).get("png")
    ok = bool(res.get("ok")) and bool(wave)
    print(f"\nPIPELINE {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
