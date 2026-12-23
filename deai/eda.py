# -*- coding: utf-8 -*-
"""EDA 能力封装：延迟加载 tools/eda 模块，避免平台启动时依赖 Quartus/ModelSim。"""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = ROOT / "tools"
_eda = None
_err: str | None = None


def _load():
    global _eda, _err
    if _eda is not None:
        return _eda
    if TOOLS_DIR.is_dir() and str(TOOLS_DIR) not in sys.path:
        sys.path.insert(0, str(TOOLS_DIR))
    try:
        mod = importlib.import_module("eda")
        missing = [n for n in ("env_report", "quartus_compile", "modelsim_sim", "vlog_check",
                               "render_waveform")
                   if not hasattr(mod, n)]
        if missing:
            _err = f"tools/eda 缺少接口: {', '.join(missing)}（模块可能仍在开发/未完成）"
            _eda = None
            return None
        _eda = mod
        _err = None
        return _eda
    except Exception as e:
        _err = f"{type(e).__name__}: {e}"
        return None


def available() -> bool:
    return _load() is not None


def error() -> str | None:
    return _err


def env_report() -> dict:
    mod = _load()
    if mod is None:
        return {"ok": False, "error": f"EDA 模块未就绪: {_err}"}
    try:
        return mod.env_report()
    except Exception as e:
        return {"ok": False, "error": f"env_report 失败: {e}"}


def quartus_compile(project_dir: str | Path, top: str | None = None, timeout: int = 600,
                    flow: str = "compile") -> dict:
    mod = _load()
    if mod is None:
        return {"ok": False, "log": "", "errors": [{"file": "", "line": None,
                "message": f"EDA 模块未就绪: {_err}"}], "warnings": []}
    try:
        try:
            return mod.quartus_compile(str(project_dir), top=top, timeout=timeout, flow=flow)
        except TypeError:
            return mod.quartus_compile(str(project_dir), top=top, timeout=timeout)
    except Exception as e:
        return {"ok": False, "log": "", "errors": [{"file": "", "line": None,
                "message": f"quartus_compile 异常: {e}"}], "warnings": []}


def modelsim_sim(srcs: list[str], top: str, project_dir: str | Path, run_time: str = "1 ms",
                 timeout: int = 300, wave_signals: list[str] | None = None) -> dict:
    mod = _load()
    if mod is None:
        return {"ok": False, "log": "", "errors": [{"file": "", "line": None,
                "message": f"EDA 模块未就绪: {_err}"}], "vcd": None, "wlf": None}
    try:
        return mod.modelsim_sim([str(s) for s in srcs], top, str(project_dir),
                                run_time=run_time, timeout=timeout, wave_signals=wave_signals)
    except TypeError:
        return mod.modelsim_sim([str(s) for s in srcs], top, str(project_dir),
                                run_time=run_time, timeout=timeout)
    except Exception as e:
        return {"ok": False, "log": "", "errors": [{"file": "", "line": None,
                "message": f"modelsim_sim 异常: {e}"}], "vcd": None, "wlf": None}


def vlog_check(srcs: list[str] | str, project_dir: str | Path | None = None,
               timeout: int = 120) -> dict:
    """ModelSim vlog 仅编译（语法检查，不仿真）；见 tools/eda.vlog_check。"""
    mod = _load()
    if mod is None:
        return {"ok": False, "log": "", "errors": [{"file": "", "line": None,
                "message": f"EDA 模块未就绪: {_err}"}], "warnings": [], "elapsed": 0.0}
    if isinstance(srcs, (str, Path)):
        srcs = [srcs]
    try:
        return mod.vlog_check([str(s) for s in srcs],
                              project_dir=str(project_dir) if project_dir else None,
                              timeout=timeout)
    except TypeError:
        try:
            return mod.vlog_check([str(s) for s in srcs],
                                  project_dir=str(project_dir) if project_dir else None)
        except Exception as e:
            return {"ok": False, "log": "", "errors": [{"file": "", "line": None,
                    "message": f"vlog_check 异常: {e}"}], "warnings": [], "elapsed": 0.0}
    except Exception as e:
        return {"ok": False, "log": "", "errors": [{"file": "", "line": None,
                "message": f"vlog_check 异常: {e}"}], "warnings": [], "elapsed": 0.0}


def render_waveform(vcd_path: str | Path, out_png: str | Path,
                    signals: list[str] | None = None, title: str = "") -> dict:
    mod = _load()
    if mod is None:
        return {"ok": False, "png": None, "error": f"EDA 模块未就绪: {_err}"}
    try:
        return mod.render_waveform(str(vcd_path), str(out_png), signals=signals, title=title)
    except TypeError:
        return mod.render_waveform(str(vcd_path), str(out_png), signals=signals)
    except Exception as e:
        return {"ok": False, "png": None, "error": f"render_waveform 异常: {e}"}
