# -*- coding: utf-8 -*-
"""验证参考 testbench 本身正确：用 tests/ref_design 下的 golden 设计跑 ref_tb，应全部 PASS。

如果这里不 PASS，说明评测 testbench 写错了，而不是模型能力问题。
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from deai import config, eda  # noqa: E402
from tests.eval_capability import TASKS  # noqa: E402


def main() -> int:
    cfg = config.load()
    results = []
    for task in TASKS:
        src_dir = ROOT / "tests" / "ref_design" / task["id"]
        if not src_dir.is_dir():
            results.append((task["id"], False, "golden 设计目录缺失"))
            continue
        out = cfg.root / "workspace" / "eval_golden" / task["id"]
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir(parents=True, exist_ok=True)
        for p in src_dir.glob("*.v"):
            shutil.copy2(p, out / p.name)
        shutil.copy2(ROOT / "tests" / "ref_tb" / task["tb"], out / task["tb"])
        srcs = sorted(p.name for p in out.glob("*.v"))
        sim = eda.modelsim_sim(srcs, task["tb_top"], out,
                               run_time=task["sim_time"], timeout=task["timeout"])
        ok = bool(sim.get("ok") and sim.get("test_passed"))
        detail = "" if ok else ((sim.get("log") or "")[-400:] or str(sim.get("errors")))
        results.append((task["id"], ok, detail.replace("\n", " ")[:300]))

    print("\n=== 参考 testbench 自验证（golden 设计） ===")
    all_ok = True
    for tid, ok, detail in results:
        print(f"  {tid:8s} {'PASS' if ok else 'FAIL'}  {'' if ok else detail}")
        all_ok = all_ok and ok
    print(f"\nRESULT: {'ALL PASS' if all_ok else 'FAIL'}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
