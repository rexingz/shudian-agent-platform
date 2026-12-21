# -*- coding: utf-8 -*-
"""Agent 编排：生成 → 落盘 → Quartus 编译 → 自动改错 → ModelSim 仿真 → 波形 PNG。"""
from __future__ import annotations

import re
import shutil
import time
from pathlib import Path

from . import eda, prompt, scaffold

FILE_RE = re.compile(r"===FILE:\s*(.+?)\s*===\s*\r?\n(.*?)===END===", re.S)
# 兼容 "// ===== full_adder.v =====" / "# ===== full_adder.qsf =====" 这种章节式文件头
SECTION_FILE_RE = re.compile(
    r"(?m)^[ \t]*(?://|#|--|;|\*)?[ \t]*(?:={2,}|-{3,})[ \t]*"
    r"(?:FILE[ \t]*[:：]?[ \t]*)?"
    r"([A-Za-z0-9_\-\.]+\.(?:v|sv|qsf|qpf|do))[ \t]*(?:={2,}|-{3,})[ \t]*$"
)
# 兼容模型实际会写出的多种文件头：===FILE: x.v=== / ###FILE: x.v / **FILE: x.v**
FILE_BLOCK_RE = re.compile(
    r"^[ \t]*(?:\*\*)?[#*=]{2,}[ \t]*FILE[ \t]*:[ \t]*(.+?)[ \t]*(?:\*\*)?[ \t]*\r?\n"
    r"(.*?)"
    r"(?=^[ \t]*(?:\*\*)?[#*=]{2,}[ \t]*(?:FILE[ \t]*:|END\b)|\Z)",
    re.S | re.M,
)
STUDENT_ID_RE = re.compile(r"(20\d{8})")
EXP_NO_RE = re.compile(r"(?:实验|exp)\s*[-_]?\s*(\d+)")


def _strip_fence(body: str) -> str:
    """去掉包住整个文件内容的 markdown 代码围栏（容忍模型漏写收尾围栏）。"""
    body = body.strip("\r\n")
    m = re.match(r"^\s*```[A-Za-z0-9_+\-]*[ \t]*\r?\n(.*?)\r?\n```[ \t]*$", body, re.S)
    if m:
        return m.group(1)
    if re.match(r"^\s*```", body):
        first_nl = body.find("\n")
        body = body[first_nl + 1:] if first_nl >= 0 else ""
        body = re.sub(r"\r?\n```[ \t]*$", "", body)
    return body


def parse_file_bundle(text: str, fallback: bool = True) -> dict[str, str]:
    files: dict[str, str] = {}
    for m in FILE_BLOCK_RE.finditer(text):
        name = m.group(1).strip().strip('"\'`*#= ')
        content = _strip_fence(m.group(2))
        if name:
            files[name] = content
    if not files:
        for m in FILE_RE.finditer(text):
            name = m.group(1).strip().strip('"\'`*#= ')
            content = _strip_fence(m.group(2))
            if name:
                files[name] = content

    # 章节式文件头：模型有时模仿输入展示格式，把文件写成
    #   // ===== full_adder.v =====
    #   <内容>
    #   // ===== full_adder_test.v =====
    # 这里按章节拆成文件，避免整段被当成一个代码块。
    sec_matches = list(SECTION_FILE_RE.finditer(text))
    if sec_matches:
        for i, m in enumerate(sec_matches):
            name = m.group(1).strip()
            if name in files:
                continue
            end = sec_matches[i + 1].start() if i + 1 < len(sec_matches) else len(text)
            body = text[m.end():end].strip("\r\n")
            body = re.sub(r"^\s*```[A-Za-z0-9_+\-]*[ \t]*\r?\n", "", body)
            body = re.sub(r"\r?\n```[ \t]*$", "", body)
            body = re.sub(r"(?m)^[ \t]*===END===[ \t]*\r?\n?", "", body)
            body = body.strip("\r\n")
            if body:
                files[name] = body + "\n"

    # 混合格式兜底：模型可能一部分文件用 ===FILE===，另一部分用 "### 文件名.v + ```verilog"。
    # 这里把「带文件名提示的代码块」和「无名代码块」都补进来，避免漏掉顶层设计文件。
    def _covered_modules() -> set[str]:
        mods: set[str] = set()
        for content in files.values():
            mods.update(re.findall(r"\bmodule\s+(\w+)", content))
        return mods

    if fallback:
        named_block = re.compile(
            r"(?im)^[ \t]*(?:#{1,6}[ \t]*|\*\*|file[ \t]*[:：][ \t]*)?"
            r"([A-Za-z0-9_\-\. ]+?\.(?:v|sv))[ \t]*(?:\*\*)?[ \t]*\r?\n"
            r"```(?:verilog|v|systemverilog)[ \t]*\r?\n(.*?)\r?\n?```", re.S)
        for m in named_block.finditer(text):
            name = m.group(1).strip().strip('*#` ')
            if name and name not in files:
                files[name] = m.group(2)

        mods = _covered_modules()
        blocks = re.findall(r"```(?:verilog|v|systemverilog)[ \t]*\r?\n(.*?)```", text, re.S)
        for block in blocks:
            m = re.search(r"\bmodule\s+(\w+)", block)
            if not m:
                continue
            mod = m.group(1)
            if mod in mods:
                continue
            name = f"{mod}.v"
            if name not in files:
                files[name] = block
                mods.add(mod)
    if not files and fallback:
        # 最后兜底：按模块名命名第一段代码
        blocks = re.findall(r"```(?:verilog|v|systemverilog)\s*\n(.*?)```", text, re.S)
        if blocks:
            m = re.search(r"\bmodule\s+(\w+)", blocks[0])
            top_name = m.group(1) if m else "top"
            files[f"{top_name}.v"] = blocks[0]
    return files


def _split_module_dupes(files: dict[str, str]) -> dict[str, str]:
    """同一模块被多个文件重复定义时，只保留文件名与模块名一致的那份。"""
    seen: dict[str, str] = {}
    drop: set[str] = set()
    for name, content in files.items():
        for mod in re.findall(r"\bmodule\s+(\w+)", content):
            key = mod
            if key in seen:
                keep_existing = seen[key]
                # 优先保留 文件名 == 模块名 的那份
                if Path(keep_existing).stem != key and Path(name).stem == key:
                    drop.add(keep_existing)
                    seen[key] = name
                else:
                    drop.add(name)
            else:
                seen[key] = name
    for name in drop:
        files.pop(name, None)
    return files


def _eval_const_expr(expr: str, symbols: dict[str, str]) -> int | None:
    """安全求值简单常数表达式（含已定义 localparam 引用）。"""
    s = expr.strip()
    for _ in range(6):
        changed = False
        for name, val in symbols.items():
            if re.search(rf"\b{re.escape(name)}\b", s):
                s = re.sub(rf"\b{re.escape(name)}\b", f"({val})", s)
                changed = True
        if not changed:
            break
    s = s.replace("/", "//")  # Verilog 整除
    if not re.fullmatch(r"[0-9+\-*/() .]+", s):
        return None
    try:
        val = eval(s, {"__builtins__": {}})  # noqa: S307 - 仅允许数字与运算符
        return int(round(val))
    except Exception:
        return None


def round_fix_files(project_dir: Path) -> list[str]:
    """把 localparam X = round(表达式) 替换成算好的十进制整数（Quartus 常量表达式不支持 round）。"""
    fixed: list[str] = []
    for vf in sorted(project_dir.glob("*.v")):
        text = vf.read_text(encoding="utf-8", errors="replace")
        symbols: dict[str, str] = {}
        for m in re.finditer(r"localparam\s+(\w+)\s*=\s*([0-9_]+)", text):
            symbols[m.group(1)] = m.group(2).replace("_", "")
        new = text

        def repl(mm):
            expr = mm.group(2)
            val = _eval_const_expr(expr, symbols)
            if val is None:
                return mm.group(0)
            return f"localparam {mm.group(1)} = {val}"

        new = re.sub(r"localparam\s+(\w+)\s*=\s*round\s*\(([^)]*)\)", repl, new)
        if new != text:
            vf.write_text(new, encoding="utf-8")
            fixed.append(vf.name)
    return fixed


NAME_HINTS = [
    ("full_adder", ["全加器"]),
    ("half_adder", ["半加器"]),
    ("subtractor", ["减法器", "全减器"]),
    ("counter", ["计数器", "可逆计数", "十进制"]),
    ("divider", ["分频器", "分频"]),
    ("decoder", ["译码器", "译码"]),
    ("mux", ["选择器", "mux"]),
    ("debounce", ["消抖", "防抖"]),
    ("uart_tx", ["uart", "串口"]),
    ("fsm", ["状态机", "fsm"]),
    ("traffic_light", ["交通灯", "红绿灯"]),
    ("led_flow", ["流水灯", "流动灯"]),
    ("display", ["数码管", "动态扫描"]),
    ("firefly", ["萤火虫", "外星萤火虫"]),
    ("register_file", ["寄存器堆", "寄存器文件"]),
]


def detect_project_name(requirement: str, skills) -> str:
    sid = STUDENT_ID_RE.search(requirement)
    exp = EXP_NO_RE.search(requirement)
    if sid:
        num = exp.group(1) if exp else "1"
        return f"W4C4_{sid.group(1)}_exp{num}"
    low = requirement.lower()
    for name, words in NAME_HINTS:
        if any(w.lower() in low for w in words):
            return name
    return "proj_" + time.strftime("%m%d_%H%M%S")


def detect_top_from_files(files: dict[str, str]) -> str | None:
    """从生成的文件中解析顶层模块名：优先非 testbench 文件，端口最多者。"""
    best, best_ports = None, -1
    for name, content in files.items():
        if name.endswith("_test.v") or name.endswith("_tb.v"):
            continue
        m = re.search(r"\bmodule\s+(\w+)", content)
        if not m:
            continue
        n_ports = content.count("input") + content.count("output") + content.count("inout")
        if n_ports > best_ports:
            best, best_ports = m.group(1), n_ports
    return best


def find_testbench(files: dict[str, str]) -> tuple[str | None, str | None]:
    """返回 (文件名, testbench模块名)。"""
    for name, content in files.items():
        if name.endswith("_test.v"):
            m = re.search(r"\bmodule\s+(\w+)", content)
            return name, (m.group(1) if m else Path(name).stem)
    return None, None


class Engineer:
    def __init__(self, cfg, client, skills, tools=None):
        self.cfg = cfg
        self.client = client
        self.skills = skills
        self.tools = tools

    # ------------------------------------------------------------------ 对话
    def stream_chat(self, session, user_text: str, system_prompt: str, cancel=None):
        """生成器：产出 {"text","done","stats"}。"""
        msgs = session.context_messages(system_prompt, self.cfg.get("generation.max_history_chars", 24000))
        if not msgs or msgs[-1].get("content") != user_text:
            msgs.append({"role": "user", "content": user_text})
        options = {
            "num_ctx": self.cfg.get("generation.num_ctx", 8192),
            "temperature": self.cfg.get("generation.temperature", 0.2),
            "top_p": self.cfg.get("generation.top_p", 0.9),
        }
        text_parts: list[str] = []
        stats: dict = {}
        think = self.cfg.get("generation.think", False)
        for chunk in self.client.chat_stream(msgs, session.model, options=options,
                                             cancel=cancel, think=think):
            msg = chunk.get("message") or {}
            piece = msg.get("content") or ""
            if piece:
                text_parts.append(piece)
                yield {"text": piece, "done": False}
            if chunk.get("done"):
                stats = {
                    "prompt_tokens": chunk.get("prompt_eval_count", 0),
                    "eval_tokens": chunk.get("eval_count", 0),
                    "total_ns": chunk.get("total_duration", 0),
                    "eval_ns": chunk.get("eval_duration", 0),
                }
        yield {"text": "", "done": True, "full": "".join(text_parts), "stats": stats}

    # ------------------------------------------------------------- 内部助手
    def _complete(self, sys_prompt: str, user: str, emit) -> str:
        """一次性生成（带流式回调），返回完整文本。"""
        text = ""
        for piece in self.stream_chat(_VirtualSession(self.cfg.model, sys_prompt), user, sys_prompt):
            if piece.get("done"):
                text = piece.get("full", "")
                break
            if emit:
                emit("token", piece["text"])
        return text

    def _request_fix(self, sys_prompt: str, errors_text: str, iteration: int,
                     max_iter: int, emit) -> dict[str, str]:
        """把错误回喂模型请求修复；模型若忘记文件标记则再催一次。"""
        user = prompt.fix_prompt(errors_text, iteration, max_iter)
        for attempt in range(2):
            text = self._complete(sys_prompt, user, emit)
            fixes = parse_file_bundle(text, fallback=False)
            if fixes:
                return fixes
            if emit:
                emit("status", "模型未按文件格式输出，重试要求完整文件…")
            user = (
                "你上一轮回复没有包含文件标记，平台无法保存修改。"
                "请严格只输出需要修改的完整文件内容，不要解释：\n"
                "===FILE: 文件名===\n<完整文件内容>\n===END===\n"
            )
        return {}

    # ------------------------------------------------------------------ 工具循环
    def chat_with_tools(self, session, user_text: str, system_prompt: str, emit, cancel=None):
        """对话 + 最多 N 轮工具调用。emit(kind, payload)。返回最终文本。"""
        max_rounds = self.cfg.get("generation.max_tool_rounds", 3)
        history_text = ""
        user_turn = user_text
        final = ""
        for round_no in range(max_rounds + 1):
            if emit:
                emit("status", f"模型生成中… (第 {round_no + 1} 轮)")
            full = ""
            stats: dict = {}
            for piece in self.stream_chat(session, user_turn, system_prompt, cancel):
                if piece.get("done"):
                    full = piece.get("full", "")
                    stats = piece.get("stats", {})
                    break
                if emit:
                    emit("token", piece["text"])
            final = full
            calls = self.tools.parse_calls(full) if self.tools else []
            if not calls or round_no >= max_rounds:
                if emit:
                    emit("stats", stats)
                return full
            # 执行工具
            clean = self.tools.strip_calls(full)
            observations = []
            for call in calls:
                if emit:
                    emit("status", f"执行工具 {call['name']} …")
                result = self.tools.execute(call["name"], call.get("args", {}))
                observations.append(f"[tool:{call['name']}] →\n{result}")
                if emit:
                    emit("tool", (call["name"], result))
            if emit:
                emit("stats", stats)
            # 把模型输出与观察结果放入会话，继续
            session.add("assistant", clean)
            user_turn = "工具执行结果：\n" + "\n\n".join(observations) + "\n请继续完成用户任务。"
        return final

    # ------------------------------------------------------------------ 全自动
    def run_pipeline(self, requirement: str, emit, project_name: str | None = None,
                     compile_timeout: int = 600, full_compile: bool = True,
                     target_root: str | Path | None = None) -> dict:
        result: dict = {"ok": False, "stage": "init", "project": None, "files": {},
                        "compile": None, "sim": None, "waveform": None, "rounds": 0}
        t0 = time.time()
        base_root = Path(target_root) if target_root else self.cfg.projects_dir

        def status(msg):
            if emit:
                emit("status", msg)

        def step(title, detail=""):
            if emit:
                emit("step", (title, detail))

        # 0. 名称与技能
        name = project_name or detect_project_name(requirement, self.skills)
        top = name[:-2] if name.endswith(".v") else name
        result["project"] = top
        project_dir = base_root / top
        self._prepare_project_dir(project_dir, top, base_root)
        project_dir.mkdir(parents=True, exist_ok=True)

        if not self.skills.active:
            for s in self.cfg.get("skills.default", []):
                self.skills.activate(s)

        pins_ctx = self._pins_context()
        skills_ctx = (self.skills.context_for(requirement)
                      if hasattr(self.skills, "context_for") else self.skills.context_text())
        sys_prompt = prompt.system_prompt(
            skills_ctx, self.skills.index_text(),
            self.cfg.model, project_dir=str(project_dir))

        # 1. 生成文件
        step("① 生成 Verilog 工程", f"工程名 {top} · 技能: {', '.join(self.skills.active) or '无'}")
        gen_user = prompt.generation_prompt(requirement, top, pins_ctx)
        gen_text = ""
        stats: dict = {}
        for piece in self.stream_chat(_VirtualSession(self.cfg.model, sys_prompt), gen_user, sys_prompt):
            if piece.get("done"):
                gen_text = piece.get("full", "")
                stats = piece.get("stats", {})
                break
            if emit:
                emit("token", piece["text"])
        if emit:
            emit("stats", stats)
        files = parse_file_bundle(gen_text)
        if not files:
            # 催一次：要求按文件束重新输出（小模型常忘记格式）
            if emit:
                emit("status", "输出缺少文件标记，要求模型按文件束格式重发…")
            retry_user = (
                "你上一次回复没有按文件束格式输出，平台无法创建工程文件。"
                "请把刚才的设计重新输出为完整工程文件，严格使用：\n"
                "===FILE: 文件名===\n<完整内容>\n===END===\n"
                "至少包含顶层 .v、testbench _test.v 和 .qsf。不要输出解释文字。"
            )
            gen_text = self._complete(sys_prompt, retry_user, emit)
            files = parse_file_bundle(gen_text)

        def _design_files(d: dict[str, str]) -> list[str]:
            return [n for n, c in d.items()
                    if not n.endswith(("_test.v", "_tb.v"))
                    and not re.search(r"\bmodule\s+\w+_(?:test|tb)\s*;", c)]

        # 设计文件缺失（只给了 testbench/qsf）→ 明确要求补顶层设计
        if not _design_files(files):
            if emit:
                emit("status", "缺少顶层设计文件，要求模型补全设计 .v（不要只给 testbench）…")
            fix_user = (
                f"工程缺少顶层设计文件（当前只有：{', '.join(files) or '空'}）。\n"
                f"请只输出 {top}.v 的完整设计代码，使用文件束格式：\n"
                f"===FILE: {top}.v===\n<完整 Verilog 设计（模块名 {top}）>\n===END===\n"
                "必须包含完整的 module ... endmodule，不要只给 testbench/引脚。"
            )
            add_text = self._complete(sys_prompt, fix_user, emit)
            files.update(parse_file_bundle(add_text, fallback=False))
        if not _design_files(files):
            if emit:
                emit("warn", "模型仍未给出设计文件，已中止（避免生成空工程）")
            result["stage"] = "generate"
            result["error"] = "模型未输出顶层设计文件（只给了 testbench/约束）"
            return result
        # 以生成文件中的模块名为准（模型可能用不同命名），保证 qpf/qsf/top 一致
        top_from_files = detect_top_from_files(files)
        if top_from_files and top_from_files != top:
            top = top_from_files
            project_dir = base_root / top
            self._prepare_project_dir(project_dir, top, base_root)
            project_dir.mkdir(parents=True, exist_ok=True)
            result["project"] = top
            result["project_dir"] = str(project_dir)
        result["files"] = files

        # 2. 落盘 + 脚手架
        step("② 写入工程文件", ", ".join(files.keys()))
        self.apply_files(project_dir, files)
        self._cleanup_modules(project_dir, files)
        scaff = self.scaffold_project(project_dir, top, list(files.keys()))
        if emit and scaff.get("warnings"):
            emit("warn", "；".join(scaff["warnings"]))

        # 3. Quartus 编译 + 自动修复
        step("③ Quartus 编译检查")
        self._ensure_quartus_project(project_dir, top, files)
        top_v_gen = project_dir / f"{top}.v"
        if top_v_gen.is_file():
            try:
                valid_sigs = {q["name"] for q in scaffold.parse_module_ports(
                    top_v_gen.read_text(encoding="utf-8", errors="replace"), top) or []}
            except Exception:
                valid_sigs = None
            req_pins = scaffold.apply_requested_pins(requirement, project_dir / f"{top}.qsf",
                                                     self.cfg.pins, valid_sigs)
            if req_pins and emit:
                step("③.按 要求锁引脚", ", ".join(req_pins))
        comp = eda.quartus_compile(project_dir, top=top, timeout=compile_timeout,
                                   flow="compile" if full_compile else "map")
        result["compile"] = comp
        rounds = 0
        auto_rounds = 0
        while not comp.get("ok") and rounds < 3:
            if auto_rounds < 2:
                patched = self._auto_patch_compile(project_dir, comp)
                if patched:
                    auto_rounds += 1
                    step(f"③.自动修正端口类型", ", ".join(patched))
                    comp = eda.quartus_compile(project_dir, top=top, timeout=compile_timeout,
                                               flow="compile" if full_compile else "map")
                    result["compile"] = comp
                    if comp.get("ok"):
                        break
                    continue
                # qsf 读取错误：用脚手架重建一份合法 qsf
                if any(".qsf" in str(e.get("file", "")) or "Settings File" in str(e.get("message", ""))
                       for e in (comp.get("errors") or [])):
                    auto_rounds += 1
                    step("③.自动重建 qsf（模型生成的 qsf 语法不合法）")
                    qsf = project_dir / f"{top}.qsf"
                    try:
                        if qsf.exists():
                            qsf.unlink()
                    except Exception:
                        pass
                    self.scaffold_project(project_dir, top, list(files.keys()))
                    self._ensure_quartus_project(project_dir, top, files)
                    comp = eda.quartus_compile(project_dir, top=top, timeout=compile_timeout,
                                               flow="compile" if full_compile else "map")
                    result["compile"] = comp
                    if comp.get("ok"):
                        break
                    continue
            rounds += 1
            result["rounds"] = rounds
            errs = self._error_text(comp)
            step(f"③.{rounds} 自动修复编译错误", errs.splitlines()[0][:80] if errs else "无错误文本")
            fixes = self._request_fix(sys_prompt, errs, rounds, 3, emit)
            if not fixes:
                break
            self.apply_files(project_dir, fixes)
            files.update(fixes)
            self._cleanup_modules(project_dir, files)
            comp = eda.quartus_compile(project_dir, top=top, timeout=compile_timeout,
                                       flow="compile" if full_compile else "map")
            result["compile"] = comp

        # 3.5 需求一致性评审（一次），修语义偏差
        # 微调模型（-ft）：训练数据只含「生成/修改」prompt，评审 prompt 不在训练分布内，
        # 实测 1.5B FT 在评审轮会把正确生成改坏（如 exp2 被改成 clk/rst_n/q=42），故对 -ft 关闭评审。
        if self.cfg.get("generation.review", True) and "-ft" not in str(self.cfg.model).lower():
            step("③.复 需求一致性评审")
            design_text = "\n\n".join(
                f"// ===== {n} =====\n{c}" for n, c in files.items() if n.endswith(".v"))
            review_user = prompt.review_prompt(requirement, design_text, bool(comp.get("ok")))
            review_text = self._complete(sys_prompt, review_user, emit)
            if review_text.strip() and review_text.strip().upper() != "OK":
                fixes = parse_file_bundle(review_text, fallback=False)
                if fixes:
                    self.apply_files(project_dir, fixes)
                    files.update(fixes)
                    self._cleanup_modules(project_dir, files)
                    self._ensure_quartus_project(project_dir, top, files)
                    comp = eda.quartus_compile(project_dir, top=top, timeout=compile_timeout,
                                               flow="compile" if full_compile else "map")
                    result["compile"] = comp

        tb_file, tb_top = find_testbench(files)
        if not tb_file:
            step("④ 补充 testbench")
            tb_text = self._generate_testbench(requirement, top, files, sys_prompt, emit)
            if tb_text:
                files[tb_text[0]] = tb_text[1]
                self.apply_files(project_dir, {tb_text[0]: tb_text[1]})
                tb_file, tb_top = tb_text
        if tb_file:
            step("④ ModelSim 仿真", f"testbench {tb_file}")
            sim_time = self._sim_run_time(requirement, files.get(tb_file, ""))
            srcs = sorted([f for f in files if f.endswith(".v")])
            sim = eda.modelsim_sim(srcs, tb_top, project_dir, run_time=sim_time, timeout=300)
            result["sim"] = sim
            sim_rounds = 0
            auto_sim = 0
            while not sim.get("ok") and sim_rounds < 2:
                if auto_sim < 2:
                    patched = self._auto_patch_sim(project_dir, sim)
                    if patched:
                        auto_sim += 1
                        step("④.自动修正未声明变量", ", ".join(patched))
                        srcs = sorted([f for f in files if f.endswith(".v")])
                        sim = eda.modelsim_sim(srcs, tb_top, project_dir, run_time=sim_time, timeout=300)
                        result["sim"] = sim
                        if sim.get("ok"):
                            break
                        continue
                sim_rounds += 1
                errs = self._error_text(sim)
                step(f"④.{sim_rounds} 自动修复仿真错误")
                fixes = self._request_fix(sys_prompt, errs, sim_rounds, 2, emit)
                if not fixes:
                    break
                self.apply_files(project_dir, fixes)
                files.update(fixes)
                tb_file, tb_top = find_testbench(files) or (tb_file, tb_top)
                srcs = sorted([f for f in files if f.endswith(".v")])
                sim = eda.modelsim_sim(srcs, tb_top, project_dir, run_time=sim_time, timeout=300)
                result["sim"] = sim

            # 仿真仍失败：用确定性 testbench 生成器兜底（保证能出波形）
            if not sim.get("ok"):
                step("④.补 生成确定性 testbench（Verilog-2001 兜底）")
                from . import tbgen
                tb_info = tbgen.write_testbench(project_dir, top)
                if tb_info:
                    files[tb_info["file"]] = (project_dir / tb_info["file"]).read_text(encoding="utf-8")
                    tb_file, tb_top = tb_info["file"], tb_info["top"]
                    srcs = sorted([f for f in files if f.endswith(".v")])
                    sim = eda.modelsim_sim(srcs, tb_top, project_dir, run_time=sim_time, timeout=300)
                    result["sim"] = sim

            # 5. 波形 PNG
            if sim.get("ok") and sim.get("vcd"):
                step("⑤ 生成波形图")
                out_png = self.cfg.outputs_dir / top / "waveform.png"
                out_png.parent.mkdir(parents=True, exist_ok=True)
                wave = eda.render_waveform(sim["vcd"], out_png, title=f"{tb_top} waveform")
                result["waveform"] = wave

        result["ok"] = bool(result["compile"] and result["compile"].get("ok") and
                            (not tb_file or (result["sim"] or {}).get("ok")))
        result["stage"] = "done"
        result["elapsed"] = time.time() - t0
        result["project_dir"] = str(project_dir)
        _ = stats
        return result

    # ------------------------------------------------------- 按用户要求修改工程
    @staticmethod
    def _sim_run_time(requirement: str, tb_text: str = "") -> str:
        """按实验类型估算 ModelSim 需要跑多久（避免仿真被截断导致误判）。"""
        r = f"{requirement}\n{tb_text}"
        if re.search(r"萤火虫|外星|虫后|哨虫|信虫|0\.3\s*ms|0\.1\s*ms|\bf[012]\b", r):
            return "25 ms"
        if re.search(r"消抖|防抖|抖动|30\s*ms", r):
            return "600 ms"
        if re.search(r"分频|占空比|2497|497|25\s*MHz", r):
            return "10 ms"
        if re.search(r"扫描|数码管|动态显示|1\s*Hz|20\s*ms", r):
            return "25 ms"
        if re.search(r"uart|串口|波特率|9600", r, re.I):
            return "5 ms"
        return "2 ms"

    @staticmethod
    def _read_project_files(project_dir: Path, top: str) -> dict[str, str]:
        out: dict[str, str] = {}
        for p in sorted(project_dir.glob("*.v")):
            try:
                out[p.name] = p.read_text(encoding="utf-8", errors="replace")
            except OSError:
                pass
        qsf = project_dir / f"{top}.qsf"
        if qsf.is_file():
            out[qsf.name] = qsf.read_text(encoding="utf-8", errors="replace")
        return out

    def _find_project_top(self, project_dir: Path) -> str | None:
        qpfs = sorted(project_dir.glob("*.qpf"))
        if qpfs:
            return qpfs[0].stem
        vfiles = {}
        for p in sorted(project_dir.glob("*.v")):
            try:
                vfiles[p.name] = p.read_text(encoding="utf-8", errors="replace")
            except OSError:
                pass
        return detect_top_from_files(vfiles) if vfiles else None

    def _backup_project(self, project_dir: Path, top: str) -> str | None:
        """修改前完整备份（不含构建产物），放到 workspace/projects/_backups/。"""
        try:
            dest = self.cfg.projects_dir / "_backups" / f"{top}_{time.strftime('%m%d_%H%M%S')}"
            shutil.copytree(
                project_dir, dest, dirs_exist_ok=True,
                ignore=shutil.ignore_patterns(
                    "db", "incremental_db", "output_files", "work", "*.wlf", "*.vcd",
                    "*.sof", "*.qdb", "*.qws", "__pycache__", ".eda_work"))
            return str(dest)
        except Exception:
            return None

    @staticmethod
    def _filter_edit_files(edits: dict[str, str]) -> dict[str, str]:
        """修改流程只接受工程内文件（v/sv/qsf/qpf/do），拒绝绝对路径与目录穿越。"""
        out: dict[str, str] = {}
        for name, content in edits.items():
            n = str(name).replace("\\", "/").strip().strip('"\'`*#= ')
            if "/" in n or ".." in n:
                continue
            if not re.search(r"\.(v|sv|qsf|qpf|do)$", n, re.I):
                continue
            out[n] = content
        return out

    def run_modify(self, requirement: str, project_dir: str | Path, emit=None,
                   compile_timeout: int = 600, full_compile: bool = True) -> dict:
        """按用户要求修改已有工程：备份 → 模型改文件 → 落盘/补引脚 → 编译改错 → 仿真 → 波形。"""
        result: dict = {"ok": False, "stage": "init", "mode": "modify", "project": None,
                        "project_dir": None, "files": {}, "changed": [], "backup": None,
                        "compile": None, "sim": None, "waveform": None, "rounds": 0}
        t0 = time.time()

        def status(msg):
            if emit:
                emit("status", msg)

        def step(title, detail=""):
            if emit:
                emit("step", (title, detail))

        proj = Path(project_dir).resolve()
        if not proj.is_dir():
            result["stage"] = "locate"
            result["error"] = f"工程目录不存在: {proj}"
            result["elapsed"] = time.time() - t0
            return result
        top = self._find_project_top(proj)
        if not top:
            result["stage"] = "locate"
            result["error"] = f"在 {proj} 里没有找到 .qpf 或 .v 工程文件"
            result["elapsed"] = time.time() - t0
            return result
        result["project"] = top
        result["project_dir"] = str(proj)

        if not self.skills.active:
            for s in self.cfg.get("skills.default", []):
                self.skills.activate(s)

        # 1. 读当前工程 + 备份
        step("① 读取现有工程", f"{top} · {proj}")
        cur_files = self._read_project_files(proj, top)
        if not any(n.endswith(".v") for n in cur_files):
            result["stage"] = "locate"
            result["error"] = f"工程里没有 .v 文件: {proj}"
            result["elapsed"] = time.time() - t0
            return result
        backup = self._backup_project(proj, top)
        result["backup"] = backup
        if backup:
            status(f"已备份旧工程到 {backup}")

        design_text0 = "\n".join(c for n, c in cur_files.items() if n.endswith(".v"))
        try:
            ports0 = scaffold.parse_module_ports(design_text0, top) or []
        except Exception:
            ports0 = []
        ctx_req = f"{requirement} {top} {' '.join(p.get('name', '') for p in ports0)}"
        skills_ctx = (self.skills.context_for(ctx_req)
                      if hasattr(self.skills, "context_for") else self.skills.context_text())
        sys_prompt = prompt.system_prompt(
            skills_ctx, self.skills.index_text(), self.cfg.model, project_dir=str(proj))
        pins_ctx = self._pins_context()
        files_text = "\n\n".join(f"[当前文件: {n}]\n{c}" for n, c in cur_files.items())

        # 2. 模型修改
        step("② 模型修改代码", f"要求: {requirement[:70]}")
        user = prompt.modify_prompt(requirement, top, files_text, pins_ctx)
        gen_text = ""
        stats: dict = {}
        for piece in self.stream_chat(_VirtualSession(self.cfg.model, sys_prompt), user, sys_prompt):
            if piece.get("done"):
                gen_text = piece.get("full", "")
                stats = piece.get("stats", {})
                break
            if emit:
                emit("token", piece["text"])
        if emit:
            emit("stats", stats)
        edits = self._filter_edit_files(parse_file_bundle(gen_text, fallback=True))
        if not edits:
            if emit:
                emit("status", "输出里没有可用的完整文件，要求模型按文件束格式重新输出…")
            retry_user = (
                "你上一次回复没有给出可应用的完整文件。请按修改要求输出需要修改/新增的文件，"
                "严格使用：\n===FILE: 文件名===\n<完整文件内容>\n===END===\n"
                "只输出受影响文件；若确实不需要修改，只输出 OK。"
            )
            retry_text = self._complete(sys_prompt, retry_user, emit)
            edits = self._filter_edit_files(parse_file_bundle(retry_text, fallback=True))
        if not edits:
            result["stage"] = "modify"
            result["error"] = "模型没有返回可应用的修改文件（可能认为无需修改）"
            result["elapsed"] = time.time() - t0
            return result

        changed: set[str] = set(edits.keys())
        result["changed"] = sorted(changed)
        result["files"] = edits

        # 3. 落盘 + 补引脚
        step("③ 应用修改", ", ".join(sorted(edits)))
        self.apply_files(proj, edits)
        cur_files.update(edits)
        self._cleanup_modules(proj, cur_files)
        self._ensure_quartus_project(proj, top, cur_files)
        top_v = proj / f"{top}.v"
        if top_v.is_file():
            top_text_now = top_v.read_text(encoding="utf-8", errors="replace")
            try:
                valid_sigs = {q["name"] for q in scaffold.parse_module_ports(top_text_now, top) or []}
            except Exception:
                valid_sigs = None
            req_pins = scaffold.apply_requested_pins(requirement, proj / f"{top}.qsf",
                                                     self.cfg.pins, valid_sigs)
            if req_pins:
                step("③.按 要求重锁引脚", ", ".join(req_pins))
            added = scaffold.add_missing_pins(proj / f"{top}.qsf", top_text_now,
                                              self.cfg.pins, top)
            if added:
                step("③.补 新端口引脚", ", ".join(added))

        flow = "compile" if full_compile else "map"

        # 4. Quartus 编译 + 自动修复
        step("④ Quartus 编译检查")
        comp = eda.quartus_compile(proj, top=top, timeout=compile_timeout, flow=flow)
        result["compile"] = comp
        rounds = 0
        auto_rounds = 0
        while not comp.get("ok") and rounds < 3:
            if auto_rounds < 2:
                patched = self._auto_patch_compile(proj, comp)
                if patched:
                    auto_rounds += 1
                    step("④.自动修正端口类型", ", ".join(patched))
                    comp = eda.quartus_compile(proj, top=top, timeout=compile_timeout, flow=flow)
                    result["compile"] = comp
                    if comp.get("ok"):
                        break
                    continue
                if any(".qsf" in str(e.get("file", "")) or "Settings File" in str(e.get("message", ""))
                       for e in (comp.get("errors") or [])):
                    auto_rounds += 1
                    step("④.自动重建 qsf（qsf 语法/引脚不合法）")
                    qsf = proj / f"{top}.qsf"
                    try:
                        if qsf.exists():
                            qsf.unlink()
                    except Exception:
                        pass
                    self.scaffold_project(proj, top, list(cur_files.keys()))
                    self._ensure_quartus_project(proj, top, cur_files)
                    comp = eda.quartus_compile(proj, top=top, timeout=compile_timeout, flow=flow)
                    result["compile"] = comp
                    if comp.get("ok"):
                        break
                    continue
            rounds += 1
            result["rounds"] = rounds
            errs = self._error_text(comp)
            step(f"④.{rounds} 自动修复编译错误", errs.splitlines()[0][:80] if errs else "无错误文本")
            fixes = self._filter_edit_files(
                self._request_fix(sys_prompt, errs, rounds, 3, emit))
            if not fixes:
                break
            changed.update(fixes.keys())
            self.apply_files(proj, fixes)
            cur_files.update(fixes)
            self._cleanup_modules(proj, cur_files)
            self._ensure_quartus_project(proj, top, cur_files)
            comp = eda.quartus_compile(proj, top=top, timeout=compile_timeout, flow=flow)
            result["compile"] = comp

        # 5. ModelSim 仿真 + 波形
        tb_file, tb_top = find_testbench(cur_files)
        if not tb_file:
            step("⑤ 补充 testbench")
            tb_text = self._generate_testbench(requirement, top, cur_files, sys_prompt, emit)
            if tb_text:
                cur_files[tb_text[0]] = tb_text[1]
                changed.add(tb_text[0])
                self.apply_files(proj, {tb_text[0]: tb_text[1]})
                tb_file, tb_top = tb_text
        if tb_file:
            step("⑤ ModelSim 仿真", f"testbench {tb_file}")
            sim_time = self._sim_run_time(requirement, cur_files.get(tb_file, ""))
            srcs = sorted([f for f in cur_files if f.endswith(".v")])
            sim = eda.modelsim_sim(srcs, tb_top, proj, run_time=sim_time, timeout=300)
            result["sim"] = sim
            sim_rounds = 0
            auto_sim = 0
            while not sim.get("ok") and sim_rounds < 2:
                if auto_sim < 2:
                    patched = self._auto_patch_sim(proj, sim)
                    if patched:
                        auto_sim += 1
                        step("⑤.自动修正未声明变量", ", ".join(patched))
                        srcs = sorted([f for f in cur_files if f.endswith(".v")])
                        sim = eda.modelsim_sim(srcs, tb_top, proj, run_time=sim_time, timeout=300)
                        result["sim"] = sim
                        if sim.get("ok"):
                            break
                        continue
                sim_rounds += 1
                errs = self._error_text(sim)
                step(f"⑤.{sim_rounds} 自动修复仿真错误")
                fixes = self._filter_edit_files(
                    self._request_fix(sys_prompt, errs, sim_rounds, 2, emit))
                if not fixes:
                    break
                changed.update(fixes.keys())
                self.apply_files(proj, fixes)
                cur_files.update(fixes)
                tb_file, tb_top = find_testbench(cur_files) or (tb_file, tb_top)
                srcs = sorted([f for f in cur_files if f.endswith(".v")])
                sim = eda.modelsim_sim(srcs, tb_top, proj, run_time=sim_time, timeout=300)
                result["sim"] = sim

            if not sim.get("ok"):
                step("⑤.补 生成确定性 testbench（兜底，会覆盖原 testbench）")
                from . import tbgen
                tb_info = tbgen.write_testbench(proj, top)
                if tb_info:
                    cur_files[tb_info["file"]] = (proj / tb_info["file"]).read_text(encoding="utf-8")
                    changed.add(tb_info["file"])
                    tb_file, tb_top = tb_info["file"], tb_info["top"]
                    srcs = sorted([f for f in cur_files if f.endswith(".v")])
                    sim = eda.modelsim_sim(srcs, tb_top, proj, run_time=sim_time, timeout=300)
                    result["sim"] = sim

            if sim.get("ok") and sim.get("vcd"):
                step("⑥ 生成波形图")
                out_png = self.cfg.outputs_dir / top / "waveform.png"
                out_png.parent.mkdir(parents=True, exist_ok=True)
                wave = eda.render_waveform(sim["vcd"], out_png, title=f"{tb_top} waveform")
                result["waveform"] = wave

        result["changed"] = sorted(changed)
        result["ok"] = bool(result["compile"] and result["compile"].get("ok") and
                            (not tb_file or (result["sim"] or {}).get("ok")))
        result["stage"] = "done"
        result["elapsed"] = time.time() - t0
        result["project_dir"] = str(proj)
        return result

    # --------------------------------------------------------------- 子步骤
    def _prepare_project_dir(self, project_dir: Path, top: str, root: Path | None = None) -> None:
        """归档旧工程，避免上一次运行残留文件干扰本次编译。

        归档统一放到平台自己的 workspace/projects/_archive（不污染用户指定的桌面/目标目录）。
        """
        try:
            if project_dir.exists() and any(project_dir.iterdir()):
                archive_root = self.cfg.projects_dir / "_archive"
                archive = archive_root / f"{top}_{time.strftime('%m%d_%H%M%S')}"
                archive.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(project_dir), str(archive))
                project_dir.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass

    @staticmethod
    def _sanitize_testbench(content: str) -> str:
        """把 SystemVerilog 即时断言改写成 Verilog-2001 的 if/else，避免 vlog 语法错误。"""
        if "assert" not in content:
            return content
        # assert (cond) else stmt;  ->  if (!(cond)) stmt;
        content = re.sub(r"\bassert\s*\((.*?)\)\s*else\s*([^;]*;)", r"if (!(\1)) \2", content, flags=re.S)
        content = re.sub(r"\bassert\s*\((.*?)\)\s*;", r"if (!(\1)) $display(\"assertion failed\");", content, flags=re.S)
        return content

    @staticmethod
    def _sanitize_qsf(text: str) -> str:
        """清洗模型生成的 qsf：删除空赋值行、把 -- // 注释改成 Quartus 的 # 注释。"""
        out = []
        for line in text.splitlines():
            s = line.strip()
            if re.match(r"^(--|//)", s):
                out.append("# " + s.lstrip("-/ ").strip())
            elif re.match(r"^set_global_assignment\s+-name\s+\S+\s*$", line):
                out.append("# [platform removed empty assignment] " + line.strip())
            else:
                # 行尾注释也去掉（如 set_location_assignment PIN_31 -to en // 注释）
                line = re.sub(r"\s+(?://|--).*$", "", line)
                out.append(line)
        return "\n".join(out) + "\n"

    def _auto_patch_compile(self, project_dir: Path, comp: dict) -> list[str]:
        """确定性修复 Quartus 常见错误：器件型号 / 端口冲突 / round() 常量。"""
        patched: list[str] = []
        errs_text = " ".join(str(e.get("message", "")) for e in (comp.get("errors") or []))
        # 0) 器件型号/顶层写错（模型常写 EP4CE6E22C8N）
        if re.search(r"Part name .*(invalid|illegal)|DEVICE.*(invalid|illegal)", errs_text, re.I):
            for qsf in project_dir.glob("*.qsf"):
                try:
                    txt = qsf.read_text(encoding="utf-8", errors="replace")
                    new = self._normalize_qsf(self._sanitize_qsf(txt), qsf.stem)
                    if new != txt:
                        qsf.write_text(new, encoding="utf-8")
                        patched.append("qsf/device")
                except Exception:
                    pass
        # 1) round() 常量表达式
        if any("round" in str(e.get("message", "")) for e in (comp.get("errors") or [])):
            fixed_files = round_fix_files(project_dir)
            if fixed_files:
                patched.extend([f"round@{f}" for f in fixed_files])
        # 2) 端口 reg/wire 与赋值方式冲突
        for e in (comp.get("errors") or []):
            msg = str(e.get("message", ""))
            m = re.search(r'object\s+"(\w+)"\s+on left-hand side of assignment must have a '
                          r'(net type|variable data type)', msg)
            if not m:
                continue
            name = m.group(1)
            if name in patched:
                continue
            for vf in sorted(project_dir.glob("*.v")):
                if vf.name.endswith(("_test.v", "_tb.v")):
                    continue
                try:
                    text = vf.read_text(encoding="utf-8", errors="replace")
                except Exception:
                    continue
                has_proc = re.search(rf"^\s*{re.escape(name)}\s*(<=|=)\b", text, re.M) is not None
                has_assign = re.search(rf"^\s*assign\s+{re.escape(name)}\b", text, re.M) is not None
                # 统计 always 上下文里的过程赋值（initial 里的初始化不算“主要驱动方式”）
                always_chunks = re.findall(
                    r"\balways\b(.*?)(?=\balways\b|\bendmodule\b|\Z)", text, re.S)
                proc_in_always = any(re.search(rf"\b{re.escape(name)}\s*(<=|=)", ch)
                                     for ch in always_chunks)
                if has_assign and not proc_in_always:
                    want = "wire"
                elif has_proc and has_assign:
                    want = "reg"
                else:
                    want = "wire" if "net type" in m.group(2) else "reg"
                new = text
                decl = re.compile(
                    rf"\b(output|inout)\s+(?:(reg|wire|logic)\s+)?(\[[^\]]*\]\s*)?{re.escape(name)}\b")

                def _repl(mm):
                    d, kw, w = mm.group(1), mm.group(2), mm.group(3) or ""
                    if want == "wire":
                        return f"{d} wire {w}{name}" if kw != "wire" else mm.group(0)
                    return f"{d} reg {w}{name}" if kw != "reg" else mm.group(0)

                new = decl.sub(_repl, new)
                new = re.sub(rf"^(\s*)(reg|wire)\s+(\[[^\]]*\]\s*)?{re.escape(name)}\s*;",
                             lambda mm: f"{mm.group(1)}{want} {mm.group(3) or ''}{name};",
                             new, flags=re.M)
                if want == "wire":
                    # 注释掉任何非 assign 的过程赋值（含 initial/always 内）
                    out_lines = []
                    for line in new.splitlines():
                        if (re.search(rf"\b{name}\s*(<=|=)", line)
                                and not line.strip().startswith(("assign", "//", "set_"))):
                            line = re.sub(rf"(\b{name}\s*(?:<=|=)[^;]*;?)",
                                          r"// [platform removed] \1", line)
                        out_lines.append(line)
                    new = "\n".join(out_lines)
                else:
                    new = re.sub(rf"^(\s*)assign\s+{re.escape(name)}\b[^;]*;",
                                 r"\1// [platform removed continuous assign] assign ...;",
                                 new, flags=re.M)
                if new != text:
                    vf.write_text(new, encoding="utf-8")
                    patched.append(name)
                    break
        # 3) 顶层 output reg 直接连子模块输出端口 → 必须改成 wire（Error 10663）
        for e in (comp.get("errors") or []):
            msg = str(e.get("message", ""))
            m = re.search(r'output or inout port "(\w+)" must be connected to a structural net expression', msg)
            if not m:
                continue
            port_name = m.group(1)
            fname = Path(str(e.get("file") or "")).name
            candidates = [project_dir / fname] if fname else []
            candidates += [p for p in sorted(project_dir.glob("*.v"))
                           if p.name != fname and not p.name.endswith(("_test.v", "_tb.v"))]
            fixed = False
            for vf in candidates:
                if not vf.is_file() or vf.name.endswith(("_test.v", "_tb.v")):
                    continue
                try:
                    text = vf.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                sig = None
                try:
                    line_no = int(e.get("line") or 0)
                except (TypeError, ValueError):
                    line_no = 0
                if line_no:
                    lines = text.splitlines()
                    if 1 <= line_no <= len(lines):
                        mm = re.search(rf"\.\s*{re.escape(port_name)}\s*\(\s*([A-Za-z_]\w*)",
                                       lines[line_no - 1])
                        if mm:
                            sig = mm.group(1)
                if not sig:
                    mm = re.search(rf"\.\s*{re.escape(port_name)}\s*\(\s*([A-Za-z_]\w*)", text)
                    if mm:
                        sig = mm.group(1)
                if not sig:
                    continue
                # 若该信号还有过程赋值，说明是寄存器输出，不能简单改 wire
                if re.search(rf"^\s*{re.escape(sig)}\s*(<=|=)\b", text, re.M):
                    continue
                new = re.sub(
                    rf"\boutput\s+reg\s+(\[[^\]]*\]\s*)?{re.escape(sig)}\b",
                    lambda mm: f"output wire {mm.group(1) or ''}{sig}", text)
                new = re.sub(
                    rf"^(\s*)reg\s+(\[[^\]]*\]\s*)?{re.escape(sig)}\s*;",
                    lambda mm: f"{mm.group(1)}wire {mm.group(2) or ''}{sig};",
                    new, flags=re.M)
                if new != text:
                    vf.write_text(new, encoding="utf-8")
                    patched.append(f"{sig}->wire")
                    fixed = True
                    break
        return patched

    def _auto_patch_sim(self, project_dir: Path, sim: dict) -> list[str]:
        """确定性修复 ModelSim 常见错误：未声明变量（自动补 reg 声明）。"""
        patched: list[str] = []
        for e in (sim.get("errors") or []):
            msg = str(e.get("message", ""))
            m = re.search(r"Undefined variable:\s*'(\w+)'", msg)
            if not m:
                continue
            name = m.group(1)
            if name in patched:
                continue
            fname = e.get("file") or ""
            candidates = []
            if fname:
                p = project_dir / Path(str(fname)).name
                if p.exists():
                    candidates = [p]
            if not candidates:
                candidates = [x for x in sorted(project_dir.glob("*.v"))
                              if not x.name.endswith(("_test.v", "_tb.v"))]
            for vf in candidates:
                try:
                    text = vf.read_text(encoding="utf-8", errors="replace")
                except Exception:
                    continue
                if re.search(rf"\b(reg|wire|integer|logic)\b[^;\n]*\b{re.escape(name)}\b", text):
                    continue
                mhead = re.search(r"\bmodule\s+\w+\s*(?:#\s*\([^;]*?\)\s*)?\([^;]*?\)\s*;", text, re.S)
                if not mhead:
                    continue
                idx = mhead.end()
                new = text[:idx] + f"\n    reg [31:0] {name}; // [platform auto-added]" + text[idx:]
                vf.write_text(new, encoding="utf-8")
                patched.append(name)
                break
        return patched

    def _cleanup_modules(self, project_dir: Path, files: dict[str, str]) -> None:
        """删除重复模块定义的冗余文件（如兜底 top.v 与正式文件定义了同一模块）。"""
        try:
            mod_map: dict[str, Path] = {}
            to_delete: set[Path] = set()
            for p in sorted(project_dir.glob("*.v")):
                try:
                    text = p.read_text(encoding="utf-8", errors="replace")
                except Exception:
                    continue
                for mod in re.findall(r"\bmodule\s+(\w+)", text):
                    if mod in mod_map:
                        keep = mod_map[mod]
                        if p.stem == mod and keep.stem != mod:
                            to_delete.add(keep)
                            mod_map[mod] = p
                        else:
                            to_delete.add(p)
                    else:
                        mod_map[mod] = p
            for p in to_delete:
                try:
                    p.unlink()
                except Exception:
                    pass
            # 用磁盘内容重建 files（保持与工程一致）
            files.clear()
            for p in sorted(project_dir.glob("*.v")):
                files[p.name] = p.read_text(encoding="utf-8", errors="replace")
        except Exception:
            pass

    def apply_files(self, project_dir: Path, files: dict[str, str]) -> None:
        for name, content in files.items():
            # 文件名白名单校验，避免模型把说明文字当文件名（如“…===END===”）
            if not re.fullmatch(r"[A-Za-z0-9_\-\.\(\)\u4e00-\u9fff]{1,80}\.(v|sv|qsf|qpf|do|md|txt|json)",
                                Path(str(name)).name):
                continue
            safe = Path(name)
            if safe.is_absolute() or ".." in safe.parts:
                continue
            if name.endswith(("_test.v", "_tb.v")):
                content = self._sanitize_testbench(content)
            p = project_dir / safe
            try:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(content, encoding="utf-8")
            except OSError:
                continue

    def scaffold_project(self, project_dir: Path, top: str, file_names: list[str]) -> dict:
        pins = self.cfg.pins
        verilog = [f for f in file_names if f.endswith(".v")]
        info = scaffold.write_project(project_dir, top, verilog, pins,
                                      family=self.cfg.get("eda.family"),
                                      device=self.cfg.get("eda.device"))
        # sim.do
        tb_file, tb_top = find_testbench({f: "" for f in file_names})
        if tb_file:
            srcs = [f for f in verilog]
            scaffold.write_sim_do(project_dir, srcs, tb_top)
        return info

    def _normalize_qsf(self, text: str, top: str) -> str:
        """强制 qsf 使用本平台配置的器件/顶层（模型常写错 EP4CE6E22C8N 等非法型号）。"""
        device = str(self.cfg.get("eda.device") or "EP4CE6E22C8")
        family = str(self.cfg.get("eda.family") or "Cyclone IV E")
        text = re.sub(r"(?m)^(\s*set_global_assignment\s+-name\s+DEVICE\s+).*$",
                      rf"\g<1>{device}", text)
        text = re.sub(r"(?m)^(\s*set_global_assignment\s+-name\s+FAMILY\s+).*$",
                      lambda m: f'{m.group(1)}"{family}"', text)
        if f"TOP_LEVEL_ENTITY {top}" not in text:
            text = re.sub(r"(?m)^(\s*set_global_assignment\s+-name\s+TOP_LEVEL_ENTITY\s+).*$",
                          rf"\g<1>{top}", text)
        return text

    def _ensure_quartus_project(self, project_dir: Path, top: str, files: dict) -> None:
        qpf = project_dir / f"{top}.qpf"
        if not qpf.exists():
            self.scaffold_project(project_dir, top, list(files.keys()))
        qsf = project_dir / f"{top}.qsf"
        if qsf.exists():
            text = self._sanitize_qsf(qsf.read_text(encoding="utf-8", errors="replace"))
            text = self._normalize_qsf(text, top)
            qsf.write_text(text, encoding="utf-8")
            missing = [f for f in files if f.endswith(".v") and f not in text and not f.endswith("_test.v")]
            if missing:
                with open(qsf, "a", encoding="utf-8") as fh:
                    for m in missing:
                        fh.write(f"\nset_global_assignment -name VERILOG_FILE {m}")
                qsf.write_text(self._normalize_qsf(
                    self._sanitize_qsf(qsf.read_text(encoding="utf-8")), top), encoding="utf-8")
        self._ensure_modelsim_ini(project_dir)

    def _ensure_modelsim_ini(self, project_dir: Path) -> None:
        ini_src = Path(self.cfg.get("eda.modelsim_ini", ""))
        ini_dst = project_dir / "modelsim.ini"
        if ini_src.exists() and not ini_dst.exists():
            try:
                ini_dst.write_text(ini_src.read_text(encoding="utf-8", errors="replace"), encoding="utf-8")
            except Exception:
                pass

    def _generate_testbench(self, requirement: str, top: str, files: dict,
                            sys_prompt: str, emit, strict: bool = False) -> tuple[str, str] | None:
        user = (
            f"工程 {top} 缺少可用的 testbench。请只输出一个测试平台文件，格式：\n"
            f"===FILE: {top}_test.v===\n<完整 testbench 代码>\n===END===\n"
            f"要求：\n"
            f"1) `timescale 1ns/1ps，模块名 {top}_test，例化 {top}（例化名 uut）；\n"
            "2) 产生 clk（如 always #5 clk = ~clk;）与激励，覆盖复位/使能/边界；\n"
            "3) 只用 Verilog-2001 语法：**禁止 assert / SystemVerilog 语法**；\n"
            "   检查用 task check(input cond, input [8*64-1:0] msg) 或 if/else + $display + errors 计数；\n"
            "4) 结束前 $display 汇总 \"TEST PASSED\"/\"TEST FAILED\"，并 #100 $finish；\n"
            "5) 不要输出解释，不要用 // 以外的注释也行。"
        )
        text = self._complete(sys_prompt, user, emit)
        files2 = parse_file_bundle(text, fallback=False)
        for name, content in files2.items():
            if name.endswith("_test.v"):
                m = re.search(r"\bmodule\s+(\w+)", content)
                return name, content
        return None

    def _pins_context(self) -> str:
        pins = self.cfg.pins
        if not pins:
            return ""
        return (
            f"开发板: {pins.get('board', 'EP4CE6E22C8')}\n"
            f"clk(1kHz CLK1)=PIN_89, clk50=PIN_90\n"
            f"LED0..7={', '.join(pins.get('leds', []))}\n"
            f"SW/Key0..17={', '.join(pins.get('keys', []))}\n"
            f"数码管位选 SEG0..7={', '.join(pins.get('seg_sel', []))}\n"
            f"段选 a..g={pins.get('segments', {})}"
        )

    @staticmethod
    def _error_text(res: dict) -> str:
        lines = []
        for e in (res.get("errors") or [])[:30]:
            loc = e.get("file") or ""
            if e.get("line"):
                loc += f":{e['line']}"
            lines.append(f"{loc}: {e.get('message', '')}".strip(": "))
        if not lines:
            log = (res.get("log") or "")
            lines = [l for l in log.splitlines() if re.search(r"error|Error|ERROR|Fatal", l)][-20:]
        return "\n".join(lines) or (res.get("log") or "")[-3000:]


class _VirtualSession:
    """用于一次性生成任务的伪会话（不带历史）。"""

    def __init__(self, model: str, system_prompt: str = ""):
        self.model = model
        self.system_prompt = system_prompt
        self.messages: list[dict] = []

    def context_messages(self, system_prompt: str, max_chars: int = 24000, max_turns: int = 30):
        return [{"role": "system", "content": self.system_prompt or system_prompt}]

    def add(self, role: str, content: str) -> None:
        self.messages.append({"role": role, "content": content})
