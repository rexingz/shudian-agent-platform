# 需求 → 交付对照表

> 用户原始需求（2026-12-07）逐条对照。状态：✔ 完成 / ◐ 部分 / ✘ 未做

| # | 需求 | 交付 | 状态 | 位置 / 验证 |
|---|---|---|---|---|
| 1 | 做一个平台 | 纯 TUI 数电 Agent 平台（对话 + 技能 + 工具 + 会话） | ✔ | `app.py`、`deai/`；`python app.py --check` 通过 |
| 2 | 不要 GUI，TUI 即可 | 全 ANSI 终端界面，无窗口依赖；无控制台时自动退化 | ✔ | `deai/ui.py`、`deai/tui.py` |
| 3 | 下千问最新 9B 以下 code 特化小模型 | Qwen2.5-Coder-7B-Instruct Q4_K_M（官方 ≤9B 唯一代码特化；`qwen3-coder` 30B 超限、`qwen3.5-coder` 官方不存在） | ✔ | `tools/setup_model.py`、`docs/model.md` |
| 4 | 加载到本地 Ollama | 多线程下载 GGUF（ModelScope）→ `/api/create` 导入为 `qwen2.5-coder:7b`；平台自动拉起 Ollama | ✔ | `tools/setup_model.py`、`deai/ollama.py` |
| 5 | 接入平台 | Ollama 流式对话、模型切换、错误提示、自动就绪检查 | ✔ | `deai/ollama.py`、`/model` `/models` |
| 6 | 蒸馏 demo 项目要求+代码写法为 skill | `verilog-codegen` 技能：7 个项目要求→写法→坑 + 11 组模板 + 自检清单 | ✔ | `skills/verilog-codegen/`（1502 行） |
| 7 | 能根据要求写出对应代码 | `/code`、`/agent` 命令 + 技能注入 + 文件束解析 + 工程脚手架（qsf/引脚） | ✔ | `deai/agent.py`、`deai/scaffold.py` |
| 8 | PDF 阅读 skill | `pdf-reader` 技能 + `pdf_extract.py`（页/JSON/MD/图片）+ 平台 `/pdf` 总结 | ✔ | `skills/pdf-reader/`、`deai/pdf.py` |
| 9 | 自动调试 Quartus（加分项） | `quartus_compile`：全编译 + `.qmsg/log` 错误解析 + 错误回喂模型自动改错（≤3 轮） | ✔ | `tools/eda/`、`/compile`、`/agent` |
| 10 | 生成 ModelSim 波形图（加分项） | `modelsim_sim`（vlog+vsim -c → VCD/WLF）+ 纯 Python VCD 解析 + matplotlib 波形 PNG | ✔ | `tools/eda/`、`/sim`、`/wave`、`/agent` |
| 11 | 项目文件夹放 D 盘「数电agent平台」 | 最终同步到 `D:\数电agent平台`（开发期在工作区，交付时镜像） | ✔ | `D:\数电agent平台` |
| 12 | 自检/可运行 | `python app.py --check` 六项检查；`tools/eda/selftest.py` EDA 链路 | ✔ | `docs/` |
| 13 | 打包模型下载器（自动下载/导入/校验） | `下载模型.bat` + `tools/setup_model.py`：Ollama 运行时自动安装、清单化模型（coder7b/coder7b-q5/coder1.5b）、多线程+断点续传+SHA256、crate/cp 导入、冒烟验证 | ✔ | `config/models.json`、`tools/download_gguf.py` |
| 14 | 确保 7B 模型「够不够实际项目」 | 独立参考 testbench 评测 6 任务：功能 4/6、编译 6/6、接口 6/6；失败类型与提升建议成文 | ✔（有边界） | `tests/eval_capability.py`、`docs/capability-eval.md` |
| 15 | 下载 Agent 附带模型的全链条安装器 | `dist/数电Agent平台-安装器-v1.0.zip`（60MB）：双击 `安装.bat` → 依赖检查 → 部署 Agent 本体 → 安装 Ollama → 下载/导入模型 → 探测 Quartus/ModelSim → 自检 → 桌面快捷方式；支持 `--agent-url` 在线包、`--skip-model`、`--force` | ✔（实测试装 6/6） | `installer/bootstrap.py`、`tools/build_installer.py`、`dist/` |

## 实测证据（本机，2026-12-07）

| 项 | 结果 |
|---|---|
| `python app.py --check` | 6/6 PASS |
| `tools/eda/selftest.py --quartus` | PASS（21.6s，code3/code7/code7_counter 波形 PNG 均 >20KB，Quartus 0 error + .sof） |
| `/agent` 全自动（qwen2.5-coder:7b，实验4） | PASS（生成→编译 0 error→ModelSim TEST PASSED→波形 PNG） |
| `/agent` 全自动（asukachan = Qwen3.5-9B，实验4） | PASS（233s，平台自动修正端口类型/qsf/testbench 后跑通） |
| 模型对比 | 7B Coder：~35s/1300 tokens/50 tok·s⁻¹；3.5-9B：~63s/2400 tokens/34-46 tok·s⁻¹ |

## 补充说明

- **模型选型**：官方千问代码特化模型只有 `qwen2.5-coder`（≤7B）与 `qwen3-coder`（30B-A3B）。
  本机已有 `Qwen3.5-9B`（通用，`asukachan:latest`）作为可选对话模型，可在平台内 `/model` 切换；
  平台默认使用代码特化 7B 以保证代码质量与 8GB 显存下的速度。
- **加分项未砍**：Quartus 自动编译查错、ModelSim 自动仿真与波形 PNG 均已实现并实测
  （见 `docs/eda.md` 实测记录）。
- **开发环境约束**：DSH 沙箱只允许写会话工作区，因此开发在
  `C:\Users\user\Documents\deepseek-harness\default-workspace\数电agent平台` 完成，
  交付时用 `robocopy /MIR` 同步到 `D:\数电agent平台`（项目运行于 D 盘，路径不受影响）。
