# -*- coding: utf-8 -*-
"""模型工具调用协议：解析模型输出中的 ```tool 块并执行受控工具。

协议（小模型友好，JSON 一行）：
```tool
{"name": "read_file", "args": {"path": "foo.v"}}
```
工具返回值以 Observation 文本回填给模型。
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

TOOL_BLOCK_RE = re.compile(r"```tool\s*\n(.*?)```", re.S)


class ToolRegistry:
    def __init__(self, root: Path, eda_mod=None, pdf_mod=None, skills=None, cfg=None):
        self.root = Path(root).resolve()
        self.eda = eda_mod
        self.pdf = pdf_mod
        self.skills = skills
        self.cfg = cfg
        self.tools: dict[str, dict] = {}

    # ---------------------------------------------------------------- 注册
    def register(self, name: str, description: str, params: dict, fn) -> None:
        self.tools[name] = {"description": description, "params": params, "fn": fn}

    def register_defaults(self) -> None:
        self.register("read_file", "读取工程内文本文件", {"path": "相对工程根的路径"}, self._read_file)
        self.register("write_file", "写入工程内文本文件（覆盖）", {"path": "...", "content": "..."}, self._write_file)
        self.register("list_dir", "列出工程目录", {"path": "相对路径，默认 ."}, self._list_dir)
        self.register("run_shell", "在工程目录运行命令并返回输出", {"command": "...", "timeout": "秒"}, self._run_shell)
        self.register("quartus_compile", "Quartus 编译当前工程并返回错误", {"dir": "工程目录", "flow": "compile|map"}, self._quartus)
        self.register("modelsim_sim", "ModelSim 仿真并生成 VCD 波形", {"dir": "工程目录", "top": "testbench 顶层", "run_time": "仿真时长"}, self._modelsim)
        self.register("render_wave", "把 VCD 渲染成 PNG 波形图", {"vcd": "vcd 路径", "out": "png 输出路径"}, self._render_wave)
        self.register("pdf_extract", "提取 PDF 文本", {"path": "pdf 路径", "pages": "如 1-5"}, self._pdf_extract)
        self.register("skill_reference", "读取已启用技能的参考文件", {"skill": "技能名", "file": "文件名"}, self._skill_ref)

    def spec_text(self) -> str:
        lines = []
        for name, t in self.tools.items():
            ps = ", ".join(f"{k}: {v}" for k, v in (t["params"] or {}).items())
            lines.append(f"- {name}({ps}): {t['description']}")
        return "\n".join(lines)

    # ---------------------------------------------------------------- 解析
    @staticmethod
    def parse_calls(text: str) -> list[dict]:
        calls = []
        for m in TOOL_BLOCK_RE.finditer(text):
            raw = m.group(1).strip()
            try:
                obj = json.loads(raw)
                if isinstance(obj, dict) and "name" in obj:
                    calls.append({"name": obj["name"], "args": obj.get("args") or obj.get("arguments") or {}})
            except Exception:
                # 宽松解析 name: xxx / args: {...}
                nm = re.search(r"\"?name\"?\s*[:=]\s*\"?([A-Za-z_]\w*)", raw)
                if nm:
                    calls.append({"name": nm.group(1), "args": {}})
        return calls

    @staticmethod
    def strip_calls(text: str) -> str:
        return TOOL_BLOCK_RE.sub("", text).strip()

    # ---------------------------------------------------------------- 执行
    def execute(self, name: str, args: dict) -> str:
        t = self.tools.get(name)
        if not t:
            return f"ERROR: 未知工具 {name}。可用工具: {', '.join(self.tools)}"
        try:
            result = t["fn"](**args)
            if isinstance(result, str):
                return result[:8000]
            return json.dumps(result, ensure_ascii=False)[:8000]
        except Exception as e:
            return f"ERROR: 工具 {name} 执行失败: {type(e).__name__}: {e}"

    def _safe(self, path: str) -> Path:
        p = (self.root / path).resolve()
        if not str(p).startswith(str(self.root)):
            raise PermissionError(f"路径越界（只允许工程目录内）: {path}")
        return p

    def _read_file(self, path: str) -> str:
        p = self._safe(path)
        if not p.exists():
            return f"ERROR: 文件不存在 {path}"
        return p.read_text(encoding="utf-8", errors="replace")[:20000]

    def _write_file(self, path: str, content: str) -> str:
        p = self._safe(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        return f"OK: 已写入 {path} ({len(content)} 字符)"

    def _list_dir(self, path: str = ".") -> str:
        p = self._safe(path)
        if not p.exists():
            return f"ERROR: 目录不存在 {path}"
        items = []
        for it in sorted(p.iterdir()):
            items.append(f"{'[D]' if it.is_dir() else '   '} {it.name}" + (f"  {it.stat().st_size}B" if it.is_file() else ""))
        return "\n".join(items) or "(空目录)"

    def _run_shell(self, command: str, timeout: int = 120) -> str:
        try:
            r = subprocess.run(command, shell=True, cwd=str(self.root), capture_output=True,
                               text=True, encoding="utf-8", errors="replace", timeout=int(timeout))
            out = (r.stdout or "")[-6000:]
            err = (r.stderr or "")[-2000:]
            return f"exit={r.returncode}\n{out}\n{err}".strip()
        except subprocess.TimeoutExpired:
            return f"ERROR: 命令超时（{timeout}s）"
        except Exception as e:
            return f"ERROR: {e}"

    def _quartus(self, dir: str = ".", flow: str = "compile") -> dict:
        if not self.eda:
            return {"ok": False, "error": "EDA 模块未就绪"}
        d = self._safe(dir)
        return self.eda.quartus_compile(d, flow=flow)

    def _modelsim(self, dir: str = ".", top: str = "", run_time: str = "1 ms") -> dict:
        if not self.eda:
            return {"ok": False, "error": "EDA 模块未就绪"}
        d = self._safe(dir)
        srcs = sorted(str(x.name) for x in d.glob("*.v"))
        return self.eda.modelsim_sim(srcs, top, d, run_time=run_time)

    def _render_wave(self, vcd: str, out: str) -> dict:
        if not self.eda:
            return {"ok": False, "error": "EDA 模块未就绪"}
        return self.eda.render_waveform(self._safe(vcd), self._safe(out))

    def _pdf_extract(self, path: str, pages: str = "") -> dict:
        if not self.pdf:
            return {"ok": False, "error": "PDF 模块未就绪"}
        libs = self.cfg.get("paths.pdf_libs") if self.cfg else None
        return self.pdf.extract(path, pages or None, libs_dir=libs)

    def _skill_ref(self, skill: str, file: str) -> str:
        if not self.skills:
            return "ERROR: 技能库未就绪"
        s = self.skills.get(skill)
        if not s:
            return f"ERROR: 技能不存在 {skill}"
        txt = s.read_reference(file)
        return txt[:20000] if txt else f"ERROR: 参考文件不存在 {file}"
