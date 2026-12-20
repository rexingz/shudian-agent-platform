# -*- coding: utf-8 -*-
"""「按用户要求修改已有工程」的意图识别与目标定位。

纯逻辑模块（不依赖 TUI / Ollama / EDA），便于单元测试与被 TUI 复用：
- ``looks_like_edit(text)``：是否包含修改类动词；
- ``resolve_target(text, current, roots)``：从用户话语里找出要修改的工程目录；
- ``is_edit_request(text, current, roots)``：综合判断是否应走「修改代码」流程。
"""
from __future__ import annotations

import os
import re
from pathlib import Path

# 修改类动词/短语（「生成/创建/写一个」不算，避免把新建工程误判成修改）
EDIT_ACTIONS = (
    r"(修改|改一下|改一改|改成|改为|改到|调整|增加|添加|加上|加一个|加个|新增|"
    r"删除|删掉|去掉|移除|换成|替换|升级|优化|修复|修一下|完善|扩展|更新|重写|重构|"
    r"补上|补一个|补齐|变成|改为|改成)"
)
REF_CURRENT = r"(当前|这个|该|刚才|刚刚|上一个|上面|之前的|已有|现有|原来|原工程|本项目|本工程)"
# 强指代：明确指「当前这个工程」，用于「给这个工程生成/补一个 testbench」这类修改请求
REF_PROJECT = r"(当前工程|当前项目|这个工程|这个项目|该项目|本项目|本工程|刚才|刚刚|上一个|上面的|之前的|已有|现有|原来|原工程)"
# 明确的新建意图（当没有指代当前工程/具体工程名时，优先按「新建」处理）
GENERATE_RE = re.compile(
    r"(编写|写一?个|写个|帮我写|生成|实现|设计|创建|新建|建立|搭建|做一?个|搞一?个|弄一?个)"
    r"[^。；\n]{0,40}"
    r"(verilog|代码|工程|项目|模块|电路|全加器|半加器|加法器|减法器|计数器|分频|译码|"
    r"选择器|mux|uart|串口|fifo|触发器|寄存器|状态机|数码管|灯|扫描|移位|萤火虫|脉冲)",
    re.I,
)
_EXPLICIT_PATH_RE = re.compile(
    r"""(?:"([^"\n]{2,200})"|“([^”\n]{2,200})”|'([^'\n]{2,200})'|"""
    r"""([A-Za-z]:[\\/][^\s"'，。；,;：]+))"""
)
_REL_TOKEN_RE = re.compile(r"[^\s\"'“”，。；,;：]+[\\/][^\s\"'“”，。；,;：]*")

# 中文功能词 → 常见工程目录名（用户说「把全加器加上使能」时定位到 full_adder）
PROJECT_HINTS = {
    "全加器": ["full_adder"],
    "半加器": ["half_adder"],
    "减法器": ["subtractor"],
    "计数器": ["counter"],
    "分频器": ["divider"],
    "分频": ["divider"],
    "译码器": ["decoder"],
    "选择器": ["mux"],
    "消抖": ["debounce"],
    "串口": ["uart_tx"],
    "uart": ["uart_tx"],
    "状态机": ["fsm"],
    "交通灯": ["traffic_light"],
    "红绿灯": ["traffic_light"],
    "流水灯": ["flow_led"],
    "数码管": ["display"],
    "动态扫描": ["display"],
    "萤火虫": ["exp8", "firefly"],
    "实验1": ["exp1"], "实验2": ["exp2"], "实验3": ["exp3"], "实验4": ["exp4"],
    "实验5": ["exp5"], "实验6": ["exp6"], "实验7": ["exp7"], "实验8": ["exp8"],
}


def looks_like_edit(text: str) -> bool:
    """是否出现修改类动词（不判断目标是否存在）。"""
    return bool(re.search(EDIT_ACTIONS, text or ""))


def looks_like_edit_request(text: str) -> bool:
    """修改类请求：有修改动词，或强指代当前工程 + 生成/补/改类动作。"""
    text = text or ""
    if looks_like_edit(text):
        return True
    return bool(re.search(REF_PROJECT, text)
                and re.search(r"(生成|写一?个|写个|补|补上|加|改|更新|重做|新增|完善)", text))


def _has_design(d: Path) -> bool:
    """目录里是否有 Verilog 设计或 Quartus 工程。"""
    try:
        if not d.is_dir():
            return False
        if any(d.glob("*.v")):
            return True
        return any(d.glob("*.qpf"))
    except OSError:
        return False


def _clean_path_token(s: str) -> str:
    s = (s or "").strip().strip('"\'“”`')
    s = re.sub(r"[，。；,;：:）)】\]]+$", "", s).strip()
    return os.path.expanduser(s)


def _iter_projects(roots) -> list[Path]:
    """收集可能被修改的工程目录（目录本身或其下 1~2 层）。"""
    out: list[Path] = []
    seen: set[str] = set()

    def add(p: Path) -> None:
        try:
            key = str(p.resolve()).lower()
        except OSError:
            key = str(p).lower()
        if key not in seen:
            seen.add(key)
            out.append(p)

    for root in roots:
        if not root:
            continue
        r = Path(root)
        if not r.exists():
            continue
        if _has_design(r):
            add(r)
            continue
        try:
            children = sorted(r.iterdir(), key=lambda x: x.name.lower())
        except OSError:
            continue
        for p in children:
            if not p.is_dir() or p.name.startswith(("_", ".")):
                continue
            if _has_design(p):
                add(p)
                continue
            try:
                for q in p.iterdir():
                    if q.is_dir() and _has_design(q):
                        add(q)
            except OSError:
                pass
    return out


def resolve_target(text: str, current: Path | str | None = None,
                   roots=()) -> Path | None:
    """从用户输入定位要修改的工程目录；找不到返回 None。

    优先级：显式路径（引号/盘符/相对路径）→ 文本中提到的工程名 → 当前工程。
    """
    text = text or ""
    cur = Path(current) if current else None
    candidates: list[Path] = []

    # 1) 显式路径（引号内 / 盘符路径 / 带分隔符的相对路径）
    raw_candidates: list[str] = []
    for m in _EXPLICIT_PATH_RE.finditer(text):
        raw_candidates.append(next(g for g in m.groups() if g))
    for m in _REL_TOKEN_RE.finditer(text):
        tok = m.group(0)
        if re.match(r"^[A-Za-z]+://", tok):
            continue
        raw_candidates.append(tok)
    for raw in raw_candidates:
        s = _clean_path_token(raw)
        if not s:
            continue
        p = Path(s)
        tries = [p] if p.is_absolute() else [Path.cwd() / p, cur / p if cur else None,
                                             *[Path(r) / p for r in roots if r]]
        for t in tries:
            if t is not None and _has_design(t):
                return t.resolve()

    # 2) 文本中提到的工程名（按名称长度从长到短匹配）
    search_roots = list(roots)
    if cur is not None:
        search_roots.append(cur.parent)
    projects = _iter_projects(search_roots)
    low = text.lower()
    name_hits: list[tuple[int, Path]] = []
    for p in projects:
        name = p.name
        if len(name) >= 3 and name.lower() in low:
            name_hits.append((len(name), p))
    if name_hits:
        name_hits.sort(key=lambda x: x[0], reverse=True)
        return name_hits[0][1]

    # 2.5) 中文功能词 → 工程名（如「把全加器加上使能」→ full_adder；「实验8」→ *_exp8）
    by_name = {p.name.lower(): p for p in projects}
    hint_hits: list[Path] = []
    for term, target_names in PROJECT_HINTS.items():
        if term not in low:
            continue
        for target_name in target_names:
            t = target_name.lower()
            for name, p in by_name.items():
                if name == t or name.endswith("_" + t):
                    hint_hits.append(p)
                    break
    if hint_hits:
        return hint_hits[0]

    # 3) 当前工程
    if cur is not None and _has_design(cur):
        return cur.resolve()
    return None


def is_edit_request(text: str, current: Path | str | None = None, roots=()) -> bool:
    """是否应进入「修改代码」流程（需要能定位到已有工程）。"""
    text = text or ""
    if not looks_like_edit_request(text):
        return False
    # 明确的「新建/生成」句子（且没有指代当前工程）→ 走生成流程，不当作修改。
    # 判定：生成动词出现在「把/将」或修改动词之前，说明用户是在要求新建一个东西。
    gen = GENERATE_RE.search(text)
    if gen and not re.search(REF_CURRENT, text):
        edit_m = re.search(EDIT_ACTIONS, text)
        edit_pos = edit_m.start() if edit_m else 10 ** 9
        ba_positions = [p for p in (text.find("把"), text.find("将")) if p >= 0]
        ba_pos = min(ba_positions) if ba_positions else 10 ** 9
        if gen.start() <= min(edit_pos, ba_pos):
            return False
    cur = Path(current) if current else None
    target = resolve_target(text, cur, roots)
    if target is None:
        return False
    return True
