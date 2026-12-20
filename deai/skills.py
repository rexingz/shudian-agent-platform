# -*- coding: utf-8 -*-
"""技能（Skill）加载：扫描 skills/<name>/SKILL.md，解析 YAML frontmatter，支持启用/停用与引用文件。"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path


def _parse_frontmatter(text: str) -> tuple[dict, str]:
    """极简 frontmatter 解析：只支持 key: value（value 可多行续行、可用 > 折叠）。"""
    if not text.startswith("---"):
        return {}, text
    lines = text.splitlines()
    end = -1
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end = i
            break
    if end < 0:
        return {}, text
    meta: dict = {}
    key = None
    for line in lines[1:end]:
        if not line.strip() or line.strip().startswith("#"):
            continue
        m = re.match(r"^([A-Za-z0-9_\-]+)\s*:\s*(.*)$", line)
        if m and not line.startswith((" ", "\t")):
            key = m.group(1).strip()
            val = m.group(2).strip()
            meta[key] = val if val not in (">", "|", ">-", "|-") else ""
        elif key:
            meta[key] = (str(meta.get(key, "")) + " " + line.strip()).strip()
    body = "\n".join(lines[end + 1:])
    return meta, body


@dataclass
class Skill:
    name: str
    description: str = ""
    when_to_use: str = ""
    dir: Path = field(default_factory=Path)
    body: str = ""
    path: Path = field(default_factory=Path)

    @property
    def summary(self) -> str:
        return self.description or self.when_to_use or "(无描述)"

    def reference_files(self) -> list[Path]:
        ref = self.dir / "references"
        if not ref.is_dir():
            return []
        return sorted(p for p in ref.rglob("*") if p.is_file())

    def read_reference(self, rel_or_name: str) -> str | None:
        target = (self.dir / "references" / rel_or_name)
        if not target.exists():
            for p in self.reference_files():
                if p.name == rel_or_name:
                    target = p
                    break
        try:
            return target.read_text(encoding="utf-8", errors="replace")
        except Exception:
            return None

    def full_text(self) -> str:
        return self.body.strip()


class SkillLibrary:
    def __init__(self, skills_dir: Path):
        self.skills_dir = Path(skills_dir)
        self.skills: dict[str, Skill] = {}
        self.active: list[str] = []
        self.reload()

    def reload(self) -> None:
        self.skills = {}
        if not self.skills_dir.is_dir():
            return
        for d in sorted(self.skills_dir.iterdir()):
            f = d / "SKILL.md"
            if not (d.is_dir() and f.exists()):
                continue
            try:
                text = f.read_text(encoding="utf-8", errors="replace")
            except Exception:
                continue
            meta, body = _parse_frontmatter(text)
            name = str(meta.get("name") or d.name).strip()
            self.skills[name] = Skill(
                name=name,
                description=str(meta.get("description", "")).strip(),
                when_to_use=str(meta.get("when_to_use", meta.get("when-to-use", ""))).strip(),
                dir=d, body=body, path=f,
            )
        for n in list(self.active):
            if n not in self.skills:
                self.active.remove(n)

    # ------------------------------------------------------------------ 操作
    def list(self) -> list[Skill]:
        return [self.skills[n] for n in sorted(self.skills)]

    def get(self, name: str) -> Skill | None:
        if name in self.skills:
            return self.skills[name]
        low = name.lower()
        for n, s in self.skills.items():
            if n.lower() == low:
                return s
        return None

    def activate(self, name: str) -> bool:
        s = self.get(name)
        if not s:
            return False
        if s.name not in self.active:
            self.active.append(s.name)
        return True

    def deactivate(self, name: str) -> bool:
        s = self.get(name)
        target = s.name if s else name
        if target in self.active:
            self.active.remove(target)
            return True
        return False

    def clear_active(self) -> None:
        self.active = []

    # ------------------------------------------------------------- 上下文注入
    def context_text(self, max_chars: int = 12000) -> str:
        parts: list[str] = []
        used = 0
        for name in self.active:
            s = self.skills.get(name)
            if not s:
                continue
            body = s.full_text()
            remain = max_chars - used
            if remain <= 200:
                break
            if len(body) > remain:
                body = body[:remain] + "\n…（技能内容过长已截断，可用 /skill ref <文件> 查看参考）"
            parts.append(f"### 已启用技能: {s.name}\n{s.description}\n\n{body}")
            used += len(body)
        return "\n\n".join(parts)

    # --------------------------------------------------------- 按需求检索内容
    KEYWORD_GROUPS = {
        "mux": ["选择器", "mux", "数据选择", "二选一", "2选1", "4选1"],
        "adder": ["全加器", "半加器", "加法器", "减法器", "组合逻辑"],
        "decoder": ["译码", "七段", "段码", "共阴", "灯效", "流动"],
        "counter": ["计数", "可逆", "进位", "借位", "十进制"],
        "divider": ["分频", "占空比"],
        "scan": ["扫描", "数码管", "动态显示", "位选"],
        "debounce": ["消抖", "抖动", "按键", "稳定"],
        "fsm": ["状态机", "fsm", "状态"],
        "uart": ["uart", "串口", "波特率", "9600", "8n1", "串行"],
        "pulse": ["萤火虫", "外星", "脉冲", "边沿检测", "同步", "定宽", "虫后", "哨虫", "信虫", "0.3ms", "0.1ms"],
        "hier": ["层次化", "子模块", "顶层", "例化"],
    }

    @classmethod
    def _keywords(cls, requirement: str) -> set[str]:
        text = requirement.lower()
        hit = set()
        for group, words in cls.KEYWORD_GROUPS.items():
            if any(w.lower() in text for w in words):
                hit.add(group)
        return hit

    @staticmethod
    def _split_sections(text: str, level: int = 2) -> list[tuple[str, str]]:
        prefix = "#" * level + " "
        out: list[tuple[str, str]] = []
        cur_title, cur_lines = None, []
        for line in text.splitlines():
            if line.startswith(prefix):
                if cur_title is not None:
                    out.append((cur_title, "\n".join(cur_lines).strip()))
                cur_title, cur_lines = line[len(prefix):].strip(), []
            else:
                cur_lines.append(line)
        if cur_title is not None:
            out.append((cur_title, "\n".join(cur_lines).strip()))
        return out

    def _match_sections(self, path: Path, groups: set[str], level: int,
                        exp_no: str | None, limit: int, max_chars: int) -> list[str]:
        """按章节标题匹配（标题比正文更能代表主题，避免把无关章节带进来）。"""
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except Exception:
            return []
        picked: list[str] = []
        used = 0
        words: list[str] = []
        for g in groups:
            words.extend(w.lower() for w in self.KEYWORD_GROUPS.get(g, []))
        for title, body in self._split_sections(text, level):
            low_title = title.lower()
            match = bool(exp_no and f"exp{exp_no}" in low_title)
            if not match:
                match = any(w in low_title for w in words)
            if not match:
                continue
            section = f"### {title}\n{body}"
            if used + len(section) > max_chars:
                section = section[: max(0, max_chars - used)]
            if not section.strip():
                break
            picked.append(section)
            used += len(section)
            if len(picked) >= limit or used >= max_chars:
                break
        return picked

    def context_for(self, requirement: str, max_chars: int = 12000) -> str:
        """按需求挑选：技能主文件 + 对应实验章节 + 对应模板 + 真实项目模板。"""
        if not self.active:
            return ""
        base_skill = self.skills.get(self.active[0])
        if not base_skill:
            return self.context_text(max_chars)
        groups = self._keywords(requirement)
        m = re.search(r"(?:实验|exp)\s*[-_]?\s*(\d+)", requirement, re.I)
        exp_no = m.group(1) if m else None

        parts: list[str] = []
        core = base_skill.full_text().strip()
        core_budget = min(4600, max_chars // 2)
        parts.append(core[:core_budget] + ("\n…（技能主文件已截断）" if len(core) > core_budget else ""))

        refs = base_skill.dir / "references"
        proj = self._match_sections(refs / "projects.md", groups, 2, exp_no, 1, 2600)
        parts.extend(proj)
        pat = self._match_sections(refs / "patterns.md", groups, 2, exp_no, 2, 3000)
        parts.extend(pat)
        real = self._match_sections(refs / "real-projects.md", groups, 2, exp_no, 2, 2600)
        parts.extend(real)
        out = "\n\n".join(p for p in parts if p).strip()
        return out[:max_chars]


    def index_text(self) -> str:
        if not self.skills:
            return "（暂无可用技能）"
        lines = []
        for s in self.list():
            lines.append(f"- {s.name}: {s.summary}")
        return "\n".join(lines)


def load(skills_dir: str | Path) -> SkillLibrary:
    return SkillLibrary(Path(skills_dir))
