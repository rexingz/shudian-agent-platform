#!/usr/bin/env python3
"""One-shot self test for the EDA automation module (``tools/eda``).

What it does
------------
1. Copies the demo projects ``code3`` (hierarchical 3-bit counter + 7-segment
   decoder) and ``code7`` (key debounce + decimal up/down counter) from
   ``D:\\design\\mywork\\lab\\demo`` into the workspace (``workspace/eda_selftest``).
2. Runs ModelSim batch simulation (vlog + vsim -c), producing ``wave.vcd`` and
   ``<top>.wlf`` in each project copy.
3. Renders a waveform PNG (``wave_code3.png`` / ``wave_code7.png``) and checks
   it exists and is larger than 20 KB.
4. Additionally builds a small supplemental testbench for the exp7 counter so
   the decimal up/down counting itself is visible (the demo testbench only
   exercises the debounce FSM and never resets the counter, so Q/CO stay X).
5. With ``--quartus`` it also runs a full Quartus compile on the code3 copy.

Usage (from the project root)::

    python tools/eda/selftest.py              # simulation + waveform checks
    python tools/eda/selftest.py --quartus    # also do a full Quartus compile
    python tools/eda/selftest.py --keep       # keep the work directory

Exit code 0 means every checked step passed.
"""

from __future__ import annotations

import argparse
import shutil
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from tools.eda import (  # noqa: E402  (import after sys.path tweak)
    env_report,
    modelsim_sim,
    quartus_compile,
    render_waveform,
)

DEFAULT_DEMO_ROOT = Path(r"D:\design\mywork\lab\demo")
WORK_ROOT = PROJECT_ROOT / "workspace" / "eda_selftest"
MIN_PNG_BYTES = 20 * 1024

COUNTER_TB = r"""// Supplemental testbench for W4C4_2025000000_exp7_counter (decimal up/down counter).
// The demo testbench only exercises the debounce FSM, so Q/CO stay X there
// (the counter is never reset).  This bench resets the counter and drives
// enough clock edges to show 1..10 up/down counting and the synchronous load.
`timescale 1ns / 1ps
module W4C4_2025000000_exp7_counter_tb;

    reg  clk, clr, en, load, upd;
    wire [3:0] Q;
    wire CO;
    integer i;

    W4C4_2025000000_exp7_counter dut (
        .clk(clk), .clr(clr), .en(en), .load(load), .upd(upd), .Q(Q), .CO(CO)
    );

    initial clk = 1'b0;
    always #5 clk = ~clk;                 // 100 MHz clock, 10 ns period

    initial begin
        clr  = 1'b0;                      // asynchronous reset, active low
        en   = 1'b1;
        load = 1'b1;
        upd  = 1'b1;
        #20 clr = 1'b1;                   // release reset, Q = 0
        #20;
        for (i = 0; i < 12; i = i + 1) begin
            @(posedge clk); #1;
            $display("UP   t=%0t Q=%0d CO=%b", $time, Q, CO);
        end
        upd = 1'b0;                       // switch to down counting
        for (i = 0; i < 12; i = i + 1) begin
            @(posedge clk); #1;
            $display("DOWN t=%0t Q=%0d CO=%b", $time, Q, CO);
        end
        load = 1'b0;                      // synchronous load, Q = 1
        @(posedge clk); #1;
        $display("LOAD t=%0t Q=%0d CO=%b", $time, Q, CO);
        load = 1'b1; upd = 1'b1;
        for (i = 0; i < 12; i = i + 1) begin
            @(posedge clk); #1;
            $display("UP2  t=%0t Q=%0d CO=%b", $time, Q, CO);
        end
        $display("COUNTER_TB_DONE");
        $finish;
    end

endmodule
"""


def _log(msg):
    print(msg, flush=True)


def _copy_sources(src_dir, dst_dir):
    dst_dir.mkdir(parents=True, exist_ok=True)
    exts = {".v", ".sv", ".svh", ".vh", ".qsf", ".qpf", ".sdc", ".tcl",
            ".hex", ".mif", ".qip", ".vhd", ".vhdl"}
    copied = []
    for f in sorted(Path(src_dir).iterdir()):
        if f.is_file() and f.suffix.lower() in exts:
            shutil.copyfile(f, dst_dir / f.name)
            copied.append(f.name)
    return copied


def _find_testbench(src_dir):
    for f in sorted(Path(src_dir).glob("*_test.v")):
        return f.stem
    for f in sorted(Path(src_dir).glob("*_tb.v")):
        return f.stem
    return None


class Check(object):
    def __init__(self, name):
        self.name = name
        self.parts = []
        self.ok = True

    def add(self, ok, label):
        self.parts.append(("PASS" if ok else "FAIL", label))
        self.ok = self.ok and bool(ok)

    def report(self):
        status = "PASS" if self.ok else "FAIL"
        _log("[%s] %s" % (status, self.name))
        for st, label in self.parts:
            _log("    [%s] %s" % (st, label))
        return self.ok


def _run_sim_case(demo_root, case_name, top, run_time, signals, png_name,
                  title, extra_sources=(), check=None):
    check = check or Check(case_name)
    src_dir = WORK_ROOT / case_name
    if src_dir.exists():
        shutil.rmtree(src_dir)
    _copy_sources(demo_root / case_name if case_name != "code7_counter" else demo_root / "code7",
                  src_dir)
    if case_name == "code7_counter":
        (src_dir / "W4C4_2025000000_exp7_counter_tb.v").write_text(
            COUNTER_TB, encoding="utf-8")
        for extra in extra_sources:
            shutil.copyfile(demo_root / "code7" / extra, src_dir / extra)
    if top is None:
        top = _find_testbench(src_dir)
    if not top:
        check.add(False, "testbench not found in %s" % src_dir)
        return check, None

    sim_srcs = sorted(str(p) for p in src_dir.glob("*.v"))
    _log("  > simulating %s (top=%s, run_time=%s)" % (case_name, top, run_time))
    sim = modelsim_sim(sim_srcs, top, src_dir, run_time=run_time,
                       timeout=300)
    check.add(sim["ok"], "modelsim_sim ok=%s elapsed=%.2fs rc-log-errors=%d"
              % (sim["ok"], sim["elapsed"], len(sim["errors"])))
    if sim["errors"]:
        for err in sim["errors"][:6]:
            _log("    ! %s" % err.get("message"))
    vcd = sim.get("vcd")
    check.add(bool(vcd and Path(vcd).is_file() and Path(vcd).stat().st_size > 0),
              "VCD produced: %s (%s bytes)"
              % (vcd, Path(vcd).stat().st_size if vcd and Path(vcd).is_file() else 0))
    check.add(bool(sim.get("wlf")), "WLF produced: %s" % sim.get("wlf"))
    if sim.get("test_passed") is not None:
        check.add(sim["test_passed"],
                  "testbench verdict: %s" % ("PASSED" if sim["test_passed"] else "FAILED"))
    if not vcd:
        return check, sim

    png = src_dir / png_name
    _log("  > rendering %s" % png)
    ren = render_waveform(vcd, png, signals=signals, title=title)
    if not ren["ok"]:
        _log("    ! render error: %s" % ren.get("error"))
    size = Path(ren["png"]).stat().st_size if Path(ren["png"]).is_file() else 0
    check.add(ren["ok"], "PNG rendered: %s (%s bytes, %.2fs)"
              % (ren["png"], size, ren["elapsed"]))
    check.add(size >= MIN_PNG_BYTES,
              "PNG size >= %d bytes (actual %d)" % (MIN_PNG_BYTES, size))
    return check, sim


def main(argv=None):
    ap = argparse.ArgumentParser(description="Self test for tools/eda")
    ap.add_argument("--quartus", action="store_true",
                    help="also run a full Quartus compile on the code3 copy")
    ap.add_argument("--keep", action="store_true",
                    help="keep the work directory after the run")
    ap.add_argument("--demo-root", default=str(DEFAULT_DEMO_ROOT),
                    help="demo project root (default: %s)" % DEFAULT_DEMO_ROOT)
    args = ap.parse_args(argv)

    demo_root = Path(args.demo_root)
    t_start = time.time()
    _log("=" * 78)
    _log("EDA module self test")
    _log("  project root : %s" % PROJECT_ROOT)
    _log("  work dir     : %s" % WORK_ROOT)
    _log("  demo root    : %s" % demo_root)
    _log("=" * 78)

    env = env_report()
    _log("[env] Quartus : %s  version=%s"
         % (env["quartus"]["exe"], env["quartus"]["version"]))
    _log("[env] ModelSim: %s  version=%s edition=%s"
         % (env["modelsim"]["exe"], env["modelsim"]["version"],
            env["modelsim"].get("edition")))
    _log("[env] ok=%s" % env["ok"])

    failures = 0
    if WORK_ROOT.exists():
        # Retry once: a log file may still be open (e.g. output redirected into
        # the work dir by the caller).
        shutil.rmtree(WORK_ROOT, ignore_errors=True)
        if WORK_ROOT.exists():
            time.sleep(0.3)
            shutil.rmtree(WORK_ROOT, ignore_errors=True)
    WORK_ROOT.mkdir(parents=True, exist_ok=True)

    # ---- code3: counter + 7-seg decoder, explicit buses --------------------
    check3, sim3 = _run_sim_case(
        demo_root, "code3", None, "1 ms",
        ["clk", "en", "Q", "codeout"], "wave_code3.png",
        "code3: 层次化3位计数器 + 7段译码")
    if sim3 and sim3.get("vcd"):
        png_auto = WORK_ROOT / "code3" / "wave_code3_auto.png"
        ren = render_waveform(sim3["vcd"], png_auto, signals=None,
                              title="code3 auto-select")
        check3.add(ren["ok"] and "Q" in " ".join(ren["signals"]),
                   "auto signal selection: %s" % (ren["signals"],))
    failures += 0 if check3.report() else 1

    # ---- code7: debounce FSM (demo testbench) ------------------------------
    # NOTE: the demo code7 testbench never resets the counter, so the top-level
    # Q/CO outputs are X in this waveform; the debounce FSM is what it tests.
    check7, sim7 = _run_sim_case(
        demo_root, "code7", None, "250 ms",
        ["clk", "sw", "clk_out", "uut.state", "uut.cnt"],
        "wave_code7.png",
        "code7: 按键消抖FSM + 计数器顶层 (demo testbench)")
    failures += 0 if check7.report() else 1

    # ---- code7 counter: supplemental bench so Q/CO are exercised ----------
    checkc, _simc = _run_sim_case(
        demo_root, "code7_counter", "W4C4_2025000000_exp7_counter_tb", "1 us",
        ["clk", "clr", "en", "upd", "load", "Q", "CO"],
        "counter_wave.png",
        "exp7 counter: 十进制可逆计数 (supplemental testbench)")
    failures += 0 if checkc.report() else 1

    # ---- optional full Quartus compile ------------------------------------
    if args.quartus:
        _log("-" * 78)
        _log("  > Quartus full compile on code3 copy (may take ~1 min)")
        qc = quartus_compile(WORK_ROOT / "code3", timeout=600)
        checkq = Check("quartus_compile(code3)")
        checkq.add(qc["ok"], "ok=%s elapsed=%.1fs project=%s"
                   % (qc["ok"], qc["elapsed"], qc["project"]))
        checkq.add(len(qc["errors"]) == 0, "errors=%d warnings=%d"
                   % (len(qc["errors"]), len(qc["warnings"])))
        if qc["artifacts"].get("sof"):
            checkq.add(True, "bitstream: %s" % qc["artifacts"]["sof"])
        checkq.add(Path(qc["output_dir"]).is_dir(),
                   "output_dir: %s" % qc["output_dir"])
        checkq.add(Path(qc["log_path"]).is_file() if qc["log_path"] else False,
                   "log: %s" % qc["log_path"])
        for err in qc["errors"][:8]:
            _log("    ! %s" % err.get("message"))
        failures += 0 if checkq.report() else 1

    elapsed = time.time() - t_start
    _log("=" * 78)
    _log("artifacts:")
    for p in sorted(WORK_ROOT.rglob("*")):
        if p.is_file() and p.suffix.lower() in (".png", ".vcd", ".wlf", ".log"):
            _log("  %-70s %8d bytes" % (str(p), p.stat().st_size))
    if failures:
        _log("RESULT: FAIL (%d failing group(s), %.1fs)" % (failures, elapsed))
    else:
        _log("RESULT: PASS (all groups, %.1fs)" % elapsed)
    _log("=" * 78)
    if not args.keep:
        _log("(work dir kept for inspection: %s)" % WORK_ROOT)
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
