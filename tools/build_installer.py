# -*- coding: utf-8 -*-
"""构建「数电 Agent 平台 · 全链条安装器」分发包。

产物:
    dist/数电Agent平台-安装器-v1.0/
    dist/数电Agent平台-安装器-v1.0.zip

用法: python tools/build_installer.py
"""
from __future__ import annotations

import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
VERSION = "1.0"
NAME = f"数电Agent平台-安装器-v{VERSION}"

EXCLUDE_DIRS = {
    "workspace", "sessions", ".logs", ".downloads", "dist", "__pycache__",
    ".git", ".idea", ".vscode",
}
EXCLUDE_FILES = {".DS_Store", "Thumbs.db", "*.pyc"}
COPY_AGENT_ITEMS = [
    "app.py", "start.bat", "下载模型.bat", "README.md", "deai", "config",
    "skills", "tools", "tests", "docs", "vendor", "installer",
]


def copy_agent(dst: Path) -> None:
    (dst / "agent").mkdir(parents=True, exist_ok=True)
    for item in COPY_AGENT_ITEMS:
        src = ROOT / item
        if not src.exists():
            print(f"  ! 跳过不存在: {item}")
            continue
        target = dst / "agent" / item
        if src.is_dir():
            shutil.copytree(src, target,
                            ignore=shutil.ignore_patterns(*EXCLUDE_DIRS, *EXCLUDE_FILES))
        else:
            shutil.copy2(src, target)
    # 空目录占位
    for d in ("sessions", "workspace/projects", "workspace/outputs", ".logs"):
        (dst / "agent" / d).mkdir(parents=True, exist_ok=True)


def build() -> Path:
    out_dir = DIST / NAME
    shutil.rmtree(out_dir, ignore_errors=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    shutil.copy2(ROOT / "安装.bat", out_dir / "安装.bat")
    (out_dir / "installer").mkdir(exist_ok=True)
    shutil.copy2(ROOT / "installer" / "bootstrap.py", out_dir / "installer" / "bootstrap.py")
    shutil.copy2(ROOT / "installer" / "README-安装说明.txt",
                 out_dir / "installer" / "README-安装说明.txt")
    (out_dir / "VERSION.txt").write_text(
        f"数电Agent平台 全链条安装器 v{VERSION}\n"
        f"包含: Agent 本体 + Ollama 自动安装 + 模型下载 + 环境探测 + 自检\n",
        encoding="utf-8")

    print("复制 Agent 本体 …")
    copy_agent(out_dir)

    zip_path = DIST / f"{NAME}.zip"
    if zip_path.exists():
        zip_path.unlink()
    print("打包 zip …")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for p in out_dir.rglob("*"):
            if p.is_file():
                z.write(p, p.relative_to(out_dir.parent))
    size = zip_path.stat().st_size / 2**20
    print(f"✔ 完成: {zip_path}  ({size:.1f} MB)")
    print(f"✔ 目录: {out_dir}")
    return zip_path


if __name__ == "__main__":
    sys.exit(0 if build() else 1)
