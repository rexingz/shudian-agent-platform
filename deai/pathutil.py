# -*- coding: utf-8 -*-
"""路径与自然语言参数解析工具：让 /pdf、/agent 等命令对「引号/空格/中文/目录/尾巴指令」鲁棒。"""
from __future__ import annotations

import os
import re
from pathlib import Path

CJK_TRAIL = "，。；;、）)】]】"


def expand(path: str) -> Path:
    s = path.strip().strip('"').strip("'")
    s = os.path.expandvars(s)
    s = os.path.expanduser(s)
    return Path(s)


def split_arg_path(rest: str) -> tuple[str, str]:
    """把「路径 + 后续指令」拆开。

    支持：
        "C:\\a b\\x.pdf" 读取并生成代码
        C:\\a\\x.pdf 读取
        C:\\a b\\x.pdf    （未加引号、路径含空格）
        ./相对路径.pdf
    """
    s = (rest or "").strip()
    if not s:
        return "", ""
    m = re.match(r'^["\'](.+?)["\']\s*(.*)$', s, re.S)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    first = s.split()[0] if s.split() else s
    if (re.match(r"^(?:[A-Za-z]:[\\/]|\\\\|/|~[/\\]|\.{1,2}[/\\])", s)
            or "/" in first or "\\" in first):
        parts = s.split()
        for n in range(len(parts), 0, -1):
            cand = " ".join(parts[:n]).strip()
            cand = cand.rstrip(CJK_TRAIL)
            if expand(cand).exists():
                return cand, " ".join(parts[n:]).strip()
        m2 = re.match(r"^(.*?\.(?:pdf|txt|md|v|sv|xlsx?|docx?))\s*(.*)$", s, re.I | re.S)
        if m2:
            return m2.group(1).strip(), m2.group(2).strip()
        return parts[0], " ".join(parts[1:]).strip()
    m3 = re.match(r"^(\S+)\s*(.*)$", s, re.S)
    if m3:
        return m3.group(1).strip(CJK_TRAIL), m3.group(2).strip()
    return s, ""


def _walk_match(root: Path, target_name: str, max_depth: int = 3, limit: int = 20000) -> list[Path]:
    hits: list[Path] = []
    if not root.exists():
        return hits
    root = root.resolve()
    norm = target_name.lower().replace(" ", "")
    count = 0
    for dirpath, dirnames, filenames in os.walk(root):
        depth = len(Path(dirpath).relative_to(root).parts)
        if depth >= max_depth:
            dirnames[:] = []
        for fn in filenames:
            count += 1
            if count > limit:
                return hits
            if fn.lower().replace(" ", "") == norm:
                hits.append(Path(dirpath) / fn)
    return hits


def resolve_file(path_str: str, suffix: str = ".pdf", search_roots: list[Path] | None = None,
                 allow_dir: bool = True) -> tuple[Path | None, list[str]]:
    """解析用户给的文件路径；支持目录（自动选唯一 PDF）、模糊搜索。

    返回 (找到的路径, 已搜索位置列表)。
    """
    searched: list[str] = []
    if not path_str:
        return None, searched
    p = expand(path_str)
    candidates = [p]
    if p.suffix.lower() != suffix:
        candidates.append(p.with_suffix(suffix))
    for c in candidates:
        try:
            if c.exists():
                if c.is_dir() and allow_dir:
                    pdfs = sorted([x for x in c.iterdir()
                                   if x.is_file() and x.suffix.lower() == suffix])
                    if len(pdfs) == 1:
                        return pdfs[0], searched
                    if len(pdfs) > 1:
                        # 选与目录名/最后一个修改的；给出提示由调用方展示
                        pdfs.sort(key=lambda x: x.stat().st_mtime, reverse=True)
                        return pdfs[0], [f"目录内有 {len(pdfs)} 个 {suffix} 文件，已选最新的: {pdfs[0].name}"]
                if c.is_file():
                    return c, searched
        except Exception:
            continue
    # 模糊搜索
    roots = search_roots or []
    name = p.name if p.name and p.name != "." else path_str
    for r in roots:
        searched.append(str(r))
        hits = _walk_match(Path(r), name)
        if hits:
            return sorted(hits, key=lambda x: x.stat().st_mtime, reverse=True)[0], searched
    return None, searched


def _home() -> Path:
    """用户主目录（Windows 优先 USERPROFILE，跨平台回退 Path.home()）。"""
    env = os.environ.get("USERPROFILE")
    if env:
        try:
            return Path(os.path.expandvars(env))
        except Exception:
            pass
    return Path.home()


def detect_output_dir(text: str) -> Path | None:
    """从自然语言里识别输出目录：桌面 / 盘符路径。"""
    if not text:
        return None
    if re.search(r"(桌面|desktop)", text, re.I):
        try:
            return _home() / "Desktop"
        except Exception:
            return None
    m = re.search(r"([A-Za-z]:[\\/][^\s，。；;、）)】\]\"']*)", text)
    if m:
        cand = m.group(1).rstrip(".。，,;；")
        try:
            p = Path(cand)
            # 若给的是文件前缀则取父目录；若不是目录，尝试当目录补全
            if p.suffix and not p.is_dir():
                p = p.parent
            return p
        except Exception:
            return None
    # 相对目录：放在/保存到 xxx/yyy 或 xxx\yyy
    m2 = re.search(r"(?:放在|放到|保存到|生成到|写到|存到|输出到)\s*[\"']?([^\s\"'，。；;]+)[\"']?", text)
    if m2:
        cand = m2.group(1).rstrip("，。；;")
        if "/" in cand or "\\" in cand or cand.endswith(("目录", "文件夹")):
            try:
                p = Path(cand)
                if not p.is_absolute():
                    p = Path.cwd() / p
                return p
            except Exception:
                return None
    return None


def default_search_roots(project_root: Path) -> list[Path]:
    roots = [Path.cwd(), project_root, project_root / "workspace"]
    for sub in ("Desktop", "Downloads", "Documents"):
        roots.append(_home() / sub)
    seen, out = set(), []
    for r in roots:
        try:
            key = str(r.resolve()).lower()
        except Exception:
            key = str(r).lower()
        if key not in seen and r.exists():
            seen.add(key)
            out.append(r)
    return out
