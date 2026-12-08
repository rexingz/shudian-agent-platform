# -*- coding: utf-8 -*-
"""数电 Agent 平台 · 全链条安装器（Agent + Ollama + 模型 + 环境）。

在一台新 Windows 机器上（已有 Python 3.10+）双击 `安装.bat` 即可：
  1) 检查/安装 Python 依赖（prompt_toolkit / matplotlib / requests）；
  2) 部署 Agent 平台本体（来自本安装包内置的 agent/ 目录，或 --agent-url 在线包）；
  3) 检测/安装 Ollama 运行时（缺失时从 ModelScope 下载并解压）；
  4) 下载千问代码模型（断点续传 + SHA256）并导入 Ollama；
  5) 自动探测 Quartus / ModelSim 路径并写入配置；
  6) 运行平台自检（python app.py --check），并可选创建桌面快捷方式。

用法（在安装包根目录）:
    安装.bat
    python installer\\bootstrap.py --target "D:\\数电agent平台"
    python installer\\bootstrap.py --skip-model          # 只装 Agent + Ollama
    python installer\\bootstrap.py --model coder1.5b
    python installer\\bootstrap.py --agent-url https://example.com/agent.zip
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

PKG_ROOT = Path(__file__).resolve().parent.parent
BUNDLED_AGENT = PKG_ROOT / "agent"
LOG_FILE = None


def log(msg: str = "") -> None:
    line = f"[安装器] {msg}"
    print(line, flush=True)
    try:
        if LOG_FILE:
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(line + "\n")
    except Exception:
        pass


def die(msg: str) -> int:
    log(f"✘ {msg}")
    return 1


def run(cmd: list[str], cwd: Path | None = None, timeout: int = 1800) -> int:
    log(f"$ {' '.join(str(c) for c in cmd)}")
    try:
        return subprocess.call([str(c) for c in cmd], cwd=str(cwd) if cwd else None, timeout=timeout)
    except Exception as e:
        log(f"  命令失败: {e}")
        return 1


# ---------------------------------------------------------------------------
def check_python() -> bool:
    log(f"Python: {sys.version.split()[0]}  ({sys.executable})")
    if sys.version_info < (3, 10):
        return False
    return True


def ensure_deps() -> bool:
    """平台依赖：prompt_toolkit、matplotlib、requests、pymupdf。缺失时尝试 pip 安装。"""
    missing = []
    for mod, pkg in [("prompt_toolkit", "prompt_toolkit"),
                     ("matplotlib", "matplotlib"),
                     ("requests", "requests"),
                     ("pymupdf", "pymupdf")]:
        try:
            __import__(mod)
            log(f"依赖 {mod}: ✔")
        except Exception:
            log(f"依赖 {mod}: ✘ 缺失")
            missing.append(pkg)
    if not missing:
        return True
    mirrors = [
        "https://pypi.tuna.tsinghua.edu.cn/simple",
        "https://mirrors.aliyun.com/pypi/simple",
        "",
    ]
    for mirror in mirrors:
        cmd = [sys.executable, "-m", "pip", "install", *missing, "--disable-pip-version-check"]
        if mirror:
            cmd += ["-i", mirror, "--trusted-host", mirror.split("/")[2]]
        log(f"尝试安装依赖（源: {mirror or '默认'}）…")
        if run(cmd, timeout=600) == 0:
            return True
    log("✘ 依赖安装失败，请手动执行：pip install prompt_toolkit matplotlib requests")
    return False


def check_disk(target: Path, models_dir: Path) -> bool:
    ok = True
    try:
        free_t = shutil.disk_usage(target.anchor or "C:\\").free
        log(f"Agent 目标盘剩余: {free_t/2**30:.1f} GB")
        if free_t < 1.5 * 2**30:
            log("⚠ Agent 目标盘空间 < 1.5GB")
            ok = False
    except Exception:
        pass
    try:
        free_m = shutil.disk_usage(str(models_dir.anchor) + "\\").free
        log(f"模型目录盘剩余: {free_m/2**30:.1f} GB（安装 7B 建议 ≥8GB）")
        if free_m < 6 * 2**30:
            log("⚠ 模型盘空间不足 6GB，7B 模型可能装不下")
            ok = False
    except Exception:
        pass
    return ok


def deploy_agent(target: Path, agent_url: str | None, force: bool) -> bool:
    """把 Agent 本体部署到 target。"""
    if target.exists() and any(target.iterdir()) and not force:
        log(f"目标目录已存在且有内容：{target}")
        log("  将保留现有 config/settings.json / sessions / workspace，只覆盖代码文件。")
    target.mkdir(parents=True, exist_ok=True)

    if agent_url:
        log(f"下载 Agent 包：{agent_url}")
        tmp_zip = target.parent / "_agent_download.zip"
        try:
            import requests
            with requests.get(agent_url, stream=True, timeout=60) as r:
                r.raise_for_status()
                with open(tmp_zip, "wb") as f:
                    for block in r.iter_content(1024 * 512):
                        f.write(block)
            with zipfile.ZipFile(tmp_zip) as z:
                # 若 zip 内有一层 agent/ 目录则用其内容
                names = z.namelist()
                prefix = "agent/" if names and names[0].startswith("agent/") else ""
                for n in names:
                    if n.endswith("/"):
                        continue
                    rel = n[len(prefix):] if prefix and n.startswith(prefix) else n
                    if not rel:
                        continue
                    out = target / rel
                    out.parent.mkdir(parents=True, exist_ok=True)
                    with z.open(n) as src, open(out, "wb") as dst:
                        shutil.copyfileobj(src, dst)
            tmp_zip.unlink(missing_ok=True)
            log("✔ Agent 包部署完成")
            return True
        except Exception as e:
            return bool(die(f"Agent 包下载/解压失败: {e}"))

    if not BUNDLED_AGENT.is_dir():
        return bool(die("安装包内缺少 agent/ 目录，且未提供 --agent-url"))
    log(f"部署 Agent 本体：{BUNDLED_AGENT} → {target}")
    skip_dirs = {"sessions", "workspace", ".logs", "__pycache__", ".downloads"}
    for src in BUNDLED_AGENT.rglob("*"):
        rel = src.relative_to(BUNDLED_AGENT)
        if any(part in skip_dirs for part in rel.parts):
            continue
        dst = target / rel
        if src.is_dir():
            dst.mkdir(parents=True, exist_ok=True)
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
    for d in ("sessions", "workspace/projects", "workspace/outputs", ".logs"):
        (target / d).mkdir(parents=True, exist_ok=True)
    log("✔ Agent 本体部署完成")
    return True


def detect_eda() -> dict:
    """探测 Quartus / ModelSim 路径。"""
    eda = {"quartus_bin": "", "modelsim_bin": "", "modelsim_ini": ""}
    candidates_q = [
        Path(r"D:\quartus\quartus\bin64"),
        Path(r"C:\intelFPGA_lite\18.1\quartus\bin64"),
        Path(r"C:\intelFPGA\18.1\quartus\bin64"),
    ]
    for k in sorted(Path("C:/").glob("intelFPGA*")):
        candidates_q.append(k / "quartus" / "bin64")
    for c in candidates_q:
        if (c / "quartus_sh.exe").exists():
            eda["quartus_bin"] = str(c)
            break
    candidates_m = [
        Path(r"D:\quartus\modelsim_ase\win32aloem"),
        Path(r"C:\intelFPGA_lite\18.1\modelsim_ase\win32aloem"),
        Path(r"C:\intelFPGA\18.1\modelsim_ase\win32aloem"),
    ]
    for k in sorted(Path("C:/").glob("intelFPGA*")):
        candidates_m.append(k / "modelsim_ase" / "win32aloem")
    for c in candidates_m:
        if (c / "vsim.exe").exists():
            eda["modelsim_bin"] = str(c)
            ini = c.parent / "modelsim.ini"
            eda["modelsim_ini"] = str(ini) if ini.exists() else ""
            break
    return eda


def configure(target: Path, models_dir: Path) -> None:
    """根据本机探测结果写 config/settings.json（保留已有自定义项）。"""
    path = target / "config" / "settings.json"
    data = {}
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    data.setdefault("platform_name", "数电 Agent 平台")
    data.setdefault("version", "1.0.0")
    data.setdefault("model", "qwen2.5-coder:7b")
    ollama = data.setdefault("ollama", {})
    exe = ""
    for c in (r"D:\Ollama_Models\minghz123\ollama\ollama-windows-amd64\ollama.exe",
              r"D:\Ollama_Models\runtime\ollama-windows-amd64\ollama.exe",
              os.path.expandvars(r"%LOCALAPPDATA%\Programs\Ollama\ollama.exe")):
        if c and Path(c).exists():
            exe = c
            break
    if exe:
        ollama["exe"] = exe
    ollama.setdefault("host", "http://127.0.0.1:11434")
    ollama["models_dir"] = str(models_dir)
    ollama.setdefault("auto_start", True)
    gen = data.setdefault("generation", {})
    gen.setdefault("num_ctx", 12288)
    gen.setdefault("temperature", 0.2)
    gen.setdefault("top_p", 0.9)
    gen.setdefault("think", False)
    gen.setdefault("review", True)
    paths = data.setdefault("paths", {})
    paths.setdefault("skills", "skills")
    paths.setdefault("sessions", "sessions")
    paths.setdefault("projects", "workspace/projects")
    paths.setdefault("outputs", "workspace/outputs")
    paths["pdf_libs"] = "vendor/pylibs" if (target / "vendor" / "pylibs").is_dir() else ""
    data.setdefault("skills", {"default": ["verilog-codegen"], "pdf": "pdf-reader"})
    eda = detect_eda()
    eda_cfg = data.setdefault("eda", {})
    eda_cfg["quartus_bin"] = eda["quartus_bin"] or eda_cfg.get("quartus_bin", "")
    eda_cfg["modelsim_bin"] = eda["modelsim_bin"] or eda_cfg.get("modelsim_bin", "")
    eda_cfg["modelsim_ini"] = eda["modelsim_ini"] or eda_cfg.get("modelsim_ini", "")
    eda_cfg.setdefault("family", "Cyclone IV E")
    eda_cfg.setdefault("device", "EP4CE6E22C8")
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"✔ 配置已写入: {path}")
    log(f"  Ollama: {ollama.get('exe') or '(待安装后写入)'}")
    log(f"  模型目录: {models_dir}")
    log(f"  Quartus: {eda['quartus_bin'] or '未检测到'}")
    log(f"  ModelSim: {eda['modelsim_bin'] or '未检测到'}")


def install_model(target: Path, model_key: str, skip_model: bool) -> bool:
    setup = target / "tools" / "setup_model.py"
    if not setup.exists():
        return bool(die("tools/setup_model.py 缺失，Agent 包不完整"))
    if skip_model:
        return run([sys.executable, str(setup), "--ollama-only"]) == 0
    return run([sys.executable, str(setup), "--model", model_key]) == 0


def self_check(target: Path) -> None:
    log("运行平台自检（python app.py --check）…")
    try:
        r = subprocess.run([sys.executable, "app.py", "--check"], cwd=str(target),
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=600)
        out = (r.stdout or "") + (r.stderr or "")
        for line in out.splitlines()[-20:]:
            log("  " + line.rstrip())
    except Exception as e:
        log(f"⚠ 自检执行失败: {e}")


def make_shortcut(target: Path) -> None:
    try:
        desktop = Path(os.path.expandvars(r"%USERPROFILE%\Desktop"))
        lnk = desktop / "数电Agent平台.lnk"
        ps = (
            "$ws = New-Object -ComObject WScript.Shell;"
            f"$s = $ws.CreateShortcut('{lnk}');"
            f"$s.TargetPath = '{target / 'start.bat'}';"
            f"$s.WorkingDirectory = '{target}';"
            "$s.Save()"
        )
        subprocess.call(["powershell", "-NoProfile", "-Command", ps], timeout=60)
        log(f"✔ 已创建桌面快捷方式: {lnk}")
    except Exception as e:
        log(f"⚠ 创建快捷方式失败（不影响使用）: {e}")


# ---------------------------------------------------------------------------
def main() -> int:
    global LOG_FILE
    ap = argparse.ArgumentParser(description="数电 Agent 平台全链条安装器")
    default_target = Path("D:\\数电agent平台") if Path("D:\\").exists() else Path.home() / "数电agent平台"
    ap.add_argument("--target", default=str(default_target), help="安装目录")
    ap.add_argument("--model", default="coder7b", help="模型 key（coder7b/coder7b-q5/coder1.5b）")
    ap.add_argument("--skip-model", action="store_true", help="不下载模型，只装 Agent + Ollama")
    ap.add_argument("--agent-url", default=None, help="从 URL 下载 Agent 包（默认用安装包内置 agent/）")
    ap.add_argument("--force", action="store_true", help="覆盖已有安装")
    ap.add_argument("--no-shortcut", action="store_true", help="不创建桌面快捷方式")
    args = ap.parse_args()

    target = Path(args.target)
    models_dir = Path(r"D:\Ollama_Models\ollama-models") if Path("D:\\").exists() \
        else Path.home() / ".ollama" / "models"
    LOG_FILE = target.parent / "数电Agent平台_安装日志.txt"

    log("=" * 60)
    log("数电 Agent 平台 · 全链条安装器")
    log("=" * 60)
    log(f"安装目录: {target}")
    log(f"模型目录: {models_dir}")

    if not check_python():
        return die("需要 Python 3.10+，请先安装 Python 并勾选 Add to PATH")
    if not ensure_deps():
        return 1
    if not check_disk(target, models_dir):
        log("⚠ 磁盘空间偏紧，继续安装（可能失败）")
    if not deploy_agent(target, args.agent_url, args.force):
        return 1
    configure(target, models_dir)
    if not install_model(target, args.model, args.skip_model):
        log("⚠ Ollama/模型安装未完全成功，请查看上方日志")
    self_check(target)
    if not args.no_shortcut:
        make_shortcut(target)

    log("")
    log("=" * 60)
    log("安装结束。启动方式：")
    log(f"  双击 {target / 'start.bat'}")
    log(f"  或运行: cd /d \"{target}\" && python app.py")
    log(f"日志: {LOG_FILE}")
    log("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
