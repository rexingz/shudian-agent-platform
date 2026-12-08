# -*- coding: utf-8 -*-
"""会话管理：历史消息持久化到 sessions/<id>.json。"""
from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Session:
    id: str
    model: str
    messages: list[dict] = field(default_factory=list)
    created: float = field(default_factory=time.time)
    updated: float = field(default_factory=time.time)
    meta: dict = field(default_factory=dict)

    @staticmethod
    def new(model: str, title: str = "") -> "Session":
        sid = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
        return Session(id=sid, model=model, meta={"title": title})

    @property
    def title(self) -> str:
        if self.meta.get("title"):
            return self.meta["title"]
        for m in self.messages:
            if m.get("role") == "user":
                t = m.get("content", "").strip().replace("\n", " ")
                return (t[:36] + "…") if len(t) > 36 else t
        return "(空会话)"

    def add(self, role: str, content: str) -> None:
        self.messages.append({"role": role, "content": content})
        self.updated = time.time()

    # ---------------------------------------------------------------- 持久化
    def save(self, sessions_dir: Path) -> Path:
        sessions_dir.mkdir(parents=True, exist_ok=True)
        path = sessions_dir / f"{self.id}.json"
        data = {
            "id": self.id, "model": self.model, "created": self.created,
            "updated": self.updated, "meta": self.meta, "messages": self.messages,
        }
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(path)
        return path

    @staticmethod
    def load(path: Path) -> "Session":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return Session(
            id=data.get("id", Path(path).stem), model=data.get("model", ""),
            messages=data.get("messages", []), created=data.get("created", time.time()),
            updated=data.get("updated", time.time()), meta=data.get("meta", {}),
        )

    @staticmethod
    def list_all(sessions_dir: Path) -> list[dict]:
        out = []
        if not sessions_dir.is_dir():
            return out
        for p in sorted(sessions_dir.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                out.append({
                    "id": data.get("id", p.stem),
                    "title": (data.get("meta") or {}).get("title") or "",
                    "model": data.get("model", ""),
                    "updated": data.get("updated", 0),
                    "count": len(data.get("messages", [])),
                })
            except Exception:
                continue
        return out

    @staticmethod
    def latest(sessions_dir: Path) -> "Session | None":
        if not sessions_dir.is_dir():
            return None
        files = sorted(sessions_dir.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True)
        if not files:
            return None
        try:
            return Session.load(files[0])
        except Exception:
            return None

    # ------------------------------------------------------------------ 上下文
    def context_messages(self, system_prompt: str, max_chars: int = 24000,
                         max_turns: int = 30) -> list[dict]:
        """系统提示 + 近期历史，按字符预算裁剪（保留最近对话）。"""
        budget = max_chars
        picked: list[dict] = []
        for m in reversed(self.messages[-max_turns * 2:]):
            c = m.get("content", "")
            if len(c) > budget:
                break
            picked.append(m)
            budget -= len(c)
        picked.reverse()
        return [{"role": "system", "content": system_prompt}] + picked
