# -*- coding: utf-8 -*-
"""用本机 Quartus 18.1 + ModelSim 10.5b 验证外部转换样本：设计能编译、TB 能 vlog。

读取 training/data/external_rtl.jsonl（build_expanded.py 产物），并行编译每个样本：
- Quartus: quartus_sh --flow compile <top>（qsf/qpf 由平台 scaffold 写）
- ModelSim: vlib work + vlog design + vlog tb
结果写 training/data/external_validation.json；build_expanded.py --valid-json 会只保留通过项。

用法（需本机装有 Quartus/ModelSim；约 5-10 分钟）：
  python training/validate_external.py --workers 4
"""
import argparse
import concurrent.futures as cf
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if not (ROOT / "deai").exists() and Path(r"D:\数电agent平台").exists():
    ROOT = Path(r"D:\数电agent平台")
sys.path.insert(0, str(ROOT))
from deai import scaffold  # noqa: E402

DEFAULT_QUARTUS = r"D:\quartus\quartus\bin64\quartus_sh.exe"
DEFAULT_MSIM = r"D:\quartus\modelsim_ase\win32aloem"
DEFAULT_MSIM_INI = r"D:\quartus\modelsim_ase\modelsim.ini"


def extract_files(bundle: str) -> dict:
    return {m.group(1): m.group(2)
            for m in re.finditer(r"===FILE: ([^=]+)===\n(.*?)\n===END===", bundle, re.S)}


def first_errors(text: str, n: int = 2) -> list:
    errs = []
    for line in text.splitlines():
        if re.search(r"Error \(|Error:", line):
            errs.append(line.strip()[:170])
            if len(errs) >= n:
                break
    return errs


def validate_one(sample: dict, tmp_root: Path, qsh: str, msim: str, msim_ini: str) -> dict:
    meta = sample["meta"]
    pid, top = meta["id"], meta["top"]
    d = tmp_root / re.sub(r"[^0-9A-Za-z_.-]+", "_", pid)
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True, exist_ok=True)
    files = extract_files(sample["messages"][2]["content"])
    for name, text in files.items():
        (d / name).write_text(text, encoding="utf-8")
    rec = {"id": pid, "source": meta.get("source"), "top": top, "design_ok": False, "tb_ok": False,
           "quartus_rc": None, "vlog_rc": None, "quartus_errors": [], "vlog_errors": []}
    env = dict(**__import__("os").environ)
    try:
        scaffold.write_project(d, top, [f"{top}.v"], {})  # 补 qpf（qsf 已存在不覆盖）
    except Exception as e:
        rec["quartus_errors"] = [f"write_project: {e}"]; return rec
    try:
        t0 = time.time()
        r = subprocess.run([qsh, "--flow", "compile", top], cwd=d, capture_output=True, text=True,
                           timeout=300, env=env)
        rec["quartus_rc"] = r.returncode
        rec["design_ok"] = (r.returncode == 0)
        rec["quartus_s"] = round(time.time() - t0, 1)
        if r.returncode != 0:
            rec["quartus_errors"] = first_errors(r.stdout + "\n" + r.stderr)
    except subprocess.TimeoutExpired:
        rec["quartus_errors"] = ["timeout 300s"]
    env2 = dict(env, MODELSIM=msim_ini)
    try:
        r1 = subprocess.run([str(Path(msim) / "vlib.exe"), "work"], cwd=d, capture_output=True,
                            text=True, timeout=60, env=env2)
        r2 = subprocess.run([str(Path(msim) / "vlog.exe"), "-quiet", "-work", "work",
                             f"{top}.v", f"{top}_test.v"], cwd=d, capture_output=True, text=True,
                            timeout=120, env=env2)
        rec["vlog_rc"] = r2.returncode
        rec["tb_ok"] = (r1.returncode == 0 and r2.returncode == 0)
        if not rec["tb_ok"]:
            rec["vlog_errors"] = first_errors(r1.stdout + "\n" + r1.stderr + "\n" + r2.stdout + "\n" + r2.stderr)
    except subprocess.TimeoutExpired:
        rec["vlog_errors"] = ["timeout 120s"]
    shutil.rmtree(d, ignore_errors=True)
    return rec


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(ROOT / "training" / "data" / "external_rtl.jsonl"))
    ap.add_argument("--out", default=str(ROOT / "training" / "data" / "external_validation.json"))
    ap.add_argument("--tmp-dir", default=str(Path(os.environ.get("TEMP", str(ROOT / "training" / "outputs"))) / "shudian_val_tmp"),
                    help="编译临时目录；Quartus/ModelSim 对含中文路径敏感，务必用纯 ASCII 路径（默认系统 TEMP）")
    ap.add_argument("--quartus", default=DEFAULT_QUARTUS)
    ap.add_argument("--modelsim-bin", default=DEFAULT_MSIM)
    ap.add_argument("--modelsim-ini", default=DEFAULT_MSIM_INI)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()
    rows = [json.loads(l) for l in Path(args.data).read_text(encoding="utf-8").splitlines() if l.strip()]
    if args.limit:
        rows = rows[:args.limit]
    tmp_root = Path(args.tmp_dir); tmp_root.mkdir(parents=True, exist_ok=True)
    t0 = time.time(); results = {}
    print(f"validating {len(rows)} samples with {args.workers} workers ...", flush=True)
    with cf.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(validate_one, s, tmp_root, args.quartus, args.modelsim_bin,
                          args.modelsim_ini): s["meta"]["id"] for s in rows}
        for i, fut in enumerate(cf.as_completed(futs), 1):
            rec = fut.result(); results[rec["id"]] = rec
            if i % 10 == 0 or i == len(rows):
                print(f"  {i}/{len(rows)} done ({time.time()-t0:.0f}s)", flush=True)
    summary = {}
    for src in ("verilogeval_v2", "rtllm_v2.0"):
        ids = [r["id"] for r in results.values() if r["source"] == src]
        ok = [i for i in ids if results[i]["design_ok"] and results[i]["tb_ok"]]
        summary[src] = {"total": len(ids), "both_ok": len(ok),
                        "design_ok": sum(1 for i in ids if results[i]["design_ok"]),
                        "tb_ok": sum(1 for i in ids if results[i]["tb_ok"])}
    payload = {"generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
               "tools": {"quartus": args.quartus, "modelsim": args.modelsim_bin},
               "summary": summary, "samples": results}
    Path(args.out).write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print("saved", args.out, f"in {time.time()-t0:.0f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
