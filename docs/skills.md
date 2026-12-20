# 技能（Skills）说明

平台技能 = `skills/<name>/SKILL.md`（YAML frontmatter + Markdown 正文）。
启动时全部扫描，默认加载 `verilog-codegen`；激活后技能正文进入系统提示词（按 12000 字符预算截断），
模型据此按项目约定写代码。参考文件不常驻上下文，可由 `/skill ref <技能> <文件>` 或模型工具 `skill_reference` 按需读取。

## 1. verilog-codegen —— 从 8 个真实实验工程蒸馏

| 文件 | 内容 |
|---|---|
| `SKILL.md`（265 行） | 工作流：读要求 → 端口/时序拆解 → 命名 → 选模板 → 可综合 RTL 规则 → testbench → qsf → 自检 → 排错；含 §4.7 边沿检测/定宽脉冲、§4.8 修改已有工程 |
| `references/projects.md`（468 行） | exp1~exp8 逐条「要求摘要 → 端口表 → 关键写法 → 易错点」（exp8 外星萤火虫：6MHz 同步/边沿检测/定宽与多脉冲） |
| `references/patterns.md`（603 行） | P1~P12 可抄模板：模块头/顶层例化、组合 case 译码、MUX、可逆计数器、分频常数计算、扫描显示、FSM、4 种 testbench、qsf、sim.do；**P12 边沿检测 + 0.3ms/0.1ms 定宽脉冲 + 双/三脉冲序列 + 测量型 testbench** |
| `references/checklist.md`（122 行） | 提交前自检 + exp1~exp8 专项检查点 + 常见症状→原因速查 |

蒸馏出的**本课程约定**（与通用教程不同）：
- 命名 `W<周>C<讲>_<10位学号>_exp<N>`，文件名 = 模块名 = `TOP_LEVEL_ENTITY`；子模块 `_1/_2/_3` 且 qsf 里子模块在前。
- exp1 共阴段码表与 `{dp,g,f,e,d,c,b,a}` 位序（8 的 dp 坑）。
- exp2 同一 MUX 的门级/三态/数据流/行为四种写法差异。
- exp3 七行流动灯效码表 + 双功能引脚（PIN_6/8/13 需设普通 IO）。
- exp4 序列是 **1~10**（不是 0~9）；`clr` 异步低有效、`load` 同步低有效置 1、`CO=upd?(Q==10):(Q==1)`。
- exp5 `N=10012/50302`、`TH=7008/35211`，实际 2497.0036/496.9981 Hz、占空比 69.996%/69.999%，16 位计数器且计数含 0。
- exp6 必须模 3（不能模 4）、one-hot 位选、`seg[7:3]=0`、单译码器 + 4 选 1、DATA=497、位选高有效。
- exp7 两级同步 + 两段式 FSM + 计数 0~29（30ms）、摩尔输出 `S2||S3`、S3 保持高保证一次按键只计 1 次。
- exp8 外星萤火虫：6MHz 下 0.1ms=600/0.3ms=1800/0.5ms=3000 周期；两级同步 + 上升沿判据 `t2==0&&t1==1`；
  f1 每个 f0 上升沿重触发、固定 0.3ms；哨虫 p=0 跟随 f1 / p=1 时在 f1 上升沿启动脉冲串；
  sta=0 双脉冲（高/低/高各 600 拍）、sta=1 三脉冲（高/低/高/低/高各 600 拍）；f0→ECLK(PIN_23)、6MHz 时钟接 CLK0/CLK1。

**修改已有代码**：`/edit <要求>` 或自然语言（“把刚才的全加器加上使能端”）会走 `Engineer.run_modify`：
读取现有工程 → 模型按 §4.8 只输出受影响文件 → 平台补新端口引脚/按需求重锁 → 编译改错 → 仿真 → 波形；
旧版备份到 `workspace/projects/_backups/`。技能要求保持模块名/端口/引脚不变、接口变更必须同步 testbench 与 qsf。

**给模型的使用方式**：`/code <要求>`、`/agent <要求>`、`/edit <要求>` 自动注入；也可 `/skill show verilog-codegen` 查看全文。

## 2. pdf-reader —— PDF 阅读

| 文件 | 内容 |
|---|---|
| `SKILL.md`（237 行） | 何时用、调用方式、输出约定（`===== PAGE n =====`）、分页/长文分块策略、扫描件处理、实测记录 |
| `scripts/pdf_extract.py`（465 行） | 独立 CLI，PyMuPDF 自动探测 `.pylibs` |

```bat
python skills\pdf-reader\scripts\pdf_extract.py "文件.pdf" --pages 1-5
python skills\pdf-reader\scripts\pdf_extract.py "文件.pdf" --json out.json
python skills\pdf-reader\scripts\pdf_extract.py "文件.pdf" --md
python skills\pdf-reader\scripts\pdf_extract.py "文件.pdf" --pages 1 --images outdir
```

平台内 `/pdf <文件> [页码] [要求]` 会提取文本 → 自动分块喂给模型总结 → 全文另存
`workspace/outputs/pdf/<文件名>.md`。路径解析与交互已做鲁棒处理：

- 支持引号路径、含空格/中文文件名、只给目录（自动选最新 PDF）、`/pdf"路径"` 无空格写法；
- 找不到时会在 当前目录/项目目录/桌面/下载/文档 中按文件名模糊搜索，并列出最近 PDF 候选；
- 路径后可追加要求（如 `读取这篇PDF生成代码`），会自动进入 Agent 生成 Verilog 工程；
- 脚本 `pdf_extract.py` 同样支持引号、目录与模糊搜索（独立 CLI 也鲁棒）。

限制：无 OCR；纯扫描 PDF 只能导出页面图片并提示。`pymupdf4llm` 缺依赖时 `--md` 降级为 text 代码块。

## 3. 自定义新技能

```
skills/<你的技能名>/
├── SKILL.md        # 必须；frontmatter: name + description（description 写清触发场景）
├── references/     # 可选：细节文档，按需读取
└── scripts/        # 可选：可执行脚本
```
重启平台即自动发现；`/skill on <名称>` 启用。平台会把 `description` 作为技能索引提供给模型。
