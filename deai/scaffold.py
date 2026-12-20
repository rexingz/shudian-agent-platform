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
        if n in ("clk", "clock", "clk_in", "clk_i", "sys_clk", "clk0", "clk1", "clk_0", "clk_1"):
            if n in ("clk0", "clk_0"):
                chosen = pins.get("clk0") or pins.get("clk")
            elif n in ("clk1", "clk_1"):
                chosen = pins.get("clk1") or pins.get("clk")
            elif n in ("clk50", "sys_clk"):
                chosen = pins.get("clk50")
            else:
                chosen = pins.get("clk")
            assign(port["name"], chosen)
            if chosen:
                used.add(chosen)
    # 特殊输入：外部时钟输入 ECLK（exp8 的 f0）、串口 RXD
    for port in ports:
        if port["direction"] != "input" or port["name"] in mapping:
            continue
        n = port["name"].lower()
        if n in ("f0", "eclk", "ext_clk", "clk_ext", "f_in", "fin"):
            pin = pins.get("eclk")
            assign(port["name"], pin)
            if pin:
                used.add(pin)
        elif n in ("rxd", "uart_rxd", "rx", "uart_rx"):
            pin = pins.get("uart_rxd")
            assign(port["name"], pin)
            if pin:
                used.add(pin)
    # 输入：按键/开关（时钟/ECLK/UART 已处理；其余输入统一按开关分配，避免漏锁引脚）
    for port in ports:
        if port["direction"] != "input" or port["name"] in mapping:
            continue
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


def add_missing_pins(qsf_path: str | Path, top_text: str, pins: dict,
                     top: str | None = None) -> list[str]:
    """给 qsf 里漏锁的端口补引脚（修改工程新增端口时用）。

    - 保留 qsf 里已有的 set_location_assignment 不动；
    - 只给「顶层端口里还没锁」的信号，从剩余可用引脚池按启发式分配；
    - 追加到 qsf 末尾，返回新增的 ['PIN_xx -> sig', ...]。
    """
    qsf = Path(qsf_path)
    if not qsf.exists():
        return []
    text = qsf.read_text(encoding="utf-8", errors="replace")
    existing: dict[str, str] = {}
    for m in re.finditer(r"set_location_assignment\s+(PIN_\w+)\s+-to\s+(\S+)", text):
        existing[m.group(2).strip()] = m.group(1)
    module_name = top
    if not module_name:
        mm = re.search(r"\bmodule\s+(\w+)", top_text)
        module_name = mm.group(1) if mm else None
    if not module_name:
        return []
    ports = parse_module_ports(top_text, module_name)
    if not ports:
        return []
    missing_ports = [p for p in ports if any(b not in existing for b in expand_bits(p))]
    if not missing_ports:
        return []
    used = set(existing.values())
    filtered = dict(pins)
    for key in ("leds", "keys", "seg_sel"):
        if key in filtered:
            filtered[key] = [p for p in filtered[key] if p not in used]
    for key in ("clk", "clk0", "clk1", "clk50", "eclk", "uart_rxd", "uart_txd"):
        if filtered.get(key) in used:
            filtered[key] = None
    mapping, _warns = assign_pins(missing_ports, filtered)
    added: list[str] = []
    lines: list[str] = []
    for sig, pin in mapping.items():
        if sig in existing or pin in used:
            continue
        used.add(pin)
        existing[sig] = pin
        lines.append(f"set_location_assignment {pin} -to {sig}")
        added.append(f"{pin} -> {sig}")
    if lines:
        if not text.endswith("\n"):
            text += "\n"
        qsf.write_text(text + "\n# [平台自动补齐新端口引脚]\n" + "\n".join(lines) + "\n",
                       encoding="utf-8")
    return added


def apply_requested_pins(requirement: str, qsf_path: str | Path, pins: dict,
                         valid_signals: set[str] | None = None) -> list[str]:
    """按需求文字里明确写出的引脚（如「en 锁到 SW3」「SW0 接 rst」）重锁 qsf。

    支持的板级别名：SW0..SW4、LED0..LED7、CLK0/CLK1、ECLK。
    返回 ['PIN_xx -> sig', ...]。
    """
    qsf = Path(qsf_path)
    if not qsf.exists() or not requirement:
        return []
    target_map: dict[str, str] = {}
    for i, p in enumerate(pins.get("keys", [])[:5]):
        target_map[f"sw{i}"] = p
    for i, p in enumerate(pins.get("leds", [])[:8]):
        target_map[f"led{i}"] = p
    for alias, key in (("clk0", "clk0"), ("clk1", "clk1"), ("eclk", "eclk")):
        if pins.get(key):
            target_map[alias] = pins[key]

    pairs: list[tuple[str, str]] = []
    p1 = re.compile(
        r"(?i)(?<![A-Za-z0-9_])([A-Za-z_]\w*)[\s，,、:：]*(?:接(?:到)?|锁到|锁在|锁|连接到|连到|→|->)"
        r"[\s，,、:：]*(SW[0-4]|LED[0-7]|CLK[01]|ECLK)(?![A-Za-z0-9_])")
    p2 = re.compile(
        r"(?i)(?<![A-Za-z0-9_])(SW[0-4]|LED[0-7]|CLK[01]|ECLK)[\s，,、:：]*(?:接(?:到)?|连到|→|->)"
        r"[\s，,、:：]*([A-Za-z_]\w*)(?![A-Za-z0-9_])")
    for m in p1.finditer(requirement):
        pairs.append((m.group(1), m.group(2).lower()))
    for m in p2.finditer(requirement):
        pairs.append((m.group(2), m.group(1).lower()))

    text = qsf.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    added: list[str] = []
    seen: set[str] = set()
    for sig, alias in pairs:
        pin = target_map.get(alias)
        if not pin or sig in seen:
            continue
        if valid_signals is not None and sig not in valid_signals:
            continue
        seen.add(sig)
        # 去掉该信号原有约束、以及该引脚被其它信号占用的情况
        lines = [ln for ln in lines
                 if not re.search(rf"set_location_assignment\s+\S+\s+-to\s+{re.escape(sig)}\s*$", ln.strip())
                 and not re.search(rf"set_location_assignment\s+{re.escape(pin)}\s+-to\s+", ln, re.I)]
        lines.append(f"set_location_assignment {pin} -to {sig}")
        added.append(f"{pin} -> {sig}")
    if added:
        qsf.write_text("\n".join(lines) + "\n# [平台按需求文字重锁引脚]\n"
                       + "\n".join(f"# {a}" for a in added) + "\n", encoding="utf-8")
    return added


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
