# -*- coding: utf-8 -*-
"""代码审查 / 语法检查（/check 命令与 app.py --review）。

功能：
1. 读取指定路径的代码（单个 .v/.sv 文件，或一个工程目录）；
2. 多级检查：静态 lint → ModelSim `vlog` 仅编译（语法）→ Quartus Analysis & Synthesis（map）；
3. 给出修改意见：确定性规则（把编译器/静态检查问题映射成具体改法）+ 可选 AI 审查；
4. 自动修改：备份原文件 → 把错误与意见交给模型修复 → 落盘 → 重新检查（最多 2 轮）。

设计：尽量不依赖 TUI，便于单元测试；EDA/Ollama 不可用时自动降级（仅静态检查/仅规则建议）。
"""
from __future__ import annotations

import os
import re
import shutil
import tempfile
import time
from pathlib import Path

from . import eda
from . import edit as edit_mod
from . import pathutil
from . import prompt as prompt_mod
from .agent import detect_top_from_files, parse_file_bundle

CODE_SUFFIXES = (".v", ".sv")
SKIP_DIRS = {"db", "incremental_db", "output_files", "work", ".eda_work", "_backups",
             "_archive", "__pycache__", ".git", ".vscode"}
GENERIC_TOKENS = {
    "检查", "检测", "排查", "审查", "审阅", "review", "lint", "语法", "语法检查", "编译",
    "综合", "错误", "问题", "文件", "代码", "工程", "项目", "模块", "这个", "该", "当前",
    "我的", "一下", "看看", "看一下", "查一下", "是否正确", "对不对", "有没有", "哪里",
    "帮我", "请", "麻烦", "以及", "和", "的", "verilog", "v", "sv", "对不对", "能编译吗",
}
MAX_FILES_DEFAULT = 60


# ---------------------------------------------------------------------------
# 意图识别 & 路径解析
# ---------------------------------------------------------------------------

_REVIEW_ACTION_RE = re.compile(
    r"(检查|检测|排查|审查|审阅|查一下|看一下|看看|review|lint|语法检查|纠错|找错|查错)",
    re.I)
_REVIEW_TOPIC_RE = re.compile(
    r"(语法|编译|综合|错误|问题|对不对|正确|能否编译|能不能编译|verilog|\.v\b|\.sv\b|"
    r"模块|代码|文件|工程|项目)", re.I)
_LEAD_RE = re.compile(
    r"^\s*(?:请|帮我|帮忙|麻烦|你)?\s*(?:检查|检测|排查|审查|审阅|查一下|看一下|看看|"
    r"review|lint|语法检查|纠错|找错|查错)\s*(?:一下)?\s*", re.I)
_PATH_TOKEN_RE = re.compile(
    r"""(?:"([^"\n]{2,240})"|“([^”\n]{2,240})”|'([^'\n]{2,240})'|"""
    r"""([A-Za-z]:[\\/][^\s"'，。；,;：]+))""")


def _strip_leading(text: str) -> str:
    s = (text or "").strip()
    prev = None
    while prev != s:
        prev = s
        s = _LEAD_RE.sub("", s, count=1).strip()
        s = re.sub(r"^一下\s*", "", s).strip()
    return s


def _clean_token(s: str) -> str:
    s = (s or "").strip().strip('"\'“”`')
    s = re.sub(r"[，。；,;：:）)】\]]+$", "", s).strip()
    s = re.sub(
        r"(?:的)?(?:语法|编译|综合|错误|问题|是否正确|对不对|有没有.*|哪里.*|怎么.*|是否.*)$",
        "", s).strip()
    return os.path.expandvars(os.path.expanduser(s))


def _dedupe_roots(roots, current=None) -> list[Path]:
    out: list[Path] = []
    seen: set[str] = set()
    cands = list(roots or [])
    if current is not None:
        cands += [Path(current), Path(current).parent]
    cands += [Path.cwd()]
    for r in cands:
        if not r:
            continue
        try:
            p = Path(r)
            key = str(p.resolve()).lower()
        except OSError:
            key = str(r).lower()
        if key not in seen:
            seen.add(key)
            out.append(Path(r))
    return out


def search_roots(cfg, current=None) -> list[Path]:
    """默认搜索根：工程目录 → examples → cwd/桌面/下载/文档。"""
    roots: list[Path] = []
    if cfg is not None:
        try:
            roots += [Path(cfg.projects_dir), Path(cfg.root) / "examples"]
        except Exception:
            pass
    try:
        roots += pathutil.default_search_roots(Path(cfg.root)) if cfg is not None else []
    except Exception:
        pass
    if current is not None:
        roots += [Path(current), Path(current).parent]
    return _dedupe_roots(roots)


def looks_like_review_request(text: str, current=None, roots=()) -> bool:
    """是否像「检查代码/语法」请求。"""
    t = text or ""
    if not _REVIEW_ACTION_RE.search(t):
        return False
    if _REVIEW_TOPIC_RE.search(t) or _PATH_TOKEN_RE.search(t):
        return True
    return resolve_target(t, current, roots) is not None


def _try_path(raw: str, cur: Path | None, roots: list[Path]) -> Path | None:
    raw = _clean_token(raw)
    if not raw:
        return None
    p = pathutil.expand(raw)
    if p.is_absolute():
        tries = [p]
    else:
        tries = [Path.cwd() / p]
        if cur is not None:
            tries += [cur / p, cur.parent / p]
        tries += [r / p for r in roots]
    for t in tries:
        cands = [t]
        if t.suffix == "":
            cands += [t.with_suffix(".v"), t.with_suffix(".sv")]
        for c in cands:
            try:
                if c.exists():
                    return c.resolve()
            except OSError:
                continue
    return None


def _find_named(name: str, roots: list[Path], max_depth: int = 2) -> Path | None:
    name = (name or "").strip().strip('"\'“”')
    if not name or name in GENERIC_TOKENS:
        return None
    low = name.lower()
    variants = {low, low + ".v", low + ".sv"}
    for root in roots:
        try:
            r = Path(root)
            if not r.exists():
                continue
            for cand in (r / name, r / (name + ".v"), r / (name + ".sv")):
                try:
                    if cand.exists():
                        return cand.resolve()
                except OSError:
                    pass
            for dirpath, dirnames, filenames in os.walk(r):
                rel = Path(dirpath).relative_to(r)
                depth = len(rel.parts)
                dirnames[:] = [d for d in dirnames
                               if d.lower() not in SKIP_DIRS and not d.startswith(".")]
                if depth >= max_depth:
                    dirnames[:] = []
                for d in dirnames:
                    if d.lower() == low:
                        return (Path(dirpath) / d).resolve()
                for fn in filenames:
                    if fn.lower() in variants:
                        return (Path(dirpath) / fn).resolve()
        except OSError:
            continue
    return None


def resolve_target(spec: str, current=None, roots=()) -> Path | None:
    """把用户给的路径/工程名/自然语言解析为文件或目录；找不到返回 None。"""
    spec = (spec or "").strip()
    cur = Path(current) if current else None
    rts = _dedupe_roots(roots, cur)
    if not spec:
        if cur is not None and cur.exists():
            return cur.resolve()
        return None

    stripped = _strip_leading(spec)
    # 1) 整串 / split_arg_path（支持带空格未加引号的路径）
    raw_cands = [stripped, spec]
    try:
        raw_cands.append(pathutil.split_arg_path(stripped)[0])
    except Exception:
        pass
    for raw in raw_cands:
        p = _try_path(raw, cur, rts)
        if p is not None:
            return p

    # 2) 引号 / 盘符路径 token
    for m in _PATH_TOKEN_RE.finditer(spec):
        raw = next(g for g in m.groups() if g)
        p = _try_path(raw, cur, rts)
        if p is not None:
            return p

    # 3) 目录/工程名/中文功能词（复用 /edit 的定位逻辑）
    try:
        t = edit_mod.resolve_target(spec, cur, rts)
    except Exception:
        t = None
    if t is not None:
        return Path(t).resolve()

    # 4) 文件名 / 工程名搜索
    name_cands: list[str] = []
    for raw in [stripped, pathutil.split_arg_path(stripped)[0] if stripped else ""]:
        raw = _clean_token(raw)
        if raw:
            name_cands.append(raw)
    for m in _PATH_TOKEN_RE.finditer(spec):
        raw = _clean_token(next(g for g in m.groups() if g))
        if raw:
            name_cands.append(raw)
    for tok in re.split(r"[\s，。；,;：:]+", stripped):
        tok = _clean_token(tok)
        if tok and tok.lower() not in GENERIC_TOKENS and len(tok) >= 2:
            name_cands.append(tok)
    seen: set[str] = set()
    for tok in name_cands:
        if tok.lower() in seen:
            continue
        seen.add(tok.lower())
        p = _find_named(tok, rts)
        if p is not None:
            return p
        stem = Path(tok).stem if Path(tok).suffix.lower() in CODE_SUFFIXES else tok
        if stem != tok:
            p = _find_named(stem, rts)
            if p is not None:
                return p

    # 5) 中文功能词（全加器/计数器/实验8…）
    low = spec.lower()
    for term, targets in edit_mod.PROJECT_HINTS.items():
        if term.lower() in low:
            for tn in targets:
                p = _find_named(tn, rts)
                if p is not None:
                    return p

    # 6) 泛指「当前/这个工程/代码」→ 当前工程目录（需确有代码，避免落到 projects 根目录）
    def _has_code(d: Path) -> bool:
        try:
            return d.is_file() or any(d.glob("*.v")) or any(d.glob("*.sv")) or any(d.glob("*.qpf"))
        except OSError:
            return False

    if cur is not None and cur.exists() and _has_code(cur):
        if (re.search(r"(当前|这个|该|本)(工程|项目|文件|代码|模块)", spec)
                or stripped.strip("，。；,;：: ") in ("代码", "文件", "工程", "项目", "当前", "这个",
                                                    "当前代码", "这个文件", "当前工程", "这个工程")):
            return cur.resolve()
    return None


def list_candidates(current=None, roots=(), limit: int = 8) -> list[str]:
    """找不到路径时给出候选（当前工程、examples、最近修改的 .v）。"""
    out: list[str] = []
    seen: set[str] = set()

    def add(p: Path) -> None:
        try:
            key = str(p.resolve()).lower()
        except OSError:
            key = str(p).lower()
        if key not in seen:
            seen.add(key)
            out.append(str(p))

    cur = Path(current) if current else None
    if cur is not None and cur.exists():
        add(cur)
    for r in roots or []:
        try:
            rp = Path(r)
            if not rp.exists():
                continue
            if rp.is_file():
                add(rp)
                continue
            if any(rp.glob("*.qpf")) or any(rp.glob("*.v")):
                add(rp)
                continue
            for ch in sorted(rp.iterdir(), key=lambda x: x.name.lower()):
                if ch.is_dir() and not ch.name.startswith(("_", ".")):
                    if any(ch.glob("*.qpf")) or any(ch.glob("*.v")):
                        add(ch)
                        if len(out) >= limit:
                            return out
        except OSError:
            continue
    return out[:limit]


# ---------------------------------------------------------------------------
# 读取代码 / 收集文件
# ---------------------------------------------------------------------------

def _read_text(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _module_names(text: str) -> list[str]:
    return re.findall(r"^\s*module\s+(\w+)", text, flags=re.M)


def _is_tb_name(name: str, text: str) -> bool:
    if name.endswith(("_test.v", "_tb.v", "_test.sv", "_tb.sv")):
        return True
    mods = _module_names(text)
    return bool(mods) and all(re.search(r"(_test|_tb|testbench|tb)$", m, re.I) for m in mods)


def _detect_top(code: dict[str, str], design_names: list[str], tb_names: list[str]) -> str | None:
    """顶层模块：优先未被其他模块实例化的模块；否则取端口最多者。"""
    mods: dict[str, str] = {}
    for n in design_names:
        t = _strip_code(code.get(n, ""))
        for m in _module_names(t):
            mods.setdefault(m, t)
    if not mods:
        return None
    instantiated: set[str] = set()
    for name, text in mods.items():
        for other in mods:
            if other == name:
                continue
            if re.search(rf"\b{re.escape(other)}\s*(?:#\s*\([^)]*\)\s*)?\w+\s*\(", text):
                instantiated.add(other)
    cands = [m for m in mods if m not in instantiated]
    if len(cands) == 1:
        return cands[0]
    if cands:
        return max(cands, key=lambda m: (mods[m].count("input") + mods[m].count("output")
                                         + mods[m].count("inout"), list(mods).index(m)))
    dmap = {n: code.get(n, "") for n in design_names}
    return detect_top_from_files(dmap) or next(iter(mods))


def collect(target, max_files: int = MAX_FILES_DEFAULT) -> dict:
    """收集要检查的文件；target 可为 .v/.sv 文件、工程目录（或 .qpf/.qsf）。"""
    t = Path(target).resolve()
    info = {"target": str(t), "base_dir": str(t.parent if t.is_file() else t),
            "kind": "file" if t.is_file() else "dir", "top": None, "primary": None,
            "design": [], "testbench": [], "qsf": [], "qpf": [],
            "files": [], "truncated": False, "error": None}
    vfiles: list[Path] = []
    base: Path

    if t.is_file():
        if t.suffix.lower() in (".qpf", ".qsf"):
            return collect(t.parent, max_files=max_files)
        if t.suffix.lower() not in CODE_SUFFIXES:
            info["error"] = f"不是 Verilog/SystemVerilog 代码文件: {t.name}（支持 .v/.sv，或传工程目录）"
            return info
        base = t.parent
        info["primary"] = t.name
        vfiles = [t]
        # 单文件位于工程目录时，连同同目录工程文件一起编译，避免误报「模块未定义」
        try:
            t_text = _read_text(t)
            sibs = sorted(p for p in base.iterdir()
                          if p.is_file() and p.suffix.lower() in CODE_SUFFIXES and p != t)
            proj_like = (any(base.glob("*.qpf")) or any(base.glob("*.qsf"))
                         or any(p.name.endswith(("_test.v", "_tb.v")) for p in sibs))
            if proj_like and sibs and len(sibs) + 1 <= max_files:
                vfiles = [t] + sibs
                info["primary"] = t.name
            elif sibs and not proj_like:
                # 文件实例化了同目录其他模块时，也带上它们
                other_mods = []
                for p in sibs:
                    other_mods += _module_names(_read_text(p))
                if any(re.search(rf"\b{re.escape(m)}\b", t_text) for m in other_mods):
                    vfiles = [t] + sibs
                    info["primary"] = t.name
        except OSError:
            pass
    else:
        base = t
        vfiles = sorted(p for p in t.iterdir()
                        if p.is_file() and p.suffix.lower() in CODE_SUFFIXES)
        if not vfiles:
            # 目录下没有 .v：往下找一层（例如项目放在子目录里）
            for sub in sorted([d for d in t.iterdir()
                               if d.is_dir() and d.name.lower() not in SKIP_DIRS
                               and not d.name.startswith((".", "_"))]):
                vs = sorted(p for p in sub.iterdir()
                            if p.is_file() and p.suffix.lower() in CODE_SUFFIXES)
                if vs:
                    base = sub
                    vfiles = vs
                    info["base_dir"] = str(sub)
                    break

    if len(vfiles) > max_files:
        vfiles = vfiles[:max_files]
        info["truncated"] = True

    info["qpf"] = sorted(base.glob("*.qpf")) if base.is_dir() else []
    info["qsf"] = sorted(base.glob("*.qsf")) if base.is_dir() else []
    info["files"] = [p.name for p in vfiles]
    info["paths"] = {p.name: p for p in vfiles}
    code = {p.name: _read_text(p) for p in vfiles}
    for p in vfiles:
        if _is_tb_name(p.name, code[p.name]):
            info["testbench"].append(p.name)
        else:
            info["design"].append(p.name)
    if not info["primary"] and vfiles:
        info["primary"] = vfiles[0].name
    top = info["qpf"][0].stem if info["qpf"] else None
    if not top:
        top = _detect_top(code, info["design"], info["testbench"])
    info["top"] = top
    info["code"] = code
    info["qsf_text"] = _read_text(info["qsf"][0]) if info["qsf"] else ""
    return info


# ---------------------------------------------------------------------------
# 静态 lint
# ---------------------------------------------------------------------------

def _strip_code(text: str) -> str:
    """去掉注释与字符串（保留换行数以维持行号）。"""
    text = re.sub(r"/\*.*?\*/", lambda m: "\n" * m.group(0).count("\n"), text, flags=re.S)
    text = re.sub(r"//[^\n]*", "", text)
    text = re.sub(r'"(?:\\.|[^"\\\n])*"', '""', text)
    return text


def _line_of(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def _lint_issue(sev: str, file: str, line, code: str, message: str, suggestion: str) -> dict:
    return {"severity": sev, "source": "lint", "file": file, "line": line,
            "code": code, "message": message, "suggestion": suggestion}


def _declared_regs(stripped: str) -> set[str]:
    regs: set[str] = set()
    # ANSI 端口：output reg [3:0] q
    for m in re.finditer(
            r"\b(?:output|inout)\s+reg\b\s*(?:signed\s+)?(?:\[[^\]]*\]\s*)?([A-Za-z_]\w*)",
            stripped):
        regs.add(m.group(1))
    for m in re.finditer(r"\breg\b\s*(?:signed\s+)?(?:\[[^\]]*\]\s*)?([^;]+);", stripped):
        body = m.group(1)
        for part in body.split(","):
            part = part.strip()
            mm = re.match(r"([A-Za-z_]\w*)", part)
            if mm:
                regs.add(mm.group(1))
    return regs


def lint_code(code: dict[str, str], design: list[str], tb: list[str],
              top: str | None = None, qsf_text: str = "", qsf_name: str = "qsf") -> list[dict]:
    """静态检查（不依赖 EDA）：结构配对、重复定义、可综合性、常见风格问题。"""
    issues: list[dict] = []

    def add(sev, file, line, code_id, msg, sug):
        issues.append(_lint_issue(sev, file, line, code_id, msg, sug))

    # 跨文件：重复模块名
    mod_owner: dict[str, tuple[str, int]] = {}
    for name in list(design) + list(tb):
        text = code.get(name, "")
        stripped = _strip_code(text)
        for m in re.finditer(r"\bmodule\s+(\w+)", stripped):
            mod = m.group(1)
            ln = _line_of(stripped, m.start())
            if mod in mod_owner and mod_owner[mod][0] != name:
                add("error", name, ln, "L000", f"模块 `{mod}` 重复定义（另一处在 {mod_owner[mod][0]}:{mod_owner[mod][1]}）",
                    "删除重复的模块定义，或把不同模块改名/拆到独立文件；同一模块只保留一处定义。")
            else:
                mod_owner[mod] = (name, ln)

    for name in list(design) + list(tb):
        text = code.get(name, "")
        stripped = _strip_code(text)
        is_tb = name in tb
        mods = [(m.group(1), _line_of(stripped, m.start()))
                for m in re.finditer(r"\bmodule\s+(\w+)", stripped)]
        ends = [_line_of(stripped, m.start()) for m in re.finditer(r"\bendmodule\b", stripped)]
        if len(mods) > len(ends):
            add("error", name, mods[-1][1], "L001",
                f"module 数量({len(mods)}) 多于 endmodule({len(ends)})：文件可能缺少 `endmodule`",
                "在文件末尾补上 `endmodule`；检查每个 `module` 是否都有对应结尾。")
        elif len(ends) > len(mods):
            add("error", name, ends[-1], "L001",
                f"endmodule 数量({len(ends)}) 多于 module({len(mods)})：可能缺少 `module` 头或多写了 endmodule",
                "删掉多余的 `endmodule`，或在缺失的模块前补上 `module 名 (...)` 声明。")
        if not mods:
            add("error", name, 1, "L001", "文件中没有找到 `module` 声明",
                "确认文件是否为 Verilog 源码；补上 `module 名 (端口...);` 与 `endmodule`。")

        # begin/end 配对
        bs = list(re.finditer(r"\bbegin\b", stripped))
        es = list(re.finditer(r"\bend\b", stripped))
        if len(bs) > len(es):
            add("error", name, _line_of(stripped, bs[-1].start()), "L002",
                f"begin({len(bs)}) 多于 end({len(es)})：存在未闭合的 begin 块",
                "在对应的 always/if/case 分支末尾补 `end`；单条语句不需要 begin…end。")
        elif len(es) > len(bs):
            add("error", name, _line_of(stripped, es[-1].start()), "L002",
                f"end({len(es)}) 多于 begin({len(bs)})：多写了 end",
                "检查是否把 `endmodule`/`endcase` 写成了 `end`，或删除多余的 `end`。")

        # 括号配对
        for op, cl, label in (("(", ")", "圆括号"), ("[", "]", "方括号")):
            no, nc = stripped.count(op), stripped.count(cl)
            if no != nc:
                add("error" if op == "(" else "warning", name, None, "L003",
                    f"{label}不配对：`{op}`×{no} vs `{cl}`×{nc}",
                    "检查端口列表、模块实例化与表达式中的括号配对；常见是漏写 `)` 或 `]`。")

        if is_tb:
            if top:
                expected = f"{top}_test"
                if mods and mods[0][0] != expected:
                    add("warning", name, mods[0][1], "L020",
                        f"testbench 模块名为 `{mods[0][0]}`，平台约定为 `{expected}`",
                        f"把 testbench 模块改名为 `{expected}`（文件名 `<top>_test.v`），并保持与工程约定一致。")
                if not re.search(rf"\b{re.escape(top)}\b", stripped):
                    add("warning", name, 1, "L021",
                        f"testbench 中没有看到对顶层模块 `{top}` 的实例化",
                        f"在 testbench 中实例化 `{top} uut (...)` 并连接输入/输出。")
            if not re.search(r"\$(finish|stop)\b", stripped):
                add("warning", name, None, "L022", "testbench 未使用 `$finish` / `$stop` 结束仿真",
                    "在测试序列末尾加 `#100 $finish;`，避免仿真一直运行。")
            if re.search(r"\b(assert|always_comb|always_ff|logic)\b", stripped):
                add("warning", name, None, "L023", "testbench 中使用了 SystemVerilog 写法（assert/always_comb/logic 等）",
                    "testbench 只用 Verilog-2001：用 if/else + $display 代替 assert，用 always @(*) 代替 always_comb。")
            continue

        # ---------- 设计文件检查 ----------
        # SystemVerilog 写法（Quartus 在 .v 里按 Verilog-2001 编译）
        for kw in ("always_comb", "always_ff", "always_latch", "logic"):
            hits = list(re.finditer(rf"\b{kw}\b", stripped))
            if hits:
                add("warning", name, _line_of(stripped, hits[0].start()), "L010",
                    f"`.v` 中使用了 SystemVerilog 关键字 `{kw}`（Quartus 18.1 按 Verilog-2001 编译会报错）",
                    "改为 Verilog-2001：`logic`→`wire/reg`，`always_comb`→`always @(*)`，"
                    "`always_ff`→`always @(posedge clk ...)`；若必须用 SV，改 `.sv` 并在工程中开启 SystemVerilog。")
                break
        m = re.search(r"\bfor\s*\(\s*(?:int|logic|bit)\b", stripped)
        if m:
            add("warning", name, _line_of(stripped, m.start()), "L011",
                "`for (int i = ...)` 属于 SystemVerilog，Verilog-2001 不支持",
                "在模块/块开头声明 `integer i;`，循环写成 `for (i = 0; ...)`。")

        # 不可综合 / 仅 testbench 可用的写法
        for pat, cid, msg, sug in (
            (r"\breal\b|\$realtime\b|\bround\s*\(", "L012",
             "设计代码中出现 `real`/`$realtime`/`round()` 等非可综合写法",
             "改用整数/定点运算：常数先算好写成十进制整数；避免 real/round/$realtime。"),
            (r"\binitial\b", "L013", "设计文件中使用了 `initial`（综合/上板通常不支持）",
             "同步复位/上电初值改用 `always @(posedge clk or negedge rst_n)` 实现；`initial` 只放在 testbench。"),
            (r"\$(display|finish|stop|monitor|dumpfile|dumpvars)\b", "L014",
             "设计文件中使用了 `$display/$finish/$dump*` 等仿真系统任务",
             "这些只应出现在 testbench；从设计文件删除，需要观察信号时在 TB 里用 `$display`/波形。"),
            (r"#\s*\d", "L015", "设计代码中出现了 `#` 延迟",
             "可综合设计不要写 `#` 延迟；时序由时钟/复位控制，延迟只放在 testbench。"),
        ):
            mm = re.search(pat, stripped)
            if mm:
                add("warning", name, _line_of(stripped, mm.start()), cid, msg, sug)

        # case 缺 default
        for cm in re.finditer(r"\bcase[xz]?\b", stripped):
            ec = re.search(r"\bendcase\b", stripped[cm.end():])
            if not ec:
                break
            body = stripped[cm.end(): cm.end() + ec.start()]
            if not re.search(r"\bdefault\b", body):
                add("warning", name, _line_of(stripped, cm.start()), "L016",
                    "`case` 语句缺少 `default` 分支",
                    "补 `default: ...;`（如 `default: state <= IDLE;`），避免综合出锁存器或仿真出现 X。")
                break

        # 组合 always 用非阻塞赋值
        for am in re.finditer(r"\balways_comb\b|\balways\s*@\s*\(\s*\*\s*\)|\balways\s*@\s*\*",
                              stripped):
            rest = stripped[am.end():]
            nxt = re.search(r"\balways\b|\bendmodule\b", rest)
            region = rest[:nxt.start()] if nxt else rest[:3000]
            if "<=" in region:
                add("warning", name, _line_of(stripped, am.start()), "L017",
                    "组合逻辑 `always @(*)` 中使用了非阻塞赋值 `<=`",
                    "组合逻辑用阻塞赋值 `=`；时序逻辑 `always @(posedge clk ...)` 才用 `<=`。")
                break

        # assign 驱动 reg
        regs = _declared_regs(stripped)
        if regs:
            for am in re.finditer(r"\bassign\s+([A-Za-z_]\w*)", stripped):
                sig = am.group(1)
                if sig in regs:
                    add("warning", name, _line_of(stripped, am.start()), "L018",
                        f"`assign` 连续赋值驱动了 `reg` 信号 `{sig}`",
                        f"把 `{sig}` 的声明改为 `wire`（或 `output wire`），或改用 `always` 过程赋值；"
                        "`assign` 只能驱动 wire。")
                    break

    # 顶层模块是否存在（qpf 指定了 top 时）
    if top and design:
        design_mods = []
        for name in design:
            design_mods += _module_names(_strip_code(code.get(name, "")))
        if design_mods and top not in design_mods:
            first = design[0]
            add("error", first, None, "L030",
                f"设计文件中未找到期望的顶层模块 `{top}`（找到: {', '.join(design_mods)}）",
                f"确认顶层模块名是否为 `{top}`（与 .qpf/工程名一致）；若改了模块名，同步文件名、qsf 与实例化。")

    # qsf 检查
    if qsf_text and top:
        m = re.search(r"TOP_LEVEL_ENTITY\s+(\S+)", qsf_text, re.I)
        if not m:
            issues.append(_lint_issue(
                "warning", qsf_name, None, "L040", "qsf 中没有 `TOP_LEVEL_ENTITY` 设置",
                "重新生成 qsf（或 /edit 时让平台自动补全顶层设置）。"))
        elif m.group(1).strip('"') != top:
            issues.append(_lint_issue(
                "warning", qsf_name, None, "L040",
                f"qsf 的 TOP_LEVEL_ENTITY 为 `{m.group(1).strip('\"')}`，与顶层模块 `{top}` 不一致",
                f"把 qsf 的 TOP_LEVEL_ENTITY 改为 `{top}`，或重新生成 qsf。"))
    # 设计文件是否被 qsf 引用（有 qsf 时）
    if qsf_text and design:
        for name in design:
            if name not in qsf_text:
                add("warning", name, None, "L041", "qsf 的工程文件列表里没有出现该设计文件",
                    "在 qsf 中补 `set_global_assignment -name VERILOG_FILE <文件名>`，或重新生成 qsf。")
                break
    return issues


# ---------------------------------------------------------------------------
# EDA 检查（vlog / Quartus map）
# ---------------------------------------------------------------------------

def _ascii_temp_dir(prefix: str, anchor: Path | None = None) -> Path:
    """创建 ASCII 临时目录（Quartus/ModelSim 不吃中文路径；沙箱下可能需退回工程祖先）。"""
    cands: list[Path] = []
    try:
        td = Path(tempfile.gettempdir())
        if str(td).isascii():
            cands.append(td)
        else:
            for anc in td.parents:
                if str(anc).isascii():
                    cands.append(anc)
                    break
    except Exception:
        pass
    if anchor is not None:
        try:
            a = Path(os.path.abspath(str(anchor)))
            for anc in a.parents:
                if str(anc).isascii():
                    cands.append(anc / ".eda_work" / "review")
                    break
        except Exception:
            pass
    cands.append(Path.cwd())
    last_err = None
    for c in cands:
        if not str(c).isascii():
            continue
        try:
            c.mkdir(parents=True, exist_ok=True)
            d = Path(tempfile.mkdtemp(prefix=prefix, dir=str(c)))
            return d
        except OSError as e:
            last_err = e
            continue
    raise RuntimeError(f"无法创建 ASCII 临时目录: {last_err}")


# 工具输出里的“级联/元信息”错误：有真实错误时只保留真实错误
_VLOG_META = (
    r"compiler reported \d+ error",
    r"\[vlog exited with code",
)
_QUARTUS_META = (
    r"flow .* was not successful",
    r"analysis & synthesis was unsuccessful",
    r"evaluation of tcl script",
    r"quartus prime shell was unsuccessful",
    r"\[quartus_sh exited with code",
)
# 与语法/综合正确性无关的常规警告（别让它们淹没真正的错误）
_QUARTUS_NOISE = (
    r"number of processors has not been specified",
    r"logiclock is only available",
    r"some pins have incomplete i/o assignments",
    r"timing requirements not specified|no timing requirements",
    r"ignored .* assignment",
    r"not been specified which may cause overloading",
)


def _filter_tool_issues(items: list[dict], meta_patterns=(), noise_patterns=()) -> list[dict]:
    """去掉噪声/级联项：若有真实错误，则只保留真实错误；否则保留元信息项。"""
    out = []
    for it in items:
        msg = str(it.get("message") or "")
        if any(re.search(p, msg, re.I) for p in noise_patterns):
            continue
        out.append(it)
    meta = [it for it in out if any(re.search(p, str(it.get("message") or ""), re.I)
                                    for p in meta_patterns)]
    real = [it for it in out if it not in meta]
    return real if real else meta


def _clean_tool_msg(msg: str, tmp: Path | None = None) -> str:
    s = str(msg or "")
    if tmp is not None:
        for pat in (str(tmp), tmp.as_posix()):
            s = s.replace(pat, "")
    s = re.sub(r"\s*Check for and fix any syntax errors.*$", "", s, flags=re.I)
    s = re.sub(r"\s*Check the Intel FPGA Knowledge Database.*$", "", s, flags=re.I)
    s = re.sub(r"\s*The Intel FPGA Knowledge Database.*$", "", s, flags=re.I)
    s = re.sub(r"\s*File:\s*\S+", "", s)
    s = re.sub(r"\s*Line:\s*\d+", "", s)
    s = re.sub(r"\s+", " ", s).strip(" .;")
    return s[:300]


def _run_vlog(info: dict, timeout: int = 120) -> dict:
    srcs = [str(p) for p in info.get("paths", {}).values()]
    if not srcs:
        return {"ran": False, "ok": None, "skipped": "没有 .v/.sv 源文件", "errors": [], "warnings": []}
    if not eda.available():
        return {"ran": False, "ok": None, "skipped": f"EDA 未就绪: {eda.error()}",
                "errors": [], "warnings": []}
    try:
        raw = eda.vlog_check(srcs, project_dir=info["base_dir"], timeout=timeout)
    except Exception as e:
        return {"ran": False, "ok": None, "skipped": f"vlog_check 异常: {e}", "errors": [], "warnings": []}
    errs = _filter_tool_issues(raw.get("errors") or [], _VLOG_META)
    warns = _filter_tool_issues(raw.get("warnings") or [], [])
    return {"ran": True, "ok": bool(raw.get("ok")), "errors": errs,
            "warnings": warns, "elapsed": raw.get("elapsed"),
            "stderr": raw.get("log", "")[-1500:] if not raw.get("ok") else ""}


def _run_quartus(info: dict, cfg=None, timeout: int = 240) -> dict:
    design = list(info.get("design") or [])
    v_design = [n for n in design if n.endswith(".v")]
    if not v_design:
        return {"ran": False, "ok": None, "skipped": "没有可综合的 .v 设计文件（仅 TB/无设计）",
                "errors": [], "warnings": []}
    if not eda.available():
        return {"ran": False, "ok": None, "skipped": f"EDA 未就绪: {eda.error()}",
                "errors": [], "warnings": []}
    top = info.get("top")
    if not top:
        return {"ran": False, "ok": None, "skipped": "未识别顶层模块", "errors": [], "warnings": []}
    tmp = None
    try:
        tmp = _ascii_temp_dir("shudian_qmap_", anchor=Path(info["base_dir"]))
        for n in v_design:
            shutil.copyfile(info["paths"][n], tmp / n)
        if info.get("qpf"):
            for p in info["qpf"]:
                shutil.copyfile(p, tmp / p.name)
            for p in info["qsf"]:
                shutil.copyfile(p, tmp / p.name)
        elif info.get("qsf"):
            for p in info["qsf"]:
                shutil.copyfile(p, tmp / p.name)
            from . import scaffold
            scaffold.write_project(tmp, top, v_design, getattr(cfg, "pins", None) or {},
                                   ((cfg.get("eda.family") or "Cyclone IV E") if cfg else "Cyclone IV E"),
                                   ((cfg.get("eda.device") or "EP4CE6E22C8") if cfg else "EP4CE6E22C8"))
        else:
            from . import scaffold
            scaffold.write_project(tmp, top, v_design, getattr(cfg, "pins", None) or {},
                                   ((cfg.get("eda.family") or "Cyclone IV E") if cfg else "Cyclone IV E"),
                                   ((cfg.get("eda.device") or "EP4CE6E22C8") if cfg else "EP4CE6E22C8"))
        res = eda.quartus_compile(tmp, top=top, timeout=timeout, flow="map")
        ok = bool(res.get("ok"))
        raw_errs = [dict(e, message=_clean_tool_msg(e.get("message", ""), tmp))
                    for e in (res.get("errors") or [])]
        raw_warns = [dict(e, message=_clean_tool_msg(e.get("message", ""), tmp))
                     for e in (res.get("warnings") or [])]
        errs = _filter_tool_issues(raw_errs, _QUARTUS_META)
        warns = _filter_tool_issues(raw_warns, [], _QUARTUS_NOISE)
        return {"ran": True, "ok": ok, "errors": errs,
                "warnings": warns, "elapsed": res.get("elapsed"),
                "flow": "map", "stderr": (res.get("log") or "")[-2000:] if not ok else ""}
    except Exception as e:
        return {"ran": False, "ok": None, "skipped": f"Quartus 检查异常: {type(e).__name__}: {e}",
                "errors": [], "warnings": []}
    finally:
        if tmp is not None:
            shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------------------
# 问题 → 修改意见（确定性规则）
# ---------------------------------------------------------------------------

_EDA_SUGGEST_RULES: list[tuple[str, str]] = [
    (r"syntax error|unexpected|expecting",
     "该行附近语法错误：优先检查上一行是否漏分号 `;`、括号/方括号是否配对、关键字是否拼错；"
     "若指向 else/end，检查前一个 if/begin 是否完整。"),
    (r"not declared|undefined variable|undeclared|is not declared",
     "信号未声明：在该模块内补 `wire`/`reg`（按位宽）声明，或修正拼写；端口名要与实例化处一致。"),
    (r"implicit net|implicitly declared|created implicit net",
     "出现隐式网络：在模块内显式声明该信号（如 `wire debug;` 或按位宽声明 `wire [3:0] x;`），"
     "并确认端口/赋值两侧名称与位宽一致。"),
    (r"illegal reference to net|must have a variable data type|variable data type",
     "赋值位置类型不匹配：`always` 过程赋值左侧必须是 `reg`，`assign` 连续赋值左侧必须是 `wire`；"
     "同一信号不要同时用 assign 与 always 驱动（二选一），改完保持位宽一致。"),
    (r"never read|assigned a value but never read|unused",
     "信号赋值后未被使用：删除无用赋值/声明，或把它作为输出/调试信号真正使用；避免悬空逻辑。"),
    (r"port .*not found|not found in the connected module|port.*mismatch|too few port|too many port",
     "实例化端口名/位宽与模块声明不一致：核对端口名（大小写/拼写/位序）；改端口后同步更新 testbench 与所有实例化。"),
    (r"already declared|redeclared|duplicate declaration",
     "同一作用域重复声明：删除重复的 wire/reg/端口声明，或合并位宽。"),
    (r"left-hand side.*net type|register is illegal|continuous assignment|assign.*reg",
     "`assign`/连续赋值左侧必须是 `wire`（不能是 `reg`）：把 `output reg` 改为 `output wire`，或改用 `always` 过程赋值。"),
    (r"IO input pads|IO output pads|only \d+ .*pad|fitter|Can't place|pin.*assign",
     "端口/引脚数超出开发板或器件可用 IO：减少端口位宽、复用引脚，或只保留必要信号；"
     "EP4CE6E22C8 可用 IO 有限，改完同步更新 qsf 引脚约束。"),
    (r"mixed single- and double-edge|posedge.*negedge|both edges|event control",
     "同一个 always 块不要混用 posedge/negedge 两种边沿：拆成两个 always 块，或统一为单一时钟边沿方案。"),
    (r"unexpected end of source|unexpected \"EOF\"|endmodule",
     "文件可能缺少 `endmodule` 或末尾块未闭合：补全 module 结尾，并检查 begin/end 配对。"),
    (r"object \"logic\" is not declared|logic\b|always_comb|always_ff|SystemVerilog",
     "Quartus 对 `.v` 按 Verilog-2001 编译，不支持 `logic`/`always_comb`/`always_ff`："
     "改为 `wire/reg` 与 `always @(*)`；若必须用 SystemVerilog，请改 `.sv` 并在工程中开启 SystemVerilog。"),
    (r"near \"for\"|unexpected for|for loop variable|int\b",
     "SystemVerilog 循环写法：把 `for (int i=...)` 改为在块/模块开头声明 `integer i;`，再写 `for (i=...)`。"),
    (r"width|bit-width|truncat|size mismatch|too many bits",
     "位宽不匹配：核对声明、实例化与赋值两侧位宽；必要时显式补零/截断或扩展位宽。"),
    (r"latch|inferred latch",
     "出现锁存器：组合 always 要覆盖所有分支并给输出赋默认值，case 补 default，时序逻辑检查复位/使能分支。"),
    (r"multiple driver|multi-driven|multiply driven",
     "同一信号被多处驱动：只保留一个 always/assign 驱动源，或合并逻辑。"),
    (r"qsf|settings file|set_global_assignment|top_level_entity",
     "qsf 配置有误：重新生成 qsf（或让平台 /edit 自动补全引脚/顶层设置），再重新检查。"),
    (r"timeout|Timed out",
     "工具超时：大工程检查可能需要更久；可先只检查单个文件，或关闭占用 CPU 的程序后重试。"),
]


def suggestion_for_issue(issue: dict) -> str:
    """把一条编译器/静态检查问题映射成具体修改意见。"""
    if issue.get("suggestion"):
        return issue["suggestion"]
    msg = str(issue.get("message") or "")
    low = msg.lower()
    if re.search(r"object \"logic\"|logic\b.*not declared|always_comb|always_ff|systemverilog", low):
        return "Quartus 对 `.v` 按 Verilog-2001 编译，不支持 `logic`/`always_comb`/`always_ff`：改为 `wire/reg` 与 `always @(*)`；" \
               "若必须用 SystemVerilog，请改 `.sv` 并在工程中开启 SystemVerilog。"
    if re.search(r"end of source|near \"?eof|unexpected end", low):
        return "文件末尾未闭合：很可能缺少 `endmodule`，或某个 `begin`/`case`/`function` 没写对应的 `end`/`endcase`；" \
               "补全后重新检查。"
    if re.search(r"expecting ['\"]?;|near \"(else|end|endmodule|endcase)\"", low):
        return "上一行/该行可能漏了分号 `;`（例如 `q <= 4'd0` 后忘记 `;`），或 if/begin 块未闭合；" \
               "先补分号/`begin…end`，再看下一条错误。"
    for pat, text in _EDA_SUGGEST_RULES:
        if re.search(pat, low):
            return text
    return ("按提示定位到该行：检查该行及上一行的语法/声明/端口连接；修改后重新运行检查确认。")


def _issue_line(issue: dict) -> str:
    f = issue.get("file") or ""
    ln = issue.get("line")
    loc = f"{f}:{ln}" if f and ln else (f or "")
    return f"{loc} {issue.get('message', '')}".strip()


def _issues_text(issues: list[dict], limit: int = 24) -> str:
    out = []
    for i, it in enumerate(issues[:limit], 1):
        sev = {"error": "错误", "warning": "警告", "info": "提示"}.get(it.get("severity"), "问题")
        src = it.get("source", "")
        out.append(f"{i}. [{sev}/{src}] {_issue_line(it)}")
    if len(issues) > limit:
        out.append(f"...（还有 {len(issues) - limit} 条）")
    return "\n".join(out)


def _rule_suggestions(issues: list[dict], limit: int = 12) -> list[dict]:
    order = {"error": 0, "warning": 1, "info": 2}
    items = sorted(issues, key=lambda x: order.get(x.get("severity", "warning"), 1))
    out: list[dict] = []
    seen: set[str] = set()
    for it in items:
        if it.get("severity") == "info":
            continue
        text = suggestion_for_issue(it)
        key = re.sub(r"\s+", "", text)
        if key in seen:
            continue
        seen.add(key)
        sev = "错误" if it.get("severity") == "error" else "警告"
        out.append({"severity": sev, "text": text, "source": "rule"})
        if len(out) >= limit:
            break
    return out


# ---------------------------------------------------------------------------
# 分析入口
# ---------------------------------------------------------------------------

def analyze(target, cfg=None, top: str | None = None, run_lint: bool = True,
            run_vlog: bool | None = None, run_quartus: bool | None = None,
            max_files: int | None = None, timeout: int = 240) -> dict:
    """检查指定路径（文件或目录）；返回结构化报告。不调用 AI。"""
    t0 = time.time()
    if run_vlog is None:
        run_vlog = bool(cfg.get("review.use_vlog", True)) if cfg else True
    if run_quartus is None:
        run_quartus = bool(cfg.get("review.use_quartus", True)) if cfg else True
    if max_files is None:
        max_files = int(cfg.get("review.max_files", MAX_FILES_DEFAULT)) if cfg else MAX_FILES_DEFAULT

    info = collect(target, max_files=max_files)
    report = {
        "ok": False, "target": info.get("target"), "kind": info.get("kind"),
        "base_dir": info.get("base_dir"), "top": top or info.get("top"),
        "primary": info.get("primary"), "files": info.get("files") or [],
        "design": info.get("design") or [], "testbench": info.get("testbench") or [],
        "qsf": [p.name for p in (info.get("qsf") or [])],
        "checks": {}, "issues": [], "errors": [], "warnings": [], "infos": [],
        "suggestions": [], "ai_suggestions": [],
        "ai": {"used": False, "error": None, "model": None},
        "degraded": False, "notes": [], "elapsed": 0.0,
        "code": info.get("code") or {}, "info": info,
    }
    if info.get("error"):
        report["notes"].append(info["error"])
        report["elapsed"] = round(time.time() - t0, 2)
        return report
    code = info.get("code") or {}
    if not code:
        report["notes"].append(f"没有找到可检查的 .v/.sv 文件: {info.get('base_dir')}")
        report["elapsed"] = round(time.time() - t0, 2)
        return report
    if info.get("truncated"):
        report["notes"].append(f"文件数超过上限 {max_files}，只检查了前 {max_files} 个。")
    report["top"] = top or info.get("top")
    if top:
        info["top"] = top

    issues: list[dict] = []
    lint_res = {"ran": False, "errors": 0, "warnings": 0}
    if run_lint:
        try:
            issues += lint_code(code, info.get("design") or [], info.get("testbench") or [],
                                top=report["top"], qsf_text=info.get("qsf_text") or "",
                                qsf_name=(info["qsf"][0].name if info.get("qsf") else "qsf"))
            lint_res = {"ran": True,
                        "errors": sum(1 for i in issues if i.get("source") == "lint" and i["severity"] == "error"),
                        "warnings": sum(1 for i in issues if i.get("source") == "lint" and i["severity"] == "warning")}
        except Exception as e:
            lint_res = {"ran": False, "errors": 0, "warnings": 0, "error": f"{type(e).__name__}: {e}"}
    report["checks"]["lint"] = lint_res

    vlog_res = {"ran": False, "ok": None, "skipped": "未启用"}
    if run_vlog:
        vlog_res = _run_vlog(info)
        for it in (vlog_res.get("errors") or []):
            issues.append({"severity": "error", "source": "vlog",
                           "file": it.get("file"), "line": it.get("line"),
                           "code": None,
                           "message": it.get("message", ""),
                           "suggestion": suggestion_for_issue({"message": it.get("message", "")})})
        for it in (vlog_res.get("warnings") or []):
            issues.append({"severity": "warning", "source": "vlog",
                           "file": it.get("file"), "line": it.get("line"), "code": None,
                           "message": it.get("message", ""),
                           "suggestion": suggestion_for_issue({"message": it.get("message", "")})})
    report["checks"]["vlog"] = {k: vlog_res.get(k) for k in ("ran", "ok", "skipped", "elapsed")}
    if vlog_res.get("skipped"):
        report["checks"]["vlog"]["skipped"] = vlog_res["skipped"]

    q_res = {"ran": False, "ok": None, "skipped": "未启用"}
    if run_quartus:
        q_res = _run_quartus(info, cfg=cfg, timeout=timeout)
        for it in (q_res.get("errors") or []):
            issues.append({"severity": "error", "source": "quartus",
                           "file": it.get("file"), "line": it.get("line"),
                           "code": it.get("code"),
                           "message": it.get("message", ""),
                           "suggestion": suggestion_for_issue({"message": it.get("message", "")})})
        for it in (q_res.get("warnings") or []):
            issues.append({"severity": "warning", "source": "quartus",
                           "file": it.get("file"), "line": it.get("line"),
                           "code": it.get("code"),
                           "message": it.get("message", ""),
                           "suggestion": suggestion_for_issue({"message": it.get("message", "")})})
    report["checks"]["quartus"] = {k: q_res.get(k) for k in ("ran", "ok", "skipped", "elapsed", "flow")}
    if q_res.get("skipped"):
        report["checks"]["quartus"]["skipped"] = q_res["skipped"]

    # 顺序：错误 → 警告 → 提示；同一问题去重
    order = {"error": 0, "warning": 1, "info": 2}
    dedup: list[dict] = []
    seen: set[tuple] = set()
    for it in sorted(issues, key=lambda x: order.get(x.get("severity", "warning"), 1)):
        key = (it.get("source"), it.get("file"), it.get("line"), str(it.get("message"))[:120])
        if key in seen:
            continue
        seen.add(key)
        dedup.append(it)
    issues = dedup
    report["issues"] = issues
    report["errors"] = [i for i in issues if i["severity"] == "error"]
    report["warnings"] = [i for i in issues if i["severity"] == "warning"]
    report["infos"] = [i for i in issues if i["severity"] == "info"]

    eda_ran = bool(vlog_res.get("ran")) or bool(q_res.get("ran"))
    if not eda_ran:
        report["degraded"] = True
        if not vlog_res.get("skipped") or "未启用" not in str(vlog_res.get("skipped")):
            pass
        report["notes"].append(
            "未检测到可用的 ModelSim/Quartus（或已禁用）：仅做静态检查，结论可能不完整；"
            + (f"（{vlog_res.get('skipped') or q_res.get('skipped') or eda.error()}）" if eda.error() else ""))

    lint_errors = lint_res.get("errors", 0)
    if eda_ran:
        eda_ok = True
        if vlog_res.get("ran") and not vlog_res.get("ok"):
            eda_ok = False
        if q_res.get("ran") and not q_res.get("ok"):
            eda_ok = False
        report["ok"] = bool(eda_ok)
        if eda_ok and lint_errors:
            report["notes"].append(
                f"编译器检查通过，但静态 lint 发现 {lint_errors} 个结构/风格问题（可能是宏或特殊写法导致的误报，"
                "请以编译器为准并人工确认）。")
    else:
        report["ok"] = (lint_errors == 0)

    report["suggestions"] = _rule_suggestions(issues)
    if not issues:
        report["notes"].append("自动检查未发现错误或警告。")
    report["elapsed"] = round(time.time() - t0, 2)
    return report


# ---------------------------------------------------------------------------
# AI 审查建议
# ---------------------------------------------------------------------------

def _parse_ai_lines(text: str, limit: int = 8) -> list[dict]:
    out: list[dict] = []
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line or line.startswith("```"):
            continue
        line = re.sub(r"^\s*(?:[-*•]|\d+[.、)])\s*", "", line).strip()
        if not line:
            continue
        if re.fullmatch(r"(?:语法|综合|代码)[^，。；]{0,16}(?:正确|通过)[。.]?|"
                        r"(?:自动)?检查通过[。.]?|通过[。.]?", line):
            continue
        sev = "建议"
        m = re.match(r"^\[(错误|警告|改进|建议)\]\s*", line)
        if m:
            sev = {"错误": "错误", "警告": "警告", "改进": "改进", "建议": "建议"}[m.group(1)]
            line = line[m.end():].strip()
        if not line or line.startswith("=="):
            continue
        out.append({"severity": sev, "text": line, "source": "ai"})
        if len(out) >= limit:
            break
    return out


def add_ai_suggestions(report: dict, client, cfg=None, model: str | None = None,
                       timeout_predict: int = 520) -> dict:
    """调用模型生成审查建议（失败则保留规则建议，不抛异常）。"""
    report.setdefault("ai", {"used": False, "error": None, "model": None})
    report.setdefault("ai_suggestions", [])
    if client is None:
        report["ai"] = {"used": False, "error": "没有可用的模型客户端", "model": None}
        return report
    model = model or (getattr(cfg, "model", None) if cfg is not None else None) or "qwen2.5-coder:7b"
    report["ai"]["model"] = model
    try:
        if hasattr(client, "is_alive") and not client.is_alive():
            report["ai"].update({"used": False, "error": "Ollama 未运行"})
            return report
    except Exception:
        pass
    code = report.get("code") or {}
    design = report.get("design") or []
    tb = report.get("testbench") or []
    order = design + tb + [n for n in code if n not in design and n not in tb]
    files_text = "\n\n".join(f"[当前文件: {n}]\n{code.get(n, '')}" for n in order)
    issues = report.get("issues") or []
    checks = report.get("checks") or {}

    def ck(name):
        c = checks.get(name) or {}
        if not c.get("ran"):
            return f"{name}: 未运行（{c.get('skipped', '未启用')}）"
        return f"{name}: {'通过' if c.get('ok') else '失败'}"

    checks_text = "\n".join([ck("vlog"), ck("quartus"), f"静态 lint: 错误 {checks.get('lint', {}).get('errors', 0)} / 警告 {checks.get('lint', {}).get('warnings', 0)}"])
    user = prompt_mod.code_review_prompt(files_text, _issues_text(issues), checks_text,
                                         report.get("top") or "")
    options = {"temperature": 0.2, "top_p": 0.9, "num_predict": timeout_predict}
    try:
        if cfg is not None:
            options["num_ctx"] = cfg.get("generation.num_ctx", 12288)
    except Exception:
        pass
    chunks: list[str] = []
    try:
        for ch in client.chat_stream(
                [{"role": "system", "content": prompt_mod.CODE_REVIEW_SYSTEM},
                 {"role": "user", "content": user}],
                model, options=options):
            msg = ch.get("message") or {}
            piece = msg.get("content") or ""
            if piece:
                chunks.append(piece)
            if ch.get("done"):
                break
        text = "".join(chunks)
        items = _parse_ai_lines(text)
        if not items:
            report["ai"] = {"used": False, "error": "模型未返回可解析的建议", "model": model}
            return report
        report["ai_suggestions"] = items
        report["ai"] = {"used": True, "error": None, "model": model}
    except Exception as e:
        report["ai"] = {"used": False, "error": f"{type(e).__name__}: {e}", "model": model}
    return report


# ---------------------------------------------------------------------------
# 自动修改（备份 → 模型修复 → 落盘 → 复查）
# ---------------------------------------------------------------------------

def _backup_review_files(cfg, target: Path, names: list[str], base_dir: Path) -> str | None:
    backup = None
    try:
        root = (Path(cfg.projects_dir) / "_backups") if cfg is not None else (Path(base_dir) / "_backups")
        stamp = time.strftime("%m%d_%H%M%S")
        backup = root / f"review_{target.stem if target.is_file() else target.name}_{stamp}"
        backup.mkdir(parents=True, exist_ok=True)
        for n in names:
            src = base_dir / n
            if src.is_file():
                shutil.copy2(src, backup / n)
        return str(backup)
    except Exception:
        return None


def _filter_fix_files(edits: dict[str, str], allowed: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    allowed_set = set(allowed)
    allowed_low = {a.lower(): a for a in allowed}
    for raw_name, content in (edits or {}).items():
        n = str(raw_name).replace("\\", "/").strip().strip('"\'`*#= ')
        n = n.rsplit("/", 1)[-1]
        if not n or ".." in n:
            continue
        if n in allowed_set:
            out[n] = content
        elif n.lower() in allowed_low:
            out[allowed_low[n.lower()]] = content
    # 单文件目标：模型若改用了别的文件名，直接映射到目标文件
    if not out and len(allowed) == 1 and len(edits or {}) == 1:
        content = next(iter(edits.values()))
        if content and content.strip():
            out[allowed[0]] = content
    return out


def fix_target(engineer, target, report: dict | None = None, system_prompt: str = "",
               cfg=None, emit=None, max_attempts: int = 2, analyze_fn=None,
               timeout: int = 240) -> dict:
    """自动修改：备份 → 模型修复 → 落盘 → 重新检查（最多 max_attempts 轮）。

    只改语法/综合错误；不生成 TB/qsf，不运行仿真（需要完整修复/仿真请用 /edit）。
    analyze_fn 可注入（单测用）；默认调用 analyze(target, cfg=cfg)。
    """
    cfg = cfg or getattr(engineer, "cfg", None)
    if analyze_fn is None:
        analyze_fn = lambda: analyze(target, cfg=cfg, timeout=timeout)  # noqa: E731
    t = Path(target).resolve()
    info = collect(t)
    allowed = list(info.get("design") or []) + list(info.get("testbench") or [])
    result = {"ok": False, "attempts": 0, "changed": [], "added": [],
              "backup": None, "report": report, "error": None, "mode": "fix"}
    if not allowed:
        result["error"] = "没有可修改的 .v/.sv 文件"
        return result
    base_dir = Path(info["base_dir"])
    backup = _backup_review_files(cfg, t, allowed, base_dir)
    result["backup"] = backup
    if report is None:
        report = analyze_fn()
        result["report"] = report
    cur = report
    initial_errs = [i for i in (cur.get("issues") or []) if i.get("severity") == "error"]
    best_count = len(initial_errs)
    best_contents = {n: _read_text(base_dir / n) for n in allowed}
    best_report = cur
    restored = False
    for attempt in range(1, max_attempts + 1):
        result["attempts"] = attempt
        errs = [i for i in (cur.get("issues") or []) if i.get("severity") == "error"]
        if not errs:
            result["ok"] = bool(cur.get("ok"))
            break
        files_text = "\n\n".join(f"[当前文件: {n}]\n{_read_text(base_dir / n)}" for n in allowed)
        # 自动修复只采纳与错误直接相关的建议：规则建议 + AI 的 [错误]/[警告]；
        # AI 的 [改进] 建议（如“声明 debug/加 TB”）可能诱导模型过度修改，不传给修复模型。
        ai_items = [it for it in (cur.get("ai_suggestions") or [])
                    if it.get("severity") in ("错误", "警告")]
        rule_items = cur.get("suggestions") or []
        sugg_text = "\n".join(
            f"- [{it.get('severity', '建议')}] {it.get('text', '')}"
            for it in list(rule_items) + list(ai_items))
        user = prompt_mod.fix_code_prompt(files_text, _issues_text(errs), sugg_text,
                                          allowed, top=cur.get("top") or info.get("top") or "")
        if emit:
            emit("status", f"模型修复中（第 {attempt}/{max_attempts} 轮）…")
        raw = ""
        try:
            raw = engineer._complete(system_prompt, user, emit) if hasattr(engineer, "_complete") else ""
        except Exception as e:
            result["error"] = f"模型调用失败: {type(e).__name__}: {e}"
            break
        edits = _filter_fix_files(parse_file_bundle(raw or "", fallback=True), allowed)
        if not edits:
            if emit:
                emit("status", "模型未按文件束输出，要求重新输出完整文件…")
            reminder = (
                "你上一轮没有按文件束格式输出可应用的文件。请严格只输出需要修复的完整文件：\n"
                "===FILE: 文件名===\n<完整文件内容>\n===END===\n"
                "允许的文件名只能是：" + "、".join(allowed) + "；不要输出解释文字。"
            )
            try:
                raw = engineer._complete(system_prompt, reminder, emit) if hasattr(engineer, "_complete") else ""
            except Exception as e:
                result["error"] = f"模型调用失败: {type(e).__name__}: {e}"
                break
            edits = _filter_fix_files(parse_file_bundle(raw or "", fallback=True), allowed)
        if not edits:
            result["error"] = "模型没有返回可应用的完整文件"
            break
        changed, added = [], []
        for n, content in edits.items():
            dest = base_dir / n
            existed = dest.is_file()
            try:
                tmp = dest.with_suffix(dest.suffix + ".tmp")
                tmp.write_text(content if content.endswith("\n") else content + "\n", encoding="utf-8")
                tmp.replace(dest)
            except OSError as e:
                result["error"] = f"写入 {n} 失败: {e}"
                break
            (changed if existed else added).append(n)
        result["changed"] = sorted(set(result["changed"]) | set(changed))
        result["added"] = sorted(set(result["added"]) | set(added))
        if emit:
            emit("status", f"已应用修改: {', '.join(result['changed'] + result['added']) or '无'}；重新检查…")
        try:
            cur = analyze_fn()
        except Exception as e:
            result["error"] = f"重新检查失败: {type(e).__name__}: {e}"
            result["report"] = cur
            break
        result["report"] = cur
        if cur.get("ok"):
            if not (cur.get("ai") or {}).get("used"):
                cur["ai"] = {"used": False, "error": "修复后未重新调用 AI 审查", "model": None}
            result["ok"] = True
            break
        cnt = len([i for i in (cur.get("issues") or []) if i.get("severity") == "error"])
        if cnt < best_count:
            best_count = cnt
            best_contents = {n: _read_text(base_dir / n) for n in allowed}
            best_report = cur
        elif cnt > best_count and attempt < max_attempts:
            # 本轮改坏了：回退到错误更少的版本，再继续下一轮（提示里的错误与文件保持对应）
            for n, content in best_contents.items():
                try:
                    (base_dir / n).write_text(content, encoding="utf-8")
                except OSError:
                    pass
            cur = best_report
            result["report"] = cur
            restored = True
            if emit:
                emit("status", f"本轮修改后错误增多，已回退到错误较少的版本（{best_count} 个错误），继续修复…")
    if not result["ok"] and result["changed"]:
        # 若修改后错误反而更多（或没减少），回退到错误最少的版本（可能是原版）
        cur_cnt = len([i for i in (cur.get("issues") or []) if i.get("severity") == "error"])
        if best_count < cur_cnt:
            for n, content in best_contents.items():
                try:
                    (base_dir / n).write_text(content, encoding="utf-8")
                except OSError:
                    pass
            cur = best_report
            result["report"] = cur
            restored = True
            result["restored"] = "已回退到错误最少的版本"
        elif cur_cnt == 0:
            result["ok"] = True
    if not result["ok"] and not result["error"]:
        result["error"] = "自动修改后仍存在错误" + ("（已回退）" if restored else "")
    return result


# ---------------------------------------------------------------------------
# 文本输出（CLI / 测试用；TUI 有自己的彩色渲染）
# ---------------------------------------------------------------------------

def _ck_line(c: dict, name: str) -> str:
    if not c.get("ran"):
        return f"{name}: 跳过（{c.get('skipped', '未启用')}）"
    st = "✔ 通过" if c.get("ok") else "✘ 失败"
    t = f"（{c.get('elapsed')}s）" if c.get("elapsed") is not None else ""
    return f"{name}: {st}{t}"


def format_report_text(report: dict, include_ai: bool = True) -> str:
    lines: list[str] = []
    kind = "工程目录" if report.get("kind") == "dir" else "文件"
    lines.append(f"代码检查: {report.get('target')}  [{kind}]")
    if report.get("primary"):
        lines.append(f"主文件: {report.get('primary')}")
    lines.append(f"顶层模块: {report.get('top') or '(未识别)'}   文件: {', '.join(report.get('files') or []) or '(无)'}")
    if report.get("notes"):
        for n in report["notes"]:
            lines.append(f"提示: {n}")
    checks = report.get("checks") or {}
    lines.append("")
    lines.append("检查项:")
    lines.append("  - " + _ck_line(checks.get("vlog") or {}, "ModelSim vlog"))
    q = checks.get("quartus") or {}
    lines.append("  - " + _ck_line(q, "Quartus Analysis&Synthesis"))
    lr = checks.get("lint") or {}
    lines.append(f"  - 静态 lint: 错误 {lr.get('errors', 0)} / 警告 {lr.get('warnings', 0)}"
                 + (f"（{lr.get('error')}）" if lr.get("error") else ""))
    lines.append("")
    lines.append("结论: " + ("✔ 语法/综合检查通过" if report.get("ok") else "✘ 存在错误，需要修改")
                 + (f"（错误 {len(report.get('errors') or [])} / 警告 {len(report.get('warnings') or [])}）"))
    issues = report.get("issues") or []
    if issues:
        lines.append("")
        lines.append("问题:")
        for i, it in enumerate(issues[:24], 1):
            sev = {"error": "错误", "warning": "警告", "info": "提示"}.get(it.get("severity"), "问题")
            src = it.get("source", "")
            loc = ""
            if it.get("file"):
                loc = f"{it['file']}:{it['line']} " if it.get("line") else f"{it['file']} "
            lines.append(f"  {i}. [{sev}/{src}] {loc}{it.get('message', '')}")
        if len(issues) > 24:
            lines.append(f"  ...（还有 {len(issues) - 24} 条）")
    sugg = report.get("suggestions") or []
    if sugg:
        lines.append("")
        lines.append("修改意见（规则）:")
        for i, it in enumerate(sugg, 1):
            lines.append(f"  {i}. [{it.get('severity', '建议')}] {it.get('text', '')}")
    if include_ai:
        ai = report.get("ai") or {}
        ai_items = report.get("ai_suggestions") or []
        lines.append("")
        if ai.get("used") and ai_items:
            lines.append(f"AI 审查建议（{ai.get('model', '')}）:")
            for i, it in enumerate(ai_items, 1):
                lines.append(f"  {i}. [{it.get('severity', '建议')}] {it.get('text', '')}")
        elif ai.get("error"):
            lines.append(f"AI 审查建议: 未生成（{ai.get('error')}）")
        else:
            lines.append("AI 审查建议: 未启用")
    return "\n".join(lines)


def public_report(report: dict) -> dict:
    """去掉大字段（代码/内部 info），用于 JSON 输出与记录。"""
    keys = ("ok", "target", "kind", "base_dir", "top", "primary", "files", "design",
            "testbench", "qsf", "checks", "issues", "errors", "warnings", "infos",
            "suggestions", "ai_suggestions", "ai", "degraded", "notes", "elapsed")
    return {k: report.get(k) for k in keys}
