# -*- coding: utf-8 -*-
"""纯 Python 单元测试（不依赖 Ollama / Quartus / ModelSim，可在 CI 上跑）。

运行：python tests/test_units.py
"""
from __future__ import annotations

import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from deai import agent, edit as edit_mod, pathutil, review as review_mod, scaffold, skills  # noqa: E402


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


class TestReview(unittest.TestCase):
    """代码检查 / 修改意见 / 自动修改（不依赖 EDA/Ollama；EDA 用 run_* 关闭）。"""

    def setUp(self):
        self.examples = ROOT / "examples"
        self.roots = [ROOT / "workspace" / "projects", self.examples]
        self.fa = self.examples / "full_adder"

    # ---- 意图识别 & 路径解析 ----
    def test_looks_like_review(self):
        self.assertTrue(review_mod.looks_like_review_request(
            r"检查 examples\full_adder 的语法", None, self.roots))
        self.assertTrue(review_mod.looks_like_review_request(
            "帮我看看 full_adder 有没有语法错误", None, self.roots))
        self.assertFalse(review_mod.looks_like_review_request("生成一个计数器", None, self.roots))
        self.assertFalse(review_mod.looks_like_review_request("把全加器加上使能端", None, self.roots))
        self.assertFalse(review_mod.looks_like_review_request("检查一下环境", None, self.roots))

    def test_resolve_dir_and_cwd_file(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td) / "my proj"
            d.mkdir()
            f = d / "foo.v"
            f.write_text("module foo; endmodule\n", encoding="utf-8")
            self.assertEqual(review_mod.resolve_target(str(d), None, []), d.resolve())
            self.assertEqual(review_mod.resolve_target('"{}"'.format(d), None, []), d.resolve())
            self.assertEqual(review_mod.resolve_target("foo.v", d, []), f.resolve())
            self.assertEqual(review_mod.resolve_target("检查 foo.v 的语法", d, []), f.resolve())

    def test_resolve_project_name_and_file_in_project(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            proj = root / "my_proj"
            proj.mkdir()
            (proj / "my_proj.v").write_text("module my_proj; endmodule\n", encoding="utf-8")
            self.assertEqual(review_mod.resolve_target("my_proj", None, [root]), proj.resolve())
            self.assertEqual(
                review_mod.resolve_target("检查 my_proj 语法", None, [root]), proj.resolve())

    def test_resolve_full_adder_by_name(self):
        t = review_mod.resolve_target("full_adder", None, self.roots)
        self.assertEqual(t, self.fa.resolve())
        t2 = review_mod.resolve_target("检查 full_adder 有没有语法错误", None, self.roots)
        self.assertEqual(t2, self.fa.resolve())

    # ---- lint / analyze ----
    def _pj(self, td, files):
        d = Path(td)
        for n, c in files.items():
            (d / n).write_text(c, encoding="utf-8")
        return d

    def test_lint_bad_and_good(self):
        with tempfile.TemporaryDirectory() as td:
            d = self._pj(td, {
                "good.v": ("module good(input wire clk, input wire a, output reg y);\n"
                           "always @(posedge clk) begin\n  y <= a;\nend\nendmodule\n"),
                "good_test.v": ("module good_test;\nreg clk, a; wire y;\n"
                                "good uut(.clk(clk), .a(a), .y(y));\n"
                                "initial begin #10 $finish; end\nendmodule\n"),
            })
            r = review_mod.analyze(d, cfg=None, run_vlog=False, run_quartus=False)
            self.assertTrue(r["ok"])
            self.assertEqual(r["errors"], [])
            self.assertEqual(r["top"], "good")
        with tempfile.TemporaryDirectory() as td:
            d = self._pj(td, {
                "bad.v": ("module bad(input wire a, output reg y);\n"
                          "always @(*) begin\n  y = a\nend\n"),
            })
            r = review_mod.analyze(d, cfg=None, run_vlog=False, run_quartus=False)
            self.assertFalse(r["ok"])
            codes = {i["code"] for i in r["errors"]}
            self.assertIn("L001", codes)   # module/endmodule 不匹配
            self.assertTrue(any("endmodule" in s["text"] for s in r["suggestions"]))

    def test_lint_style_rules(self):
        with tempfile.TemporaryDirectory() as td:
            d = self._pj(td, {"style.v": (
                "module style(input wire clk, input wire a, output reg y, output reg z);\n"
                "always_comb begin\n  y <= a;\nend\n"
                "always @(*) begin\n  z = a;\nend\n"
                "assign z = a;\n"
                "always @(posedge clk) begin\n  case (a)\n    1'b0: y <= 1'b0;\n  endcase\nend\n"
                "real r;\n"
                "initial y = 0;\n"
                "endmodule\n")})
            r = review_mod.analyze(d, cfg=None, run_vlog=False, run_quartus=False)
            wcodes = {i["code"] for i in r["warnings"]}
            self.assertIn("L010", wcodes)  # logic/always_comb
            self.assertIn("L016", wcodes)  # case 缺 default
            self.assertIn("L017", wcodes)  # 组合 always 用 <=
            self.assertIn("L018", wcodes)  # assign 驱动 reg
            self.assertIn("L012", wcodes)  # real
            self.assertIn("L013", wcodes)  # initial
            self.assertTrue(r["ok"])     # 只有 warning，不算语法错误

    def test_lint_top_missing_and_tb_checks(self):
        with tempfile.TemporaryDirectory() as td:
            d = self._pj(td, {
                "foo.v": "module foo(input wire a, output wire y); assign y = a; endmodule\n",
                "foo_test.v": "module foo_test; reg a; wire y; initial begin #10 $finish; end endmodule\n",
            })
            r = review_mod.analyze(d, cfg=None, top="other", run_vlog=False, run_quartus=False)
            self.assertFalse(r["ok"])
            self.assertTrue(any(i["code"] == "L030" for i in r["errors"]))
            self.assertTrue(any(i["code"] == "L021" for i in r["warnings"]))  # TB 未实例化顶层

    def test_analyze_missing_path_and_empty_dir(self):
        with tempfile.TemporaryDirectory() as td:
            r = review_mod.analyze(td, cfg=None, run_vlog=False, run_quartus=False)
            self.assertFalse(r["ok"])
            self.assertTrue(r["notes"])

    def test_top_detection_prefers_uninstantiated(self):
        with tempfile.TemporaryDirectory() as td:
            d = self._pj(td, {
                "a_sub.v": "module sub(input wire a, output wire y); assign y = a; endmodule\n",
                "b_top.v": ("module top(input wire a, output wire y);\n"
                            "sub u(.a(a), .y(y));\nendmodule\n"),
            })
            info = review_mod.collect(d)
            self.assertEqual(info["top"], "top")
            self.assertEqual(sorted(info["design"]), ["a_sub.v", "b_top.v"])

    # ---- 建议映射 / 输出 ----
    def test_suggestion_mapping(self):
        self.assertIn("分号", review_mod.suggestion_for_issue(
            {"message": "(vlog-13069) x.v(3): near \"else\": syntax error, unexpected else, expecting ';'."}))
        self.assertIn("endmodule", review_mod.suggestion_for_issue(
            {"message": "(vlog-13069) x.v(9): near \"EOF\": syntax error, unexpected end of source code."}))
        self.assertIn("端口", review_mod.suggestion_for_issue(
            {"message": "(vsim-3389) ref.v(8): Port 'a' not found in the connected module."}))
        self.assertIn("Verilog-2001", review_mod.suggestion_for_issue(
            {"message": 'Error (10161): Verilog HDL error at TopModule.v(5): object "logic" is not declared.'}))
        self.assertIn("assign", review_mod.suggestion_for_issue(
            {"message": "Error (10219): Register is illegal in left-hand side of continuous assignment"}))
        self.assertIn("引脚", review_mod.suggestion_for_issue(
            {"message": "Error (169281): There are 201 IO input pads in the design, but only 92 IO input pad locations available"}))

    def test_format_report_text(self):
        with tempfile.TemporaryDirectory() as td:
            d = self._pj(td, {"bad.v": "module bad; always @(*) begin y = 1; end\n"})
            r = review_mod.analyze(d, cfg=None, run_vlog=False, run_quartus=False)
            txt = review_mod.format_report_text(r)
            self.assertIn("代码检查:", txt)
            self.assertIn("结论:", txt)
            self.assertIn("修改意见", txt)
            self.assertIn("静态 lint", txt)

    def test_ai_suggestions_parse_and_fallback(self):
        base_report = {"code": {"x.v": "module x; endmodule\n"}, "design": ["x.v"],
                       "testbench": [], "issues": [], "checks": {"lint": {"errors": 0, "warnings": 0}},
                       "top": "x", "suggestions": [{"severity": "警告", "text": "规则建议", "source": "rule"}]}

        class FakeClient:
            def is_alive(self):
                return True

            def chat_stream(self, messages, model, options=None, **kw):
                yield {"message": {"content": "语法/综合检查通过\n- [改进] x.v:3 建议加 default 分支\n"}}
                yield {"done": True}

        cfg = types.SimpleNamespace(model="m", get=lambda k, d=None: d)
        r = review_mod.add_ai_suggestions(dict(base_report), FakeClient(), cfg, model="m")
        self.assertTrue(r["ai"]["used"])
        self.assertEqual(len(r["ai_suggestions"]), 1)
        self.assertTrue(r["ai_suggestions"][0]["text"].startswith("x.v:3"))

        class BadClient:
            def is_alive(self):
                return True

            def chat_stream(self, *a, **k):
                raise RuntimeError("boom")

        r2 = review_mod.add_ai_suggestions(dict(base_report), BadClient(), cfg, model="m")
        self.assertFalse(r2["ai"]["used"])
        self.assertIn("boom", r2["ai"]["error"])
        self.assertEqual(len(r2["suggestions"]), 1)  # 规则建议保留

    # ---- 自动修改 ----
    def test_filter_fix_files(self):
        edits = {"../evil.v": "x", "sub/good.v": "ok", "other.v": "no"}
        out = review_mod._filter_fix_files(edits, ["good.v"])
        self.assertEqual(out, {"good.v": "ok"})
        out2 = review_mod._filter_fix_files({"renamed.v": "fixed"}, ["bad.v"])
        self.assertEqual(out2, {"bad.v": "fixed"})

    def test_fix_target_with_fake_engineer(self):
        fixed = ("module bad(input wire clk, input wire a, output reg y);\n"
                 "always @(posedge clk) begin\n  y <= a;\nend\nendmodule\n")

        class FakeEngineer:
            def __init__(self):
                self.calls = 0

            def _complete(self, sys_prompt, user, emit=None):
                self.calls += 1
                return "===FILE: bad.v===\n" + fixed + "===END===\n"

        with tempfile.TemporaryDirectory() as td:
            d = self._pj(td, {"bad.v": "module bad; always @(*) begin y = 1; end\n"})
            old = (d / "bad.v").read_text(encoding="utf-8")
            cfg = types.SimpleNamespace(projects_dir=Path(td) / "projects")
            calls = {"n": 0}

            def analyze_fn():
                calls["n"] += 1
                return review_mod.analyze(d, cfg=None, run_vlog=False, run_quartus=False)

            initial = analyze_fn()
            self.assertFalse(initial["ok"])
            eng = FakeEngineer()
            res = review_mod.fix_target(eng, d, initial, system_prompt="sys", cfg=cfg,
                                        analyze_fn=analyze_fn)
            self.assertTrue(res["ok"], res)
            self.assertEqual(res["changed"], ["bad.v"])
            self.assertEqual(eng.calls, 1)
            self.assertEqual(calls["n"], 2)
            self.assertEqual((d / "bad.v").read_text(encoding="utf-8").strip(), fixed.strip())
            self.assertIsNotNone(res["backup"])
            self.assertEqual((Path(res["backup"]) / "bad.v").read_text(encoding="utf-8"), old)
            self.assertTrue(res["report"]["ok"])

    def test_fix_target_no_usable_output(self):
        class BadEngineer:
            def _complete(self, sys_prompt, user, emit=None):
                return "我修好了，但忘了用文件束格式。"

        with tempfile.TemporaryDirectory() as td:
            d = self._pj(td, {"bad.v": "module bad; endmodule\n"})
            cfg = types.SimpleNamespace(projects_dir=Path(td) / "projects")
            initial = review_mod.analyze(
                self._pj(td, {"bad.v": "module bad; always @(*) begin y = 1; end\n"}),
                cfg=None, run_vlog=False, run_quartus=False)
            res = review_mod.fix_target(
                BadEngineer(), d, initial, system_prompt="sys", cfg=cfg,
                analyze_fn=lambda: review_mod.analyze(
                    self._pj(td, {"bad.v": "module bad; always @(*) begin y = 1; end\n"}),
                    cfg=None, run_vlog=False, run_quartus=False))
            self.assertFalse(res["ok"])
            self.assertTrue(res["error"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
