# -*- coding: utf-8 -*-
"""下载公开 RTL 数据集（均 MIT 许可）到 training/data/external_raw/。

- VerilogEval v2 spec→RTL（156 题；HF 镜像；MIT）：https://huggingface.co/datasets/dakies/nvlabs-verilogeval-v2-spec-to-rtl
- RTLLM v2.0（50 题；GitHub；MIT）：https://github.com/hkust-zhiyao/RTLLM

用法：
  python training/fetch_external.py
网络受限时可在浏览器手动下载同名文件放进 external_raw/ 再运行 build_expanded.py。
"""
import argparse
import sys
import zipfile
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
VE_URL = "https://hf-mirror.com/datasets/dakies/nvlabs-verilogeval-v2-spec-to-rtl/resolve/main/data/test-00000-of-00001.parquet"
VE_README = "https://hf-mirror.com/datasets/dakies/nvlabs-verilogeval-v2-spec-to-rtl/resolve/main/README.md"
RTLLM_URL = "https://codeload.github.com/hkust-zhiyao/RTLLM/zip/refs/heads/main"


def fetch(url: str, dst: Path, timeout: int = 180) -> None:
    if dst.exists() and dst.stat().st_size > 0:
        print(f"[skip] {dst.name} ({dst.stat().st_size} bytes)")
        return
    print(f"[get ] {url}")
    r = requests.get(url, timeout=timeout, headers={"User-Agent": "shudian-training"})
    r.raise_for_status()
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(r.content)
    print(f"[ok  ] {dst.name} ({len(r.content)} bytes)")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw-dir", default=str(ROOT / "training" / "data" / "external_raw"))
    args = ap.parse_args()
    raw = Path(args.raw_dir)
    raw.mkdir(parents=True, exist_ok=True)
    fetch(VE_URL, raw / "verilogeval_v2.parquet")
    fetch(VE_README, raw / "verilogeval_v2_README.md")
    zpath = raw / "rtllm.zip"
    fetch(RTLLM_URL, zpath)
    rdir = raw / "rtllm"
    if not (rdir / "RTLLM-main").exists():
        with zipfile.ZipFile(zpath) as z:
            z.extractall(rdir)
        print("[ok  ] extracted rtllm.zip")
    lic = rdir / "RTLLM-main" / "LICENSE"
    if lic.exists():
        print("[info] RTLLM license:", lic.read_text(encoding="utf-8", errors="ignore").splitlines()[0])
    print("done. now run: python training/build_expanded.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
