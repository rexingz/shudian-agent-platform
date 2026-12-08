# Changelog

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
