# -*- coding: utf-8 -*-
"""对比基座模型与微调模型在 7 任务评测上的结果，生成 Markdown 表格与汇总指标。

用法：
  python training/eval_compare.py
输入：training/eval/base_1.5b.json、training/eval/ft_1.5b.json（eval_capability.py 产物）
输出：training/eval/compare_1.5b.md
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ORDER = ["exp2", "exp4", "exp5", "exp6", "exp7", "exp8", "uart"]
SEEN = {"exp2", "exp4", "exp5", "exp7", "exp8"}      # 训练集覆盖的任务
HELDOUT = {"exp6", "uart"}                            # 未进入训练的任务
TITLES = {
    "exp2": "2选1选择器", "exp4": "十进制可逆计数器", "exp5": "可控分频器",
    "exp6": "3位动态扫描", "exp7": "按键消抖+计数器", "exp8": "外星萤火虫", "uart": "UART发送器",
}


def load(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    return {r["id"]: r for r in data.get("results", [])}, data


def mark(r: dict | None) -> str:
    if not r:
        return "—"
    c = "✔" if r.get("compile_ok") else "✘"
    i = "✔" if r.get("interface_ok") else "✘"
    s = "✔" if r.get("semantic_ok") else "✘"
    return f"{c}/{i}/{s}"


def agg(rows: dict, ids: set[str]) -> dict:
    vals = [rows[i] for i in ids if i in rows]
    n = len(vals) or 1
    return {
        "n": len(vals),
        "compile": sum(1 for r in vals if r.get("compile_ok")),
        "interface": sum(1 for r in vals if r.get("interface_ok")),
        "semantic": sum(1 for r in vals if r.get("semantic_ok")),
        "pipeline": sum(1 for r in vals if r.get("pipeline_ok")),
        "elapsed": sum(float(r.get("elapsed") or 0) for r in vals),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=str(ROOT / "training" / "eval" / "base_1.5b.json"))
    ap.add_argument("--ft", default=str(ROOT / "training" / "eval" / "ft_1.5b.json"))
    ap.add_argument("--fullsys", default=str(ROOT / "training" / "eval" / "ft_1.5b_fullsys.json"),
                    help="可选：微调模型用平台原始 system（含技能全文）评测的结果（用于对照 system 不匹配）")
    ap.add_argument("--out", default=str(ROOT / "training" / "eval" / "compare_1.5b.md"))
    args = ap.parse_args()
    base, base_meta = load(Path(args.base))
    ft, ft_meta = load(Path(args.ft))
    full = None
    if args.fullsys and Path(args.fullsys).exists():
        full, _ = load(Path(args.fullsys))

    lines = []
    lines.append("# Qwen2.5-Coder-1.5B：基座 vs 课程 QLoRA 微调（7 任务评测对比）\n")
    lines.append(f"- 基座：`{base_meta.get('model')}`；微调：`{ft_meta.get('model')}`")
    lines.append("- 单元格 = 编译/接口/功能（✔/✘）；功能以 `tests/ref_tb` 独立参考 testbench PASS 为准")
    lines.append("- 训练集覆盖（seen）：" + "、".join(f"{i}({TITLES[i]})" for i in ORDER if i in SEEN))
    lines.append("- 留出（held-out）：" + "、".join(f"{i}({TITLES[i]})" for i in ORDER if i in HELDOUT))
    lines.append("")
    lines.append("| 任务 | 划分 | 基座 1.5B 编译/接口/功能 | 微调 1.5B（匹配 system）编译/接口/功能 | 微调失败原因 |" + (" 微调（平台完整 system） |" if full is not None else ""))
    lines.append("|---|---|---|---|---|" + ("---|" if full is not None else ""))
    for tid in ORDER:
        b, f = base.get(tid), ft.get(tid)
        split = "seen" if tid in SEEN else "held-out"
        reason = "" if (f and f.get("semantic_ok")) else ((f or {}).get("reason", "") or "").replace("\n", " ")
        reason = reason[:80]
        extra = f" {mark(full.get(tid))} |" if full is not None else ""
        lines.append(f"| {tid} {TITLES[tid]} | {split} | {mark(b)} | {mark(f)} | {reason} |{extra}")
    lines.append("")

    def line(label: str, ids: set[str]):
        ab, af = agg(base, ids), agg(ft, ids)
        lines.append(
            f"- **{label}**（{af['n']} 题）：功能 基座 {ab['semantic']}/{ab['n']} → 微调 {af['semantic']}/{af['n']}；"
            f"编译 {ab['compile']}/{ab['n']} → {af['compile']}/{af['n']}；"
            f"接口 {ab['interface']}/{ab['n']} → {af['interface']}/{af['n']}；"
            f"平台流水线自洽 {ab['pipeline']}/{ab['n']} → {af['pipeline']}/{af['n']}；"
            f"耗时 {ab['elapsed']:.0f}s → {af['elapsed']:.0f}s")

    lines.append("## 汇总\n")
    line("全部", set(ORDER))
    line("训练集覆盖（seen）", SEEN)
    line("留出（held-out）", HELDOUT)
    if full is not None:
        af = agg(full, set(ORDER))
        lines.append(
            f"- **微调 1.5B + 平台原始 system（含技能全文，与训练不匹配）**（{af['n']} 题）："
            f"功能 {af['semantic']}/{af['n']}；编译 {af['compile']}/{af['n']}；接口 {af['interface']}/{af['n']}")
    lines.append("")
    lines.append("> 口径说明：7 任务评测走平台完整 `/agent` 流程（技能检索 + 生成 + Quartus 自动修复 + "
                 "评审 + 参考 TB 独立验证），因此对比的是「模型 + 平台」端到端效果；"
                 "编译/接口/功能互相独立（编译过、接口对但不代表功能对）。")
    text = "\n".join(lines) + "\n"
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(text)
    print(f"saved: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
