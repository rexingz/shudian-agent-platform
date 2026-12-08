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

from deai import agent, pathutil, scaffold, skills  # noqa: E402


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
        self.assertEqual(pathutil.detect_output_dir(r"放在 D:\abc\proj"), Path(r"D:\abc\proj"))
        rel = pathutil.detect_output_dir(r"保存到 workspace\save_test 目录")
        self.assertIsNotNone(rel)
        self.assertTrue(str(rel).endswith(r"workspace\save_test"))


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


if __name__ == "__main__":
    unittest.main(verbosity=2)
