# -*- coding: utf-8 -*-
"""把公开 RTL 数据转成平台的 SFT 文件束格式，并扩增课程数据 / 合并成 sft_train_v2.jsonl。

来源（均 MIT）：
- VerilogEval v2 spec→RTL（156 题）：prompt/ref/test；取 prompt 作需求，ref 改名 TopModule 作设计，
  testbench 用平台 tbgen 生成（保持 <top>_test 约定），qsf 用平台 scaffold 生成。
- RTLLM v2.0（50 题）：design_description.txt 作需求，verified_*.v 改名题目要求模块名作设计，
  原始 testbench.v 改名 <top>_test 作 TB，qsf 用平台 scaffold 生成。
- 课程数据：28 条原样 + 2 个其它学号（2025000001/2025000002）变体 48 条（保持题目/格式一致）。

用法：
  python training/build_expanded.py --raw-dir training/data/external_raw
产物（training/data/）：
  course_aug.jsonl / external_rtl.jsonl / sft_train_v2.jsonl / stats_v2.json / holdout_v2.json
"""
import argparse
import glob
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if not (ROOT / "deai").exists() and Path(r"D:\数电agent平台").exists():
    ROOT = Path(r"D:\数电agent平台")  # 允许在仓库外（如工作区审阅目录）试运行
sys.path.insert(0, str(ROOT))

from deai import prompt, scaffold, tbgen  # noqa: E402

DEFAULT_TOKENIZER = r"D:\models\Qwen2.5-Coder-1.5B-Instruct"
SRC_ID = "2025000000"


def bundle(files: dict) -> str:
    """按平台文件束格式拼接（与课程数据一致：===FILE: 名=== … ===END===）。"""
    parts = []
    for name, text in files.items():
        parts.append(f"===FILE: {name}===\n{text.strip()}\n===END===")
    return "\n\n".join(parts) + "\n"


def make_sample(requirement: str, top: str, files: dict, meta: dict) -> dict:
    return {
        "messages": [
            {"role": "system", "content": prompt.FT_SYSTEM},
            {"role": "user", "content": prompt.generation_prompt(requirement, top, "")},
            {"role": "assistant", "content": bundle(files)},
        ],
        "meta": meta,
    }


def make_qsf(top: str, design: str, workdir: Path) -> str:
    vfile = workdir / f"{top}.v"
    vfile.write_text(design, encoding="utf-8")
    scaffold.write_project(workdir, top, [vfile.name], {})
    return (workdir / f"{top}.qsf").read_text(encoding="utf-8")


def rename_module_def(text: str, old: str, new: str) -> str:
    return re.sub(rf"\bmodule\s+{re.escape(old)}\b", f"module {new}", text, count=1)


def replace_word(text: str, old: str, new: str) -> str:
    return re.sub(rf"\b{re.escape(old)}\b", new, text)


def modules(text: str) -> list:
    return re.findall(r"^\s*module\s+(\w+)", text, flags=re.M)


def n_tokens(tokenizer, sample: dict) -> int:
    return len(tokenizer.apply_chat_template(sample["messages"], tokenize=True,
                                              add_generation_prompt=False))


def convert_ve(parquet: Path, tokenizer, max_len: int, tmp_root: Path, limit: int = 0) -> tuple:
    import pandas as pd
    df = pd.read_parquet(parquet)
    out, skipped = [], []
    if limit:
        df = df.head(limit)
    for _, row in df.iterrows():
        pid = str(row["problem_id"])
        req = str(row["prompt"]).strip()
        ref = str(row["ref"])
        top = "TopModule"
        if not re.search(r"\bmodule\s+RefModule\b", ref):
            skipped.append((pid, "ref 无 RefModule")); continue
        design = rename_module_def(ref, "RefModule", top)
        if not re.search(rf"\bmodule\s+{top}\b", design):
            skipped.append((pid, "改名失败")); continue
        ports = scaffold.parse_module_ports(design, top)
        if not ports:
            skipped.append((pid, "端口解析失败")); continue
        tb = tbgen.generate_testbench(top, ports)
        if not tb or f"module {top}_test" not in tb:
            skipped.append((pid, "tbgen 失败")); continue
        if "TopModule" not in req:
            req = req.rstrip() + "\n\n(Use module name TopModule.)"
        td = tmp_root / f"ve_{pid}"
        try:
            td.mkdir(parents=True, exist_ok=True)
            qsf = make_qsf(top, design, td)
        except Exception as e:
            skipped.append((pid, f"qsf: {type(e).__name__}")); continue
        finally:
            shutil.rmtree(td, ignore_errors=True)
        s = make_sample(req, top, {f"{top}.v": design, f"{top}_test.v": tb, f"{top}.qsf": qsf},
                        {"id": f"ext_ve_{pid}", "kind": "generate", "source": "verilogeval_v2",
                         "license": "MIT", "split": "external", "top": top, "problem_id": pid,
                         "origin": "https://huggingface.co/datasets/dakies/nvlabs-verilogeval-v2-spec-to-rtl"})
        nt = n_tokens(tokenizer, s)
        if nt > max_len:
            skipped.append((pid, f"过长 {nt}")); continue
        s["meta"]["tokens"] = nt
        out.append(s)
    return out, skipped


def convert_rtllm(rt_root: Path, tokenizer, max_len: int, tmp_root: Path, limit: int = 0) -> tuple:
    out, skipped = [], []
    tasks = []
    for cat in ("Arithmetic", "Control", "Memory", "Miscellaneous"):
        for d in sorted(glob.glob(str(rt_root / cat / "*" / "*"))):
            if (Path(d) / "design_description.txt").exists() and (Path(d) / "testbench.v").exists() \
                    and glob.glob(str(Path(d) / "verified_*.v")):
                tasks.append(Path(d))
    if limit:
        tasks = tasks[:limit]
    for d in tasks:
        key = f"{d.parent.name}/{d.name}"
        desc = (d / "design_description.txt").read_text(encoding="utf-8", errors="replace")
        tb = (d / "testbench.v").read_text(encoding="utf-8", errors="replace")
        ref_path = glob.glob(str(d / "verified_*.v"))[0]
        ref = Path(ref_path).read_text(encoding="utf-8", errors="replace")
        m = re.search(r"Module name:\s*\n?\s*(\w+)", desc)
        refmods = modules(ref)
        if not m or not refmods:
            skipped.append((key, "缺模块名/设计")); continue
        top = m.group(1)
        # ref 里的顶层模块：优先 verified_<top> / <top>，否则取 TB 里实例化的那个模块
        if f"verified_{top}" in refmods:
            ref_top = f"verified_{top}"
        elif top in refmods:
            ref_top = top
        else:
            cand = [x for x in refmods if re.search(rf"\b{re.escape(x)}\b", tb)]
            ref_top = cand[0] if cand else refmods[0]
        design = ref
        if ref_top != top:
            design = rename_module_def(ref, ref_top, top)
        if not re.search(rf"\bmodule\s+{top}\b", design):
            skipped.append((key, "顶层改名失败")); continue
        tbmods = modules(tb)
        if not tbmods:
            skipped.append((key, "TB 无模块")); continue
        tb_new = rename_module_def(tb, tbmods[0], f"{top}_test")
        if ref_top != top:
            tb_new = replace_word(tb_new, ref_top, top)
        if not re.search(rf"\bmodule\s+{top}_test\b", tb_new):
            skipped.append((key, "TB 改名失败")); continue
        if not re.search(rf"\b{re.escape(top)}\b", tb_new):
            skipped.append((key, "TB 未使用顶层")); continue
        if top not in desc:
            desc = desc.rstrip() + f"\n\n(Module name: {top})"
        td = tmp_root / f"rt_{re.sub(r'[^0-9A-Za-z]+', '_', key)}"
        try:
            td.mkdir(parents=True, exist_ok=True)
            qsf = make_qsf(top, design, td)
        except Exception as e:
            skipped.append((key, f"qsf: {type(e).__name__}")); continue
        finally:
            shutil.rmtree(td, ignore_errors=True)
        s = make_sample(desc.strip(), top,
                        {f"{top}.v": design, f"{top}_test.v": tb_new, f"{top}.qsf": qsf},
                        {"id": f"ext_rtllm_{re.sub(r'[^0-9A-Za-z]+', '_', key)}", "kind": "generate",
                         "source": "rtllm_v2.0", "license": "MIT", "split": "external",
                         "top": top, "origin": "https://github.com/hkust-zhiyao/RTLLM"})
        nt = n_tokens(tokenizer, s)
        if nt > max_len:
            skipped.append((key, f"过长 {nt}")); continue
        s["meta"]["tokens"] = nt
        out.append(s)
    return out, skipped


def augment_course(base: list, alt_ids: list) -> list:
    out = []
    for s in base:
        if s["meta"].get("kind") != "generate":
            continue
        joined = "\n".join(m["content"] for m in s["messages"])
        if SRC_ID not in joined:
            continue
        for alt in alt_ids:
            msgs = [{"role": m["role"], "content": m["content"].replace(SRC_ID, alt)}
                    for m in s["messages"]]
            meta = dict(s["meta"])
            meta.update({"id": f"{s['meta']['id']}__id{alt}", "source": "course_aug",
                         "orig_id": s["meta"]["id"], "student_id": alt})
            out.append({"messages": msgs, "meta": meta})
    return out


def summarize(rows: list) -> dict:
    by_src, by_split = {}, {}
    toks = []
    for s in rows:
        src = s["meta"].get("source", "course")
        by_src[src] = by_src.get(src, 0) + 1
        sp = s["meta"].get("split", "course")
        by_split[sp] = by_split.get(sp, 0) + 1
        t = s["meta"].get("tokens")
        if t:
            toks.append(t)
    toks.sort()
    return {"total": len(rows), "by_source": by_src, "by_split": by_split,
            "tokens": {"min": toks[0] if toks else None,
                       "median": toks[len(toks) // 2] if toks else None,
                       "max": toks[-1] if toks else None}}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw-dir", default=str(ROOT / "training" / "data" / "external_raw"))
    ap.add_argument("--ve-parquet", default="")
    ap.add_argument("--rtllm-dir", default="")
    ap.add_argument("--base-data", default=str(ROOT / "training" / "data" / "sft_train.jsonl"))
    ap.add_argument("--out-dir", default=str(ROOT / "training" / "data"))
    ap.add_argument("--tokenizer", default=DEFAULT_TOKENIZER)
    ap.add_argument("--max-len", type=int, default=4864)
    ap.add_argument("--alt-ids", default="2025000001,2025000002")
    ap.add_argument("--limit-ve", type=int, default=0)
    ap.add_argument("--limit-rtllm", type=int, default=0)
    ap.add_argument("--tmp-dir", default="")
    ap.add_argument("--valid-json", default="",
                    help="external_validation.json；给出时只保留 design_ok & tb_ok 的外部样本（推荐）")
    args = ap.parse_args()

    from transformers import AutoTokenizer
    raw = Path(args.raw_dir)
    ve_pq = Path(args.ve_parquet) if args.ve_parquet else raw / "verilogeval_v2.parquet"
    rt_dir = Path(args.rtllm_dir) if args.rtllm_dir else raw / "rtllm" / "RTLLM-main"
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp_root = Path(args.tmp_dir) if args.tmp_dir else out_dir / "_tmp_qsf"
    tmp_root.mkdir(parents=True, exist_ok=True)
    tok = AutoTokenizer.from_pretrained(args.tokenizer)

    base = [json.loads(l) for l in Path(args.base_data).read_text(encoding="utf-8").splitlines() if l.strip()]
    # 给课程数据补 token 数（保留原有 split=train/heldout）
    for s in base:
        s["meta"].setdefault("tokens", n_tokens(tok, s))
        s["meta"].setdefault("source", "course")
        s["meta"].setdefault("split", "train")
    alt_ids = [x.strip() for x in args.alt_ids.split(",") if x.strip()]
    aug = augment_course(base, alt_ids)
    for s in aug:
        s["meta"]["tokens"] = n_tokens(tok, s)

    ve, ve_skip = ([], [])
    if ve_pq.exists():
        ve, ve_skip = convert_ve(ve_pq, tok, args.max_len, tmp_root, args.limit_ve)
    else:
        print(f"[warn] 未找到 {ve_pq}，跳过 VerilogEval（先运行 training/fetch_external.py）")
    rt, rt_skip = ([], [])
    if rt_dir.exists():
        rt, rt_skip = convert_rtllm(rt_dir, tok, args.max_len, tmp_root, args.limit_rtllm)
    else:
        print(f"[warn] 未找到 {rt_dir}，跳过 RTLLM")

    # 可选：按 Quartus/ModelSim 验证清单过滤（仅保留能编译的设计 + 能 vlog 的 TB）
    valid_meta = {}
    if args.valid_json and Path(args.valid_json).exists():
        vr = json.loads(Path(args.valid_json).read_text(encoding="utf-8"))
        for pid, rec in vr.get("samples", {}).items():
            if rec.get("design_ok") and rec.get("tb_ok"):
                valid_meta[pid] = {"design_ok": True, "tb_ok": True}
        before_ve, before_rt = len(ve), len(rt)
        ve = [s for s in ve if s["meta"]["id"] in valid_meta]
        rt = [s for s in rt if s["meta"]["id"] in valid_meta]
        print(f"[valid] VerilogEval {before_ve}->{len(ve)}, RTLLM {before_rt}->{len(rt)} "
              f"(依据 {Path(args.valid_json).name})")

    def dump(path: Path, rows: list) -> None:
        with path.open("w", encoding="utf-8", newline="\n") as f:
            for s in rows:
                f.write(json.dumps(s, ensure_ascii=False) + "\n")
        print(f"[write] {path.name}: {len(rows)} 条")

    dump(out_dir / "course_aug.jsonl", aug)
    dump(out_dir / "external_rtl.jsonl", ve + rt)
    merged = base + aug + ve + rt
    dump(out_dir / "sft_train_v2.jsonl", merged)
    stats = summarize(merged)
    stats.update({"max_len": args.max_len,
                  "validation_filter": (str(args.valid_json) if (args.valid_json and Path(args.valid_json).exists()) else "none"),
                  "sources": {
                      "verilogeval_v2": {"url": "https://huggingface.co/datasets/dakies/nvlabs-verilogeval-v2-spec-to-rtl", "license": "MIT", "converted": len(ve), "skipped": ve_skip},
                      "rtllm_v2.0": {"url": "https://github.com/hkust-zhiyao/RTLLM", "license": "MIT", "converted": len(rt), "skipped": rt_skip},
                      "course_aug": {"alt_ids": alt_ids, "converted": len(aug)},
                      "course": {"converted": len(base)}}})
    (out_dir / "stats_v2.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    holdout_old = {}
    try:
        holdout_old = json.loads((out_dir / "holdout.json").read_text(encoding="utf-8"))
    except Exception:
        pass
    (out_dir / "holdout_v2.json").write_text(json.dumps({
        "held_out_tasks": holdout_old.get("held_out_tasks", ["exp6", "uart"]),
        "seen_tasks": holdout_old.get("seen_tasks", []),
        "note": "sft_train_v2 = 原课程 28 条（含 seen 要求原文）+ 课程学号变体 48 + VerilogEval v2 + RTLLM v2.0；"
                "exp6/uart 的评测题不加入训练；外部题与平台 7 任务不重叠。",
        "seen_eval_tasks": ["exp2", "exp4", "exp5", "exp7", "exp8"],
        "heldout_eval_tasks": ["exp6", "uart"],
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(stats, ensure_ascii=False, indent=2)[:1200])
    if ve_skip:
        print(f"VE skipped {len(ve_skip)}:", ve_skip[:6])
    if rt_skip:
        print(f"RTLLM skipped {len(rt_skip)}:", rt_skip[:6])
    return 0


if __name__ == "__main__":
    sys.exit(main())
