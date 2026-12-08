# -*- coding: utf-8 -*-
"""Quartus 工程脚手架：从生成的文件束中解析端口，自动生成 .qpf/.qsf/仿真脚本。"""
from __future__ import annotations

import json
import re
from pathlib import Path

VERILOG_KEYWORDS = {
    "input", "output", "inout", "wire", "reg", "logic", "signed", "unsigned",
    "integer", "genvar", "time", "real", "parameter", "localparam",
}


def parse_module_ports(text: str, module: str | None = None) -> list[dict]:
    """解析 Verilog 端口，返回 [{name, direction, width(string), msb, lsb}]。支持 ANSI 与老式声明。"""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"//[^\n]*", "", text)
    m = re.search(r"\bmodule\s+(\w+)\s*(#\s*\(.*?\)\s*)?\((.*?)\)\s*;", text, flags=re.S)
    if not m:
        return []
    body_ports = m.group(3)
    ports: list[dict] = []

    def add_port(name: str, direction: str = "", width: str = "") -> None:
        name = name.strip()
        if not name:
            return
        if "[" in width:
            rng = re.search(r"\[(.+?):(.+?)\]", width)
            msb, lsb = (rng.group(1).strip(), rng.group(2).strip()) if rng else ("", "")
        else:
            msb, lsb = "", ""
        ports.append({"name": name, "direction": direction, "width": width.strip(),
                      "msb": msb, "lsb": lsb})

    # ANSI 风格：input [3:0] a, output reg b
    if re.search(r"\b(input|output|inout)\b", body_ports):
        for chunk in _split_commas(body_ports):
            mm = re.match(
                r"\s*(input|output|inout)\b\s*(wire|reg|logic)?\s*(\[[^\]]*\])?\s*(.*)$",
                chunk, flags=re.S)
            if not mm:
                continue
            direction = mm.group(1)
            width = mm.group(3) or ""
            rest = mm.group(4)
            for name in re.split(r"\s*,\s*", rest):
                name = name.strip().split("=")[0].strip()
                if name and re.fullmatch(r"[A-Za-z_]\w*", name):
                    add_port(name, direction, width)
        return ports

    # 老式风格：模块头只有名字，方向在模块体内声明
    names = [p.strip() for p in _split_commas(body_ports) if p.strip()]
    for name in names:
        add_port(name)
    for decl in re.finditer(
            r"\b(input|output|inout)\b\s*(wire|reg)?\s*(\[[^\]]*\])?\s*([^;]+);", text):
        direction, width = decl.group(1), decl.group(3) or ""
        rng = re.search(r"\[(.+?):(.+?)\]", width)
        msb, lsb = (rng.group(1).strip(), rng.group(2).strip()) if rng else ("", "")
        for name in re.split(r"\s*,\s*", decl.group(4)):
            name = name.strip()
            for p in ports:
                if p["name"] == name:
                    p["direction"] = direction
                    p["width"] = width
                    p["msb"], p["lsb"] = msb, lsb
    return ports


def _split_commas(s: str) -> list[str]:
    out, depth, cur = [], 0, ""
    for ch in s:
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth = max(0, depth - 1)
        if ch == "," and depth == 0:
            out.append(cur)
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur)
    return out


def expand_bits(port: dict) -> list[str]:
    """把端口展开为具体位（用于 qsf 引脚分配）。"""
    name = port["name"]
    msb, lsb = port["msb"], port["lsb"]
    try:
        if msb and lsb:
            a, b = int(msb), int(lsb)
            stride = -1 if a >= b else 1
            return [f"{name}[{i}]" for i in range(a, b + stride, stride)]
    except Exception:
        pass
    return [name]


def assign_pins(ports: list[dict], pins: dict, quarter: bool = False) -> tuple[dict, list[str]]:
    """按端口名/位宽启发式分配引脚。返回 ({signal: pin}, [warnings])。"""
    mapping: dict[str, str] = {}
    used: set[str] = set()
    warnings: list[str] = []
    leds = [p for p in pins.get("leds", [])]
    keys = [p for p in pins.get("keys", [])]
    seg_sel = pins.get("seg_sel", [])
    segs = pins.get("segments", {})
    key_idx = 0

    def take(pool: list[str]) -> str | None:
        for p in pool:
            if p not in used:
                used.add(p)
                return p
        return None

    def assign(sig: str, pin: str | None) -> None:
        if pin:
            mapping[sig] = pin

    all_sigs: list[str] = []
    for port in ports:
        if port["direction"] in ("output",):
            all_sigs.extend([(port, b) for b in expand_bits(port)])
    # 先分配时钟
    for port in ports:
        if port["direction"] != "input":
            continue
        n = port["name"].lower()
        if n in ("clk", "clock", "clk_in", "clk_i", "sys_clk"):
            chosen = pins.get("clk50") if n in ("clk50", "sys_clk") else pins.get("clk")
            assign(port["name"], chosen)
            used.add(chosen)
    # 输入：按键/开关
    for port in ports:
        if port["direction"] != "input" or port["name"] in mapping:
            continue
        n = port["name"].lower()
        if any(k in n for k in ("sw", "key", "en", "clr", "load", "upd", "rst", "start", "stop", "sel", "din")):
            for bit in expand_bits(port):
                pin = take(keys)
                if pin:
                    assign(bit, pin)
                    key_idx += 1
                else:
                    warnings.append(f"按键引脚不足: {bit}")
    # 输出：LED / 数码管 / 段选
    for port in ports:
        if port["direction"] not in ("output",):
            continue
        n = port["name"].lower()
        if n in ("seg", "seg_sel", "sel_out") or n.startswith("seg"):
            for i, bit in enumerate(expand_bits(port)):
                pin = seg_sel[i] if i < len(seg_sel) and seg_sel[i] not in used else take(leds)
                if pin:
                    assign(bit, pin)
                    used.add(pin)
            continue
        if n in ("a", "b", "c", "d", "e", "f", "g", "dp") or n.startswith("seg_"):
            segname = n.split("_")[-1]
            pin = segs.get(segname) or segs.get(n)
            assign(port["name"], pin)
            if pin:
                used.add(pin)
            continue
        # 其余输出按 LED 顺序
        for bit in expand_bits(port):
            pin = take(leds)
            if pin:
                assign(bit, pin)
            else:
                warnings.append(f"LED 引脚不足: {bit}")
    return mapping, warnings


QPF_TEMPLATE = """# -------------------------------------------------------------------------- #
# Quartus Prime project file (auto-generated by 数电 Agent 平台)
# -------------------------------------------------------------------------- #

QUARTUS_VERSION = "18.1"
DATE = "{date}"

# Revisions

PROJECT_REVISION = "{top}"
"""

QSF_HEADER = """# -------------------------------------------------------------------------- #
# Quartus Prime Settings File (auto-generated by 数电 Agent 平台)
# -------------------------------------------------------------------------- #

set_global_assignment -name FAMILY "{family}"
set_global_assignment -name DEVICE {device}
set_global_assignment -name TOP_LEVEL_ENTITY {top}
set_global_assignment -name ORIGINAL_QUARTUS_VERSION 18.1.0
set_global_assignment -name PROJECT_OUTPUT_DIRECTORY output_files
set_global_assignment -name MIN_CORE_JUNCTION_TEMP 0
set_global_assignment -name MAX_CORE_JUNCTION_TEMP 85
set_global_assignment -name ERROR_CHECK_FREQUENCY_DIVISOR 1
set_global_assignment -name NOMINAL_CORE_SUPPLY_VOLTAGE 1.2V
"""


def write_project(project_dir: str | Path, top: str, verilog_files: list[str],
                  pins: dict, family: str = "Cyclone IV E", device: str = "EP4CE6E22C8",
                  include_testbench_in_qsf: bool = False) -> dict:
    """生成 .qpf/.qsf（若不存在），返回 {qpf,qsf,pins,warnings}。"""
    d = Path(project_dir)
    d.mkdir(parents=True, exist_ok=True)
    qpf = d / f"{top}.qpf"
    qsf = d / f"{top}.qsf"
    import time as _time
    if not qpf.exists():
        qpf.write_text(QPF_TEMPLATE.format(top=top, date=_time.strftime("%H:%M:%S  %B %d, %Y")),
                       encoding="utf-8")
    if qsf.exists():
        return {"qpf": str(qpf), "qsf": str(qsf), "pins": {}, "warnings": ["qsf 已存在，未覆盖"]}

    # 解析顶层端口用于引脚分配
    top_port_file = None
    for vf in verilog_files:
        p = d / vf
        if p.exists() and re.search(rf"\bmodule\s+{re.escape(top)}\b", p.read_text(encoding="utf-8", errors="replace")):
            top_port_file = p
            break
    ports = parse_module_ports(top_port_file.read_text(encoding="utf-8", errors="replace"), top) if top_port_file else []
    pin_map, warnings = assign_pins(ports, pins) if ports else ({}, ["未能解析顶层端口，qsf 未分配引脚"])

    lines = [QSF_HEADER.format(family=family, device=device, top=top)]
    qsf_verilog = [f for f in verilog_files if not f.endswith("_test.v")] if not include_testbench_in_qsf else verilog_files
    for f in qsf_verilog:
        lines.append(f"set_global_assignment -name VERILOG_FILE {f}")
    lines.append("")
    for sig, pin in pin_map.items():
        lines.append(f"set_location_assignment {pin} -to {sig}")
    lines.append("")
    qsf.write_text("\n".join(lines), encoding="utf-8")
    return {"qpf": str(qpf), "qsf": str(qsf), "pins": pin_map, "warnings": warnings}


SIM_DO_TEMPLATE = """# Auto-generated ModelSim batch script by 数电 Agent 平台
# usage: vsim -c -do sim.do
if {{[file exists work]}} {{
    vdel -all -lib work
}}
vlib work
vmap work work
{compile_lines}
vsim -c -nowlfdeleteonquit -wlf {wlf} -do "run -all; quit -f" work.{tb}
"""


def write_sim_do(project_dir: str | Path, srcs: list[str], tb: str, wlf: str | None = None) -> str:
    d = Path(project_dir)
    compile_lines = "\n".join(f"vlog -work work {s}" for s in srcs)
    do = SIM_DO_TEMPLATE.format(compile_lines=compile_lines, tb=tb,
                                wlf=wlf or f"{tb}.wlf")
    path = d / "sim.do"
    path.write_text(do, encoding="utf-8")
    return str(path)
