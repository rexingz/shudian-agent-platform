# -*- coding: utf-8 -*-
"""纯 Python 单元测试（不依赖 Ollama / Quartus / ModelSim，可在 CI 上跑）。

运行：python tests/test_units.py
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from deai import agent, edit as edit_mod, pathutil, scaffold, skills  # noqa: E402


class TestPathUtil(unittest.TestCase):
    def test_split_quoted_with_tail(self):
        p, tail = pathutil.split_arg_path('"C:\\a b\\实验 3.pdf"读取这篇pdf生成代码')
        self.assertEqual(p, "C:\\a b\\实验 3.pdf")
        self.assertEqual(tail, "读取这篇pdf生成代码")

    def test_split_quoted_with_space_tail(self):
        p, tail = pathutil.split_arg_path('"D:\\x\\y.pdf" 1-5 生成代码')
        self.assertEqual(p, "D:\\x\\y.pdf")
        self.assertEqual(tail, "1-5 生成代码")

    def test_split_unquoted_path_with_spaces(self):
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "a b.pdf"
            f.write_bytes(b"%PDF-1.4\n")
            p, tail = pathutil.split_arg_path(f"{f} 读取")
            self.assertEqual(Path(p), f)
            self.assertEqual(tail, "读取")

    def test_resolve_direct_file(self):
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "x.pdf"
            f.write_bytes(b"%PDF-1.4\n")
            hit, _ = pathutil.resolve_file(str(f), ".pdf", [Path(td)])
            self.assertEqual(hit, f)

    def test_resolve_directory_picks_pdf(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / "a.pdf").write_bytes(b"a")
            (d / "b.txt").write_text("b")
            hit, _ = pathutil.resolve_file(td, ".pdf", [d])
            self.assertEqual(hit.name, "a.pdf")

    def test_resolve_fuzzy_name(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            f = d / "实验 3.pdf"
            f.write_bytes(b"x")
            hit, _ = pathutil.resolve_file(str(d / "实验3.pdf"), ".pdf", [d])
            self.assertEqual(hit, f)

    def test_detect_output_dir(self):
        self.assertTrue(str(pathutil.detect_output_dir("项目放在桌面")).endswith("Desktop"))
        self.assertEqual(str(pathutil.detect_output_dir(r"放在 D:\abc\proj")).replace("\\", "/"),
                         "D:/abc/proj")
        rel = pathutil.detect_output_dir(r"保存到 workspace\save_test 目录")
        self.assertIsNotNone(rel)
        self.assertTrue(str(rel).replace("\\", "/").endswith("workspace/save_test"))


class TestFileBundleParser(unittest.TestCase):
    def test_standard_bundle(self):
        text = ("===FILE: a.v===\nmodule a; endmodule\n===END===\n"
                "===FILE: a_test.v===\nmodule a_test; endmodule\n===END===")
        files = agent.parse_file_bundle(text)
        self.assertIn("a.v", files)
        self.assertIn("a_test.v", files)
        self.assertTrue(files["a.v"].startswith("module a;"))

    def test_hash_style(self):
        text = ("### mux2.v\n```verilog\nmodule mux2(input a, output y);\n"
                "assign y=a;\nendmodule\n```\n")
        files = agent.parse_file_bundle(text)
        self.assertIn("mux2.v", files)
        self.assertIn("endmodule", files["mux2.v"])

    def test_mixed_formats_do_not_lose_design(self):
        text = (
            "### full_adder.v\n```verilog\nmodule full_adder(input a, output s);\n"
            "assign s=a;\nendmodule\n```\n"
            "===FILE: full_adder_test.v===\nmodule full_adder_test; endmodule\n===END===\n"
            "===FILE: full_adder.qsf===\nset_global_assignment -name DEVICE EP4CE6E22C8\n===END==="
        )
        files = agent.parse_file_bundle(text)
        self.assertIn("full_adder.v", files)
        self.assertIn("full_adder_test.v", files)
        self.assertIn("full_adder.qsf", files)

    def test_section_style_with_heading_comments(self):
        text = (
            "```verilog\n"
            "// ===== full_adder.v =====\n"
            "module full_adder(input a, input b, output sum);\nassign sum = a ^ b;\nendmodule\n\n"
            "// ===== full_adder_test.v =====\n"
            "module full_adder_test; full_adder uut(); endmodule\n\n"
            "// ===== full_adder.qsf =====\n"
            "set_global_assignment -name DEVICE EP4CE6E22C8\n```\n"
        )
        files = agent.parse_file_bundle(text)
        self.assertIn("full_adder.v", files)
        self.assertIn("full_adder_test.v", files)
        self.assertIn("full_adder.qsf", files)
        self.assertTrue(files["full_adder.v"].startswith("module full_adder"))
        self.assertNotIn("```", files["full_adder.v"])
        self.assertTrue(files["full_adder.qsf"].startswith("set_global_assignment"))

    def test_plain_fences(self):
        text = ("```verilog\nmodule top(input a, output y);\nassign y=a;\nendmodule\n```\n"
                "```verilog\nmodule top_test; top u(); endmodule\n```")
        files = agent.parse_file_bundle(text)
        self.assertIn("top.v", files)
        self.assertIn("top_test.v", files)


class TestNamingAndScaffold(unittest.TestCase):
    def test_project_name_student_id(self):
        name = agent.detect_project_name("实验4：十进制可逆计数器，学号2025000000", None)
        self.assertEqual(name, "W4C4_2025000000_exp4")

    def test_project_name_hint(self):
        self.assertEqual(agent.detect_project_name("编写一个全加器", None), "full_adder")
        self.assertEqual(agent.detect_project_name("做一个 UART 发送器", None), "uart_tx")

    def test_parse_ports_ansi(self):
        text = """module m (
    input wire clk,
    input wire [3:0] d,
    output reg [7:0] q
); endmodule"""
        ports = scaffold.parse_module_ports(text, "m")
        names = {p["name"]: p for p in ports}
        self.assertEqual(names["clk"]["direction"], "input")
        self.assertEqual(names["q"]["msb"], "7")
        self.assertEqual(names["d"]["msb"], "3")

    def test_parse_ports_old_style(self):
        text = """module m(clk, en, q);
input clk, en;
output [2:0] q;
reg [2:0] q;
endmodule"""
        ports = scaffold.parse_module_ports(text, "m")
        names = {p["name"]: p for p in ports}
        self.assertEqual(names["q"]["direction"], "output")
        self.assertEqual(names["q"]["msb"], "2")

    def test_expand_bits(self):
        port = {"name": "q", "msb": "3", "lsb": "0"}
        self.assertEqual(scaffold.expand_bits(port), ["q[3]", "q[2]", "q[1]", "q[0]"])


class TestSkills(unittest.TestCase):
    def test_skills_load(self):
        lib = skills.load(ROOT / "skills")
        names = [s.name for s in lib.list()]
        self.assertIn("verilog-codegen", names)
        self.assertIn("pdf-reader", names)
        s = lib.get("verilog-codegen")
        self.assertTrue(s.description)
        self.assertTrue(s.reference_files())

    def test_context_for_retrieval(self):
        lib = skills.load(ROOT / "skills")
        lib.activate("verilog-codegen")
        ctx = lib.context_for("实验5：可控分频器 25MHz，占空比 70%")
        self.assertIn("分频", ctx)
        self.assertIn("P5", ctx)


class TestExp8Skill(unittest.TestCase):
    def test_context_includes_exp8_and_pulse_template(self):
        lib = skills.load(ROOT / "skills")
        lib.activate("verilog-codegen")
        ctx = lib.context_for("实验8 外星萤火虫：6MHz 时钟，f0 输入，输出 f1/f2，"
                              "检测上升沿产生 0.3ms 脉冲，双脉冲/三脉冲，虫后、信虫、哨虫")
        for kw in ("exp8", "萤火虫", "P12", "0.3ms", "600"):
            self.assertIn(kw, ctx)

    def test_exp8_pins_and_name(self):
        import json
        pins = json.loads((ROOT / "config" / "pins.json").read_text(encoding="utf-8"))
        ports = [
            {"name": "clk", "direction": "input", "msb": None, "lsb": None},
            {"name": "f0", "direction": "input", "msb": None, "lsb": None},
            {"name": "p", "direction": "input", "msb": None, "lsb": None},
            {"name": "sta", "direction": "input", "msb": None, "lsb": None},
            {"name": "f1", "direction": "output", "msb": None, "lsb": None},
            {"name": "f2", "direction": "output", "msb": None, "lsb": None},
        ]
        mapping, warn = scaffold.assign_pins(ports, pins)
        self.assertEqual(mapping["f0"], "PIN_23")     # ECLK
        self.assertEqual(mapping["p"], "PIN_24")      # SW0
        self.assertEqual(mapping["sta"], "PIN_31")    # SW1
        self.assertEqual(mapping["f1"], "PIN_46")     # LED0
        self.assertEqual(mapping["f2"], "PIN_50")     # LED1
        self.assertEqual(warn, [])
        self.assertEqual(agent.detect_project_name("实验8 外星萤火虫，学号2025000000", None),
                         "W4C4_2025000000_exp8")

    def test_add_missing_pins(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            top = "m"
            (d / "m.v").write_text(
                "module m(input clk, input a, input en, output y);\nassign y = a & en;\nendmodule\n",
                encoding="utf-8")
            (d / "m.qsf").write_text(
                'set_global_assignment -name TOP_LEVEL_ENTITY m\n'
                "set_location_assignment PIN_89 -to clk\n"
                "set_location_assignment PIN_46 -to y\n", encoding="utf-8")
            import json
            pins = json.loads((ROOT / "config" / "pins.json").read_text(encoding="utf-8"))
            added = scaffold.add_missing_pins(d / "m.qsf", (d / "m.v").read_text(encoding="utf-8"),
                                              pins, "m")
            text = (d / "m.qsf").read_text(encoding="utf-8")
            self.assertTrue(added)
            self.assertIn("-to a", text)
            self.assertIn("-to en", text)
            # 已有引脚不被改动
            self.assertIn("PIN_89 -to clk", text)
            self.assertIn("PIN_46 -to y", text)
            # 不重复使用已占用引脚
            added_pins = [x.split(" -> ")[0] for x in added]
            self.assertNotIn("PIN_89", added_pins)
            self.assertNotIn("PIN_46", added_pins)


    def test_apply_requested_pins(self):
        import json
        pins = json.loads((ROOT / "config" / "pins.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            qsf = d / "m.qsf"
            qsf.write_text(
                "set_location_assignment PIN_24 -to a\n"
                "set_location_assignment PIN_31 -to b\n"
                "set_location_assignment PIN_46 -to y\n", encoding="utf-8")
            added = scaffold.apply_requested_pins(
                "修改 m：增加使能端 en，锁到 SW3（PIN_33）；输出 y 接 LED2",
                qsf, pins, valid_signals={"a", "b", "y", "en"})
            text = qsf.read_text(encoding="utf-8")
            self.assertIn("PIN_33 -to en", text)      # SW3
            self.assertIn("PIN_52 -to y", text)       # LED2
            self.assertNotIn("PIN_46 -to y", text)    # 旧引脚被替换
            self.assertIn("PIN_24 -to a", text)
            self.assertEqual(len([l for l in text.splitlines() if "-to en" in l]), 1)
            self.assertTrue(added)


class TestEditIntent(unittest.TestCase):
    def setUp(self):
        self.examples = ROOT / "examples"
        self.roots = [ROOT / "workspace" / "projects", self.examples]
        self.fa = self.examples / "full_adder"

    def test_resolve_explicit_relative_path(self):
        t = edit_mod.resolve_target(r"修改 examples\full_adder 增加 en", None, self.roots)
        self.assertEqual(t, self.fa.resolve())

    def test_resolve_by_chinese_hint(self):
        t = edit_mod.resolve_target("把刚才的全加器加上使能端", None, self.roots)
        self.assertEqual(t, self.fa.resolve())

    def test_resolve_current_project(self):
        t = edit_mod.resolve_target("帮我改一下", self.fa, self.roots)
        self.assertEqual(t, self.fa.resolve())

    def test_generation_is_not_edit(self):
        self.assertFalse(edit_mod.is_edit_request("在桌面创建一个全加器项目", None, self.roots))
        self.assertFalse(edit_mod.is_edit_request("编写一个全加器，加上使能端", None, self.roots))
        self.assertFalse(edit_mod.is_edit_request("生成一个带使能的计数器，把输出改成 8 位",
                                                 None, self.roots))

    def test_edit_phrases(self):
        self.assertTrue(edit_mod.is_edit_request("把刚才的全加器加上使能端", None, self.roots))
        self.assertTrue(edit_mod.is_edit_request("修改 full_adder，增加使能 en", None, self.roots))
        self.assertTrue(edit_mod.is_edit_request("给这个工程加一个使能端", self.fa, self.roots))
        self.assertTrue(edit_mod.is_edit_request("帮我改一下", self.fa, self.roots))
        self.assertTrue(edit_mod.is_edit_request("把生成的全加器加上使能", None, self.roots))

    def test_context_generate_is_edit(self):
        self.assertTrue(edit_mod.looks_like_edit_request("给这个工程生成一个新 testbench"))
        self.assertTrue(edit_mod.is_edit_request("给这个工程生成一个新 testbench", self.fa, self.roots))
        self.assertFalse(edit_mod.is_edit_request("这个实验要求生成一个全加器", None, self.roots))

    def test_no_target_no_edit(self):
        self.assertFalse(edit_mod.is_edit_request("修改一下", None, self.roots))
        self.assertIsNone(edit_mod.resolve_target("修改一下", None, self.roots))


if __name__ == "__main__":
    unittest.main(verbosity=2)
