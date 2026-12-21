# 外部 RTL 数据来源与转换说明

本目录的 `external_rtl.jsonl` 由 `training/build_expanded.py` 从两个 **MIT 许可** 的公开数据集转换而来；
`course_aug.jsonl` 是课程数据的学号变体；合并后的 `sft_train_v2.jsonl` 为 **282 条候选 → 验证后 205 条**
（28 课程 + 48 课程变体 + 91 VerilogEval + 38 RTLLM）。

> 说明：公开的「纯 Quartus 工程（含 .qpf/.qsf）」数据集很少且多为板级 demo（VHDL/HLS、无明确许可）。
> 这里的做法是：**取公开 RTL 的「需求 → 设计 + testbench」数据，用平台 `deai.scaffold` 生成 `.qsf`、统一成平台的
> `===FILE: …===` 文件束格式，再用本机 Quartus 18.1 + ModelSim 10.5b 实际编译/编译筛选**，得到「Quartus 可编译」的训练样本。

## 1. 采用的来源

| 来源 | URL | 许可 | 原始规模 | 转换后 | 说明 |
|---|---|---|---|---|---|
| VerilogEval v2 spec→RTL | https://huggingface.co/datasets/dakies/nvlabs-verilogeval-v2-spec-to-rtl （镜像 `hf-mirror.com`） | **MIT**（dataset card；上游 `NVlabs/verilog-eval`） | 156 题 × (prompt, ref, test) | **156 候选 → 91 保留** | prompt 作需求（英文）；`RefModule` 改名 `TopModule` 作设计；TB 用平台 `deai.tbgen` 重新生成（保持 `<top>_test` 约定）；qsf 用 scaffold 生成 |
| RTLLM v2.0 | https://github.com/hkust-zhiyao/RTLLM | **MIT**（仓库 LICENSE） | 50 题 × (design_description.txt, verified_*.v, testbench.v) | **50 候选 → 38 保留** | 描述作需求（英文）；`verified_*` 顶层改名题目要求的模块名；原始 `testbench.v` 改名为 `<top>_test.v` 并替换 DUT 引用；qsf 用 scaffold 生成 |
| 课程数据变体 | 本仓库 `sft_train.jsonl` | 本仓库 | 24 条生成 × 2 个学号 | **48** 条 | 学号 `2025000000` → `2025000001` / `2025000002`（模块/文件名/工程名同步替换），原 28 条保留 |
| 课程原始数据 | 本仓库 `sft_train.jsonl` | 本仓库 | 28 条 | **28** 条 | 见 `README.md` |

### 转换要点（`training/build_expanded.py`）

- **文件束**：`===FILE: <top>.v=== … ===END===` + `<top>_test.v` + `<top>.qsf`，与平台 `generation_prompt` / `_parse_file_bundle` 完全一致；
- **system**：`deai.prompt.FT_SYSTEM`（精简 183 字符，与微调训练/推理一致）；
- **user**：`deai.prompt.generation_prompt(requirement, top, "")`（外部题没有引脚表，故 `pins_ctx=""`）；
- **qsf**：`deai.scaffold.write_project` 按端口自动分配引脚（**通用/启发式引脚，不是某块开发板的真实引脚表**，qsf 中会自带注释说明）；
- **VerilogEval TB**：原 harness 是「RefModule + TopModule 对比 + stimulus_gen」的形式，不符合平台 `<top>_test` 约定且依赖 golden 文件；
  这里改为用平台 `tbgen.generate_testbench` 根据端口生成 TB（和平台生成的任务 TB 风格一致）；
- **RTLLM TB**：使用原始 `testbench.v`（保留其激励/检查逻辑），仅改名模块 + 替换 DUT 引用；
- **去重/过滤**：需求里若没有模块名会补 `(Module name: <top>)`；超过 `--max-len`（4864）的样本丢弃（实际 0 条超长）；
  最后用 Quartus/ModelSim 验证清单过滤（见下）。

## 2. 验证与过滤（`training/validate_external.py`）

对每条候选样本：写入临时工程 → Quartus 18.1 `quartus_sh --flow compile <top>`（设计能否综合/编译）→
ModelSim 10.5b `vlib work` + `vlog`（`<top>.v` + `<top>_test.v` 能否编译）。
结果存 `external_validation.json`；`build_expanded.py --valid-json` 只保留 **design_ok && tb_ok** 的样本。

> ⚠️ **中文路径坑**：Quartus/ModelSim 对含中文的工程路径会直接失败（`Error (23031) qsh_flow.tcl` / `vlog Verilog Compiler exiting`）。
> 验证时请用 ASCII 临时目录：`--tmp-dir C:\Users\Public\shudian_val_tmp`（脚本默认用系统 `%TEMP%`）。

验证结果（2026-12-21，Quartus 18.1 / ModelSim 10.5b；206 条候选耗时 549s / 6 并发）：

| 来源 | 候选 | Quartus 编译通过 | ModelSim vlog 通过 | 双通过（保留） |
|---|---|---|---|---|
| VerilogEval v2 | 156 | 91 | 102 | **91** |
| RTLLM v2.0 | 50 | 38 | 45 | **38** |
| 合计 | 206 | 129 | 147 | **129** |

- VerilogEval 未通过的主因：①**题目/参考设计使用 SystemVerilog**（`logic`、`always_comb`、`int`、`for` 内声明等），Quartus 以 Verilog-2001 模式编译 `.v` 报错（约 40+ 题）；
  ②**端口数超出 EP4CE6E22C8 可用引脚**（如 `mux256to1` 264/1032 个输入、`mux2to1v` 201 个输入 > 92），Quartus fitter 报错（`Error 169281`，约 15 题）；平台要求 Verilog-2001 可综合/可上板，所以这些题直接丢弃（不做 SV→Verilog 改写）。
- RTLLM 未通过的主因：①引脚数超板（`adder_32bit` 97 输入、`pipe_64bit` 131 输入、`sub_64bit` 128 输入、`fixed_point_*` 96 输入，fitter `Error 176205/169281`）；②SystemVerilog/语法问题（`multi_8bit` 的 `int`、`float_multi` 双边沿、`ring_counter` 对 reg 连续赋值等）；③TB 5 条 vlog 失败。逐条原因见 `external_validation.json`。
- 通过验证的样本 = **Quartus 可编译设计 + ModelSim 可编译 TB**，可以安全作为「Quartus 工程」训练目标。

## 3. 未采用但可继续扩展的来源（供下一轮参考）

| 数据集 | 规模/内容 | 许可 | 未采用原因 |
|---|---|---|---|
| `davide221/verilog-instruct-60k`（HF） | 60k 条 instruction→module 代码（system_prompt/instruction/output） | 未声明 | 许可不明；且无 TB/qsf、多为模块级片段，需大量改写 |
| `shailja/Verilog_GitHub`（HF） | 1.9GB CSV，109k 段 GitHub Verilog 原始代码 | MIT | 纯代码、无需求/TB；可做继续预训练或合成需求，成本高 |
| `emilgoh/verilog-dataset-v2`（HF） | 580MB CSV，~68k Mistral-Verilog 原始代码 | Apache-2.0 | 同上，纯代码无指令 |
| `SCORE-CIRCUITS/score`（GitHub） | 2.1GB，一致性生成的 RTL+TB 数据 | CC-BY-4.0 | 体量大、需筛选；可作下一轮高价值来源（带 TB） |
| `ahmedallam/RTL-Repo`（HF） | 2.9k train + 1.2k test，repo 级 RTL | 未声明 | 许可不明；含完整仓库，需清洗 |
| `LLM4Code/expanded_origen_126k`（HF） | 126k，带测试平台 | 未声明 | 许可不明；623MB |
| `hkust-zhiyao/RTL-Coder`（RTLCoder-Data） | 27k 条 instruction+code | 仓库未声明 | 许可不明 |
| Quartus 板级示例仓库（`emb4fun/neorv32-examples`、`coldnew-examples/DE2-115-Led-Blink`、`altaga/Intel-FPGA-Quartus`、`rafaelcorsi/Intel-FPGA-hls-examples-18.01`） | 小规模板级 demo | 多为 VHDL/HLS 或无许可 | 不是 Verilog 题目型数据；可作 qsf 引脚/板级参考，不适合直接做 SFT |

> 结论：**「Quartus 可编译、带需求/TB/qsf」的公开数据极少**；本轮用「MIT RTL 数据 + 平台 scaffold + Quartus 实测筛选」是最务实的路线。
> 若要进一步扩量，优先考虑 **SCORE（CC-BY-4.0，带 TB）** 与 **davide221/verilog-instruct-60k（需确认许可）**，并把题目/模块级数据改写成文件束。

## 4. 局限

1. 外部题是 **英文需求**；课程/评测是中文需求，混合训练可提升通用 RTL 泛化，但也会改变输出语言/风格分布；
2. 外部样本的 **qsf 引脚是 scaffold 启发式**，不是真实板级引脚；功能训练价值主要在 `.v` 设计与 TB；
3. VerilogEval 的 **TB 是 tbgen 生成的**（不是原 harness），激励覆盖弱于原题；RTLLM 保留原 TB（更好）；
4. 过滤后样本量与多样性仍远小于工业级 SFT（目标 200–500+ 条高质量、含 review/fix 轨迹）；**282 条不是终点**；
5. 平台 7 任务评测中 exp6/uart 仍为 held-out，未进入 v2 训练集。

## 5. 复现

```bat
:: 1) 下载（约 3MB）
python training\fetch_external.py
:: 2) 先全量转换（得到含 SV 的 206 条候选 + 282 条合并集）
python training\build_expanded.py
:: 3) 用本机 Quartus/ModelSim 验证（约 10 分钟；注意 --tmp-dir 用 ASCII 路径）
python training\validate_external.py --workers 6 --tmp-dir C:\Users\Public\shudian_val_tmp
:: 4) 按验证清单过滤重建（最终 external_rtl.jsonl / sft_train_v2.jsonl / stats_v2.json）
python training\build_expanded.py --valid-json training\data\external_validation.json
```
