# Changelog

## v1.1.0 (2026-12-20)

### 新增
- **exp8 外星萤火虫整合进 `verilog-codegen` 技能**：
  - `SKILL.md`：§4.7 边沿检测 + 定宽/多脉冲（6MHz 时间换算表、两级同步/上升沿判据、f1 重触发、哨虫双/三脉冲、引脚）；
  - `references/projects.md`：exp8 要求摘要 → 端口表 → 关键写法 → 9 条易错点；
  - `references/patterns.md`：P12（时间换算 / 两级同步+沿检测 / 定宽脉冲 / 多脉冲序列 / 测量型 testbench / exp8 顶层）；
  - `references/checklist.md`：exp8 专项检查点；
  - 检索关键词（萤火虫/脉冲/边沿检测…）、工程名提示（firefly/`W4C4_*_exp8`）、引脚启发式（f0→ECLK PIN_23、p→SW0、sta→SW1、f1→LED0、f2→LED1）；
  - 评测：新增 exp8 golden 设计、`tests/ref_tb/ref_exp8.v`（28 项检查）与评测任务；`validate_ref_tb.py` 7 任务 ALL PASS；7B 实测 0/1（记录为能力边界）。
- **按用户要求修改已有代码（`/edit` / 自然语言修改）**：
  - `deai/edit.py`：修改意图识别 + 目标定位（显式路径 → 工程名/中文提示 → 当前工程；区分“新建”与“修改”）；
  - `Engineer.run_modify`：备份旧版 → 模型只输出受影响完整文件 → 落盘/清理 → 按需求重锁引脚/补新端口引脚 → Quartus 编译改错 → ModelSim 仿真 → 波形；
  - `prompt.modify_prompt`、`deai/tui.py` 的 `/edit`（别名 `/modify`/`/change`）与自然语言路由、结果面板；
  - 支持连续多轮修改（“把刚才的全加器再改成…”）；修改前自动备份到 `workspace/projects/_backups/`；
  - 解析器兼容 `// ===== 文件名 =====` 章节式输出；qsf 行尾注释清理；顶层 `output reg` 直连子模块输出自动改 wire；按实验类型选择仿真时长。
- 示例工程 `examples/full_adder/` 补全引脚并清理未用端口；`tests/test_units.py` 扩充到 30 项（exp8 检索/引脚、补引脚、按需求锁引脚、修改意图）。

### 修复
- 模型把文件写成 `// ===== full_adder.v =====` 章节格式时整段被当成一个代码块 → 正确拆分为多文件；
- 修改流程中模型输出 `output reg` 连子模块输出（Quartus 10663）→ 自动改 wire；
- 新端口/缺失端口自动补引脚，并支持按需求文字（「en 锁到 SW3」「y 接 LED2」）重锁引脚；
- 相对路径 `workspace\_edit_cli\full_adder：…` 带中文冒号时解析失败 → 正确截断并优先于工程名模糊匹配。

## v1.0.0 (2026-12-08)

首个公开版本。

### 功能
- 纯 TUI 数电 Agent 平台：流式对话、会话历史、斜杠命令、技能注入。
- 本地 Ollama 接入：Qwen2.5-Coder-7B（<=9B 代码特化）下载 / 导入 / 切换 / 自启动。
- 全自动 Agent：自然语言或 `/agent` → 生成工程 → Quartus 编译 → 自动改错 → ModelSim 仿真 → 波形 PNG。
- 自然语言路由：`在桌面创建一个全加器项目` 自动建工程（支持桌面/绝对路径/相对路径）。
- 技能：`verilog-codegen`（蒸馏 7 个 Quartus 实验）、`pdf-reader`（鲁棒路径 + PDF→代码）。
- Quartus / ModelSim 自动化：编译错误解析、确定性修复、仿真、VCD 波形渲染。
- 一键安装器：Agent + Ollama + 模型全链条部署（`dist/`，`tools/build_installer.py` 构建）。

### 修复
- 模型输出混合格式（`===FILE===` + `### 文件名` + 代码块）时丢失设计文件。
- 只输出 testbench 时生成空工程（现在强制补设计文件）。
- 桌面等 ASCII 路径下 Quartus 产物拷贝 `SameFileError`。
- 模型 qsf 器件型号写错（如 `EP4CE6E22C8N`）导致编译失败。
- `/pdf` 对引号/空格/中文/无空格命令/目录路径解析失败。
- 自然语言“创建/新建/做一个 … 项目”未触发 Agent。

### 评测
- 独立参考 testbench 6 任务：功能正确 4/6，Quartus 编译 6/6，接口契约 6/6（详见 `docs/capability-eval.md`）。
