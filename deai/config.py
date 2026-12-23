# -*- coding: utf-8 -*-
"""平台配置加载（config/settings.json + config/pins.json）。"""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"

DEFAULTS = {
    "platform_name": "数电 Agent 平台",
    "version": "1.2.0",
    "model": "qwen2.5-coder:7b",
    "ollama": {
        "host": "http://127.0.0.1:11434",
        "exe": "",
        "models_dir": "",
        "auto_start": True,
        "start_timeout": 40,
    },
    "generation": {
        "num_ctx": 12288,
        "temperature": 0.2,
        "top_p": 0.9,
        "think": False,
        "review": True,
        "max_history_chars": 24000,
        "max_tool_rounds": 3,
    },
    "review": {
        "use_ai": True,
        "use_vlog": True,
        "use_quartus": True,
        "max_files": 60,
    },
    "paths": {
        "skills": "skills",
        "sessions": "sessions",
        "projects": "workspace/projects",
        "outputs": "workspace/outputs",
        "pdf_libs": "",
    },
    "skills": {"default": ["verilog-codegen"], "pdf": "pdf-reader"},
    "agent": {
        "auto_route": True,
        "auto_apply": True,
    },
    "eda": {
        "quartus_bin": "D:\\quartus\\quartus\\bin64",
        "modelsim_bin": "D:\\quartus\\modelsim_ase\\win32aloem",
        "modelsim_ini": "D:\\quartus\\modelsim_ase\\modelsim.ini",
        "family": "Cyclone IV E",
        "device": "EP4CE6E22C8",
    },
}


def _deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def _read_json(path: Path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except Exception:
        return default


class Config:
    def __init__(self, settings_path: Path | None = None):
        self.root = ROOT
        raw = _read_json(settings_path or CONFIG_DIR / "settings.json", {})
        self.data = _deep_merge(DEFAULTS, raw)
        self.pins = _read_json(CONFIG_DIR / "pins.json", {})
        self._resolve_paths()

    def _resolve_paths(self) -> None:
        for key in ("skills", "sessions", "projects", "outputs", "pdf_libs"):
            p = Path(self.data["paths"][key])
            if not p.is_absolute():
                p = (self.root / p).resolve()
            self.data["paths"][key] = str(p)
        for d in ("sessions", "projects", "outputs"):
            Path(self.data["paths"][d]).mkdir(parents=True, exist_ok=True)
        (self.root / ".logs").mkdir(parents=True, exist_ok=True)

    # --- 便捷访问 ---
    def get(self, dotted: str, default=None):
        cur = self.data
        for part in dotted.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return default
            cur = cur[part]
        return cur

    @property
    def model(self) -> str:
        return self.data["model"]

    @property
    def skills_dir(self) -> Path:
        return Path(self.data["paths"]["skills"])

    @property
    def sessions_dir(self) -> Path:
        return Path(self.data["paths"]["sessions"])

    @property
    def projects_dir(self) -> Path:
        return Path(self.data["paths"]["projects"])

    @property
    def outputs_dir(self) -> Path:
        return Path(self.data["paths"]["outputs"])

    def save(self) -> None:
        path = CONFIG_DIR / "settings.json"
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=2)


def load(settings_path: str | os.PathLike | None = None) -> Config:
    return Config(Path(settings_path) if settings_path else None)
