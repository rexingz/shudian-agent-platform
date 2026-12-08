# -*- coding: utf-8 -*-
"""数电 Agent 平台 · 一键下载器 / 安装器

自动完成：
  1) 检测/安装 Ollama 运行时（缺失时从 ModelScope 下载 ollama-windows-amd64.zip）；
  2) 按清单下载千问代码模型 GGUF（多线程 + 断点续传 + SHA256 校验）；
  3) 导入 Ollama（ollama create + cp 官方命名别名）；
  4) 冒烟验证（让模型写一段 Verilog 并检查 module/endmodule）。

用法：
    python tools/setup_model.py                  # 默认安装 coder7b（推荐）
    python tools/setup_model.py --model coder1.5b
    python tools/setup_model.py --model all      # 安装清单里全部模型
    python tools/setup_model.py --list           # 查看可安装模型
    python tools/setup_model.py --check          # 只检查当前环境（不下载）
    python tools/setup_model.py --ollama-only    # 只安装/检查 Ollama 运行时
    python tools/setup_model.py --force          # 强制重新下载
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

MANIFEST_PATH = ROOT / "config" / "models.json"
SETTINGS_PATH = ROOT / "config" / "settings.json"
DOWNLOADS = ROOT / ".downloads"
OLLAMA_DEFAULT = Path(r"D:\Ollama_Models\minghz123\ollama\ollama-windows-amd64\ollama.exe")


# ---------------------------------------------------------------------------
def log(msg: str = "") -> None:
    print(f"[安装器] {msg}", flush=True)


def read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def manifest() -> dict:
    data = read_json(MANIFEST_PATH, {})
    if not data.get("models"):
        log(f"错误：清单文件缺失或损坏: {MANIFEST_PATH}")
        sys.exit(1)
    return data


# ---------------------------------------------------------------------------
# Ollama
# ---------------------------------------------------------------------------
def find_ollama() -> str | None:
    settings = read_json(SETTINGS_PATH, {}) or {}
    cands = [
        (settings.get("ollama") or {}).get("exe") or "",
        str(OLLAMA_DEFAULT),
        shutil.which("ollama") or "",
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\Ollama\ollama.exe"),
        r"D:\Ollama_Models\runtime\ollama-windows-amd64\ollama.exe",
    ]
    for c in cands:
        if c and Path(c).exists():
            return str(Path(c))
    return None


def ollama_version(exe: str) -> str | None:
    try:
        r = subprocess.run([exe, "--version"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=20)
        out = (r.stdout or "") + (r.stderr or "")
        m = re.search(r"(\d+\.\d+\.\d+)", out)
        return m.group(1) if m else None
    except Exception:
        return None


def server_alive(host: str = "http://127.0.0.1:11434") -> bool:
    try:
        import requests
        return requests.get(f"{host}/api/version", timeout=3).status_code == 200
    except Exception:
        return False


def models_dir() -> Path | None:
    settings = read_json(SETTINGS_PATH, {}) or {}
    d = (settings.get("ollama") or {}).get("models_dir") or ""
    return Path(d) if d.strip() else None


def ensure_server(exe: str) -> bool:
    if server_alive():
        return True
    log("启动 Ollama 服务 …")
    kwargs = {"creationflags": 0x08000000} if os.name == "nt" else {}
    env = os.environ.copy()
    md = models_dir()
    if md:
        md.mkdir(parents=True, exist_ok=True)
        env["OLLAMA_MODELS"] = str(md)
    logf = open(ROOT / ".logs" / "ollama-serve.log", "a", encoding="utf-8", errors="replace")
    subprocess.Popen([exe, "serve"], stdout=logf, stderr=logf, env=env, **kwargs)
    for _ in range(40):
        time.sleep(0.8)
        if server_alive():
            log("Ollama 服务已就绪")
            return True
    return False


def install_ollama(man: dict) -> str | None:
    spec = man.get("ollama_runtime") or {}
    url, size, sha = spec.get("url"), spec.get("size"), spec.get("sha256")
    extract_to = Path(spec.get("extract_to") or r"D:\Ollama_Models\runtime")
    if not url:
        log("清单中没有 Ollama 运行时下载地址")
        return None
    log("未检测到 Ollama，准备下载运行时 …")
    zip_path = DOWNLOADS / "ollama-windows-amd64.zip"
    from tools.download_gguf import download
    if not download(url, zip_path, chunks=4, sha256=sha,
                    force=("--force" in sys.argv)):
        return None
    log(f"解压到 {extract_to} …")
    extract_to.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(extract_to)
    exe = None
    for p in extract_to.rglob("ollama.exe"):
        exe = p
        break
    if not exe:
        log("解压后未找到 ollama.exe")
        return None
    log(f"Ollama 已安装: {exe}")
    settings = read_json(SETTINGS_PATH, {}) or {}
    settings.setdefault("ollama", {})["exe"] = str(exe)
    write_json(SETTINGS_PATH, settings)
    return str(exe)


# ---------------------------------------------------------------------------
# 模型导入与检查
# ---------------------------------------------------------------------------
def ollama_list(exe: str) -> list[str]:
    try:
        r = subprocess.run([exe, "list"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=30)
        lines = (r.stdout or "").splitlines()[1:]
        return [l.split()[0] for l in lines if l.strip()]
    except Exception:
        return []


def model_present(exe: str, name: str) -> bool:
    names = set(ollama_list(exe))
    if name in names:
        return True
    if ":" not in name and f"{name}:latest" in names:
        return True
    return False


def import_model(exe: str, gguf: Path, model_name: str, alias: str, num_ctx: int) -> bool:
    template = (
        "{{- if .System }}<|im_start|>system\n{{ .System }}<|im_end|>\n{{ end }}"
        "{{- range .Messages }}<|im_start|>{{ .Role }}\n{{ .Content }}<|im_end|>\n{{ end }}"
        "<|im_start|>assistant\n"
    )
    modelfile = (
        f"FROM {str(gguf.resolve()).replace(chr(92), '/')}\n"
        f'TEMPLATE """{template}"""\n'
        'PARAMETER stop "<|im_end|>"\n'
        f"PARAMETER num_ctx {num_ctx}\n"
        "PARAMETER temperature 0.2\n"
        "PARAMETER repeat_penalty 1.05\n"
    )
    mf = DOWNLOADS / f"Modelfile.{alias}"
    mf.parent.mkdir(parents=True, exist_ok=True)
    mf.write_text(modelfile, encoding="utf-8")
    log(f"导入模型 {alias}（4.7GB 级文件，首次 1-3 分钟）…")
    t0 = time.time()
    rc = subprocess.call([exe, "create", alias, "-f", str(mf)])
    if rc != 0:
        log(f"ollama create 失败（退出码 {rc}）")
        return False
    log(f"导入完成，用时 {time.time()-t0:.1f}s")
    if model_name != alias:
        rc = subprocess.call([exe, "cp", alias, model_name])
        if rc != 0:
            log(f"ollama cp 到 {model_name} 失败（退出码 {rc}），模型已作为 {alias} 存在")
    return True


def verify(exe: str, name: str, skip: bool = False) -> bool:
    if skip:
        log("跳过冒烟验证")
        return True
    try:
        import requests
    except Exception:
        log("缺少 requests，跳过验证")
        return True
    log(f"冒烟验证 {name}（生成一段 Verilog）…")
    t0 = time.time()
    try:
        r = requests.post("http://127.0.0.1:11434/api/chat", json={
            "model": name, "stream": False, "think": False,
            "messages": [{"role": "user",
                          "content": "用 Verilog 写一个 2 选 1 数据选择器，模块名 mux2，只输出代码块。"}],
            "options": {"num_predict": 400, "temperature": 0.2},
        }, timeout=600)
        text = (r.json().get("message") or {}).get("content", "")
    except Exception as e:
        log(f"⚠ 验证请求失败: {e}（模型已安装，可稍后手动测试）")
        return True
    dt = time.time() - t0
    low = text.lower()
    good = "module" in low and "endmodule" in low
    if good:
        log(f"✔ 模型回复 {len(text)} 字符，{dt:.1f}s，包含 module/endmodule")
    else:
        log(f"⚠ 模型回复 {len(text)} 字符（{dt:.1f}s），未检测到完整 module/endmodule；"
            f"模型已安装，功能可用但输出格式一般，建议实际使用观察")
        log(f"  回复片段: {text.strip()[:160]}")
    return True


# ---------------------------------------------------------------------------
def _writable(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".write_probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True
    except Exception:
        return False


def install_one(exe: str, key: str, spec: dict, force: bool, skip_verify: bool) -> bool:
    name = spec["model"]
    alias = spec.get("alias") or name
    log("")
    log(f"===== {key} · {spec.get('desc', '')} =====")
    log(f"模型名: {name}  (别名 {alias})")
    if model_present(exe, name) and not force:
        log(f"✔ 本地已有模型 {name}，跳过下载/导入")
        return verify(exe, name, skip_verify)

    spec_gguf = spec.get("gguf")
    gguf = Path(spec_gguf or (DOWNLOADS / f"{key}.gguf"))
    if spec_gguf and not _writable(gguf.parent):
        log(f"⚠ 目录不可写，改存到项目内: {DOWNLOADS}")
        gguf = DOWNLOADS / Path(spec_gguf).name
    url = spec.get("url")
    if not gguf.exists() or force:
        if not url:
            log("✘ 清单缺少下载 URL")
            return False
        from tools.download_gguf import download
        ok = download(url, gguf, chunks=8, sha256=spec.get("sha256"), force=force)
        if not ok:
            return False
    else:
        log(f"GGUF 已存在: {gguf}（SHA256 校验中…）")
        from tools.download_gguf import _sha256_file
        sha = spec.get("sha256")
        if sha and _sha256_file(gguf).lower() != sha.lower():
            log("✘ SHA256 不匹配，重新下载")
            from tools.download_gguf import download
            if not download(url, gguf, chunks=8, sha256=sha, force=True):
                return False
        else:
            log("✔ GGUF 校验通过")

    if not ensure_server(exe):
        log("✘ Ollama 服务启动失败")
        return False
    # 磁盘空间检查（导入会复制一份 blob）
    try:
        import shutil as _sh
        need = gguf.stat().st_size * 1.4
        target = models_dir() or Path.home() / ".ollama" / "models"
        free = _sh.disk_usage(str(target)).free
        if free < need:
            log(f"⚠ 模型目录剩余空间不足：{target} 剩余 {free/1e9:.1f}GB，建议 ≥{need/1e9:.1f}GB")
            log("  可在 config/settings.json → ollama.models_dir 指到空间更大的盘后重试")
            return False
    except Exception:
        pass
    if not import_model(exe, gguf, name, alias, int(spec.get("num_ctx", 8192))):
        return False
    return verify(exe, name, skip_verify)


def do_check(man: dict, exe: str | None) -> int:
    log("========== 环境检查 ==========")
    log(f"Python: {sys.version.split()[0]}")
    try:
        import prompt_toolkit
        log(f"prompt_toolkit: {prompt_toolkit.__version__} ✔")
    except Exception:
        log("prompt_toolkit: ✘ 缺失（pip install prompt_toolkit）")
    try:
        import matplotlib
        log(f"matplotlib: {matplotlib.__version__} ✔")
    except Exception:
        log("matplotlib: ✘ 缺失（影响波形渲染；pip install matplotlib）")
    pdf_ok = (ROOT / "vendor" / "pylibs" / "pymupdf").exists()
    log(f"PyMuPDF(内置): {'✔' if pdf_ok else '✘ vendor/pylibs 缺失'}")
    if not exe:
        log("Ollama: ✘ 未检测到（运行本脚本会自动下载）")
        return 1
    log(f"Ollama: {exe}  版本 {ollama_version(exe) or '?'}")
    if not ensure_server(exe):
        log("Ollama 服务: ✘ 启动失败")
        return 1
    log("Ollama 服务: ✔ 运行中")
    names = ollama_list(exe)
    log(f"本地模型: {', '.join(names) or '无'}")
    for key, spec in man["models"].items():
        ok = model_present(exe, spec["model"])
        log(f"  {key:12s} {spec['model']:22s} {'✔ 已安装' if ok else '— 未安装'}")
    return 0


def main() -> int:
    man = manifest()
    model_keys = list(man["models"].keys())
    default_key = "coder7b"

    ap = argparse.ArgumentParser(description="数电 Agent 平台一键下载器")
    ap.add_argument("--model", default=default_key,
                    help=f"要安装的模型 key（{'/'.join(model_keys)}/all），默认 {default_key}")
    ap.add_argument("--list", action="store_true", help="列出可安装模型")
    ap.add_argument("--check", action="store_true", help="只检查环境，不下载")
    ap.add_argument("--ollama-only", action="store_true", help="只安装/检查 Ollama 运行时")
    ap.add_argument("--force", action="store_true", help="强制重新下载安装")
    ap.add_argument("--skip-verify", action="store_true", help="跳过冒烟验证")
    args = ap.parse_args()

    (ROOT / ".logs").mkdir(exist_ok=True)
    DOWNLOADS.mkdir(exist_ok=True)

    if args.list:
        log("可安装模型：")
        for k, s in man["models"].items():
            log(f"  {k:12s} {s['model']:22s} {s.get('desc','')}")
        log("本机已有模型（不下载，可手动导入）：")
        for k, s in man.get("local_models", {}).items():
            log(f"  {k:12s} {s.get('desc','')}")
        return 0

    exe = find_ollama()
    if args.check:
        return do_check(man, exe)

    log("========== 数电 Agent 平台 · 模型下载器 ==========")
    if not exe:
        exe = install_ollama(man)
        if not exe:
            log("✘ 无法安装 Ollama，请手动安装后重试：https://ollama.com/download")
            return 1
    else:
        log(f"检测到 Ollama: {exe}（{ollama_version(exe) or '?'}）")

    if args.ollama_only:
        log("✔ Ollama 运行时就绪")
        return 0

    keys = model_keys if args.model == "all" else [args.model]
    unknown = [k for k in keys if k not in man["models"]]
    if unknown:
        log(f"✘ 未知模型 key: {', '.join(unknown)}（可用: {', '.join(model_keys)}）")
        return 2
    if not ensure_server(exe):
        log("✘ Ollama 服务启动失败，请手动运行 ollama serve 后重试")
        return 1

    results = {}
    for k in keys:
        try:
            results[k] = install_one(exe, k, man["models"][k], args.force, args.skip_verify)
        except KeyboardInterrupt:
            log("\n已中断（模型下载支持断点续传，重跑即可继续）")
            return 130
        except Exception as e:
            log(f"✘ {k} 安装异常: {type(e).__name__}: {e}")
            results[k] = False

    log("")
    log("========== 结果 ==========")
    for k, ok in results.items():
        log(f"  {k:12s} {'✔ 成功' if ok else '✘ 失败'}")
    if all(results.values()):
        log("")
        log("全部完成！启动平台：python app.py   （或双击 start.bat）")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
