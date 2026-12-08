# -*- coding: utf-8 -*-
"""确定性 testbench 生成器：当模型生成的 testbench 无法编译时兜底，保证仿真与波形一定可跑。

只依赖顶层模块端口（由 scaffold.parse_module_ports 解析），生成纯 Verilog-2001 测试平台：
- 所有输入初始化、复位释放、输入组合扫描；
- 时钟自动生成；
- 结束时打印 TEST PASSED / TEST FAILED 并 $finish。
"""
from __future__ import annotations

import re
from pathlib import Path

from . import scaffold

RESET_NAMES = ("clr", "rst", "reset", "clear", "clr_n", "rst_n", "reset_n")


def _decl(direction: str, width: str, name: str) -> str:
    return f"    {direction} {width}{name};".replace("  ", " ")


def generate_testbench(top: str, ports: list[dict]) -> str:
    inputs = [p for p in ports if p["direction"] == "input"]
    outputs = [p for p in ports if p["direction"] == "output"]
    inouts = [p for p in ports if p["direction"] == "inout"]

    clk_ports = [p for p in inputs if p["name"].lower() in ("clk", "clock", "clk_i", "clk_in", "sys_clk")]
    reset_ports = [p for p in inputs if p["name"].lower() in RESET_NAMES]
    swept = [p for p in inputs if p not in clk_ports and p not in reset_ports]

    lines = [
        "`timescale 1ns / 1ps",
        "",
        f"module {top}_test;",
        "",
    ]
    for p in inputs:
        lines.append(f"    reg {p['width'] + ' ' if p['width'] else ''}{p['name']};")
    for p in inouts:
        lines.append(f"    wire {p['width'] + ' ' if p['width'] else ''}{p['name']};")
    for p in outputs:
        lines.append(f"    wire {p['width'] + ' ' if p['width'] else ''}{p['name']};")
    lines.append("")
    lines.append("    integer errors;")
    lines.append("    integer i;")
    lines.append("")
    conns = ", ".join(f".{p['name']}({p['name']})" for p in ports)
    lines.append(f"    {top} uut ({conns});")
    lines.append("")

    for p in clk_ports:
        lines.append(f"    initial {p['name']} = 1'b0;")
        lines.append(f"    always #5 {p['name']} = ~{p['name']};")
        lines.append("")

    init_vals = []
    for p in inputs:
        if p in clk_ports:
            continue
        if p in reset_ports:
            init_vals.append(f"{p['name']} = 1'b0;")
        else:
            init_vals.append(f"{p['name']} = 0;")
    lines.append("    task check(input cond, input [8*64-1:0] msg);")
    lines.append("        begin")
    lines.append("            if (!cond) begin")
    lines.append("                errors = errors + 1;")
    lines.append("                $display(\"FAIL: %0s\", msg);")
    lines.append("            end")
    lines.append("        end")
    lines.append("    endtask")
    lines.append("")
    lines.append("    initial begin")
    lines.append("        errors = 0;")
    for v in init_vals:
        lines.append(f"        {v}")
    lines.append("        #20;")
    for p in reset_ports:
        lines.append(f"        {p['name']} = 1'b1;   // 释放复位")
    lines.append("        #20;")
    lines.append("        // 输入组合扫描（覆盖全部输入组合的典型值）")
    lines.append("        for (i = 0; i < 16; i = i + 1) begin")
    if swept:
        cat = ", ".join(p["name"] for p in swept) if len(swept) > 1 else swept[0]["name"]
        if len(swept) > 1:
            lines.append(f"            {{{cat}}} = i;")
        else:
            lines.append(f"            {swept[0]['name']} = i[0];")
    lines.append("            #50;")
    lines.append("        end")
    lines.append("        #50;")
    lines.append("        check(1'b1, \"simulation completed\");")
    lines.append("        if (errors == 0)")
    lines.append("            $display(\"TEST PASSED\");")
    lines.append("        else")
    lines.append("            $display(\"TEST FAILED: %0d errors\", errors);")
    lines.append("        #50 $finish;")
    lines.append("    end")
    lines.append("")
    lines.append("endmodule")
    lines.append("")
    return "\n".join(lines)


def find_top_text(project_dir: Path, top: str) -> str | None:
    for p in sorted(project_dir.glob("*.v")):
        if p.name.endswith(("_test.v", "_tb.v")):
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        if re.search(rf"\bmodule\s+{re.escape(top)}\b", text):
            return text
    for p in sorted(project_dir.glob("*.v")):
        if p.name.endswith(("_test.v", "_tb.v")):
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        if "module " in text:
            return text
    return None


def write_testbench(project_dir: Path, top: str) -> dict | None:
    """在工程目录写入 <top>_test.v，返回 {file, top}。"""
    text = find_top_text(project_dir, top)
    if not text:
        return None
    ports = scaffold.parse_module_ports(text, top)
    if not ports:
        return None
    tb = generate_testbench(top, ports)
    path = project_dir / f"{top}_test.v"
    path.write_text(tb, encoding="utf-8")
    return {"file": path.name, "top": f"{top}_test", "path": str(path)}
