# -*- coding: utf-8 -*-
"""PDF 读取：优先使用项目内 PyMuPDF（.pylibs），无依赖时给出可操作提示。"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

_PYMUPDF = None
_PYMUPDF_ERR = ""


def _ensure_pymupdf(libs_dir: str | None = None) -> bool:
    global _PYMUPDF, _PYMUPDF_ERR
    if _PYMUPDF is not None:
        return True
    try:
        import pymupdf  # type: ignore
        _PYMUPDF = pymupdf
        return True
    except Exception:
        pass
    try:
        import fitz  # type: ignore
        _PYMUPDF = fitz
        return True
    except Exception as e:
        _PYMUPDF_ERR = str(e)
    if libs_dir:
        p = Path(libs_dir)
        if p.is_dir():
            sys.path.insert(0, str(p))
            try:
                import pymupdf  # type: ignore
                _PYMUPDF = pymupdf
                return True
            except Exception:
                try:
                    import fitz  # type: ignore
                    _PYMUPDF = fitz
                    return True
                except Exception as e:
                    _PYMUPDF_ERR = str(e)
    return False


def parse_pages(spec: str | None, total: int) -> list[int]:
    """'1-5,8,10-' -> [1,2,3,4,5,8,10..total]，1-based。"""
    if not spec:
        return list(range(1, total + 1))
    pages: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        m = re.match(r"^(\d+)\s*-\s*(\d*)$", part)
        if m:
            a = int(m.group(1))
            b = int(m.group(2)) if m.group(2) else total
            for p in range(max(1, a), min(total, b) + 1):
                pages.add(p)
        elif part.isdigit():
            pages.add(int(part))
    return [p for p in sorted(pages) if 1 <= p <= total]


def open_pdf(path: str, libs_dir: str | None = None):
    if not _ensure_pymupdf(libs_dir):
        raise RuntimeError(
            "缺少 PyMuPDF，无法读取 PDF。请先安装：pip install pymupdf\n"
            f"（也可把 PyMuPDF 放到 .pylibs/ 或 vendor/pylibs/ 目录，并在 config/settings.json "
            f"的 paths.pdf_libs 指向它）\n原始错误: {_PYMUPDF_ERR}"
        )
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"PDF 不存在: {p}")
    return _PYMUPDF.open(str(p))


def extract(path: str, pages: str | None = None, libs_dir: str | None = None,
            max_chars_per_page: int = 20000) -> dict:
    doc = open_pdf(path, libs_dir)
    total = doc.page_count
    want = parse_pages(pages, total)
    out = {"file": str(Path(path).resolve()), "total_pages": total,
           "pages": [], "title": (doc.metadata or {}).get("title", "")}
    for n in want:
        page = doc.load_page(n - 1)
        try:
            text = page.get_text("text")
        except Exception:
            text = ""
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
        out["pages"].append({"n": n, "text": text[:max_chars_per_page],
                             "chars": len(text)})
    out["empty"] = all(not pg["text"] for pg in out["pages"])
    doc.close()
    return out


def to_markdown(extract_result: dict) -> str:
    lines = [f"# {Path(extract_result['file']).stem}", ""]
    for pg in extract_result["pages"]:
        lines.append(f"\n===== PAGE {pg['n']} =====")
        lines.append(pg["text"])
    return "\n".join(lines)


def render_pages(path: str, outdir: str, pages: str | None = None,
                 libs_dir: str | None = None, dpi: int = 144) -> list[str]:
    doc = open_pdf(path, libs_dir)
    total = doc.page_count
    want = parse_pages(pages, total)
    outdir_p = Path(outdir)
    outdir_p.mkdir(parents=True, exist_ok=True)
    results = []
    for n in want:
        page = doc.load_page(n - 1)
        pix = page.get_pixmap(dpi=dpi)
        out = outdir_p / f"page-{n:03d}.png"
        pix.save(str(out))
        results.append(str(out))
    doc.close()
    return results


def pages_text(result: dict, max_chars: int = 20000) -> str:
    parts = []
    for pg in result["pages"]:
        parts.append(f"===== PAGE {pg['n']} =====\n{pg['text']}")
    text = "\n".join(parts)
    return text[:max_chars]
