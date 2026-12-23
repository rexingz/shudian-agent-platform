# -*- coding: utf-8 -*-
"""系统提示词与任务提示词构建。"""
from __future__ import annotations

import platform as _platform
import time
from pathlib import Path

SYSTEM_BASE = """你是「数电 Agent 平台」的本地 AI 工程师助手，运行在用户 Windows 电脑上，由本地 Ollama 提供模型（千问代码小模型）。
你擅长数字电路与 FPGA 开发：Verilog/SystemVerilog、Quartus Prime、ModelSim 仿真、testbench 编写、引脚约束。

## 回答规则
1. 默认使用简体中文；专业术语可保留英文。
2. 代码一律放在 ```verilog / ```tcl / ```json 等带语言标记的代码块里，代码要可综合、可编译。
3. 写 Verilog 时遵守：命名与顶层模块保持一致；时序逻辑用 always @(posedge clk ...) + 非阻塞赋值；组合逻辑用 always @(*) + 阻塞赋值；位宽显式标注；case 要有 default；异步复位要写进敏感列表；testbench 里给 `timescale。
4. 不确定时明确说明假设，不要编造引脚或器件型号。
5. 用户给出实验要求时，先给出简短设计思路（端口表/状态说明），再给完整代码。

## 平台能力（用户可用 / 命令触发）
- /code <要求>      生成完整 Verilog 工程文件（含 testbench 与 qsf）
- /agent <要求>     全自动流程：生成 → Quartus 编译 → 自动改错 → ModelSim 仿真 → 波形 PNG
- /edit <要求>      按用户要求修改已有工程（保留模块名/端口/引脚，只改受影响文件，重新编译+仿真）
- /pdf <文件>        读取 PDF 并总结
- /compile <目录>    对已有 Quartus 工程编译并解析错误
- /sim <目录>        对已有工程跑 ModelSim 仿真并出波形
- 当前目录与工程上下文会在任务提示中给出。
"""

FILE_BUNDLE_RULES = """
## 文件输出格式（重要）
当需要生成工程文件时，必须使用以下“文件束”格式，每个文件一块，路径相对工程目录：
===FILE: 文件名===
<文件完整内容>
===END===

规则：
- 顶层模块文件名必须与模块名一致，例如 W4C4_2025000000_exp3.v。
- 必须包含 testbench（文件名以 _test.v 结尾），顶层模块名以 _test 结尾，例化设计顶层。
- 必须包含 .qsf 引脚约束（按用户给的要求/引脚表），没有引脚信息时用常见 DE2 风格引脚并在文件里注释说明。
- 不要输出任何解释文字以外的其他标记；文件束之后可以写简短说明。
"""


FT_SYSTEM = (
    "你是「数电 Agent 平台」的本地 AI 工程师助手，擅长数字电路与 FPGA：Verilog/Quartus/ModelSim。\n"
    "输出规则：严格按用户消息中的「文件输出格式」输出 ===FILE: 文件名=== … ===END=== 文件束；"
    "生成任务包含设计 .v、testbench（_test.v）与 .qsf；修改任务只输出受影响文件；不要输出解释文字。"
)

# 代码审查（/check 的 AI 修改意见）：只输出意见，不输出文件束/完整代码
CODE_REVIEW_SYSTEM = """你是数字电路与 FPGA 代码审查专家，熟悉 Verilog-2001、Quartus Prime 18.1 与 ModelSim。
你的任务是审查用户给出的 Verilog 代码和 EDA 检查结果，只输出修改意见：
- 不重写完整代码，不输出 ===FILE=== 文件束，不粘贴大段代码；
- 用简体中文，按 [错误]/[警告]/[改进] 分类，每条尽量给出 `文件名:行号` 与具体改法；
- 只针对给定的代码与错误，不臆造不存在的文件/模块；
- 平台工程按 Verilog-2001 + Quartus 18.1 编译：**不要建议 logic / always_comb / always_ff / assert 等 SystemVerilog 写法**；
  若某个改进确实必须用 SystemVerilog，请明确写“需改 .sv 并在工程中开启 SystemVerilog”，否则给 Verilog-2001 方案；
- 建议要具体可执行（改哪一行、改成什么），避免“考虑…”“建议…一下”这类空泛表述；
- 不要建议给顶层新增 testbench、不要重命名已经正确的复位/时钟/端口（如已有 rst_n 就别再建议改 rst_n）；
  不要把“未使用/未声明”之外的正常代码当错误；只针对实际错误、综合隐患与可执行的改进；
- `assign` 连续赋值是组合逻辑的推荐写法，**不要**建议把它改成 `always`；不要建议加 `$monitor`/`$stop` 等非必要改动；
  不要为了“风格”建议改 `#20 $finish` 这类正常 testbench 写法；
- 若语法/综合都正确，第一行明确说“语法/综合检查通过”，再给可综合性、复位/边界、赋值风格、testbench 覆盖等改进建议。"""


def system_prompt(skills_ctx: str, skills_index: str, model_name: str,
                  project_dir: str | None = None) -> str:
    # 微调模型（名字含 -ft）：训练时用的是精简 system + 不注入技能全文；推理保持同一分布。
    if "-ft" in (model_name or "").lower():
        return FT_SYSTEM
    parts = [SYSTEM_BASE]
    parts.append(f"\n## 运行时信息\n- 日期: {time.strftime('%Y-%m-%d %H:%M')}")
    parts.append(f"- 操作系统: {_platform.system()} {_platform.release()}")
    parts.append(f"- 本地模型: {model_name}")
    if project_dir:
        parts.append(f"- 当前工程目录: {project_dir}")
    parts.append(f"\n## 可用技能索引\n{skills_index}")
    if skills_ctx.strip():
        parts.append("\n" + skills_ctx)
    return "\n".join(parts)


def generation_prompt(requirement: str, project_name: str, pins_ctx: str = "",
                      extra: str = "") -> str:
    msg = (
        "请根据下面的实验要求生成完整的 Verilog 工程文件。\n\n"
        f"## 实验要求\n{requirement}\n\n"
        f"## 工程名\n{project_name}\n\n"
    )
    if pins_ctx:
        msg += f"## 可用引脚表\n{pins_ctx}\n\n"
    msg += (
        "## 设计流程（先想后写）\n"
        "1) 先在回答开头用 5-12 行列出：端口表（信号/方向/位宽/含义）、复位与使能语义、"
        "关键常数（已算好的十进制整数）、状态/循环边界；\n"
        "2) 再输出文件束（===FILE: 文件名=== … ===END===），不要省略任何文件。\n\n"
        "## 重要约束\n"
        "- 只实现本题要求，不要照搬其他实验的常数/逻辑（例如本实验不是分频题就不要写 N/TH 分频常数）。\n"
        "- 顶层模块名用工程名，文件名与模块名一致；testbench 模块名 = 顶层名 + _test。\n"
        "- 所有 Verilog 必须可综合：**禁止 round()、real、$realtime 等非可综合写法**；"
        "常数（如分频系数、占空比计数）先在纸上算好，直接写十进制整数（可加注释说明算式）。\n"
        "- 端口方向/位宽/名字严格按题目；同一个信号不要同时用 assign 和 always 赋值。\n"
        "- **组合逻辑不要引入 clk**（全加器/半加器/选择器/译码器等）：用 assign 或 always @(*)，"
        "除非题目明确要求时钟/寄存器输出。\n"
        "- 全加器/半加器**默认按 1 位**实现（a、b、cin、sum、cout 均 1 位，cout 是进位）；"
        "只有题目明确写“N 位加法器/多位”时才扩位宽。\n"
        "- 若需求说明某个信号作为时钟（例如消抖输出 `clk_out` 作为计数器时钟），"
        "必须显式把它接到对应模块的时钟端口，不能改用系统 clk。\n"
        "- 时序逻辑用非阻塞赋值，组合逻辑用 always @(*) + 阻塞赋值；所有分支都要给输出赋值，避免 X。\n"
        "- testbench 只用 Verilog-2001 风格：禁止 assert/SystemVerilog；用 task check 或 if/else + $display。\n"
        "- testbench 最后打印 \"TEST PASSED\" 或 \"TEST FAILED\"，并 #100 $finish。\n"
    )
    if extra:
        msg += f"## 额外约定\n{extra}\n\n"
    msg += FILE_BUNDLE_RULES
    return msg


def review_prompt(requirement: str, files_text: str, compile_ok: bool) -> str:
    return (
        "请作为严格的 Verilog 评审员，检查下面工程是否**完全符合需求**（不只是能编译）。\n\n"
        f"## 需求\n{requirement}\n\n"
        "## 检查清单\n"
        "- 端口表：名称/方向/**位宽/位序**是否与需求一致（如 `[7:0]`、`[3:0]`）；\n"
        "- **位选/编码**：如需求要求 one-hot 位选、共阴段码、某位为 0，逐位核对；\n"
        "- **时钟与信号连接**：复位/使能/方向/分频或去抖后的时钟，是否接对了模块与端口；"
        "组合逻辑（全加器/译码器等）不应无故引入 clk；\n"
        "- **输出驱动方式**：assign 与 always 不能同时驱动同一信号；reg/wire 类型必须匹配；\n"
        "- 复位类型（同步/异步、高低有效）、置数/使能/加减选择语义是否正确；\n"
        "- 循环与边界：计数范围、进/借位时刻、回绕方向；\n"
        "- 常数：分频系数、占空比计数、扫描频率等是否算对；\n"
        "- 时序质量：是否漏分支导致 X/latch、位宽是否够；\n"
        "- testbench 是否覆盖复位、使能、边界、方向切换（若缺少可以补）。\n\n"
        f"## 当前文件（Quartus 编译{'通过' if compile_ok else '失败'}）\n{files_text[:20000]}\n\n"
        "## 输出要求\n"
        "如果发现任何不符合需求的地方，只输出需要修改的**完整文件**（===FILE: 文件名=== … ===END===），"
        "文件名与现有文件一致；如果完全正确，只输出一行：OK\n"
        "不要输出解释。"
    )


def fix_prompt(errors_text: str, iteration: int, max_iter: int) -> str:
    return (
        f"上一步生成的工程在 Quartus/ModelSim 编译或仿真时报错（第 {iteration}/{max_iter} 轮修复）。\n"
        "请仔细分析错误日志，用同样的 ===FILE: 文件名=== 格式输出**完整文件内容**（不要只给差异或说明），"
        "未修改的文件不要重复输出。\n"
        "注意：testbench 只能用 Verilog-2001 语法，不要使用 assert / SystemVerilog。\n\n"
        f"## 错误日志\n{errors_text[:12000]}\n"
    )


def code_review_prompt(files_text: str, issues_text: str, checks_text: str,
                       top: str = "") -> str:
    """「/check」AI 修改意见的 user prompt（只输出意见，不改代码）。"""
    return (
        "请审查下面的 Verilog 代码，并结合自动检查结果给出修改意见。\n\n"
        f"## 工程 / 顶层模块\n{top or '(未识别)'}\n\n"
        f"## 自动检查结果\n{checks_text}\n\n"
        f"## 编译器 / 静态检查问题\n{issues_text or '(无)'}\n\n"
        f"## 当前代码（最多 20000 字符）\n{files_text[:20000]}\n\n"
        "## 输出要求\n"
        "1) 第一行用一句话判断：语法/综合是否正确；\n"
        "2) 然后列出 3-8 条修改意见，每条以 `- [错误]` / `- [警告]` / `- [改进]` 开头，"
        "尽量带 `文件名:行号` 与具体改法；\n"
        "3) 即使语法正确，也要给出可综合性/时序与赋值风格/复位与边界/testbench 覆盖等改进建议；\n"
        "4) 不要输出完整代码或 ===FILE=== 文件束，不要重复粘贴大段代码；\n"
        "5) 平台按 Verilog-2001 + Quartus 18.1 编译：不要建议 logic/always_comb/always_ff/assert 等 SystemVerilog 写法，"
        "每条建议给出具体改法（哪一行改成什么）。"
    )


def fix_code_prompt(files_text: str, issues_text: str, suggestions_text: str,
                    allowed_names: list[str], top: str = "") -> str:
    """「自动修改」的 user prompt：只修语法/综合错误，输出完整受影响文件。"""
    names = "\n".join(f"- {n}" for n in allowed_names)
    return (
        "请修复下面工程中的语法/综合错误，目标是通过 ModelSim vlog 与 Quartus Analysis & Synthesis。\n\n"
        f"## 顶层模块\n{top or '(未识别)'}\n\n"
        f"## 需要修复的错误\n{issues_text[:8000] or '(无)'}\n\n"
        f"## 参考修改意见（可采纳，不必全做）\n{suggestions_text[:4000] or '(无)'}\n\n"
        f"## 当前文件（仅供阅读，不要照抄 [当前文件: ...] 格式）\n{files_text[:24000]}\n\n"
        "## 允许输出的文件（只能是这些文件名，保持文件名/模块名/端口名与位宽不变）\n"
        f"{names}\n\n"
        "## 输出要求（重要）\n"
        "1. 只输出**需要修改**的完整文件，严格使用：\n"
        "   ===FILE: 文件名===\n<完整文件内容>\n===END===\n"
        "2. 未修改的文件不要输出；不要输出解释文字；不要只给 diff；\n"
        "3. **只修复「需要修复的错误」列表里的错误**；不要采纳“改进/建议”类意见、不要重构、不要新增功能或信号；"
        "不要改变既有功能与接口（错误本身要求改接口时除外）；若某条修改不确定，保持原样；\n"
        "4. 保持 Verilog-2001 可综合：不要使用 logic / always_comb / always_ff / assert 等 SystemVerilog；"
        "testbench 也只用 Verilog-2001；避免 initial/#delay/real 进入可综合设计；\n"
        "5. 修复后应能让 `vlog` 编译通过、Quartus 分析综合（map）通过；如原设计有锁存器/多驱动等隐患一并修正。"
    )


def modify_prompt(requirement: str, project_name: str, files_text: str,
                  pins_ctx: str = "") -> str:
    """修改已有工程：给出当前完整文件 + 修改要求，模型只输出受影响的完整文件。"""
    msg = (
        "用户要求**修改**下面这个已有的 Verilog 工程（不是从零重写）。\n\n"
        f"## 修改要求\n{requirement}\n\n"
        f"## 工程名 / 顶层模块\n{project_name}\n\n"
        "## 当前工程文件（用 [当前文件: 名字] 标注，仅供阅读，不要照抄这个格式输出）\n"
        f"{files_text[:22000]}\n\n"
    )
    if pins_ctx:
        msg += f"## 可用引脚表\n{pins_ctx}\n\n"
    msg += (
        "## 修改规则（重要）\n"
        "1. 先判断改动影响哪些文件：只输出**需要修改或新增**的文件；未改动的文件不要重复输出。\n"
        "2. 输出必须严格使用文件束格式（不要用 // ===== 文件名 =====、[当前文件: ...] 或 markdown 标题代替）：\n"
        "   ===FILE: 文件名===\n<完整内容>\n===END===\n"
        "3. 保持模块名、文件名、已有端口名/方向/位宽、引脚约束不变——"
        "除非用户明确要求修改接口/端口；新增端口时必须同时更新 testbench（例化/激励）"
        "和 .qsf（给新端口锁引脚，别与已有引脚冲突，引脚按上方引脚表选）。\n"
        "4. 若改了行为，必须同步更新 testbench 的激励与期望值，使其仍然能验证新功能。\n"
        "5. 全部保持可综合；testbench 只用 Verilog-2001（禁止 assert/SystemVerilog）。\n"
        "6. 若按用户要求逐条核对后确认当前代码已经满足、无需改动，只输出一行：OK。\n"
        "7. 不要输出解释文字；不要省略任何文件内容。\n"
    )
    return msg


def pdf_prompt(text: str, filename: str, page_info: str, question: str = "") -> str:
    q = question or "请总结这份文档的核心内容，分点列出：主题、关键概念/公式、对数字电路或实验有用的信息。"
    return (
        f"下面是从 PDF《{filename}》（{page_info}）中提取的文本，可能含排版噪声。\n"
        f"请完成任务：{q}\n\n"
        "要求：用简体中文；如涉及电路/公式/步骤请结构化列出；不要编造文中没有的内容。\n\n"
        f"## PDF 文本\n{text[:20000]}\n"
    )


def summarize_files_prompt(file_list: str, requirement: str, compile_log: str = "") -> str:
    msg = f"工程文件已生成：\n{file_list}\n\n原始要求：\n{requirement}\n"
    if compile_log:
        msg += f"\n编译日志摘要：\n{compile_log[:4000]}\n"
    msg += "\n请用中文给出：设计说明、端口表、测试方法、仿真波形应观察的关键点。"
    return msg
