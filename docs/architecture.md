# 架构说明

## 1. 总体结构

```
┌──────────────────────────────────────────── 终端 (Windows Terminal / cmd) ──┐
│  app.py  ──►  deai.tui.TUI                                                  │
│               │  prompt_toolkit 输入（无控制台时退化为 input）               │
│               │  ANSI 面板 / 流式 token 渲染 / 历史会话                     │
│               ├─ 普通对话 ──► deai.agent.Engineer.stream_chat               │
│               ├─ /agent   ──► deai.agent.Engineer.run_pipeline              │
│               ├─ /edit    ──► deai.agent.Engineer.run_modify（修改已有工程） │
│               ├─ /check   ──► deai.review（lint + vlog + Quartus map + 修复） │
│               ├─ /pdf     ──► deai.pdf.extract ──► 模型总结                 │
│               └─ /compile /sim /wave ──► deai.eda ──► tools/eda            │
└──────────────┬───────────────────────────────┬──────────────────────────────┘
               │ HTTP (localhost)              │ 进程调用 / Python API
               ▼                               ▼
        Ollama 服务 :11434               Quartus / ModelSim (D:\quartus)
        qwen2.5-coder:7b                tools/eda: 编译、仿真、VCD→PNG
```

## 2. 模块职责

| 模块 | 职责 |
|---|---|
| `app.py` | 参数解析、Ollama 就绪检查、技能加载、启动 TUI；`--check` 自检；`--review/--auto-fix` 非交互代码检查 |
| `deai/config.py` | 读取 `config/settings.json` + `config/pins.json`，路径解析 |
| `deai/ollama.py` | 健康检查、自动拉起 `ollama serve`（含 `OLLAMA_MODELS`）、流式 chat、模型列表/导入 |
| `deai/tui.py` | 主循环、斜杠命令分发、流式渲染、会话持久化 |
| `deai/skills.py` | 扫描 `skills/*/SKILL.md`、解析 frontmatter、激活/注入上下文、读 references |
| `deai/agent.py` | `run_pipeline`：生成→落盘→编译→改错→评审→仿真→波形；`run_modify`：备份→按需求修改→补引脚→编译→仿真→波形 |
| `deai/edit.py` | 修改意图识别（动词/指代/新建区分）与目标工程定位（显式路径→工程名/中文提示→当前工程） |
| `deai/review.py` | 代码检查：路径解析、静态 lint、vlog/Quartus map 检查、问题→修改意见（规则+AI）、自动修改（备份→只修错误→复查/回退） |
| `deai/prompt.py` | 系统提示词、文件束格式、修复提示、`modify_prompt`、PDF 提示 |
| `deai/scaffold.py` | Verilog 端口解析、引脚启发式分配、qpf/qsf/sim.do 生成、新端口补引脚、按需求重锁引脚 |
| `deai/pdf.py` | PyMuPDF 定位与按页提取、markdown/图片导出 |
| `deai/eda.py` | `tools/eda` 的延迟加载封装（缺失时给出可读错误） |
| `deai/tools.py` | 模型工具调用协议（```tool JSON```），受控文件/命令/EDA/PDF 工具 |
| `tools/eda/` | Quartus 编译与错误解析、ModelSim 仿真、纯 Python VCD 解析 + matplotlib 波形 |
| `skills/verilog-codegen/` | 从 8 个真实实验工程蒸馏的代码生成/修改技能（含 exp8 外星萤火虫） |
| `skills/pdf-reader/` | PDF 阅读技能 + 独立 CLI 脚本 |

## 3. 数据流：一次 `/agent`

1. `Engineer.run_pipeline(requirement)`
2. 从要求中抽取学号/实验号 → 工程名（`W4C4_<学号>_exp<N>`）
3. 系统提示 = 平台规则 + 已激活技能全文 + 技能索引 + 引脚表
4. 模型按 `===FILE: 文件名=== … ===END===` 输出文件束
5. `parse_file_bundle()` 解析 → `apply_files()` 写入 `workspace/projects/<工程名>/`
6. `scaffold.write_project()` 解析端口并生成 `.qpf/.qsf`，`write_sim_do()` 生成 `sim.do`
7. `eda.quartus_compile()`：`quartus_sh --flow compile` → 解析 `.qmsg`/stdout 错误
8. 失败：错误文本 `fix_prompt()` → 模型只输出被修改的文件 → 重编（≤3 轮）
9. `eda.modelsim_sim()`：vlog 编译 + `vsim -c` 运行 testbench → VCD/WLF
10. 失败：日志回喂模型修复（≤2 轮）
11. `eda.render_waveform()`：解析 VCD → matplotlib 数字波形 PNG → `workspace/outputs/<工程>/waveform.png`

## 3.1 数据流：修改已有工程（`/edit` 或自然语言）

1. `edit.looks_like_edit_request(text)`：识别「修改/加一个/改成/去掉…」或「对这个工程…」；
   `edit.resolve_target(text, current, roots)` 定位工程：显式路径（引号/盘符/相对路径）→
   文本提到的工程名（`full_adder`/`*_exp8`/中文提示「全加器」「萤火虫」）→ 当前工程；
2. `Engineer.run_modify(requirement, project_dir)`：
   - 读现有 `.v`/`.qsf`，**先备份**到 `workspace/projects/_backups/<工程>_<时间>/`；
   - `modify_prompt` 给出修改要求 + 当前完整文件 + 引脚表，要求模型只输出受影响文件的完整内容
     （`===FILE: 文件名=== … ===END===`；兼容 `// ===== 文件名 =====` 章节式输出）；
   - 只接受工程内 `v/sv/qsf/qpf/do` 文件，拒绝目录穿越；落盘 → 清理重复模块；
   - `scaffold.apply_requested_pins()` 按需求文字（如「en 锁到 SW3」）重锁引脚 →
     `scaffold.add_missing_pins()` 给新增端口补引脚；
3. 编译循环（同 `/agent`：确定性修复 + 模型改错 ≤3 轮）→ ModelSim（按实验类型选仿真时长）→ 波形；
4. 结果面板显示：修改文件、旧版备份、Quartus/ModelSim、波形；当前工程自动切换为被改工程，
   支持「把刚才的…再改成…」连续多轮修改。

## 3.3 数据流：代码检查（`/check` 或自然语言「检查 xxx.v 的语法」）

1. `review.resolve_target` 定位文件/工程（支持引号/空格路径、工程名、中文提示、当前工程；单文件在工程目录内会自动带上同目录工程文件）；
2. `review.analyze` 依次执行：静态 lint（module/endmodule、begin/end、括号、重复模块、SystemVerilog 写法、不可综合写法、case 无 default、组合 always 用 `<=`、assign 驱动 reg、TB 约定、qsf 顶层）→
   ModelSim `vlog` 仅编译（`deai.eda.vlog_check`，临时 ASCII 目录，不污染原目录）→ Quartus Analysis & Synthesis（`flow="map"`，临时工程复制设计+qpf/qsf）；
3. 问题 → 修改意见：规则映射（漏分号/端口/位宽/隐式网络/assign-reg/`logic`/引脚超限/缺少 endmodule…）+ 可选 AI 审查（`CODE_REVIEW_SYSTEM`，只给意见不改代码）；
4. TUI 展示结论并询问「是否自动修改」；选 y → `review.fix_target`：备份原文件 → 模型按**错误列表**输出完整文件 → 落盘 → 重新检查（最多 2 轮）；
   某轮错误增多则回退到错误最少版本；AI 的 `[改进]` 建议不会传给修复模型，避免过度重构；
5. 非交互等价入口：`app.py --review <路径> [--auto-fix] [--no-ai] [--json]`。

## 4. 关键设计取舍

- **不用 GUI**：全部 ANSI/终端能力，零窗口依赖；TUI 用 prompt_toolkit（已随环境安装）。
- **技能即上下文**：技能是 Markdown，激活后全文进入系统提示；小模型不需要复杂 RAG。
- **文件束协议**：7B 模型对 JSON schema 不敏感，但能稳定输出带标记的代码块；
  平台据此把回答变成真实工程文件；容忍 `===FILE:` / `###FILE:` / `**FILE:**` 多种写法。
- **确定性修复优先**：常见机器可判断的问题（端口类型冲突、qsf 语法、未声明变量、
  testbench `assert`）由代码直接修，修不好再回喂模型，减少小模型来回次数。
- **确定性 testbench 兜底**：`deai/tbgen.py` 按顶层端口生成 Verilog-2001 testbench，
  保证仿真与波形一定能出图。
- **检查与修复分离**：`/check` 的规则建议只来自真实检查结果，AI 只做补充；自动修复只喂「错误」+规则/错误级建议，
  并在改坏时回退——避免小模型为“改进建议”重构正确逻辑；
- **EDA 延迟加载**：`deai.eda` 只在命令触发时 import `tools/eda`，启动不受 Quartus 影响。
- **失败可解释**：每一步都返回结构化 `{ok, log, errors, ...}`，面板直接展示错误行列。
- **模型可替换**：`/model` 可在本地任意 Ollama 模型间切换（代码模型/通用模型）。
