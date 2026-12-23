# 需求 → 交付对照表

> 用户原始需求（2026-12-07）逐条对照。状态：✔ 完成 / ◐ 部分 / ✘ 未做

| # | 需求 | 交付 | 状态 | 位置 / 验证 |
|---|---|---|---|---|
| 1 | 做一个平台 | 纯 TUI 数电 Agent 平台（对话 + 技能 + 工具 + 会话） | ✔ | `app.py`、`deai/`；`python app.py --check` 通过 |
| 2 | 不要 GUI，TUI 即可 | 全 ANSI 终端界面，无窗口依赖；无控制台时自动退化 | ✔ | `deai/ui.py`、`deai/tui.py` |
| 3 | 下千问最新 9B 以下 code 特化小模型 | Qwen2.5-Coder-7B-Instruct Q4_K_M（官方 ≤9B 唯一代码特化；`qwen3-coder` 30B 超限、`qwen3.5-coder` 官方不存在） | ✔ | `tools/setup_model.py`、`docs/model.md` |
| 4 | 加载到本地 Ollama | 多线程下载 GGUF（ModelScope）→ `/api/create` 导入为 `qwen2.5-coder:7b`；平台自动拉起 Ollama | ✔ | `tools/setup_model.py`、`deai/ollama.py` |
| 5 | 接入平台 | Ollama 流式对话、模型切换、错误提示、自动就绪检查 | ✔ | `deai/ollama.py`、`/model` `/models` |
| 6 | 蒸馏 demo 项目要求+代码写法为 skill | `verilog-codegen` 技能：8 个项目要求→写法→坑（新增 exp8 外星萤火虫：同步/边沿检测/定宽与多脉冲 + P12 模板 + 检查点） | ✔ | `skills/verilog-codegen/`（1458 行） |
| 7 | 能根据要求写出对应代码 | `/code`、`/agent` 命令 + 技能注入 + 文件束解析 + 工程脚手架（qsf/引脚） | ✔ | `deai/agent.py`、`deai/scaffold.py` |
| 8 | PDF 阅读 skill | `pdf-reader` 技能 + `pdf_extract.py`（页/JSON/MD/图片）+ 平台 `/pdf` 总结 | ✔ | `skills/pdf-reader/`、`deai/pdf.py` |
| 9 | 自动调试 Quartus（加分项） | `quartus_compile`：全编译 + `.qmsg/log` 错误解析 + 错误回喂模型自动改错（≤3 轮） | ✔ | `tools/eda/`、`/compile`、`/agent` |
| 10 | 生成 ModelSim 波形图（加分项） | `modelsim_sim`（vlog+vsim -c → VCD/WLF）+ 纯 Python VCD 解析 + matplotlib 波形 PNG | ✔ | `tools/eda/`、`/sim`、`/wave`、`/agent` |
| 11 | 项目文件夹放 D 盘「数电agent平台」 | 最终同步到 `D:\数电agent平台`（开发期在工作区，交付时镜像） | ✔ | `D:\数电agent平台` |
| 12 | 自检/可运行 | `python app.py --check` 六项检查；`tools/eda/selftest.py` EDA 链路 | ✔ | `docs/` |
| 13 | 打包模型下载器（自动下载/导入/校验） | `下载模型.bat` + `tools/setup_model.py`：Ollama 运行时自动安装、清单化模型（coder7b/coder7b-q5/coder1.5b）、多线程+断点续传+SHA256、crate/cp 导入、冒烟验证 | ✔ | `config/models.json`、`tools/download_gguf.py` |
| 14 | 确保 7B 模型「够不够实际项目」 | 独立参考 testbench 评测 7 任务（含 exp8）：功能 4/7、编译 6/7、接口 7/7；失败类型与提升建议成文 | ✔（有边界） | `tests/eval_capability.py`、`docs/capability-eval.md` |
| 15 | 下载 Agent 附带模型的全链条安装器 | `dist/数电Agent平台-安装器-v1.0.zip`（60MB）：双击 `安装.bat` → 依赖检查 → 部署 Agent 本体 → 安装 Ollama → 下载/导入模型 → 探测 Quartus/ModelSim → 自检 → 桌面快捷方式；支持 `--agent-url` 在线包、`--skip-model`、`--force` | ✔（实测试装 6/6） | `installer/bootstrap.py`、`tools/build_installer.py`、`dist/` |
| 16 | 把 2026 新增的第 8 个实验（外星萤火虫）整合进 skill | exp8 技能正文 §4.7 + projects.md exp8 + patterns.md P12 + checklist exp8 + 检索关键词/工程名/f0→ECLK/PIN_23 引脚启发式 + exp8 golden/参考 TB/能力评测任务；`tests/validate_ref_tb.py` 7 任务 ALL PASS | ✔ | `skills/verilog-codegen/`、`tests/ref_tb/ref_exp8.v`、`tests/eval_capability.py` |
| 17 | 新增「Agent 根据要求修改代码」功能 | 自然语言修改路由（修改/加/改/去掉/给这个工程… / 指代当前工程 / 显式路径 / 工程名/中文提示）+ `/edit`（别名 `/modify`）：备份旧版→只改受影响文件→按需求重锁引脚/补新端口引脚→编译改错→仿真→波形；支持连续多轮修改；`tests/test_units.py` 30 项通过 | ✔ | `deai/edit.py`、`deai/agent.py::run_modify`、`deai/prompt.py::modify_prompt`、`deai/tui.py::cmd_edit` |
| 18 | 整理项目并发布到 GitHub | 脱敏（学号/用户名）→ 仓库规范化（README/LICENSE/CHANGELOG/CONTRIBUTING/CI/.gitignore/requirements/示例/截图/单元测试）→ 本地 git 初始化 → 上传 `rexingz/shudian-agent-platform`；Release v1.0.0、v1.1.0（exp8 + 修改功能）、**v1.2.0（/check 代码语法检查+自动修改 + 数据扩充，附新安装包）**；GitHub Actions CI（编译 + 45 项单测） | ✔ | https://github.com/rexingz/shudian-agent-platform |

| 19 | 后训练/微调验证（小规模） | 1.5B 4-bit QLoRA（28 条课程数据）：训练→合并→Ollama 导入→7 任务评测；记录负结果与原因；定位并修复文档中 `attention_mask` 导致的显存超卖（6.8GB→4.23GB）；产出 `training/`（数据/曲线/指标/脚本/报告）与 `-ft` 精简 system 分支 | ✔（负结果） | `training/`、`deai/prompt.py::FT_SYSTEM`、`deai/agent.py`(评审门控) |

| 20 | 新增「读取指定路径代码检查语法 → 给修改意见 → 询问是否自动修改」功能 | `/check <文件.v/工程目录>`（别名 `/review` `/lint` `/syntax`）与自然语言（“检查 xxx.v 的语法”）：静态 lint → ModelSim `vlog` → Quartus 分析综合（map）；问题→修改意见（规则+可选 AI 审查）；交互询问「是否自动修改」→ 备份→模型只修错误→复查（≤2 轮，改坏回退）；非交互 `app.py --review [--auto-fix] [--no-ai] [--json]`；`--check` 新增自检项 | ✔ | `deai/review.py`、`deai/eda.py::vlog_check`、`tools/eda`、`deai/prompt.py`、`deai/tui.py`、`app.py`、`tests/test_units.py` |


## 实测证据（本机，2026-12-07 初测；2026-12-20 补充 exp8 与修改功能）

| 项 | 结果 |
|---|---|
| `python app.py --check` | **7/7 PASS**（2026-12-23 新增「代码检查」自检项后复测 7/7） |
| `tools/eda/selftest.py --quartus` | PASS（21.6s，code3/code7/code7_counter 波形 PNG 均 >20KB，Quartus 0 error + .sof） |
| `/agent` 全自动（qwen2.5-coder:7b，实验4） | PASS（生成→编译 0 error→ModelSim TEST PASSED→波形 PNG） |
| `/agent` 全自动（asukachan = Qwen3.5-9B，实验4） | PASS（233s，平台自动修正端口类型/qsf/testbench 后跑通） |
| 模型对比 | 7B Coder：~35s/1300 tokens/50 tok·s⁻¹；3.5-9B：~63s/2400 tokens/34-46 tok·s⁻¹ |
| exp8 技能整合 | `validate_ref_tb.py` **7 任务 ALL PASS**（exp8 golden 设计 + `ref_exp8.v` 28 项检查）；检索上下文含 exp8 章节 + P12；f0→PIN_23、p→PIN_24、sta→PIN_31、f1→PIN_46、f2→PIN_50；工程名 `W4C4_2025000000_exp8` |
| exp8 模型能力（7B） | 编译 ✘ / 接口 ✔ / 功能 ✘（136.8s）；7B 生成的哨虫子模块漏 f1 且多驱动 reg → 已记录为能力边界 |
| 修改功能（`run_modify` 直测） | 全加器增加高有效 en：改动 `full_adder.v/_test.v/.qsf`，en 按“锁到 SW3”重锁 PIN_33，Quartus ✔ / ModelSim ✔（TEST PASSED）/ 波形 PNG ✔，旧版备份 `_backups/full_adder_*`（约 47s） |
| 修改功能（TUI 自然语言连续两轮） | “修改 `workspace\_edit_cli\full_adder`：使能改低有效”→“把刚才的全加器改成高有效使能”：目标定位正确、未误改 examples、两轮均编译/仿真通过、最终 en 高有效 |
| 修改意图路由单测 | `tests/test_units.py` **45 项全过**（2026-12-23 新增 15 项 `TestReview`）：意图/路径、lint、建议映射、AI 解析降级、自动修复与回退、假工程师注入 |
| 代码检查 `/check`（本地实测） | `examples/full_adder`：vlog ✔ 0.6s + Quartus map ✔ ~9s + lint 0 error；坏样例（缺 `;`/`endmodule`）：vlog/Quartus/lint 均报错并给出规则+AI 建议；交互输入 `y` 后自动修改成功（1 轮，备份到 `_backups/review_*`，复查通过）；`--review --auto-fix --json` stdout 为纯 JSON、退出码 0；连续 2 次坏样例副本自动修复均 1 轮通过 |
| 数据扩充（第二轮） | 新增 282 条训练集：课程 28 + 学号变体 48 + VerilogEval v2（MIT）156→91 + RTLLM v2.0（MIT）50→38；外部样本用平台 scaffold 生成 qsf、统一文件束，并用 Quartus 18.1 + ModelSim 10.5b 验证；新增 fetch/build/validate 三个脚本与 `EXTERNAL_SOURCES.md`；小显存实测：`--max-len 2048` 峰值 3.19GB（batch 已固定=1，`--grad-accum` 不降峰值） |
| 后训练验证（1.5B QLoRA） | 28 条×4 epoch（56 步、531s、峰值 4.23GB，无异常）；train loss 0.81→0.088；LM loss 训练内 0.61→0.13、留出 0.75→0.52；7 任务：基座 3/7 → 微调 0/7（匹配 system+关评审仍 0/7；完整 system 也 0/7）→ 结论：小规模 SFT 不划算，仅作工具链验证与负结果记录 |
| GitHub 仓库 | 83 文件、2 提交、tag/Release v1.0.0、安装包资产 63.3MB；本机 `github.com` 直连受限，经 REST API 上传并校验 |

## 补充说明

- **模型选型**：官方千问代码特化模型只有 `qwen2.5-coder`（≤7B）与 `qwen3-coder`（30B-A3B）。
  本机已有 `Qwen3.5-9B`（通用，`asukachan:latest`）作为可选对话模型，可在平台内 `/model` 切换；
  平台默认使用代码特化 7B 以保证代码质量与 8GB 显存下的速度。
- **加分项未砍**：Quartus 自动编译查错、ModelSim 自动仿真与波形 PNG 均已实现并实测
  （见 `docs/eda.md` 实测记录）。
- **开发环境约束**：DSH 沙箱只允许写会话工作区，因此开发在
  `C:\Users\user\Documents\deepseek-harness\default-workspace\数电agent平台` 完成，
  交付时用 `robocopy /MIR` 同步到 `D:\数电agent平台`（项目运行于 D 盘，路径不受影响）。
