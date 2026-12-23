# -*- coding: utf-8 -*-
"""交互式 TUI（prompt_toolkit 输入 + ANSI 面板输出 + 流式 token + 斜杠命令）。"""
from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
from pathlib import Path

from prompt_toolkit import PromptSession
from prompt_toolkit.completion import Completer, Completion
from prompt_toolkit.formatted_text import HTML
from prompt_toolkit.history import FileHistory
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.auto_suggest import AutoSuggestFromHistory

from .ui import C, dwidth, err, info, ok, panel_close, panel_title, term_width, warn
from .agent import Engineer, parse_file_bundle
from . import edit as edit_mod
from . import review as review_mod
from . import pathutil
from .session import Session
from .ui import StreamPrinter

COMMANDS = {
    "/help": "显示帮助",
    "/models": "列出本地模型",
    "/model": "切换模型: /model <名称>",
    "/new": "新建会话",
    "/sessions": "查看历史会话",
    "/load": "加载会话: /load <id>",
    "/save": "保存当前会话",
    "/clear": "清空当前会话上下文",
    "/skill": "技能: /skill list|on <名>|off <名>|show <名>|ref <技能> <文件>",
    "/pdf": "读 PDF 并总结/生成代码: /pdf <文件> [页码] [要求]（支持引号/空格/目录）",
    "/code": "生成 Verilog 工程: /code <实验要求>（说「放在桌面/某个目录」会自动建目录）",
    "/agent": "全自动: 生成→编译→改错→仿真→波形: /agent <实验要求>",
    "/edit": "按你的要求修改已有工程（备份→模型改代码→编译→仿真→波形）: /edit <修改要求>（当前/指定工程）",
    "/check": "检查指定路径代码语法并给修改意见（可自动修改）: /check <文件.v/工程目录> [--no-ai] [--fix]",
    "/compile": "Quartus 编译当前/指定工程: /compile [目录]",
    "/sim": "ModelSim 仿真并出波形: /sim [目录] [testbench]",
    "/wave": "渲染 VCD 波形: /wave <vcd文件> [png]",
    "/env": "检查 Quartus/ModelSim/Ollama 环境",
    "/tools": "列出可用工具",
    "/system": "查看当前系统提示词",
    "/proj": "列出已生成工程",
    "/cd": "切换工程目录: /cd <目录>",
    "/pwd": "显示当前工程目录",
    "/quit": "退出",
}


class SlashCompleter(Completer):
    def __init__(self, tui):
        self.tui = tui

    def get_completions(self, document, complete_event):
        text = document.text_before_cursor
        if not text.startswith("/"):
            return
        if " " not in text:
            for cmd in sorted(COMMANDS):
                if cmd.startswith(text):
                    yield Completion(cmd, start_position=-len(text), display_meta=COMMANDS[cmd])
            return
        cmd, _, arg = text.partition(" ")
        if cmd in ("/skill", "/load", "/model", "/cd", "/pdf", "/wave",
                   "/check", "/review", "/lint", "/syntax") and " " not in arg:
            for cand in self.tui.complete_arg(cmd, arg):
                yield Completion(cand, start_position=-len(arg))


class TUI:
    def __init__(self, cfg, client, skills):
        self.cfg = cfg
        self.client = client
        self.skills = skills
        self.session = Session.latest(cfg.sessions_dir) or Session.new(cfg.model)
        self.engineer = Engineer(cfg, client, skills)
        self.project_dir = cfg.projects_dir
        self._cancel = threading.Event()
        self.ps = None
        try:
            self.ps = PromptSession(
                history=FileHistory(str(cfg.root / ".logs" / "input_history")),
                completer=SlashCompleter(self),
                complete_while_typing=True,
                auto_suggest=AutoSuggestFromHistory(),
            )
        except Exception:
            # 非交互终端（管道/重定向/无控制台）退化为普通 input
            self.ps = None

    # ------------------------------------------------------------ 输入提示
    def _prompt_msg(self):
        skill = ",".join(self.skills.active) or "无技能"
        model = self.session.model.split(":")[0]
        return HTML(
            f"<style fg='#5fd7ff'><b>{model}</b></style>"
            f" <style fg='#808080'>· {skill} · {self.project_dir.name}</style>\n"
            f"<style fg='#87ff87'><b>❯</b></style> "
        )

    def _prompt_plain(self) -> str:
        skill = ",".join(self.skills.active) or "无技能"
        model = self.session.model.split(":")[0]
        sys.stdout.write(f"\n{C.BCYAN}{model}{C.RESET} {C.GRAY}· {skill} · {self.project_dir.name}{C.RESET}\n")
        sys.stdout.write(f"{C.BGREEN}❯{C.RESET} ")
        sys.stdout.flush()
        return input()

    def complete_arg(self, cmd: str, arg: str) -> list[str]:
        if cmd == "/skill":
            return [s.name for s in self.skills.list()] + ["list", "on", "off", "show", "ref"]
        if cmd == "/model":
            try:
                return [m.get("name", "") for m in self.client.list_models()]
            except Exception:
                return []
        if cmd in ("/load", "/sessions"):
            return [s["id"] for s in Session.list_all(self.cfg.sessions_dir)]
        if cmd == "/cd":
            return [p.name for p in self.cfg.projects_dir.iterdir() if p.is_dir()] if self.cfg.projects_dir.exists() else []
        if cmd in ("/pdf", "/wave"):
            base = Path(arg).parent if arg else self.cfg.root
            try:
                return [p.name for p in base.iterdir() if p.is_file()]
            except Exception:
                return []
        if cmd in ("/check", "/review", "/lint", "/syntax"):
            base = Path(arg).parent if arg else self.project_dir
            try:
                out = []
                for p in sorted(base.iterdir(), key=lambda x: x.name.lower()):
                    if p.is_dir() or p.suffix.lower() in (".v", ".sv", ".qpf", ".qsf"):
                        out.append(p.name + ("/" if p.is_dir() else ""))
                return out[:25]
            except Exception:
                return []
        return []

    # ---------------------------------------------------------------- 主循环
    def run(self) -> None:
        while True:
            try:
                line = (self.ps.prompt(self._prompt_msg()) if self.ps else self._prompt_plain()).strip()
            except KeyboardInterrupt:
                continue
            except EOFError:
                print()
                break
            if not line:
                continue
            if line.startswith("/"):
                if not self.dispatch(line):
                    break
            else:
                self.chat(line)

    # ---------------------------------------------------------------- 斜杠命令
    def dispatch(self, line: str) -> bool:
        m = re.match(r"^/([A-Za-z]+)\s*(.*)$", line, re.S)
        if not m:
            warn("命令格式：/命令 [参数]，输入 / 查看帮助")
            return True
        cmd = "/" + m.group(1).lower()
        rest = m.group(2).strip()
        args = rest.split()
        handler = {
            "/help": self.cmd_help, "/quit": self.cmd_quit, "/exit": self.cmd_quit,
            "/models": self.cmd_models, "/model": self.cmd_model,
            "/new": self.cmd_new, "/clear": self.cmd_clear, "/save": self.cmd_save,
            "/sessions": self.cmd_sessions, "/load": self.cmd_load,
            "/skill": self.cmd_skill, "/skills": self.cmd_skill,
            "/pdf": self.cmd_pdf, "/code": self.cmd_code, "/agent": self.cmd_agent,
            "/edit": self.cmd_edit, "/modify": self.cmd_edit, "/change": self.cmd_edit,
            "/check": self.cmd_check, "/review": self.cmd_check,
            "/lint": self.cmd_check, "/syntax": self.cmd_check,
            "/compile": self.cmd_compile, "/sim": self.cmd_sim, "/wave": self.cmd_wave,
            "/env": self.cmd_env, "/tools": self.cmd_tools, "/system": self.cmd_system,
            "/proj": self.cmd_proj, "/cd": self.cmd_cd, "/pwd": self.cmd_pwd,
        }.get(cmd)
        if not handler:
            warn(f"未知命令 {cmd}，输入 / 查看帮助")
            return True
        try:
            return handler(rest, args)
        except KeyboardInterrupt:
            print()
            warn("已中断")
            return True
        except Exception as e:
            err(f"{type(e).__name__}: {e}")
            return True

    # ---------------------------------------------------------------- 普通对话
    CODEGEN_ACTION = (
        r"(编写|写一|写个|写一个|帮我写|生成|实现|设计|创建|新建|建立|搭建|"
        r"做一|做个|搞一|搞个|弄一|弄个|画一|画个|给出|输出|来一)")
    CODEGEN_DOMAIN = (
        r"(verilog|代码|工程|项目|模块|电路|全加器|半加器|加法器|减法器|计数器|分频|译码|"
        r"选择器|mux|uart|串口|fifo|触发器|寄存器|状态机|数码管|灯|扫描|移位)")
    CODEGEN_RE = re.compile(CODEGEN_ACTION + r"[^。；\n]{0,60}" + CODEGEN_DOMAIN, re.I)
    CODEGEN_RE2 = re.compile(
        r"(verilog|代码|工程|项目)[^。；\n]{0,20}(编写|写|生成|实现|创建|建)", re.I)
    CODEGEN_RE3 = re.compile(
        r"(项目|工程)[^。；\n]{0,20}(放|存|建|生成|创建)|"
        r"(创建|新建|建立一个|建一个|生成)[^。；\n]{0,20}(项目|工程)", re.I)
    SAVE_RE = re.compile(
        r"(保存|生成|放到|写到|放在|存到|输出|创建|建)[^。；\n]{0,15}"
        r"(桌面|目录|文件夹|路径|[A-Za-z]:[\\/])", re.I)

    def system_prompt(self) -> str:
        from . import prompt
        return prompt.system_prompt(self.skills.context_text(), self.skills.index_text(),
                                    self.session.model, str(self.project_dir))

    def _is_codegen_request(self, text: str) -> bool:
        return bool(self.CODEGEN_RE.search(text) or self.CODEGEN_RE2.search(text)
                    or self.CODEGEN_RE3.search(text))

    def _save_intent(self, text: str) -> bool:
        return bool(self.SAVE_RE.search(text))

    def _project_roots(self) -> list:
        return [self.cfg.projects_dir, self.cfg.root / "examples"]

    def _review_roots(self) -> list:
        return review_mod.search_roots(self.cfg, self.project_dir)

    def chat(self, text: str) -> None:
        # 0) 「检查指定路径代码语法/给修改意见」→ 自动进入检查流程（优先于修改/新建）
        if self.cfg.get("agent.auto_route", True):
            roots = self._review_roots()
            if review_mod.looks_like_review_request(text, self.project_dir, roots):
                target = review_mod.resolve_target(text, self.project_dir, roots)
                if target is not None:
                    self._notice(f"检测到代码检查需求，进入检查流程（{target.name}）")
                    self.session.add("user", "[自动检查] " + text)
                    report = self._run_review(target)
                    if report:
                        self.session.add("assistant", self._review_summary(report))
                        self.session.save(self.cfg.sessions_dir)
                    return

        # 0) 「按我的要求修改代码」→ 自动进入修改流程（优先于新建/保存）
        if self.cfg.get("agent.auto_route", True) and edit_mod.looks_like_edit_request(text):
            roots = self._project_roots()
            target = edit_mod.resolve_target(text, self.project_dir, roots)
            if target is not None and edit_mod.is_edit_request(text, self.project_dir, roots):
                self._notice(f"检测到修改代码需求，进入修改流程（工程: {target.name}）")
                self.session.add("user", "[自动修改] " + text)
                result = self._run_edit(text, target)
                if result:
                    msg = (f"[自动修改工程] {result.get('project')} → {result.get('project_dir')}"
                           f"（改动: {', '.join(result.get('changed') or []) or '无'}；"
                           f"编译{'通过' if (result.get('compile') or {}).get('ok') else '未通过'}，"
                           f"仿真{'通过' if (result.get('sim') or {}).get('ok') else '未通过'}）")
                    self.session.add("assistant", msg)
                    self.session.save(self.cfg.sessions_dir)
                return
            if not self._is_codegen_request(text):
                warn("没找到要修改的工程：请在话里带上工程名/路径（如 full_adder、examples\\full_adder 或 "
                     "D:\\...），或先 /cd <工程目录>；也可以直接说“创建一个…项目”。")
                return

        # 1) 「保存/生成到桌面·目录」这类后续指令：把上一条回复里的代码落盘
        if self._save_intent(text) and not self._is_codegen_request(text):
            applied = self._apply_last_reply(text)
            if applied:
                self.session.add("user", text)
                self.session.add("assistant", applied)
                self.session.save(self.cfg.sessions_dir)
                return

        # 2) 自然语言代码生成需求 → 自动走 Agent 流程
        if self.cfg.get("agent.auto_route", True) and self._is_codegen_request(text):
            target = pathutil.detect_output_dir(text)
            self._notice("检测到代码生成需求，自动进入 Agent 流程"
                         + (f"（输出目录: {target}）" if target else ""))
            self.session.add("user", "[自动Agent] " + text)
            result = self._run_agent(text, full_compile=True, target_root=target)
            if result:
                msg = (f"[自动生成工程] {result.get('project')} → {result.get('project_dir')}"
                       f"（编译{'通过' if (result.get('compile') or {}).get('ok') else '未通过'}，"
                       f"仿真{'通过' if (result.get('sim') or {}).get('ok') else '未通过'}）")
                self.session.add("assistant", msg)
                self.session.save(self.cfg.sessions_dir)
            return

        panel_title(f"你  {C.GRAY}· {time.strftime('%H:%M:%S')}{C.RESET}", C.BGREEN)
        print(f"{C.GRAY}{text[:400]}{C.RESET}")
        panel_close("", C.BGREEN)
        self.session.add("user", text)
        sys_prompt = self.system_prompt()
        printer = StreamPrinter(show_spinner=True)
        printer.start()
        stats: dict = {}
        self._cancel.clear()
        full = ""
        try:
            for piece in self.engineer.stream_chat(self.session, text, sys_prompt, cancel=self._cancel):
                if piece.get("done"):
                    full = piece.get("full", "")
                    stats = piece.get("stats", {})
                    break
                printer.feed(piece["text"])
            full = printer.finish()
            panel_close(self._footer(stats), C.BCYAN)
            if full.strip():
                self.session.add("assistant", full)
                self.session.save(self.cfg.sessions_dir)
                # 模型如果直接按文件束输出，自动落盘（无需再 /code）
                if "===FILE" in full or "###FILE" in full:
                    applied = self._persist_code(full, text)
                    if applied:
                        self.session.add("assistant", applied)
                        self.session.save(self.cfg.sessions_dir)
                # 兜底：用户明确要项目/工程，但意图路由没命中 → 回复里有 Verilog 代码也落盘
                elif re.search(r"(项目|工程)", text) and (
                        re.search(r"```(?:verilog|v)\b", full, re.I)
                        or ("module " in full and "endmodule" in full)):
                    applied = self._persist_code(full, text)
                    if applied:
                        self.session.add("assistant", applied)
                        self.session.save(self.cfg.sessions_dir)
        except KeyboardInterrupt:
            printer.finish()
            panel_close("已手动中断", C.BYELLOW)
            self.session.add("user", text + "\n[用户中断]")
        except Exception as e:
            printer.finish()
            panel_close("", C.BCYAN)
            err(f"生成失败: {e}")

    # ------------------------------------------------------ 把回复中的代码落盘
    def _last_assistant_code(self) -> str:
        for m in reversed(self.session.messages):
            if m.get("role") != "assistant":
                continue
            c = m.get("content", "")
            if "```" in c or "===FILE" in c or "###FILE" in c:
                return c
        return ""

    def _apply_last_reply(self, text: str) -> str | None:
        content = self._last_assistant_code()
        if not content:
            warn("上一条回复里没有可保存的代码，请先描述要生成的电路（例如：编写一个全加器）")
            return None
        return self._persist_code(content, text, announce=True)

    def _persist_code(self, content: str, text: str, announce: bool = True) -> str | None:
        """把模型输出（文件束或代码块）写成完整工程目录，并做一次 Quartus 语法检查。"""
        files = parse_file_bundle(content, fallback=True)
        if not files:
            if announce:
                warn("模型回复中没有识别到 Verilog 代码块，无法落盘")
            return None
        from .agent import detect_top_from_files
        from . import scaffold, tbgen
        top = detect_top_from_files(files) or next(iter(files)).rsplit(".", 1)[0]
        target = pathutil.detect_output_dir(text) or self.cfg.projects_dir
        folder = Path(target) / top
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except Exception as e:
            err(f"无法创建目录 {folder}: {e}")
            return None
        self.engineer.apply_files(folder, files)
        self.engineer._cleanup_modules(folder, files)
        vf = [f for f in files if f.endswith(".v")]
        scaffold.write_project(folder, top, vf, self.cfg.pins,
                               self.cfg.get("eda.family"), self.cfg.get("eda.device"))
        if not any(f.endswith(("_test.v", "_tb.v")) for f in files):
            tbgen.write_testbench(folder, top)
        status = "未检查编译"
        try:
            from . import eda as eda_mod
            if eda_mod.available():
                comp = eda_mod.quartus_compile(folder, top=top, timeout=180, flow="map")
                status = "编译通过" if comp.get("ok") else "编译未通过（可 /compile 或 /agent 自动修）"
        except Exception:
            pass
        msg = f"已生成工程: {folder}（{len(files)} 个文件，{status}）"
        try:
            self.project_dir = folder
        except Exception:
            pass
        if announce:
            panel_title("工程已生成", C.BGREEN)
            print(f"{C.GRAY}目录: {folder}{C.RESET}")
            print(f"{C.GRAY}文件: {', '.join(sorted(files))}{C.RESET}")
            print(f"{C.GRAY}状态: {status}{C.RESET}")
            panel_close()
            ok(msg)
        return msg

    def _notice(self, text: str) -> None:
        panel_title("Agent", C.BMAGENTA)
        print(text)
        panel_close("", C.BMAGENTA)

    def _footer(self, stats: dict) -> str:
        if not stats:
            return ""
        parts = []
        if stats.get("eval_tokens"):
            parts.append(f"{stats['eval_tokens']} tokens")
        if stats.get("eval_ns") and stats.get("eval_tokens"):
            parts.append(f"{stats['eval_tokens'] / (stats['eval_ns'] / 1e9):.1f} tok/s")
        if stats.get("total_ns"):
            parts.append(f"{stats['total_ns'] / 1e9:.1f}s")
        return " · ".join(parts)

    # ---------------------------------------------------------------- 命令实现
    def cmd_help(self, rest: str, args) -> bool:
        panel_title("命令帮助", C.BCYAN)
        from .ui import table
        table(["命令", "说明"], [[k, v] for k, v in COMMANDS.items()])
        panel_close("输入普通文字 = 与模型对话")
        return True

    def cmd_quit(self, rest: str, args) -> bool:
        if self.session.messages:
            self.session.save(self.cfg.sessions_dir)
        print("再见！")
        return False

    def cmd_models(self, rest: str, args) -> bool:
        try:
            models = self.client.list_models()
        except Exception as e:
            err(f"无法获取模型列表: {e}")
            return True
        if not models:
            warn("本地还没有模型。可执行: ollama pull qwen2.5-coder:7b")
            return True
        from .ui import table
        rows = []
        for m in models:
            d = m.get("details") or {}
            rows.append([m.get("name", ""), d.get("parameter_size", ""),
                         d.get("quantization_level", ""),
                         f"{m.get('size', 0) / 1024**3:.1f} GB"])
        panel_title("本地模型", C.BCYAN)
        table(["模型", "参数", "量化", "大小"], rows)
        panel_close(f"当前: {self.session.model}", C.BCYAN)
        return True

    def cmd_model(self, rest: str, args) -> bool:
        if not rest:
            info(f"当前模型: {self.session.model}")
            self.cmd_models("", [])
            return True
        name = rest.strip()
        try:
            names = [m.get("name", "") for m in self.client.list_models()]
        except Exception as e:
            err(f"无法获取模型: {e}")
            return True
        if name not in names and f"{name}:latest" not in names:
            warn(f"模型 {name} 不在本地: {', '.join(names)}")
            return True
        self.session.model = name
        self.cfg.data["model"] = name
        try:
            import json as _json
            p = self.cfg.root / "config" / "settings.json"
            raw = _json.loads(p.read_text(encoding="utf-8"))
            raw["model"] = name
            p.write_text(_json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass
        ok(f"已切换模型: {name}")
        return True

    def cmd_new(self, rest: str, args) -> bool:
        self.session.save(self.cfg.sessions_dir)
        self.session = Session.new(self.cfg.model)
        ok(f"新会话: {self.session.id}")
        return True

    def cmd_clear(self, rest: str, args) -> bool:
        self.session.messages = []
        ok("已清空当前会话上下文")
        return True

    def cmd_save(self, rest: str, args) -> bool:
        p = self.session.save(self.cfg.sessions_dir)
        ok(f"已保存: {p.name}")
        return True

    def cmd_sessions(self, rest: str, args) -> bool:
        from .ui import table
        sessions = Session.list_all(self.cfg.sessions_dir)
        if not sessions:
            info("暂无历史会话")
            return True
        rows = [[s["id"], s["title"], s["model"], time.strftime("%m-%d %H:%M", time.localtime(s["updated"]))]
                for s in sessions[:15]]
        panel_title("历史会话", C.BCYAN)
        table(["ID", "标题", "模型", "时间"], rows)
        panel_close("/load <ID> 可载入")
        return True

    def cmd_load(self, rest: str, args) -> bool:
        if not rest:
            warn("用法: /load <会话ID>")
            return True
        path = self.cfg.sessions_dir / f"{rest.strip()}.json"
        if not path.exists():
            warn(f"会话不存在: {rest}")
            return True
        self.session = Session.load(path)
        ok(f"已载入会话 {self.session.id}（{len(self.session.messages)} 条消息）")
        return True

    def cmd_skill(self, rest: str, args) -> bool:
        sub = args[0] if args else "list"
        rest2 = args[1] if len(args) > 1 else ""
        if sub in ("list", "", "ls"):
            from .ui import table
            rows = []
            for s in self.skills.list():
                rows.append([("●" if s.name in self.skills.active else "○"), s.name, s.summary[:60]])
            panel_title("技能库", C.BCYAN)
            table(["", "名称", "说明"], rows)
            panel_close("默认启用: verilog-codegen · /skill on <名> 启用")
            return True
        if sub == "on":
            if self.skills.activate(rest2):
                ok(f"已启用技能 {rest2}")
            else:
                warn(f"技能不存在: {rest2}")
            return True
        if sub == "off":
            if self.skills.deactivate(rest2):
                ok(f"已停用技能 {rest2}")
            else:
                warn(f"技能未启用或不存在: {rest2}")
            return True
        if sub == "show":
            s = self.skills.get(rest2)
            if not s:
                warn(f"技能不存在: {rest2}")
                return True
            panel_title(f"技能 {s.name}", C.BMAGENTA)
            print(s.description)
            print()
            print(s.body[:5000])
            panel_close(f"参考文件: {', '.join(p.name for p in s.reference_files()) or '无'}")
            return True
        if sub == "ref":
            sp = rest2.split()
            if len(sp) < 2:
                warn("用法: /skill ref <技能名> <参考文件>")
                return True
            s = self.skills.get(sp[0])
            if not s:
                warn(f"技能不存在: {sp[0]}")
                return True
            txt = s.read_reference(sp[1])
            if not txt:
                warn(f"参考文件不存在。可用: {', '.join(p.name for p in s.reference_files())}")
                return True
            panel_title(f"{s.name} / {sp[1]}", C.BMAGENTA)
            self._pager(txt)
            panel_close()
            return True
        warn(f"未知子命令: {sub}")
        return True

    def _pager(self, text: str) -> None:
        lines = text.splitlines()
        for line in lines[:200]:
            print(line)
        if len(lines) > 200:
            print(f"{C.GRAY}… 省略 {len(lines) - 200} 行{C.RESET}")

    # ---------------------------------------------------------------- PDF
    def cmd_pdf(self, rest: str, args) -> bool:
        if not rest:
            warn("用法: /pdf <pdf文件> [页码] [要求]")
            info('例如: /pdf "D:\\实验3.pdf" 1-5 生成代码')
            info("路径支持引号/空格/中文；也可直接给目录（自动选其中 PDF）；说“生成代码”会自动进入 Agent")
            return True
        path_str, tail = pathutil.split_arg_path(rest)
        pages = None
        m = re.match(r"^(\d+(?:\s*[-,]\s*\d+)*)\s*(.*)$", tail)
        if m:
            pages, tail = m.group(1).replace(" ", ""), m.group(2).strip()
        roots = pathutil.default_search_roots(self.cfg.root)
        file, hints = pathutil.resolve_file(path_str, ".pdf", roots)
        from . import pdf as pdf_mod
        if file is None:
            err(f"找不到 PDF: {path_str}")
            if hints:
                info("补充信息: " + "；".join(hints[:3]))
            info("已搜索: " + ", ".join(str(r) for r in roots[:6]))
            cands = []
            for r in roots[:5]:
                try:
                    cands += [p for p in r.glob("*.pdf") if p.is_file()]
                except Exception:
                    pass
            if cands:
                cands.sort(key=lambda p: p.stat().st_mtime, reverse=True)
                info("最近修改的 PDF（可直接复制路径）:")
                for p in cands[:6]:
                    print(f"  {p}")
            info('提示：路径含空格/中文时加引号，例如 /pdf "D:\\a b\\实验.pdf"')
            return True
        try:
            res = pdf_mod.extract(str(file), pages, libs_dir=self.cfg.get("paths.pdf_libs"))
        except Exception as e:
            err(f"PDF 读取失败: {e}")
            return True
        if res.get("empty"):
            warn("该 PDF 未提取到文本，可能是扫描件（需要 OCR）")
        panel_title(f"PDF: {file.name}", C.BYELLOW)
        info(f"共 {res['total_pages']} 页，提取 {len(res['pages'])} 页")
        text = pdf_mod.pages_text(res, max_chars=20000)
        out_md = self.cfg.outputs_dir / "pdf" / (file.stem + ".md")
        out_md.parent.mkdir(parents=True, exist_ok=True)
        out_md.write_text(pdf_mod.to_markdown(res), encoding="utf-8")
        ok(f"全文已存: {out_md}")
        panel_close()
        if not text.strip():
            return True

        codegen = bool(re.search(
            r"(生成|写|实现|输出|转成|转)\s*(代码|verilog|工程|项目)|生成代码|写出代码|做成工程",
            tail, re.I))
        if codegen:
            target = pathutil.detect_output_dir(tail)
            self._notice("PDF 已读取，按你的要求生成 Verilog 工程（自动进入 Agent 流程）")
            requirement = (
                f"根据以下实验文档内容生成完整 Verilog 工程。\n"
                f"用户要求：{tail or '生成代码'}\n\n"
                f"## 文档内容（{file.name}，共 {res['total_pages']} 页）\n{text[:12000]}"
            )
            result = self._run_agent(requirement, full_compile=False, target_root=target)
            if result:
                msg = (f"[PDF→工程] {result.get('project')} → {result.get('project_dir')}")
                self.session.add("assistant", msg)
                self.session.save(self.cfg.sessions_dir)
            return True

        from . import prompt as prompt_mod
        user = prompt_mod.pdf_prompt(text, file.name,
                                     f"共{res['total_pages']}页，本次 {len(res['pages'])} 页",
                                     question=tail or "")
        printer = StreamPrinter(show_spinner=True)
        printer.start()
        self._cancel.clear()
        stats: dict = {}
        summary = ""
        try:
            for piece in self.engineer.stream_chat(self.session, user, self.system_prompt(), cancel=self._cancel):
                if piece.get("done"):
                    summary = piece.get("full", "")
                    stats = piece.get("stats", {})
                    break
                printer.feed(piece["text"])
            printer.finish()
            panel_close(self._footer(stats), C.BCYAN)
            if summary.strip():
                self.session.add("assistant", f"[PDF总结] {file.name}\n{summary}")
                self.session.save(self.cfg.sessions_dir)
        except Exception as e:
            printer.finish()
            err(f"总结失败: {e}")
        return True

    # ---------------------------------------------------------------- 代码生成
    def cmd_code(self, rest: str, args) -> bool:
        if not rest:
            warn("用法: /code <实验要求>（说「放在桌面/某目录」会自动建目录；也可直接自然语言描述）")
            return True
        self.session.add("user", "[/code] " + rest)
        result = self._run_agent(rest, full_compile=False,
                                 target_root=pathutil.detect_output_dir(rest))
        if result:
            self.session.add("assistant", f"[生成工程] {result.get('project')} → {result.get('project_dir')}")
            self.session.save(self.cfg.sessions_dir)
        return True

    def cmd_agent(self, rest: str, args) -> bool:
        if not rest:
            warn("用法: /agent <实验要求>")
            return True
        self.session.add("user", "[/agent] " + rest)
        result = self._run_agent(rest, full_compile=True,
                                 target_root=pathutil.detect_output_dir(rest))
        if result:
            self.session.add("assistant", json.dumps({k: v for k, v in result.items() if k in ("ok", "project", "project_dir")}, ensure_ascii=False))
            self.session.save(self.cfg.sessions_dir)
        return True

    def _run_agent(self, requirement: str, full_compile: bool,
                   target_root: Path | None = None) -> dict | None:
        state: dict = {"streaming": False, "printer": None, "stats": {}}

        def close_stream():
            if state["streaming"]:
                try:
                    state["printer"].finish()
                finally:
                    panel_close("", C.BCYAN)
                    state["streaming"] = False

        def emit(kind: str, payload) -> None:
            if kind == "token":
                if not state["streaming"]:
                    state["printer"] = StreamPrinter(show_spinner=False)
                    state["streaming"] = True
                state["printer"].feed(payload)
                return
            close_stream()
            if kind == "status":
                from .ui import clear_line
                sys.stdout.write(f"\r{C.CYAN}⠿{C.RESET} {payload}\x1b[K\n")
                sys.stdout.flush()
            elif kind == "step":
                title, detail = payload if isinstance(payload, tuple) else (payload, "")
                panel_title(title, C.BMAGENTA)
                if detail:
                    print(f"{C.GRAY}{detail}{C.RESET}")
                panel_close("", C.BMAGENTA)
            elif kind == "stats":
                state["stats"] = payload
            elif kind == "tool":
                name, res = payload
                print(f"{C.GRAY}  ↳ {name}: {str(res)[:200]}{C.RESET}")
            elif kind == "warn":
                warn(payload)

        try:
            result = self.engineer.run_pipeline(requirement, emit=emit,
                                                full_compile=full_compile,
                                                target_root=target_root)
        except KeyboardInterrupt:
            print()
            warn("已中断自动化流程")
            return None
        except Exception as e:
            err(f"自动化流程失败: {type(e).__name__}: {e}")
            return None
        finally:
            close_stream()

        # 结果面板
        self._show_agent_result(result)
        if result and result.get("project_dir"):
            try:
                self.project_dir = Path(result["project_dir"])
            except Exception:
                pass
        return result

    # ------------------------------------------------------------ 修改已有工程
    def cmd_edit(self, rest: str, args) -> bool:
        if not rest:
            warn("用法: /edit <修改要求>（先 /cd 进入工程，或要求里带工程名/路径，如 full_adder / D:\\proj）")
            return True
        roots = self._project_roots()
        target = edit_mod.resolve_target(rest, self.project_dir, roots)
        if target is None:
            warn("没有找到要修改的工程：请在要求里带工程名/路径（如 full_adder、examples\\full_adder、"
                 "D:\\我的项目），或先 /cd <工程目录> 进入工程。")
            return True
        self.session.add("user", "[/edit] " + rest)
        result = self._run_edit(rest, target)
        if result:
            self.session.add("assistant", json.dumps(
                {k: v for k, v in result.items()
                 if k in ("ok", "project", "project_dir", "changed", "backup")},
                ensure_ascii=False))
            self.session.save(self.cfg.sessions_dir)
        return True

    def _run_edit(self, requirement: str, project_dir: Path) -> dict | None:
        state: dict = {"streaming": False, "printer": None, "stats": {}}

        def close_stream():
            if state["streaming"]:
                try:
                    state["printer"].finish()
                finally:
                    panel_close("", C.BCYAN)
                    state["streaming"] = False

        def emit(kind: str, payload) -> None:
            if kind == "token":
                if not state["streaming"]:
                    state["printer"] = StreamPrinter(show_spinner=False)
                    state["streaming"] = True
                state["printer"].feed(payload)
                return
            close_stream()
            if kind == "status":
                from .ui import clear_line
                sys.stdout.write(f"\r{C.CYAN}⠿{C.RESET} {payload}\x1b[K\n")
                sys.stdout.flush()
            elif kind == "step":
                title, detail = payload if isinstance(payload, tuple) else (payload, "")
                panel_title(title, C.BMAGENTA)
                if detail:
                    print(f"{C.GRAY}{detail}{C.RESET}")
                panel_close("", C.BMAGENTA)
            elif kind == "stats":
                state["stats"] = payload
            elif kind == "warn":
                warn(payload)

        try:
            result = self.engineer.run_modify(requirement, project_dir, emit=emit,
                                              full_compile=True)
        except KeyboardInterrupt:
            print()
            warn("已中断修改流程")
            return None
        except Exception as e:
            err(f"修改流程失败: {type(e).__name__}: {e}")
            return None
        finally:
            close_stream()
        self._show_edit_result(result)
        if result and result.get("project_dir"):
            try:
                self.project_dir = Path(result["project_dir"])
            except Exception:
                pass
        return result

    def _show_edit_result(self, result: dict) -> None:
        from .ui import table
        panel_title("修改结果", C.BGREEN if result.get("ok") else C.BYELLOW)
        rows = [["工程", result.get("project", "")],
                ["目录", result.get("project_dir", "")],
                ["修改文件", ", ".join(result.get("changed") or []) or "（无）"],
                ["旧版备份", result.get("backup") or "-"],
                ["耗时", f"{result.get('elapsed', 0):.1f}s"]]
        comp = result.get("compile") or {}
        rows.append(["Quartus", "✔ 通过" if comp.get("ok") else "✘ 失败"])
        sim = result.get("sim") or {}
        if sim:
            rows.append(["ModelSim", "✔ 通过" if sim.get("ok") else "✘ 失败"])
        wave = result.get("waveform") or {}
        if wave.get("png"):
            rows.append(["波形图", wave["png"]])
        table(["项目", "值"], rows)
        if not result.get("ok"):
            if result.get("error"):
                err(str(result["error"]))
            for e in (comp.get("errors") or [])[:5]:
                print(f"  {C.BRED}• {e.get('file', '')}:{e.get('line', '')} {e.get('message', '')}{C.RESET}")
            if sim and not sim.get("ok"):
                for e in (sim.get("errors") or [])[:5]:
                    print(f"  {C.BRED}• {e.get('file', '')}:{e.get('line', '')} {e.get('message', '')}{C.RESET}")
        panel_close()
        if result.get("ok"):
            ok("修改完成并通过编译/仿真！可查看工程目录与波形图。")
        else:
            warn("修改流程未完全通过，可查看上方日志或再 /edit 说明要调整的地方。")

    # ------------------------------------------------------------ 代码检查（/check）
    def cmd_check(self, rest: str, args) -> bool:
        txt = rest or ""
        use_ai = True
        ask_fix = True
        auto_fix = False
        for flag in ("--no-ai", "--no-fix", "--fix", "--auto-fix"):
            if re.search(rf"(?<!\S){re.escape(flag)}(?!\S)", txt):
                if flag == "--no-ai":
                    use_ai = False
                elif flag == "--no-fix":
                    ask_fix = False
                else:
                    auto_fix = True
                txt = re.sub(rf"(?<!\S){re.escape(flag)}(?!\S)", " ", txt)
        spec = txt.strip()
        roots = self._review_roots()
        if spec:
            target = review_mod.resolve_target(spec, self.project_dir, roots)
        else:
            cur = self.project_dir
            has_code = cur.exists() and (cur.is_file() or any(cur.glob("*.v"))
                                         or any(cur.glob("*.qpf")))
            target = cur if has_code else None
            spec = str(target) if target else ""
        if target is None:
            warn(f"找不到要检查的路径: {spec or '(空)'}")
            info("用法: /check <文件.v 或 工程目录> [--no-ai] [--fix]")
            cands = review_mod.list_candidates(self.project_dir, roots)
            if cands:
                info("可检查的工程/文件（示例）:\n  " + "\n  ".join(cands[:8]))
            return True
        self.session.add("user", "[/check] " + (spec or str(target)))
        report = self._run_review(target, ask_fix=ask_fix, auto_fix=auto_fix, use_ai=use_ai)
        if report:
            self.session.add("assistant", self._review_summary(report))
            self.session.save(self.cfg.sessions_dir)
        return True

    def _review_summary(self, report: dict) -> str:
        ch = report.get("changed") or []
        ad = report.get("added") or []
        tail = ""
        if ch or ad:
            tail = (f"；已修改: {', '.join(list(ch) + list(ad))}；"
                    f"备份: {report.get('backup') or '-'}")
        return (f"[代码检查] {report.get('target')} → {'通过' if report.get('ok') else '存在错误'}"
                f"（错误 {len(report.get('errors') or [])}，警告 {len(report.get('warnings') or [])}）{tail}")

    def _show_review(self, report: dict, title: str = "代码检查") -> None:
        from .ui import table
        okf = bool(report.get("ok"))
        panel_title(title, C.BGREEN if okf else C.BYELLOW)
        kind = "工程目录" if report.get("kind") == "dir" else "文件"
        rows = [["检查对象", f"{report.get('target')}（{kind}）"],
                ["顶层模块", report.get("top") or "（未识别）"],
                ["文件", ", ".join(report.get("files") or []) or "（无）"]]
        checks = report.get("checks") or {}
        v = checks.get("vlog") or {}
        if v.get("ran"):
            rows.append(["ModelSim vlog", f"{'✔ 通过' if v.get('ok') else '✘ 失败'}"
                         + (f"（{v.get('elapsed')}s）" if v.get("elapsed") is not None else "")])
        else:
            rows.append(["ModelSim vlog", f"跳过（{v.get('skipped', '未启用')}）"])
        q = checks.get("quartus") or {}
        if q.get("ran"):
            rows.append(["Quartus 分析综合", f"{'✔ 通过' if q.get('ok') else '✘ 失败'}"
                         + (f"（{q.get('elapsed')}s）" if q.get("elapsed") is not None else "")])
        else:
            rows.append(["Quartus 分析综合", f"跳过（{q.get('skipped', '未启用')}）"])
        lr = checks.get("lint") or {}
        rows.append(["静态 lint", f"错误 {lr.get('errors', 0)} / 警告 {lr.get('warnings', 0)}"])
        ai = report.get("ai") or {}
        if ai.get("used"):
            rows.append(["AI 审查建议", f"✔ 已生成（{ai.get('model', '')}）"])
        elif ai.get("error"):
            rows.append(["AI 审查建议", f"未生成（{ai.get('error')}）"])
        if report.get("changed") or report.get("added"):
            rows.append(["本次修改", ", ".join((report.get("changed") or []) + (report.get("added") or []))])
        if report.get("backup"):
            rows.append(["旧版备份", report["backup"]])
        table(["项目", "结果"], rows)
        for n in (report.get("notes") or []):
            print(f"{C.GRAY}提示: {n}{C.RESET}")
        issues = report.get("issues") or []
        if issues:
            print(f"\n{C.BCYAN}问题（错误 {len(report.get('errors') or [])} / 警告 {len(report.get('warnings') or [])}）:{C.RESET}")
            for i, it in enumerate(issues[:16], 1):
                sev = {"error": "错误", "warning": "警告", "info": "提示"}.get(it.get("severity"), "问题")
                color = (C.BRED if it.get("severity") == "error"
                         else (C.BYELLOW if it.get("severity") == "warning" else C.GRAY))
                loc = ""
                if it.get("file"):
                    loc = f"{it['file']}:{it['line']} " if it.get("line") else f"{it['file']} "
                print(f"  {color}{i}. [{sev}/{it.get('source', '')}] {loc}{str(it.get('message', ''))[:200]}{C.RESET}")
            if len(issues) > 16:
                print(f"  {C.GRAY}…还有 {len(issues) - 16} 条（完整结果可用 app.py --review --json 查看）{C.RESET}")
        sugg = report.get("suggestions") or []
        if sugg:
            print(f"\n{C.BCYAN}修改意见（规则）:{C.RESET}")
            for i, it in enumerate(sugg, 1):
                print(f"  {i}. [{it.get('severity', '建议')}] {it.get('text', '')}")
        ai_items = report.get("ai_suggestions") or []
        if ai.get("used") and ai_items:
            print(f"\n{C.BCYAN}AI 审查建议（{ai.get('model', '')}）:{C.RESET}")
            for i, it in enumerate(ai_items, 1):
                print(f"  {i}. [{it.get('severity', '建议')}] {it.get('text', '')}")
        panel_close("")

    def _run_review(self, target, ask_fix: bool = True, auto_fix: bool = False,
                    use_ai: bool = True) -> dict | None:
        from .ui import Spinner
        target = Path(target)
        spinner = Spinner(f"语法检查 {target.name}")
        spinner.start()
        try:
            report = review_mod.analyze(target, cfg=self.cfg)
        except Exception as e:
            spinner.stop()
            err(f"检查失败: {type(e).__name__}: {e}")
            return None
        finally:
            try:
                spinner.stop()
            except Exception:
                pass
        if use_ai:
            spinner = Spinner("AI 审查中，生成修改意见")
            spinner.start()
            try:
                report = review_mod.add_ai_suggestions(report, self.client, self.cfg,
                                                       model=self.session.model)
            except Exception as e:
                report["ai"] = {"used": False, "error": f"{type(e).__name__}: {e}",
                                "model": self.session.model}
            finally:
                try:
                    spinner.stop()
                except Exception:
                    pass
        else:
            report["ai"] = {"used": False, "error": "已用 --no-ai 禁用", "model": None}
        self._show_review(report)
        try:
            self.project_dir = target if target.is_dir() else target.parent
        except Exception:
            pass

        if report.get("ok") or not (report.get("errors") or []):
            if report.get("ok"):
                ok("语法/综合检查通过，无需自动修改。")
            return report
        if not (ask_fix or auto_fix):
            info("未自动修改（--no-fix）。可按上方修改意见手动修改，或用 /edit <修改要求> 让平台修改。")
            return report

        proceed = bool(auto_fix)
        if not auto_fix:
            try:
                ans = input(f"\n{C.BYELLOW}是否自动修改上述错误？[y/N] {C.RESET}").strip().lower()
            except (EOFError, KeyboardInterrupt):
                print()
                ans = ""
            proceed = ans in ("y", "yes", "是", "1")
        if not proceed:
            info("未自动修改。可按上方修改意见手动修改，或用 /edit <修改要求> 让平台修改。")
            return report
        try:
            alive = self.client.is_alive()
        except Exception:
            alive = False
        if not alive:
            warn("Ollama 未运行，无法自动修改；可先启动 Ollama，或按上方修改意见手动修改。")
            return report

        # 自动修改不把模型原始输出刷到终端（内容很长且可能重复）；只显示状态与复查结果
        def emit(kind: str, payload) -> None:
            if kind == "token":
                return
            if kind == "status":
                sys.stdout.write(f"\r{C.CYAN}⠿{C.RESET} {payload}\x1b[K\n")
                sys.stdout.flush()
            elif kind == "warn":
                warn(payload)

        print(f"\n{C.BMAGENTA}自动修改{C.RESET} {C.GRAY}（备份→模型修复→复查；只修语法/综合错误）{C.RESET}")
        try:
            result = review_mod.fix_target(self.engineer, target, report,
                                           system_prompt=self.system_prompt(),
                                           cfg=self.cfg, emit=emit)
        except KeyboardInterrupt:
            print()
            warn("已中断自动修改")
            return report
        except Exception as e:
            err(f"自动修改失败: {type(e).__name__}: {e}")
            return report
        final = result.get("report") or report
        final["changed"] = result.get("changed") or []
        final["added"] = result.get("added") or []
        final["backup"] = result.get("backup")
        print()
        self._show_review(final, title="修复后检查")
        if result.get("ok"):
            ok(f"自动修改完成（{result.get('attempts')} 轮），复查通过；备份: {result.get('backup') or '-'}")
        else:
            warn(f"自动修改未完全通过：{result.get('error') or '仍有错误'}；备份: {result.get('backup') or '-'}")
        return final

    def _show_agent_result(self, result: dict) -> None:
        from .ui import table
        panel_title("自动化结果", C.BGREEN if result.get("ok") else C.BYELLOW)
        rows = [["工程", result.get("project", "")],
                ["目录", result.get("project_dir", "")],
                ["耗时", f"{result.get('elapsed', 0):.1f}s"]]
        comp = result.get("compile") or {}
        rows.append(["Quartus", "✔ 通过" if comp.get("ok") else "✘ 失败"])
        sim = result.get("sim") or {}
        if sim:
            rows.append(["ModelSim", "✔ 通过" if sim.get("ok") else "✘ 失败"])
        wave = result.get("waveform") or {}
        if wave.get("png"):
            rows.append(["波形图", wave["png"]])
        table(["项目", "值"], rows)
        if not result.get("ok"):
            if result.get("error"):
                err(str(result["error"]))
            for e in (comp.get("errors") or [])[:5]:
                print(f"  {C.BRED}• {e.get('file', '')}:{e.get('line', '')} {e.get('message', '')}{C.RESET}")
            if sim and not sim.get("ok"):
                for e in (sim.get("errors") or [])[:5]:
                    print(f"  {C.BRED}• {e.get('file', '')}:{e.get('line', '')} {e.get('message', '')}{C.RESET}")
        panel_close()
        if result.get("ok"):
            ok("全流程通过！可查看工程目录与波形图。")
        else:
            warn("流程未完全通过，可查看上方日志或使用 /compile /sim 手动重试。")

    # ---------------------------------------------------------------- EDA 命令
    def _resolve_project(self, arg: str) -> Path | None:
        if arg:
            p = Path(arg.strip('"'))
            if not p.is_absolute():
                p = self.project_dir / p
            return p if p.exists() else None
        # 自动找当前工程
        if (self.project_dir / f"{self.project_dir.name}.qpf").exists():
            return self.project_dir
        if self.project_dir.exists():
            qpfs = list(self.project_dir.glob("*.qpf"))
            if qpfs:
                return qpfs[0].parent
        return self.project_dir if self.project_dir.exists() else None

    def cmd_compile(self, rest: str, args) -> bool:
        from . import eda as eda_mod
        if not eda_mod.available():
            err(f"EDA 模块未就绪: {eda_mod.error()}")
            info("提示：需要 tools/eda 模块，运行 /env 查看环境")
            return True
        pdir = self._resolve_project(rest)
        if not pdir or not any(pdir.glob("*.qpf")):
            warn(f"未找到 Quartus 工程（*.qpf）: {pdir}")
            return True
        spinner = None
        from .ui import Spinner
        spinner = Spinner("Quartus 编译")
        spinner.start()
        try:
            res = eda_mod.quartus_compile(pdir, timeout=600)
        finally:
            spinner.stop()
        ok_flag = res.get("ok")
        panel_title("Quartus 编译结果", C.BGREEN if ok_flag else C.BRED)
        print(f"{C.GRAY}工程: {pdir}{C.RESET}")
        if ok_flag:
            ok("编译通过")
        else:
            err(f"编译失败，{len(res.get('errors') or [])} 个错误")
            for e in (res.get("errors") or [])[:12]:
                print(f"  {C.BRED}• {e.get('file', '')}:{e.get('line', '')} {e.get('message', '')}{C.RESET}")
        warns = res.get("warnings") or []
        if warns:
            print(f"{C.GRAY}警告 {len(warns)} 条（略）{C.RESET}")
        panel_close(f"输出目录: {res.get('output_dir', '')}")
        return True

    def cmd_sim(self, rest: str, args) -> bool:
        from . import eda as eda_mod
        if not eda_mod.available():
            err(f"EDA 模块未就绪: {eda_mod.error()}")
            return True
        pdir = self._resolve_project(rest)
        if not pdir or not pdir.exists():
            warn("未找到工程目录")
            return True
        tb = None
        tb_top = None
        for f in pdir.glob("*_test.v"):
            tb = f.name
            m = re.search(r"\bmodule\s+(\w+)", f.read_text(encoding="utf-8", errors="replace"))
            tb_top = m.group(1) if m else f.stem
            break
        if not tb:
            warn(f"未找到 testbench（*_test.v）: {pdir}")
            return True
        srcs = sorted(p.name for p in pdir.glob("*.v"))
        from .ui import Spinner
        spinner = Spinner("ModelSim 仿真")
        spinner.start()
        try:
            res = eda_mod.modelsim_sim(srcs, tb_top, pdir, run_time="2 ms", timeout=300)
        finally:
            spinner.stop()
        panel_title("ModelSim 仿真结果", C.BGREEN if res.get("ok") else C.BRED)
        if res.get("ok"):
            ok("仿真通过")
        else:
            err("仿真失败")
            for e in (res.get("errors") or [])[:10]:
                print(f"  {C.BRED}• {e.get('file', '')}:{e.get('line', '')} {e.get('message', '')}{C.RESET}")
        if res.get("vcd"):
            info(f"VCD: {res['vcd']}")
            png = Path(pdir) / "waveform.png"
            w = eda_mod.render_waveform(res["vcd"], png, title=tb_top)
            if w.get("ok"):
                ok(f"波形图: {w.get('png')}")
        panel_close()
        return True

    def cmd_wave(self, rest: str, args) -> bool:
        from . import eda as eda_mod
        if not eda_mod.available():
            err(f"EDA 模块未就绪: {eda_mod.error()}")
            return True
        if not rest:
            warn("用法: /wave <vcd文件> [输出png]")
            return True
        sp = rest.split()
        vcd = Path(sp[0].strip('"'))
        if not vcd.is_absolute():
            vcd = self.project_dir / vcd
        out = Path(sp[1]) if len(sp) > 1 else (self.cfg.outputs_dir / (vcd.stem + ".png"))
        res = eda_mod.render_waveform(vcd, out, title=vcd.stem)
        if res.get("ok"):
            ok(f"波形图: {res.get('png')}")
        else:
            err(f"渲染失败: {res.get('error')}")
        return True

    # ---------------------------------------------------------------- 其他
    def cmd_env(self, rest: str, args) -> bool:
        from . import eda as eda_mod
        from .ui import table
        rows = []
        rows.append(["Ollama 服务", f"✔ {self.client.version()}" if self.client.is_alive() else "✘ 未运行"])
        rows.append(["Ollama 地址", self.cfg.get("ollama.host")])
        rows.append(["模型", self.session.model])
        rep = eda_mod.env_report()
        rows.append(["EDA 模块", "✔ 已加载" if eda_mod.available() else f"✘ {eda_mod.error()}"])
        if rep.get("quartus"):
            q = rep["quartus"]
            rows.append(["Quartus", f"{q.get('version') or '?'} @ {q.get('bin') or '未找到'}"])
        if rep.get("modelsim"):
            m = rep["modelsim"]
            rows.append(["ModelSim", f"{m.get('version') or '?'} @ {m.get('bin') or '未找到'}"])
        try:
            rows.append(["PDF(PyMuPDF)", "✔ 可用" if __import__("deai.pdf", fromlist=["x"])._ensure_pymupdf(self.cfg.get("paths.pdf_libs")) else "✘ 缺失"])
        except Exception:
            rows.append(["PDF(PyMuPDF)", "?"])
        panel_title("环境自检", C.BCYAN)
        table(["项目", "状态"], rows)
        panel_close()
        return True

    def cmd_tools(self, rest: str, args) -> bool:
        from .ui import table
        from .tools import ToolRegistry
        reg = ToolRegistry(self.cfg.root, eda_mod=None, pdf_mod=None, skills=self.skills, cfg=self.cfg)
        reg.register_defaults()
        panel_title("模型可用工具", C.BCYAN)
        table(["工具", "说明"], [[n, t["description"]] for n, t in reg.tools.items()])
        panel_close("模型可输出 ```tool JSON 代码块调用（/agent 流程自动使用）")
        return True

    def cmd_system(self, rest: str, args) -> bool:
        panel_title("系统提示词", C.BCYAN)
        self._pager(self.system_prompt())
        panel_close()
        return True

    def cmd_proj(self, rest: str, args) -> bool:
        from .ui import table
        if not self.cfg.projects_dir.exists():
            info("暂无工程")
            return True
        rows = []
        for d in sorted(self.cfg.projects_dir.iterdir(), reverse=True):
            if d.is_dir():
                rows.append([d.name, "✔" if list(d.glob("*.qpf")) else "-",
                             time.strftime("%m-%d %H:%M", time.localtime(d.stat().st_mtime))])
        panel_title("已生成工程", C.BCYAN)
        table(["工程", "Quartus", "时间"], rows[:20])
        panel_close("/cd <工程名> 进入")
        return True

    def cmd_cd(self, rest: str, args) -> bool:
        if not rest:
            info(f"当前工程目录: {self.project_dir}")
            return True
        p = Path(rest.strip('"'))
        if not p.is_absolute():
            cands = [self.cfg.projects_dir / rest.strip('"'),
                     self.cfg.root / "examples" / rest.strip('"'),
                     self.project_dir / rest.strip('"')]
            p = next((c for c in cands if c.is_dir()), cands[0])
        if p.is_dir():
            self.project_dir = p
            ok(f"当前工程目录: {p}")
        else:
            warn(f"目录不存在: {p}")
        return True

    def cmd_pwd(self, rest: str, args) -> bool:
        info(str(self.project_dir))
        return True
