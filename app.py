# -*- coding: utf-8 -*-
"""数电 Agent 平台入口。

用法:
    python app.py                 # 启动 TUI
    python app.py --check         # 环境自检（不进入交互）
    python app.py --model qwen2.5-coder:7b
"""
from __future__ import annotations

import argparse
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
    args = parser.parse_args()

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

    check("Ollama 服务", _ollama)
    check("千问代码模型", _model)
    check("模型代码生成", _generate)
    check("技能库", _skills)
    check("PDF 阅读", _pdf)
    check("EDA 环境", _eda_env)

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
