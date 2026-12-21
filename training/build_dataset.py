# -*- coding: utf-8 -*-
"""构建「数电课程」小规模指令微调数据集（SFT，JSONL）。

数据来源（全部来自本仓库 / 本地课程 demo，已脱敏）：
- 生成任务：exp1/exp2/exp3/exp4/exp5/exp7/exp8 + full_adder（每任务 3 种要求措辞）；
  其中 exp2/4/5/7/8 的其中一条用 `tests/eval_capability.py` 里的评测要求原文（in-distribution）。
- 修改任务：full_adder 加使能 en、mux2 加使能 en（各 2 种要求措辞）。
- 留出（不进入训练）：exp6 动态扫描、uart 发送器（用于观察微调后的泛化边界）。

样本结构（与平台推理时尽量一致）：
  system    = deai.prompt.SYSTEM_BASE
  user      = deai.prompt.generation_prompt(...) 或 deai.prompt.modify_prompt(...)
  assistant = 文件束（===FILE: 文件名=== … ===END===），生成任务含设计/TB/qsf，修改任务只含改动文件。

用法：
  python training/build_dataset.py
输出：
  training/data/sft_train.jsonl
  training/data/holdout.json
"""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from deai import config, prompt, scaffold, tbgen  # noqa: E402
from deai.agent import Engineer  # noqa: E402

DEMO = Path(r"D:\design\mywork\lab\demo")
DATA = ROOT / "training" / "data"
OLD_ID, NEW_ID = "2025112497", "2025000000"
# 训练用精简 system（推理时平台 system 还含技能全文；这里保留任务/格式核心指令，控制序列长度）
SYS_PROMPT = (
    "你是「数电 Agent 平台」的本地 AI 工程师助手，擅长数字电路与 FPGA：Verilog/Quartus/ModelSim。\n"
    "输出规则：严格按用户消息中的「文件输出格式」输出 ===FILE: 文件名=== … ===END=== 文件束；"
    "生成任务包含设计 .v、testbench（_test.v）与 .qsf；修改任务只输出受影响文件；不要输出解释文字。"
)


def _anon(text: str) -> str:
    return text.replace(OLD_ID, NEW_ID)


def _read(p: Path) -> str:
    return _anon(Path(p).read_text(encoding="utf-8", errors="replace"))


def _qsf_clean(qsf: str) -> str:
    """去掉 qsf 里 testbench 的 VERILOG_FILE（本课程规范：testbench 不参与综合）。"""
    lines = [ln for ln in qsf.splitlines()
             if not (ln.strip().startswith("set_global_assignment -name VERILOG_FILE")
                     and ln.strip().endswith("_test.v"))]
    return "\n".join(lines).strip("\n") + "\n"


def _from_demo(code: str, names: list[str], qsf_name: str | None) -> dict[str, str]:
    d = DEMO / f"code{code}"
    files: dict[str, str] = {}
    for n in names:
        files[_anon(n)] = _read(d / n)
    if qsf_name:
        files[_anon(qsf_name)] = _qsf_clean(_read(d / qsf_name))
    return files


def _gen_simple(design_path: Path, top: str) -> dict[str, str]:
    """给定设计文件，用平台脚手架生成 qsf + 确定性 testbench（exp1/exp2 无 demo TB 时用）。"""
    cfg = config.load()
    design = _read(design_path)
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        (d / f"{top}.v").write_text(design, encoding="utf-8")
        scaffold.write_project(d, top, [f"{top}.v"], cfg.pins,
                               cfg.get("eda.family"), cfg.get("eda.device"))
        tbgen.write_testbench(d, top)
        files = {p.name: p.read_text(encoding="utf-8") for p in d.glob("*.v")}
        qsf = d / f"{top}.qsf"
        if qsf.exists():
            files[f"{top}.qsf"] = qsf.read_text(encoding="utf-8")
    return files


def _bundle(files: dict[str, str]) -> str:
    parts = []
    for name, content in files.items():
        c = content.replace("\r\n", "\n").strip("\n")
        parts.append(f"===FILE: {name}===\n{c}\n===END===")
    return "\n\n".join(parts) + "\n"


def _eval_reqs() -> dict:
    spec = importlib.util.spec_from_file_location(
        "eval_capability", ROOT / "tests" / "eval_capability.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return {t["id"]: t["requirement"] for t in mod.TASKS}


EVAL_REQ = _eval_reqs()
SYS_PROMPT = prompt.FT_SYSTEM  # 与平台对 -ft 模型的推理 system 保持一致

# ---------------------------------------------------------------- 生成任务定义
EXP1_REQ = ("实验1：七段译码器。模块名 W4C4_2025000000_exp1，端口：input [3:0] din，"
            "output [7:0] dout，output seg（恒为 1）。共阴数码管，dout[7:0]={dp,g,f,e,d,c,b,a}；"
            "0~F 对应段码（8 的 dp 也亮）；非法输入全灭。学号 2025000000。生成 testbench 与 qsf。")
EXP3_REQ = ("实验3：层次化文件设计——汽车流动转向灯。顶层模块名 W4C4_2025000000_exp3，端口："
            "input clk，input en，output [2:0] Q，output [6:0] codeout。要求层次化：顶层只例化，"
            "子模块 _1 为模 7 计数器（0→6 循环，en=1 前进、en=0 保持），_2 为灯效译码器"
            "（把 Q 译成 7 位流动灯效码）；学号 2025000000。生成 testbench 与 qsf。")
FA_REQ = ("编写一个 1 位全加器工程：模块名 full_adder，端口 input a、input b、input cin、"
          "output sum、output cout；纯组合逻辑（不要引入 clk）：sum = a^b^cin，"
          "cout = (a&b)|(cin&(a^b))。生成 testbench 和 qsf。")


def generation_tasks() -> list[dict]:
    fa = ROOT / "examples" / "full_adder"
    fa_files = {p.name: p.read_text(encoding="utf-8")
                for p in sorted(fa.iterdir()) if p.suffix in (".v", ".qsf")}
    return [
        {"id": "exp1", "top": "W4C4_2025000000_exp1", "files": _from_demo(
            "1", ["W4C4_2025112497_exp1.v"], "W4C4_2025112497_exp1.qsf"),
         "reqs": [EXP1_REQ,
                  "实验1：共阴七段译码器，模块名 W4C4_2025000000_exp1，输入 din[3:0]，"
                  "输出 dout[7:0]（{dp,g,f,e,d,c,b,a}）和 seg（恒 1）；0~F 段码，8 点亮 dp；"
                  "学号 2025000000。生成 testbench 和 qsf。",
                  "写一个七段译码器（共阴），模块名 W4C4_2025000000_exp1，din[3:0]→dout[7:0]，"
                  "seg 恒为 1；生成 testbench 和 qsf。"]},
        {"id": "exp2", "top": "W4C4_2025000000_exp2", "files": _gen_simple(
            ROOT / "tests" / "ref_design" / "exp2" / "W4C4_2025000000_exp2.v",
            "W4C4_2025000000_exp2"),
         "reqs": [EVAL_REQ["exp2"],
                  "实验2：用数据流方式实现 2 选 1 数据选择器。模块名 W4C4_2025000000_exp2，"
                  "端口 a、b、sel、y，y = sel ? b : a；学号 2025000000。生成 testbench 和 qsf。",
                  "帮我写一个 2 选 1 数据选择器，模块名 W4C4_2025000000_exp2，输入 a/b/sel，"
                  "输出 y，用 assign 实现；同时生成 testbench 和 qsf。"]},
        {"id": "exp3", "top": "W4C4_2025000000_exp3", "files": _from_demo(
            "3", ["W4C4_2025112497_exp3.v", "W4C4_2025112497_exp3_1.v",
                  "W4C4_2025112497_exp3_2.v", "W4C4_2025112497_exp3_test.v"],
            "W4C4_2025112497_exp3.qsf"),
         "reqs": [EXP3_REQ,
                  "实验3：层次化汽车流动转向灯，顶层 W4C4_2025000000_exp3（clk, en, Q[2:0], "
                  "codeout[6:0]），子模块 _1 模 7 计数器、_2 灯效译码器；学号 2025000000。"
                  "生成 testbench 和 qsf。",
                  "帮我写层次化的流动转向灯：顶层只例化，_1 计数 0~6、_2 译码成 7 位灯效；"
                  "顶层端口 clk/en/Q/codeout，模块名 W4C4_2025000000_exp3；生成 testbench 和 qsf。"]},
        {"id": "exp4", "top": "W4C4_2025000000_exp4", "files": _from_demo(
            "4", ["W4C4_2025112497_exp4.v", "W4C4_2025112497_exp4_test.v"],
            "W4C4_2025112497_exp4.qsf"),
         "reqs": [EVAL_REQ["exp4"],
                  "实验4：十进制可逆计数器。模块名 W4C4_2025000000_exp4，端口 clk、clr、en、load、"
                  "upd、Q[3:0]、CO；Q 在 1~10 循环，clr 异步清零低有效，load 同步置 1 低有效，"
                  "en 使能，upd=1 加/0 减，CO 在 Q=10（加）或 Q=1（减）时为 1；学号 2025000000。"
                  "生成 testbench 和 qsf。",
                  "帮我写实验4的十进制可逆计数器，模块名 W4C4_2025000000_exp4，1~10 循环、"
                  "异步低有效 clr、同步置数 load、en、upd，带 CO；生成 testbench 和 qsf。"]},
        {"id": "exp5", "top": "W4C4_2025000000_exp5", "files": _from_demo(
            "5", ["W4C4_2025112497_exp5.v", "W4C4_2025112497_exp5_test.v"],
            "W4C4_2025112497_exp5.qsf"),
         "reqs": [EVAL_REQ["exp5"],
                  "实验5：可控分频器。模块名 W4C4_2025000000_exp5，端口 clk_in（25MHz）、sel、"
                  "clk_out；sel=0 输出 2497Hz、sel=1 输出 497Hz，占空比 70%；学号 2025000000。"
                  "生成 testbench 和 qsf。",
                  "写一个可控分频器：输入 25MHz，sel 选择 2497Hz 或 497Hz，占空比 70%，"
                  "模块名 W4C4_2025000000_exp5；生成 testbench 和 qsf。"]},
        {"id": "exp7", "top": "W4C4_2025000000_exp7", "files": _from_demo(
            "7", ["W4C4_2025112497_exp7.v", "W4C4_2025112497_exp7_counter.v",
                  "W4C4_2025112497_exp7_test.v"], "W4C4_2025112497_exp7.qsf"),
         "reqs": [EVAL_REQ["exp7"],
                  "实验7：按键消抖 FSM + 计数器。模块名 W4C4_2025000000_exp7，端口 clk（1kHz）、"
                  "sw、clr、en、upd、load、clk_out、Q[3:0]、CO；sw 经消抖（稳定 30ms 才跟随）"
                  "产生 clk_out，作为计数器时钟；计数器同实验4（1~10 可逆、clr 低有效、load 置 1、"
                  "en、upd、CO）；学号 2025000000。生成 testbench 和 qsf。",
                  "帮我写按键消抖 + 计数器：1kHz 采样、30ms 稳定判据，消抖输出接计数器时钟，"
                  "计数器 1~10 可逆；模块名 W4C4_2025000000_exp7；生成 testbench 和 qsf。"]},
        {"id": "exp8", "top": "W4C4_2025000000_exp8", "files": _from_demo(
            "8", ["W4C4_2025112497_exp8.v", "W4C4_2025112497_exp8_1.v",
                  "W4C4_2025112497_exp8_2.v", "W4C4_2025112497_exp8_test.v"],
            "W4C4_2025112497_exp8.qsf"),
         "reqs": [EVAL_REQ["exp8"],
                  "实验8：外星萤火虫。模块名 W4C4_2025000000_exp8，端口 clk(6MHz)、f0、p、sta、f1、f2；"
                  "信虫在 f0 上升沿产生 f1（高 0.3ms），哨虫 p=0 时 f2 跟随 f1，p=1 时在 f1 上升沿"
                  "产生双脉冲（sta=0）或三脉冲（sta=1），每脉冲 0.1ms；学号 2025000000。"
                  "生成 testbench 和 qsf。",
                  "帮我写实验8外星萤火虫：6MHz 时钟、f0 输入、f1 固定 0.3ms 高电平；哨虫根据 "
                  "p/sta 输出跟随/双脉冲/三脉冲；模块名 W4C4_2025000000_exp8；生成 testbench 和 qsf。"]},
        {"id": "full_adder", "top": "full_adder", "files": fa_files,
         "reqs": [FA_REQ,
                  "实验：1 位全加器。模块名 full_adder，输入 a、b、cin，输出 sum、cout，组合逻辑；"
                  "生成 testbench 和 qsf。",
                  "帮我写一个全加器工程 full_adder（a,b,cin→sum,cout，纯组合），带 testbench 和 qsf。"]},
    ]


# ---------------------------------------------------------------- 修改任务定义
EDIT_FA = {
    "base_files": {
        "full_adder.v": ""  # 运行时从 examples 读取
    },
    "top": "full_adder",
    "files": {
        "full_adder.v": """module full_adder (
    input  wire a,
    input  wire b,
    input  wire cin,
    input  wire en,
    output wire sum,
    output wire cout
);
    assign sum  = en ? (a ^ b ^ cin) : 1'b0;
    assign cout = en ? ((a & b) | (cin & (a ^ b))) : 1'b0;
endmodule
""",
        "full_adder_test.v": """`timescale 1ns / 1ps

module full_adder_test;
    reg a, b, cin, en;
    wire sum, cout;
    integer errors = 0;
    integer i;

    full_adder uut (
        .a(a), .b(b), .cin(cin), .en(en), .sum(sum), .cout(cout)
    );

    initial begin
        errors = 0;
        for (i = 0; i < 8; i = i + 1) begin
            {a, b, cin} = i[2:0];
            en = 1'b0;
            #10;
            if (sum !== 1'b0 || cout !== 1'b0) begin
                errors = errors + 1;
                $display("FAIL: en=0 a=%b b=%b cin=%b -> sum=%b cout=%b", a, b, cin, sum, cout);
            end
            en = 1'b1;
            #10;
            if (sum !== (a ^ b ^ cin) || cout !== ((a & b) | (cin & (a ^ b)))) begin
                errors = errors + 1;
                $display("FAIL: en=1 a=%b b=%b cin=%b -> sum=%b cout=%b", a, b, cin, sum, cout);
            end
        end
        if (errors == 1'b0) $display("TEST PASSED");
        else $display("TEST FAILED (errors=%0d)", errors);
        #20 $finish;
    end
endmodule
""",
        "full_adder.qsf": """#
# Quartus Prime Settings File (auto-generated by 数电 Agent 平台)
#

set_global_assignment -name FAMILY "Cyclone IV E"
set_global_assignment -name DEVICE EP4CE6E22C8
set_global_assignment -name TOP_LEVEL_ENTITY full_adder
set_global_assignment -name ORIGINAL_QUARTUS_VERSION 18.1.0
set_global_assignment -name PROJECT_OUTPUT_DIRECTORY output_files
set_global_assignment -name MIN_CORE_JUNCTION_TEMP 0
set_global_assignment -name MAX_CORE_JUNCTION_TEMP 85
set_global_assignment -name ERROR_CHECK_FREQUENCY_DIVISOR 1
set_global_assignment -name NOMINAL_CORE_SUPPLY_VOLTAGE 1.2V

set_global_assignment -name VERILOG_FILE full_adder.v

set_location_assignment PIN_46 -to sum
set_location_assignment PIN_50 -to cout
set_location_assignment PIN_24 -to a
set_location_assignment PIN_31 -to b
set_location_assignment PIN_30 -to cin
set_location_assignment PIN_33 -to en
""",
    },
    "reqs": [
        "修改 full_adder：增加一个高有效使能端 en——en=1 时正常输出 sum/cout；en=0 时 sum 和 cout "
        "都强制为 0（纯组合逻辑，不要引入时钟）。同步更新 testbench（覆盖 en=0 和 en=1 的全部输入"
        "组合）和 qsf（en 锁到 SW3）。保持模块名 full_adder 以及 a/b/cin 端口不变。",
        "给全加器加一个使能 en（高有效，en=0 时输出清零），同步更新 testbench 和 qsf，en 接 SW3。",
    ],
}

MUX2_BASE = {
    "mux2.v": """module mux2 (
    input  wire a,
    input  wire b,
    input  wire sel,
    output wire y
);
    assign y = sel ? b : a;
endmodule
""",
    "mux2_test.v": """`timescale 1ns / 1ps

module mux2_test;
    reg a, b, sel;
    wire y;
    integer errors = 0;
    integer i;

    mux2 uut (.a(a), .b(b), .sel(sel), .y(y));

    initial begin
        errors = 0;
        for (i = 0; i < 8; i = i + 1) begin
            {a, b, sel} = i[2:0];
            #10;
            if (y !== (sel ? b : a)) begin
                errors = errors + 1;
                $display("FAIL: a=%b b=%b sel=%b -> y=%b", a, b, sel, y);
            end
        end
        if (errors == 1'b0) $display("TEST PASSED");
        else $display("TEST FAILED (errors=%0d)", errors);
        #20 $finish;
    end
endmodule
""",
    "mux2.qsf": """#
# Quartus Prime Settings File (auto-generated by 数电 Agent 平台)
#

set_global_assignment -name FAMILY "Cyclone IV E"
set_global_assignment -name DEVICE EP4CE6E22C8
set_global_assignment -name TOP_LEVEL_ENTITY mux2
set_global_assignment -name ORIGINAL_QUARTUS_VERSION 18.1.0
set_global_assignment -name PROJECT_OUTPUT_DIRECTORY output_files
set_global_assignment -name MIN_CORE_JUNCTION_TEMP 0
set_global_assignment -name MAX_CORE_JUNCTION_TEMP 85
set_global_assignment -name ERROR_CHECK_FREQUENCY_DIVISOR 1
set_global_assignment -name NOMINAL_CORE_SUPPLY_VOLTAGE 1.2V

set_global_assignment -name VERILOG_FILE mux2.v

set_location_assignment PIN_24 -to sel
set_location_assignment PIN_31 -to a
set_location_assignment PIN_30 -to b
set_location_assignment PIN_46 -to y
""",
}

MUX2_EN = {
    "mux2.v": """module mux2 (
    input  wire a,
    input  wire b,
    input  wire sel,
    input  wire en,
    output wire y
);
    assign y = en ? (sel ? b : a) : 1'b0;
endmodule
""",
    "mux2_test.v": """`timescale 1ns / 1ps

module mux2_test;
    reg a, b, sel, en;
    wire y;
    integer errors = 0;
    integer i;

    mux2 uut (.a(a), .b(b), .sel(sel), .en(en), .y(y));

    initial begin
        errors = 0;
        for (i = 0; i < 8; i = i + 1) begin
            {a, b, sel} = i[2:0];
            en = 1'b0;
            #10;
            if (y !== 1'b0) begin
                errors = errors + 1;
                $display("FAIL: en=0 -> y=%b", y);
            end
            en = 1'b1;
            #10;
            if (y !== (sel ? b : a)) begin
                errors = errors + 1;
                $display("FAIL: en=1 a=%b b=%b sel=%b -> y=%b", a, b, sel, y);
            end
        end
        if (errors == 1'b0) $display("TEST PASSED");
        else $display("TEST FAILED (errors=%0d)", errors);
        #20 $finish;
    end
endmodule
""",
    "mux2.qsf": MUX2_BASE["mux2.qsf"].replace(
        "set_location_assignment PIN_46 -to y",
        "set_location_assignment PIN_46 -to y\nset_location_assignment PIN_33 -to en"),
}


def edit_tasks() -> list[dict]:
    fa = ROOT / "examples" / "full_adder"
    fa_base = {p.name: p.read_text(encoding="utf-8")
               for p in sorted(fa.iterdir()) if p.suffix in (".v", ".qsf")}
    return [
        {"id": "edit_full_adder_en", "top": "full_adder", "base": fa_base,
         "files": EDIT_FA["files"], "reqs": EDIT_FA["reqs"]},
        {"id": "edit_mux2_en", "top": "mux2", "base": MUX2_BASE,
         "files": MUX2_EN, "reqs": [
             "修改 mux2：增加一个高有效使能端 en——en=1 时 y = sel ? b : a；en=0 时 y 强制为 0；"
             "同步更新 testbench 和 qsf（en 锁到 SW3）。保持模块名 mux2 和 a/b/sel 端口不变。",
             "给 mux2 加一个使能 en（高有效，en=0 时 y 输出 0），更新 testbench 和 qsf，en 接 SW3。",
         ]},
    ]


def main() -> int:
    cfg = config.load()
    eng = Engineer(cfg, None, None, None)
    pins_ctx = eng._pins_context()
    samples: list[dict] = []

    for task in generation_tasks():
        top = task["top"]
        files = task["files"]
        for vi, req in enumerate(task["reqs"]):
            user = prompt.generation_prompt(req, top, pins_ctx)
            asst = _bundle(files)
            samples.append({
                "messages": [
                    {"role": "system", "content": SYS_PROMPT},
                    {"role": "user", "content": user},
                    {"role": "assistant", "content": asst},
                ],
                "meta": {"id": f"gen_{task['id']}_v{vi}", "task": task["id"],
                         "kind": "generate", "variant": vi, "split": "train",
                         "files": list(files.keys())},
            })

    for task in edit_tasks():
        top = task["top"]
        files_text = "\n\n".join(f"[当前文件: {n}]\n{c.replace(chr(13) + chr(10), chr(10)).strip(chr(10))}"
                                 for n, c in task["base"].items())
        asst = _bundle(task["files"])
        for vi, req in enumerate(task["reqs"]):
            user = prompt.modify_prompt(req, top, files_text, pins_ctx)
            samples.append({
                "messages": [
                    {"role": "system", "content": SYS_PROMPT},
                    {"role": "user", "content": user},
                    {"role": "assistant", "content": asst},
                ],
                "meta": {"id": f"{task['id']}_v{vi}", "task": task["id"],
                         "kind": "modify", "variant": vi, "split": "train",
                         "files": list(task["files"].keys())},
            })

    DATA.mkdir(parents=True, exist_ok=True)
    out = DATA / "sft_train.jsonl"
    out.write_text("\n".join(json.dumps(s, ensure_ascii=False) for s in samples) + "\n",
                   encoding="utf-8")
    holdout = {
        "held_out_tasks": ["exp6", "uart"],
        "seen_tasks": ["exp1", "exp2", "exp3", "exp4", "exp5", "exp7", "exp8", "full_adder"],
        "edit_tasks": ["edit_full_adder_en", "edit_mux2_en"],
        "note": ("生成任务要求均含学号 2025000000；exp2/4/5/7/8 的其中一条措辞取自 "
                 "tests/eval_capability.py 的评测要求（in-distribution）；exp6/uart 不参与训练，"
                 "用于观察微调后的泛化边界。"),
    }
    (DATA / "holdout.json").write_text(json.dumps(holdout, ensure_ascii=False, indent=2),
                                       encoding="utf-8")
    print(f"samples: {len(samples)} -> {out}")
    by_kind: dict[str, int] = {}
    for s in samples:
        k = s["meta"]["kind"]
        by_kind[k] = by_kind.get(k, 0) + 1
    print("by kind:", by_kind)
    print("size KB:", round(out.stat().st_size / 1024, 1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
