# -*- coding: utf-8 -*-
"""离线测试：用当前本地模型 + verilog-codegen 技能生成一个工程文件束，落盘并解析端口。

用法: python tests/test_generation.py <要求文本或 @文件> [模型]
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from deai import config, ollama, skills, agent, scaffold  # noqa: E402
from deai.agent import Engineer, parse_file_bundle, detect_project_name  # noqa: E402


def main() -> int:
    if len(sys.argv) < 2:
        requirement = (
            "实验4：设计一个十进制可逆计数器。输入 clk, clr(异步低有效), en(同步使能), load(同步置数,低有效), upd(1加0减)；"
            "输出 Q[3:0] 十进制1~10循环，CO 进位/借位（加到10或减到1时输出1）。"
            "命名按 W4C4_<学号2025000000>_exp4，生成 testbench 和 qsf。"
        )
    else:
        arg = sys.argv[1]
        requirement = Path(arg[1:]).read_text(encoding="utf-8") if arg.startswith("@") else arg
    model = sys.argv[2] if len(sys.argv) > 2 else config.load().model

    cfg = config.load()
    cfg.data["model"] = model
    client = ollama.OllamaClient(cfg.get("ollama.host"), cfg.get("ollama.exe"),
                                  cfg.get("ollama.models_dir"), auto_start=True,
                                  log_dir=str(ROOT / ".logs"))
    client.ensure_server()
    lib = skills.load(cfg.skills_dir)
    lib.activate("verilog-codegen")
    eng = Engineer(cfg, client, lib)

    name = detect_project_name(requirement, lib)
    out_dir = cfg.projects_dir / "test" / name
    out_dir.mkdir(parents=True, exist_ok=True)
    sys_prompt = __import__("deai.prompt", fromlist=["x"]).system_prompt(
        lib.context_text(), lib.index_text(), model, str(out_dir))
    from deai import prompt as prompt_mod
    user = prompt_mod.generation_prompt(requirement, name, eng._pins_context())

    text = ""
    print(f"[gen] model={model} project={name}", flush=True)
    for piece in eng.stream_chat(__import__("deai.session", fromlist=["x"]).Session.new(model), user, sys_prompt):
        if piece.get("done"):
            text = piece.get("full", "")
            stats = piece.get("stats", {})
            break
    print(f"[gen] {len(text)} chars, stats={stats}", flush=True)
    files = parse_file_bundle(text)
    print(f"[parse] files: {list(files)}", flush=True)
    for fname, content in files.items():
        (out_dir / fname).write_text(content, encoding="utf-8")
    info = scaffold.write_project(out_dir, name, [f for f in files if f.endswith(".v")],
                                  cfg.pins, cfg.get("eda.family"), cfg.get("eda.device"))
    print(f"[scaffold] {info}", flush=True)
    print(f"[out] {out_dir}", flush=True)
    return 0 if files else 2


if __name__ == "__main__":
    sys.exit(main())
