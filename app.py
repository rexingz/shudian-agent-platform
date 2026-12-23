# -*- coding: utf-8 -*-
"""数电 Agent 平台入口。

用法:
    python app.py                 # 启动 TUI
    python app.py --check         # 环境自检（不进入交互）
    python app.py --model qwen2.5-coder:7b
    python app.py --review examples/full_adder --no-ai   # 代码检查（可 --auto-fix/--json）
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from deai import config, ui, ollama, skills as skills_mod, eda  # noqa: E402


def _log(msg: str) -> None:
    print(f"{ui.C.CYAN}ℹ{ui.C.RESET} {msg}")


def main() -> int:
    parser = argparse.ArgumentParser(description="数电 Agent 平台（TUI）")
    parser.add_argument("--model", default=None, help="指定模型，默认读 config/settings.json")
    parser.add_argument("--check", action="store_true", help="环境自检后退出")
    parser.add_argument("--no-server", action="store_true", help="不自动启动 Ollama")
    parser.add_argument("--project-dir", default=None, help="初始工程目录")
    parser.add_argument("--review", default=None, metavar="PATH",
                        help="检查指定代码/工程（.v 文件或工程目录）：语法/综合检查 + 修改意见，然后退出")
    parser.add_argument("--auto-fix", action="store_true", help="配合 --review：自动修改错误并复查")
    parser.add_argument("--no-ai", action="store_true", help="配合 --review：不调用模型生成 AI 审查建议")
    parser.add_argument("--json", action="store_true", help="配合 --review：以 JSON 输出检查结果")
    args = parser.parse_args()
    if args.auto_fix and not args.review:
        parser.error("--auto-fix 需要配合 --review PATH 使用")

    ui.init_terminal()
    cfg = config.load()
    if args.model:
        cfg.data["model"] = args.model

    client = ollama.OllamaClient(
        host=cfg.get("ollama.host"),
        exe=cfg.get("ollama.exe"),
        models_dir=cfg.get("ollama.models_dir"),
        auto_start=cfg.get("ollama.auto_start") and not args.no_server,
        start_timeout=cfg.get("ollama.start_timeout", 40),
        log_dir=str(cfg.root / ".logs"),
    )

    lib = skills_mod.load(cfg.skills_dir)
    for s in cfg.get("skills.default", []):
        lib.activate(s)

    if args.check:
        return run_check(cfg, client, lib)
    if args.review:
        return run_review_cli(cfg, client, lib, args)

    ui.banner(cfg)
    # ---- Ollama ----
    try:
        if not client.is_alive():
            _log("Ollama 服务未运行，正在尝试启动…")
            client.ensure_server(on_status=_log)
        _log(f"Ollama 已就绪 v{client.version()} · 模型 {cfg.model}")
    except Exception as e:
        ui.err(f"Ollama 启动失败: {e}")
        ui.warn("可手动运行: ollama serve  然后重试")
        return 1
    try:
        names = [m.get("name", "") for m in client.list_models()]
    except Exception as e:
        ui.err(f"无法获取模型列表: {e}")
        names = []
    if names and cfg.model not in names and f"{cfg.model}:latest" not in names:
        ui.warn(f"模型 {cfg.model} 不在本地，可用模型: {', '.join(names)}")
        ui.info("可执行 /model <名称> 切换；或先 ollama pull qwen2.5-coder:7b")
    if not names:
        ui.warn("本地没有模型！请先下载或导入千问代码模型（见 README）。")

    _log(f"已加载 {len(lib.list())} 个技能: {', '.join(s.name for s in lib.list()) or '无'}")
    if not eda.available():
        ui.warn(f"EDA 模块未就绪（Quartus/ModelSim 相关命令不可用）: {eda.error()}")
    else:
        rep = eda.env_report()
        if rep.get("ok"):
            ui.dim(f"  Quartus: {rep.get('quartus', {}).get('version') or '未找到'} · "
                   f"ModelSim: {rep.get('modelsim', {}).get('version') or '未找到'}")

    tui = __import__("deai.tui", fromlist=["TUI"]).TUI(cfg, client, lib)
    if args.project_dir:
        tui.project_dir = Path(args.project_dir)
    tui.run()
    return 0


# ---------------------------------------------------------------------------
def run_review_cli(cfg, client, lib, args) -> int:
    """非交互式代码检查（--review）：检查 → 打印意见 → 可选 --auto-fix 自动修改。"""
    from deai import review, prompt as prompt_mod
    from deai.agent import Engineer
    from deai.ui import ok as ui_ok, warn as ui_warn

    cur = Path(args.project_dir) if args.project_dir else None
    roots = review.search_roots(cfg, cur)
    target = review.resolve_target(args.review, cur, roots)
    if target is None:
        ui.err(f"找不到要检查的路径: {args.review}")
        cands = review.list_candidates(cur, roots)
        if cands:
            ui.info("可检查的工程/文件（示例）:\n  " + "\n  ".join(cands[:8]))
        return 2

    def ensure_ollama() -> bool:
        try:
            if client.is_alive():
                return True
            if cfg.get("ollama.auto_start"):
                _log("Ollama 未运行，尝试启动…")
                client.ensure_server(on_status=_log)
            return bool(client.is_alive())
        except Exception as e:
            _log(f"Ollama 启动失败: {e}")
            return False

    report = review.analyze(target, cfg=cfg)
    if args.no_ai:
        report["ai"] = {"used": False, "error": "已用 --no-ai 禁用", "model": None}
    else:
        if ensure_ollama():
            report = review.add_ai_suggestions(report, client, cfg, model=cfg.model)
        else:
            report["ai"] = {"used": False, "error": "Ollama 未运行", "model": None}

    final_report = report
    fix_info = None
    if args.auto_fix and report.get("errors"):
        if not ensure_ollama():
            ui.err("Ollama 未运行，无法自动修改；可用 --no-ai 先看检查结果。")
            return 2
        eng = Engineer(cfg, client, lib)
        proj = target if target.is_dir() else target.parent
        ctx = lib.context_text() if hasattr(lib, "context_text") else ""
        sys_prompt = prompt_mod.system_prompt(ctx, lib.index_text(), cfg.model, str(proj))

        def emit(kind: str, payload) -> None:
            if kind == "status":
                print(f"… {payload}", file=sys.stderr)

        res = review.fix_target(eng, target, report, system_prompt=sys_prompt,
                                cfg=cfg, emit=emit)
        final = res.get("report") or report
        final["changed"] = res.get("changed") or []
        final["added"] = res.get("added") or []
        final["backup"] = res.get("backup")
        final_report = final
        fix_info = {"ok": bool(res.get("ok")), "attempts": res.get("attempts"),
                    "changed": final["changed"], "added": final["added"],
                    "backup": final["backup"], "error": res.get("error")}
    if args.json:
        payload = review.public_report(final_report)
        if fix_info is not None:
            payload["fix"] = fix_info
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(review.format_report_text(report))
        if fix_info is not None:
            print("\n" + "=" * 60 + "\n修复后检查:")
            print(review.format_report_text(final_report))
            ui_ok(f"自动修改完成（{fix_info.get('attempts')} 轮）；备份: {fix_info.get('backup') or '-'}") \
                if fix_info.get("ok") else ui_warn(
                    f"自动修改未完全通过：{fix_info.get('error') or '仍有错误'}；备份: {fix_info.get('backup') or '-'}")
    return 0 if final_report.get("ok") else 1


# ---------------------------------------------------------------------------
def run_check(cfg, client, lib) -> int:
    """环境自检，返回 0=全过。"""
    from deai import pdf as pdf_mod

    ui.banner(cfg)
    results: list[tuple[str, bool, str]] = []

    def check(name: str, fn) -> None:
        try:
            okv, detail = fn()
            results.append((name, bool(okv), detail))
        except Exception as e:
            results.append((name, False, f"{type(e).__name__}: {e}"))

    def _ollama():
        if not client.is_alive():
            client.ensure_server(on_status=_log)
        v = client.version()
        return bool(v), f"v{v} @ {cfg.get('ollama.host')}"

    def _model():
        names = [m.get("name", "") for m in client.list_models()]
        hit = cfg.model in names or f"{cfg.model}:latest" in names
        return hit, f"{cfg.model} {'存在' if hit else '缺失'} · 本地: {', '.join(names) or '无'}"

    def _generate():
        msgs = [{"role": "user", "content": "用 Verilog 写一个 2 选 1 数据选择器，只给代码块。"}]
        text = ""
        t = time.time()
        for ch in client.chat_stream(msgs, cfg.model, options={"num_predict": 160, "temperature": 0.2}):
            text += (ch.get("message") or {}).get("content", "")
            if ch.get("done"):
                break
        has = "module" in text and "endmodule" in text
        return has, f"{time.time() - t:.1f}s · {len(text)} 字符 · {'含 module/endmodule' if has else '输出异常'}"

    def _skills():
        names = [s.name for s in lib.list()]
        need = ["verilog-codegen", "pdf-reader"]
        missing = [n for n in need if n not in names]
        return not missing, f"已加载 {names or '无'}" + (f" · 缺 {missing}" if missing else "")

    def _pdf():
        # 不依赖外部样例 PDF：临时生成一个 1 页 PDF 再提取，保证任何环境都能自检
        import tempfile
        tmpdir = Path(tempfile.mkdtemp(prefix="deai_pdf_"))
        sample = tmpdir / "selftest.pdf"
        try:
            libs = cfg.get("paths.pdf_libs")
            if not pdf_mod._ensure_pymupdf(libs):
                return False, "缺少 PyMuPDF，请 pip install pymupdf"
            pymupdf = pdf_mod._PYMUPDF
            doc = pymupdf.open()
            page = doc.new_page()
            page.insert_text((72, 100), "Digital Electronics Lab self-test")
            doc.save(str(sample))
            doc.close()
            res = pdf_mod.extract(str(sample), "1", libs_dir=libs)
            chars = sum(p["chars"] for p in res["pages"])
            return chars > 0, f"临时 PDF 第1页 {chars} 字符"
        except Exception as e:
            return False, f"{type(e).__name__}: {e}"
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    def _eda_env():
        rep = eda.env_report()
        if not rep.get("ok"):
            return False, rep.get("error", "EDA 模块未就绪")
        q = (rep.get("quartus") or {}).get("version")
        m = (rep.get("modelsim") or {}).get("version")
        return bool(q and m), f"Quartus={q} ModelSim={m}"

    def _review():
        # 不依赖 EDA/Ollama：给静态 lint 一个“好文件 + 坏文件”自检
        import tempfile
        from deai import review as review_mod
        d = Path(tempfile.mkdtemp(prefix="deai_review_"))
        try:
            good = d / "good.v"
            good.write_text(
                "module good(input wire clk, input wire a, output reg y);\n"
                "always @(posedge clk) begin\n  y <= a;\nend\nendmodule\n",
                encoding="utf-8")
            bad = d / "bad.v"
            bad.write_text(
                "module bad(input wire a, output reg y);\n"
                "always @(*) begin\n  y = a\nend\n", encoding="utf-8")
            rg = review_mod.analyze(good, cfg=cfg, run_vlog=False, run_quartus=False)
            rb = review_mod.analyze(bad, cfg=cfg, run_vlog=False, run_quartus=False)
            okv = bool(rg.get("ok")) and bool(rb.get("errors")) and bool(rb.get("suggestions"))
            return okv, f"好文件通过/坏文件识别: {'✔' if okv else '✘'}（坏文件错误 {len(rb.get('errors') or [])} 条）"
        finally:
            shutil.rmtree(d, ignore_errors=True)

    check("Ollama 服务", _ollama)
    check("千问代码模型", _model)
    check("模型代码生成", _generate)
    check("技能库", _skills)
    check("PDF 阅读", _pdf)
    check("EDA 环境", _eda_env)
    check("代码检查", _review)

    print()
    from deai.ui import table
    table(["检查项", "结果", "详情"],
          [[n, "✔ PASS" if okv else "✘ FAIL", d] for n, okv, d in results])
    passed = sum(1 for _, okv, _ in results if okv)
    print()
    if passed == len(results):
        ui.ok(f"全部通过（{passed}/{len(results)}）")
        return 0
    ui.warn(f"通过 {passed}/{len(results)}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
