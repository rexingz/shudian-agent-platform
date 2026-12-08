#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pdf_extract.py —— 数电 Agent 平台的 PDF 文本 / Markdown / 页面图片提取器

用法（脚本位置：数电agent平台/skills/pdf-reader/scripts/pdf_extract.py）：

    python pdf_extract.py <pdf>                      # 全部页纯文本
    python pdf_extract.py <pdf> --pages 1-5          # 第 1~5 页
    python pdf_extract.py <pdf> --pages 1,3,7-9      # 指定页/页段
    python pdf_extract.py <pdf> --md                 # Markdown（pymupdf4llm 可用时）
    python pdf_extract.py <pdf> --json out.json      # 另存结构化 JSON
    python pdf_extract.py <pdf> --images outdir      # 页面导出 PNG
    python pdf_extract.py <pdf> --max-chars 4000     # 每页最多输出 N 字符

输出约定：
    - 纯文本/Markdown 时，每页前有分隔行：===== PAGE n =====（n 从 1 开始）
    - 文本写到 stdout，便于管道/模型直接消费；提示信息写 stderr
    - --json 文件结构：{"pages": [{"n": 1, "text": "..."}], "meta": {...}}

依赖：PyMuPDF（pymupdf / fitz）。若当前解释器找不到，会自动尝试
      C:\\Users\\user\\Documents\\deepseek-harness\\default-workspace\\.pylibs
      （也可用环境变量 PDF_PYLIBS 指定额外的库目录）。
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import sys
import traceback
from pathlib import Path

# ---------------------------------------------------------------------------
# 依赖探测：先正常 import，失败则把工作区 .pylibs 插到 sys.path 再试
# ---------------------------------------------------------------------------

DEFAULT_PYLIBS = r"C:\Users\user\Documents\deepseek-harness\default-workspace\.pylibs"
IMAGE_DPI = 150
PAGE_SEP = "===== PAGE {n} ====="
EMPTY_PAGE_TEXT = "[本页无可提取文本，可能是图片/扫描页]"
SCANNED_HINT = (
    "警告：所选页面几乎没有可提取文本（可能是扫描件或纯图片 PDF）。"
    "可先用 --images 导出页面 PNG，再用 OCR（如 PaddleOCR/Tesseract）识别；"
    "若只是个别页，可跳过该页。"
)


def _candidate_libdirs() -> list[Path]:
    """返回可能包含 PyMuPDF 的目录，按优先级排列。"""
    cands: list[Path] = []
    env = os.environ.get("PDF_PYLIBS", "")
    for item in env.split(os.pathsep):
        if item.strip():
            cands.append(Path(item.strip()))
    cands.append(Path(DEFAULT_PYLIBS))
    # 相对脚本位置推断：<workspace>/数电agent平台/skills/pdf-reader/scripts/
    here = Path(__file__).resolve()
    for parent in here.parents:
        cands.append(parent / ".pylibs")
        cands.append(parent / "vendor" / "pylibs")
    # 去重且保持顺序
    seen, out = set(), []
    for c in cands:
        key = str(c).lower()
        if key not in seen:
            seen.add(key)
            out.append(c)
    return out


def load_pymupdf():
    """返回 (module, 说明) 或抛出带可操作提示的 ImportError。"""
    try:
        return importlib.import_module("pymupdf"), "pymupdf"
    except ImportError:
        pass

    tried: list[str] = []
    for libdir in _candidate_libdirs():
        if not libdir.is_dir():
            tried.append(f"{libdir}（不存在）")
            continue
        sys.path.insert(0, str(libdir))
        for modname in ("pymupdf", "fitz"):
            try:
                return importlib.import_module(modname), modname
            except ImportError:
                continue
        tried.append(f"{libdir}（已加入 sys.path，但仍未找到 pymupdf/fitz）")
        sys.path.pop(0)

    raise ImportError(
        "无法导入 PyMuPDF。\n"
        "已尝试：\n  - 直接 import pymupdf / fitz\n"
        + "\n".join(f"  - {t}" for t in tried)
        + "\n可操作方案：\n"
        f"  1) 确认目录存在：{DEFAULT_PYLIBS}\n"
        "  2) 设置环境变量后重试：set PDF_PYLIBS=<包含 pymupdf 的目录>\n"
        "  3) 或在能联网的环境安装：python -m pip install pymupdf\n"
        "本平台环境已内置到 .pylibs，通常设置 PDF_PYLIBS 或使用默认路径即可。"
    )


def load_pymupdf4llm():
    """尝试导入 pymupdf4llm，失败返回 None（--md 自动降级）。"""
    for libdir in _candidate_libdirs():
        if libdir.is_dir() and str(libdir) not in sys.path:
            sys.path.insert(0, str(libdir))
    try:
        return importlib.import_module("pymupdf4llm")
    except ImportError:
        return None


# ---------------------------------------------------------------------------
# 参数解析
# ---------------------------------------------------------------------------


def parse_pages(spec: str, total: int) -> list[int]:
    """把 "1-5" / "1,3,7-9" / "4" / "2-" 解析为 1-based 页码列表（升序去重）。"""
    if not spec:
        return list(range(1, total + 1))
    pages: set[int] = set()
    for raw in spec.split(","):
        token = raw.strip()
        if not token:
            continue
        if "-" in token:
            lo_s, _, hi_s = token.partition("-")
            try:
                lo = int(lo_s) if lo_s.strip() else 1
                hi = int(hi_s) if hi_s.strip() else total
            except ValueError as exc:
                raise ValueError(f"无法解析页码范围 '{token}'（示例：--pages 1-5,8）") from exc
        else:
            try:
                lo = hi = int(token)
            except ValueError as exc:
                raise ValueError(f"无法解析页码 '{token}'（示例：--pages 1-5,8）") from exc
        if lo < 1 or hi < 1 or lo > total or hi > total or lo > hi:
            raise ValueError(
                f"页码超出范围：'{token}'（本文档共 {total} 页，页码从 1 开始）"
            )
        pages.update(range(lo, hi + 1))
    if not pages:
        raise ValueError("--pages 没有解析出任何页码")
    return sorted(pages)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="pdf_extract.py",
        description="从 PDF 提取文本 / Markdown / 页面图片（PyMuPDF，自动探测工作区 .pylibs）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例：\n"
            "  python pdf_extract.py report.pdf\n"
            "  python pdf_extract.py report.pdf --pages 1-3 --md\n"
            "  python pdf_extract.py report.pdf --pages 1,5-7 --json out.json --max-chars 4000\n"
            "  python pdf_extract.py scan.pdf --images pages_out\n"
        ),
    )
    p.add_argument("pdf", help="PDF 文件路径")
    p.add_argument(
        "--pages",
        default="",
        metavar="SPEC",
        help="页码范围，如 1-5 或 1,3,7-9（默认全部页）",
    )
    p.add_argument(
        "--md",
        action="store_true",
        help="输出 Markdown（优先用 pymupdf4llm，不可用时降级为纯文本块）",
    )
    p.add_argument(
        "--json",
        default="",
        metavar="OUT.json",
        help="另存结构化 JSON：{pages:[{n,text}], meta}",
    )
    p.add_argument(
        "--images",
        default="",
        metavar="OUTDIR",
        help="把所选页面导出为 PNG（150 DPI）到该目录",
    )
    p.add_argument(
        "--max-chars",
        type=int,
        default=0,
        metavar="N",
        help="每页最多输出 N 字符（0=不限制），超出部分截断并标注",
    )
    return p


# ---------------------------------------------------------------------------
# 输出与记录
# ---------------------------------------------------------------------------


def warn(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def safe_stdout() -> None:
    """Windows 控制台/重定向统一用 UTF-8，避免中文乱码。"""
    stream = getattr(sys.stdout, "reconfigure", None)
    if callable(stream):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass
    stream = getattr(sys.stderr, "reconfigure", None)
    if callable(stream):
        try:
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass


def truncate_text(text: str, limit: int) -> tuple[str, int]:
    """按字符数截断，返回 (新文本, 被截掉的字符数)。limit<=0 表示不限制。"""
    if limit <= 0 or len(text) <= limit:
        return text, 0
    cut = len(text) - limit
    return text[:limit] + f"\n...[已截断 {cut} 字符，原长 {len(text)} 字符]", cut


def emit_page_text(page_no: int, text: str) -> None:
    print(f"\n{PAGE_SEP.format(n=page_no)}")
    print(text if text.strip() else EMPTY_PAGE_TEXT)


# ---------------------------------------------------------------------------
# Markdown 降级渲染（pymupdf4llm 不可用时使用）
# ---------------------------------------------------------------------------


def fallback_page_markdown(page) -> str:
    """pymupdf4llm 不可用时的降级：原文放进 ```text 代码块。

    保留 PDF 原始行结构（表格逐行可读），比强行拼段落/猜标题更可靠。
    本环境 pymupdf4llm 依赖的 tabulate/onnxruntime 未安装，无法做语义化还原。
    """
    try:
        raw = (page.get_text("text") or "").strip()
    except Exception:
        raw = ""
    if not raw:
        return EMPTY_PAGE_TEXT
    return "```text\n" + raw + "\n```"


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------


def _resolve_pdf_arg(raw: str) -> Path | None:
    """鲁棒解析 PDF 路径：引号/空格/目录/模糊搜索。"""
    s = (raw or "").strip().strip('"').strip("'")
    p = Path(os.path.expandvars(os.path.expanduser(s)))
    if p.exists() and p.is_file():
        return p
    if p.exists() and p.is_dir():
        pdfs = sorted([x for x in p.iterdir() if x.is_file() and x.suffix.lower() == ".pdf"],
                      key=lambda x: x.stat().st_mtime, reverse=True)
        if pdfs:
            warn(f"提示：{p} 是目录，已自动选择最新的 PDF：{pdfs[0].name}")
            return pdfs[0]
        return None
    # 尝试补 .pdf
    if p.suffix.lower() != ".pdf":
        q = p.with_suffix(".pdf")
        if q.exists():
            return q
    # 模糊搜索（按文件名忽略大小写/空格）
    name = p.name.lower().replace(" ", "")
    roots = [Path.cwd()]
    here = Path(__file__).resolve()
    roots += list(here.parents[:4])
    for sub in ("Desktop", "Downloads", "Documents"):
        roots.append(Path(os.path.expandvars(r"%USERPROFILE%")) / sub)
    for root in roots:
        try:
            if not root.exists():
                continue
            for dirpath, dirnames, filenames in os.walk(root):
                if len(Path(dirpath).relative_to(root).parts) > 3:
                    dirnames[:] = []
                    continue
                for fn in filenames:
                    if fn.lower().replace(" ", "") == name:
                        hit = Path(dirpath) / fn
                        warn(f"提示：按文件名匹配到：{hit}")
                        return hit
        except Exception:
            continue
    return None


def main(argv: list[str] | None = None) -> int:
    safe_stdout()
    args = build_parser().parse_args(argv)

    pdf_path = _resolve_pdf_arg(args.pdf)
    if pdf_path is None:
        warn(f"错误：找不到 PDF 文件：{args.pdf}")
        warn("提示：路径含空格/中文时用引号包住；也可以直接传目录（自动选最新 PDF）。")
        return 2
    if pdf_path.suffix.lower() != ".pdf":
        warn(f"警告：文件扩展名不是 .pdf（仍尝试按 PDF 解析）：{pdf_path.name}")

    try:
        pymupdf, modname = load_pymupdf()
    except ImportError as exc:
        warn(str(exc))
        return 2

    try:
        doc = pymupdf.open(str(pdf_path))
    except Exception as exc:  # pymupdf 的异常类型随版本变化，统一友好提示
        warn(f"错误：无法打开 PDF（文件损坏或格式不支持）：{exc}")
        return 1

    try:
        if getattr(doc, "needs_pass", False):
            warn("错误：PDF 已加密，需要密码。请先解密后再提取。")
            return 2

        total = doc.page_count
        if total <= 0:
            warn("错误：PDF 没有任何页面。")
            return 1

        try:
            selected = parse_pages(args.pages, total)
        except ValueError as exc:
            warn(f"错误：{exc}")
            return 2

        if args.max_chars < 0:
            warn("错误：--max-chars 不能为负数（0 表示不限制）。")
            return 2

        # ---- 逐页取文本 ----
        plain_texts: dict[int, str] = {}
        for page_no in selected:
            page = doc[page_no - 1]
            try:
                raw = page.get_text("text") or ""
            except Exception as exc:
                warn(f"警告：第 {page_no} 页文本提取失败：{exc}")
                raw = ""
            plain_texts[page_no] = raw.replace("\r\n", "\n").replace("\r", "\n").strip()

        total_chars = sum(len(t) for t in plain_texts.values())
        if total_chars < 20 * len(selected):
            warn(SCANNED_HINT)

        # ---- 可选：Markdown ----
        md_texts: dict[int, str] | None = None
        md_engine = ""
        if args.md:
            md_mod = load_pymupdf4llm()
            md_texts = {}
            if md_mod is not None:
                for page_no in selected:
                    try:
                        piece = md_mod.to_markdown(
                            doc, pages=[page_no - 1], show_progress=False
                        )
                        md_texts[page_no] = (piece or "").strip()
                    except TypeError:
                        # 老版本签名不支持 show_progress 时再试一次
                        try:
                            piece = md_mod.to_markdown(doc, pages=[page_no - 1])
                            md_texts[page_no] = (piece or "").strip()
                        except Exception as exc:
                            warn(f"警告：第 {page_no} 页 Markdown 转换失败，降级为内置渲染：{exc}")
                            md_texts[page_no] = fallback_page_markdown(doc[page_no - 1])
                    except Exception as exc:
                        warn(f"警告：第 {page_no} 页 Markdown 转换失败，降级为内置渲染：{exc}")
                        md_texts[page_no] = fallback_page_markdown(doc[page_no - 1])
                md_engine = "pymupdf4llm"
            else:
                for page_no in selected:
                    md_texts[page_no] = fallback_page_markdown(doc[page_no - 1])
                md_engine = "text-fence-fallback"
                warn(
                    "提示：pymupdf4llm 不可用，--md 降级为原文 ```text 代码块"
                    "（保留行结构，不做语义化标题/表格还原）。"
                )

        # ---- 可选：页面 PNG ----
        image_dir = Path(args.images) if args.images else None
        image_files: list[str] = []
        if image_dir is not None:
            try:
                image_dir.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                warn(f"错误：无法创建图片输出目录 {image_dir}：{exc}")
                return 2
            for page_no in selected:
                page = doc[page_no - 1]
                try:
                    pix = page.get_pixmap(dpi=IMAGE_DPI)
                    out_png = image_dir / f"page_{page_no:03d}.png"
                    pix.save(str(out_png))
                    image_files.append(str(out_png))
                except Exception as exc:
                    warn(f"警告：第 {page_no} 页导出 PNG 失败：{exc}")

        # ---- 组装 meta / pages ----
        metadata = doc.metadata or {}
        meta = {
            "file": str(pdf_path.resolve()),
            "file_name": pdf_path.name,
            "size_bytes": pdf_path.stat().st_size,
            "page_count": total,
            "selected_pages": selected,
            "format": "markdown" if md_texts is not None else "text",
            "md_engine": md_engine,
            "text_layer": "yes" if total_chars >= 20 * len(selected) else "no_or_sparse",
            "total_chars": total_chars,
            "max_chars": args.max_chars,
            "images": image_files,
            "images_dpi": IMAGE_DPI if image_dir is not None else None,
            "title": metadata.get("title", "") or "",
            "author": metadata.get("author", "") or "",
            "subject": metadata.get("subject", "") or "",
            "creator": metadata.get("creator", "") or "",
            "producer": metadata.get("producer", "") or "",
            "pymupdf_module": modname,
            "pymupdf_version": getattr(pymupdf, "version", None),
        }

        # ---- 输出正文（stdout）----
        if md_texts is not None:
            if not args.json:
                print(f"# {meta['title'] or pdf_path.stem}\n")
            for page_no in selected:
                text = md_texts[page_no] or EMPTY_PAGE_TEXT
                text, _ = truncate_text(text, args.max_chars)
                emit_page_text(page_no, text)
        else:
            for page_no in selected:
                text, _ = truncate_text(plain_texts[page_no], args.max_chars)
                emit_page_text(page_no, text)

        # ---- 可选：JSON 落盘 ----
        if args.json:
            out_path = Path(args.json)
            try:
                if out_path.parent and not out_path.parent.exists():
                    out_path.parent.mkdir(parents=True, exist_ok=True)
                pages_payload = []
                truncated_pages = 0
                for page_no in selected:
                    source = md_texts[page_no] if md_texts is not None else plain_texts[page_no]
                    if not (source or "").strip():
                        source = EMPTY_PAGE_TEXT
                    text, cut = truncate_text(source, args.max_chars)
                    if cut:
                        truncated_pages += 1
                    pages_payload.append({"n": page_no, "text": text})
                payload = {"pages": pages_payload, "meta": meta}
                out_path.write_text(
                    json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
                )
                if truncated_pages:
                    warn(f"提示：{truncated_pages} 页文本因 --max-chars 被截断。")
                warn(f"已写入 JSON：{out_path.resolve()}")
            except OSError as exc:
                warn(f"错误：无法写入 JSON 文件 {out_path}：{exc}")
                return 2

        warn(
            f"完成：{pdf_path.name} 共 {total} 页，输出 {len(selected)} 页，"
            f"{total_chars} 字符"
            + (f"，导出 {len(image_files)} 张 PNG 到 {image_dir}" if image_dir else "")
        )
        return 0

    except BrokenPipeError:
        # 下游提前关闭管道（如 | head / Select-Object -First）时安静退出
        try:
            sys.stdout.close()
        except Exception:
            pass
        return 0
    except Exception:  # 兜底：打印可读堆栈，避免 TUI 只看到空白
        warn("错误：提取过程中出现未预期异常：\n" + traceback.format_exc())
        return 1
    finally:
        try:
            doc.close()
        except Exception:
            pass


if __name__ == "__main__":
    sys.exit(main())
