# -*- coding: utf-8 -*-
"""能力评测：让平台在真实实验/项目需求上跑全自动流程，再用独立参考 testbench 打分。

评测维度：
  - 接口契约：生成的设计是否包含要求的模块名与端口（参考 testbench 能否编译）；
  - 功能正确性：参考 testbench 的 PASS/FAIL（与模型自带的 testbench 无关）；
  - 工程质量：Quartus 编译是否通过。

用法:
    python tests/eval_capability.py                 # 全部任务
    python tests/eval_capability.py exp4 uart       # 指定任务
    python tests/eval_capability.py --model qwen2.5-coder:1.5b
"""
from __future__ import annotations

import json
import re
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from deai import config, ollama, skills, eda  # noqa: E402
from deai.agent import Engineer  # noqa: E402

TB_DIR = ROOT / "tests" / "ref_tb"

TASKS = [
    {
        "id": "exp2",
        "title": "2选1数据选择器（组合逻辑）",
        "module": "W4C4_2025000000_exp2",
        "tb": "ref_exp2.v",
        "tb_top": "ref_tb_exp2",
        "sim_time": "100 ns",
        "timeout": 120,
        "requirement": (
            "实验2：2 选 1 数据选择器。模块名 W4C4_2025000000_exp2，端口：input a, input b, "
            "input sel, output y（均 1 位），y = sel ? b : a。生成 testbench 和 qsf。"
        ),
    },
    {
        "id": "exp4",
        "title": "十进制可逆计数器（时序+边界）",
        "module": "W4C4_2025000000_exp4",
        "tb": "ref_exp4.v",
        "tb_top": "ref_tb_exp4",
        "sim_time": "10 us",
        "timeout": 180,
        "requirement": (
            "实验4：十进制可逆计数器。模块名 W4C4_2025000000_exp4，端口：input clk, clr, en, load, upd；"
            "output [3:0] Q；output CO。语义：clr 异步清零（低有效，Q=0）；load 同步置数（低有效，Q=1）；"
            "en 同步使能；upd=1 加计数、0 减计数；Q 在 1~10 循环；CO 为组合输出："
            "加计数且 Q=10 时为 1，减计数且 Q=1 时为 1。生成 testbench 与 qsf。"
        ),
    },
    {
        "id": "exp5",
        "title": "可控分频器（占空比/常数计算）",
        "module": "W4C4_2025000000_exp5",
        "tb": "ref_exp5.v",
        "tb_top": "ref_tb_exp5",
        "sim_time": "10 ms",
        "timeout": 300,
        "requirement": (
            "实验5：可控分频器。模块名 W4C4_2025000000_exp5，端口：input clk_in, input sel, output clk_out。"
            "clk_in=25MHz；sel=0 时 clk_out=2497Hz，sel=1 时 497Hz；占空比 70%（±1%）。生成 testbench 与 qsf。"
        ),
    },
    {
        "id": "exp6",
        "title": "3位动态扫描显示（层次化）",
        "module": "W4C4_2025000000_exp6",
        "tb": "ref_exp6.v",
        "tb_top": "ref_tb_exp6",
        "sim_time": "20 ms",
        "timeout": 300,
        "requirement": (
            "实验6：3 位动态扫描显示。模块名 W4C4_2025000000_exp6，端口：input clk；output [7:0] seg；"
            "output a, b, c, d, e, f, g。clk 为 1kHz 扫描时钟（直接作为扫描计数器时钟，不要再分频）；"
            "seg[2:0] 高有效位选，仅 seg[2:0] 有效（seg[7:3]=0）；循环扫描 SEG0/SEG1/SEG2，"
            "分别显示学号后三位 7、9、4（SEG0=7 个位、SEG1=9 十位、SEG2=4 百位）；a~g 高有效，共阴编码。"
            "生成 testbench 与 qsf。"
        ),
    },
    {
        "id": "exp7",
        "title": "按键消抖 FSM + 计数器（状态机）",
        "module": "W4C4_2025000000_exp7",
        "tb": "ref_exp7.v",
        "tb_top": "ref_tb_exp7",
        "sim_time": "500 ms",
        "timeout": 300,
        "requirement": (
            "实验7：按键消抖 + 计数。模块名 W4C4_2025000000_exp7，端口：input clk, sw, clr, en, upd, load；"
            "output clk_out；output [3:0] Q；output CO。clk=1kHz；sw 为按键输入；"
            "clk_out 在 sw 连续稳定 30ms 后才跟随（短于 30ms 的抖动/脉冲被滤除），按下为高、松开为低；"
            "clk_out 作为十进制可逆计数器时钟（上升沿计数一次）；计数器语义同实验4：clr 异步清零低有效、"
            "load 同步置数低有效置 1、en 使能、upd 加减选择、Q 1~10 循环、CO 组合进位/借位。"
            "生成 testbench 与 qsf。"
        ),
    },
    {
        "id": "exp8",
        "title": "外星萤火虫（6MHz 同步/边沿检测/定宽与多脉冲）",
        "module": "W4C4_2025000000_exp8",
        "tb": "ref_exp8.v",
        "tb_top": "ref_tb_exp8",
        "sim_time": "10 ms",
        "timeout": 300,
        "requirement": (
            "实验8：外星萤火虫。模块名 W4C4_2025000000_exp8，顶层端口：input clk（6MHz 系统时钟）、"
            "input f0（虫后信号，1kHz 方波，高电平 0.3ms）、input p（0=不在边界/1=在边界）、"
            "input sta（0=安全/1=敌人来犯）、output f1（信虫发光）、output f2（防卫信号）。"
            "信虫：f1 与 f0 同频同相（f0 每个上升沿触发），高电平宽度固定 0.3ms（6MHz 下 1800 个周期），"
            "f0 高电平 0.5ms 或 0.1ms 时 f1 仍为 0.3ms。哨虫：p=0 时变信虫，f2 跟随 f1；"
            "p=1 时在 f1 上升沿产生防卫脉冲串：sta=0 输出双脉冲（高 0.1ms/低 0.1ms/高 0.1ms），"
            "sta=1 输出三脉冲（高/低/高/低/高，每段 0.1ms）。6MHz 下 0.1ms=600 周期、0.3ms=1800 周期。"
            "层次化：信虫 _1、哨虫 _2、顶层例化；生成 testbench 与 qsf。"
        ),
    },
    {
        "id": "uart",
        "title": "UART 发送器 9600 8N1（真实项目）",
        "module": "uart_tx_9600",
        "tb": "ref_uart.v",
        "tb_top": "ref_tb_uart",
        "sim_time": "3 ms",
        "timeout": 300,
        "requirement": (
            "实际项目：UART 发送器。模块名 uart_tx_9600，端口：input clk（50MHz），input start，"
            "input [7:0] data，output tx，output busy。9600 波特率 8N1：start 上升沿后开始发送一帧："
            "起始位 0、8 位数据（LSB 先发）、停止位 1；发送期间 busy=1，结束后 busy=0；tx 空闲为 1。"
            "生成 testbench 与 qsf。"
        ),
    },
]


def module_names(text: str) -> list[str]:
    return re.findall(r"\bmodule\s+(\w+)", text)


def run_task(cfg, eng, task: dict) -> dict:
    t0 = time.time()
    out = {"id": task["id"], "title": task["title"], "module": task["module"],
           "compile_ok": False, "interface_ok": False, "semantic_ok": False,
           "pipeline_ok": False, "reason": "", "elapsed": 0.0}
    try:
        res = eng.run_pipeline(task["requirement"], emit=None, full_compile=False)
        out["pipeline_ok"] = bool(res.get("ok"))
        out["compile_ok"] = bool((res.get("compile") or {}).get("ok"))
        proj = Path(res.get("project_dir") or "")
        if not proj.exists():
            out["reason"] = "未生成工程目录"
            return out

        # 收集设计文件（排除模型自带的 testbench）
        design_files = []
        for p in sorted(proj.glob("*.v")):
            text = p.read_text(encoding="utf-8", errors="replace")
            mods = module_names(text)
            if any(m.endswith(("_test", "_tb")) or m.startswith("ref_tb") for m in mods):
                continue
            if p.name.endswith(("_test.v", "_tb.v")):
                continue
            design_files.append(p)
        found = any(task["module"] in module_names(p.read_text(encoding="utf-8", errors="replace"))
                    for p in design_files)
        if not found:
            out["reason"] = f"设计中未找到模块 {task['module']}"
            return out

        # 独立评测目录 + 参考 testbench
        eval_dir = cfg.root / "workspace" / "eval" / task["id"]
        shutil.rmtree(eval_dir, ignore_errors=True)
        eval_dir.mkdir(parents=True, exist_ok=True)
        for p in design_files:
            shutil.copy2(p, eval_dir / p.name)
        tb_path = TB_DIR / task["tb"]
        if not tb_path.exists():
            out["reason"] = f"参考 testbench 缺失: {tb_path}"
            return out
        shutil.copy2(tb_path, eval_dir / tb_path.name)
        out["interface_ok"] = True

        srcs = sorted(p.name for p in eval_dir.glob("*.v"))
        sim = eda.modelsim_sim(srcs, task["tb_top"], eval_dir,
                               run_time=task["sim_time"], timeout=task["timeout"])
        out["semantic_ok"] = bool(sim.get("ok") and sim.get("test_passed"))
        if not out["semantic_ok"]:
            errs = [str(e.get("message", ""))[:160] for e in (sim.get("errors") or [])][:3]
            log_tail = (sim.get("log") or "")[-800:]
            out["reason"] = "; ".join(errs) if errs else log_tail.replace("\n", " ")[-300:]
        out["vcd"] = sim.get("vcd")
    except Exception as e:
        out["reason"] = f"{type(e).__name__}: {e}"
    out["elapsed"] = round(time.time() - t0, 1)
    return out


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    model = None
    if "--model" in sys.argv:
        model = sys.argv[sys.argv.index("--model") + 1]
        args = [a for a in args if a != model]

    cfg = config.load()
    if model:
        cfg.data["model"] = model
    client = ollama.OllamaClient(cfg.get("ollama.host"), cfg.get("ollama.exe"),
                                  cfg.get("ollama.models_dir"), auto_start=True,
                                  log_dir=str(ROOT / ".logs"))
    client.ensure_server()
    lib = skills.load(cfg.skills_dir)
    if not lib.active:
        lib.activate("verilog-codegen")
    eng = Engineer(cfg, client, lib, None)

    wanted = [t for t in TASKS if not args or t["id"] in args]
    results = []
    print(f"\n模型: {cfg.model} | 任务数: {len(wanted)}\n", flush=True)
    for t in wanted:
        print(f"=== [{t['id']}] {t['title']} ===", flush=True)
        r = run_task(cfg, eng, t)
        results.append(r)
        print(f"    compile={r['compile_ok']} interface={r['interface_ok']} "
              f"semantic={r['semantic_ok']} ({r['elapsed']}s)"
              + (f"  reason={r['reason'][:120]}" if r["reason"] else ""), flush=True)

    out_path = cfg.outputs_dir / "eval_capability.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"model": cfg.model, "results": results,
               "score": sum(1 for r in results if r["semantic_ok"]),
               "total": len(results)}
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n================ 能力评测汇总 ================")
    print(f"{'任务':10s} {'编译':6s} {'接口':6s} {'功能':6s} {'耗时':>8s}")
    for r in results:
        print(f"{r['id']:10s} {'✔' if r['compile_ok'] else '✘':6s} "
              f"{'✔' if r['interface_ok'] else '✘':6s} "
              f"{'✔' if r['semantic_ok'] else '✘':6s} {r['elapsed']:7.1f}s")
    score = payload["score"]
    print(f"\n功能正确率: {score}/{len(results)}")
    print(f"结果已保存: {out_path}")
    return 0 if score == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
