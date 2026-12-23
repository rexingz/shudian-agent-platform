# 数电 Agent 平台（Shudian Agent Platform）

> 纯终端（TUI）的数字电路 / FPGA 本地 AI Agent 平台：接入本地 Ollama 上的千问代码小模型，
> 内置从真实 Quartus 实验蒸馏的 **verilog-codegen** 技能与 **PDF 阅读** 技能，
> 能自动调用 **Quartus 编译查错** 与 **ModelSim 仿真出波形图**。

![Python](https://img.shields.io/badge/Python-3.10%2B-blue)
![Platform](https://img.shields.io/badge/Platform-Windows-0078D6)
![Model](https://img.shields.io/badge/Local%20LLM-Qwen2.5--Coder--7B-8A2BE2)
![License](https://img.shields.io/badge/License-MIT-green)

![full_adder 波形](docs/images/full_adder_waveform.png)

## 这是什么

一句话：**在终端里说“在桌面创建一个全加器项目”**，平台会用本地 7B 代码模型生成
Verilog 工程（RTL + testbench + qsf），自动调用 Quartus 编译、ModelSim 仿真，
最后渲染出数字波形 PNG——全程不联网、不需要 GUI。

适合：
- 数字电子技术 / FPGA 课程实验（Quartus 18.1 + ModelSim ASE）；
- 想用一个本地小模型 + 技能 + 工具链自动写 Verilog 的人；
- 想参考「小模型 + 编译器反馈 + 确定性修复」做本地代码 Agent 的开发者。

## 功能

| 能力 | 说明 |
|---|---|
| **TUI 对话** | 流式回答、代码块高亮、会话历史、斜杠补全；无 GUI 依赖 |
| **本地千问代码模型** | Qwen2.5-Coder-7B-Instruct（Ollama，8GB 显存可跑 Q4） |
| **自然语言 Agent** | “编写/创建/做一个…项目，放在桌面” → 自动生成完整工程目录 |
| **按需求修改代码** | `/edit <要求>` 或直接说“把刚才的全加器加上使能端” → 备份旧版→改文件→补引脚→编译→仿真（支持连续多轮修改） |
| **代码语法检查** | `/check <路径>` 或说“检查 xxx.v 的语法” → 静态 lint + ModelSim `vlog` + Quartus 分析综合；列出错误与修改意见（规则 + AI），并询问是否自动修改（备份→模型只修错误→复查，最多 2 轮） |
| **代码生成技能** | 从 8 个真实 Quartus 实验蒸馏：要求→端口表→RTL→testbench→qsf→自检（含新增 exp8 外星萤火虫） |
| **PDF 阅读技能** | PyMuPDF 按页提取；支持 `/pdf "路径.pdf" 读取这篇生成代码` |
| **Quartus 自动编译** | `quartus_sh --flow compile` + `.qmsg` 错误解析 + 自动改错（≤3 轮） |
| **ModelSim 自动仿真** | `vlog + vsim -c` → VCD/WLF → 数字波形 PNG |
| **全自动流水线** | 生成 → 编译 → 确定性修复/模型修复 → 仿真 → 波形，一条命令完成 |
| **一键安装器** | Agent + Ollama + 模型全链条部署（`tools/build_installer.py`） |

![自动流程生成波形](docs/images/waveform_exp4.png)

## 快速开始

### 1. 环境

- Windows 10/11 + Python 3.10+
- [Ollama](https://ollama.com/)（平台可自动拉起；缺失时安装器会从 ModelScope 下载运行时）
- 可选：Quartus Prime 18.1 Lite、ModelSim ASE（没有则 EDA 命令不可用，其它功能正常）
- 显存：7B Q4 约 5.6GB（8GB 可跑）

```bat
git clone https://github.com/rexingz/shudian-agent-platform.git
cd <repo>
pip install -r requirements.txt
```

### 2. 准备模型（二选一）

```bat
:: 方式 A：一键安装器（推荐，自动下载 Ollama + 模型 + 校验）
安装.bat
:: 或
python tools\setup_model.py --model coder7b

:: 方式 B：已有 Ollama 模型，只做检查
python tools\setup_model.py --check
```

模型清单在 `config/models.json`：`coder7b`（默认 4.7GB）、`coder7b-q5`（5.4GB）、`coder1.5b`（1.1GB）。

### 3. 配置（可选）

```bat
copy config\settings.example.json config\settings.json
:: 按需填写 ollama.exe / Quartus / ModelSim 路径；留空会自动探测/使用默认值
```

> 安装器 / `tools/setup_model.py` 会自动写入本机路径，一般不需要手改。

### 4. 启动

```bat
start.bat
:: 或
python app.py
```

自检：

```bat
python app.py --check
```

## 使用示例

直接输入自然语言（不需要记命令）：

```
在桌面创建一个全加器项目
编写一个十进制可逆计数器，项目放在 D:\我的项目
做一个 UART 发送器 9600 8N1
```

让 Agent **按你的要求改代码**（自动定位当前/指定工程，改完重新编译+仿真，旧版自动备份）：

```
把刚才的全加器加上使能端 en（en=0 时输出清零），更新 testbench，en 锁到 SW3
修改 full_adder，把输出改成低有效
给这个工程加一个复位信号 rst（低有效），并更新 testbench 和 qsf
```

```
修改 workspace\_edit_cli\full_adder：把使能端 en 改成低有效，同步更新 testbench
/edit 把计数器改成 0~9 循环      # /edit 作用于当前工程（先用 /cd 或生成后自动成为当前工程）
```

> 修改流程：`workspace/projects/_backups/<工程>_<时间>/` 备份旧版 → 模型只输出受影响文件 →
> 自动补新端口引脚（按引脚表/需求里写的 SW/LED 重锁）→ Quartus → ModelSim → 波形；
> 支持连续多轮修改（“把刚才的…再改成…”）。

检查现有代码（单文件或工程目录；语法/综合检查 + 修改意见 + 可选自动修改）：

```
/check examples\full_adder
/check D:\我的项目\counter\counter.v
检查 D:\我的项目\counter\counter.v 有没有语法错误        # 自然语言同样路由
/check examples\full_adder --no-ai --no-fix            # 只看检查与规则建议
/check D:\我的项目\bad\bad.v --fix                     # 有错时直接自动修改（不询问）
```

> 检查内容：静态 lint（结构配对/可综合性/常见风格）→ ModelSim `vlog`（语法）→ Quartus Analysis & Synthesis（map，综合语义）；
> 都通过才算语法/综合正确。有错误时会列出问题列表与修改意见（规则 + 可选 7B AI 审查），并询问 `是否自动修改上述错误？[y/N]`；
> 选 y 后：备份到 `workspace/projects/_backups/review_*` → 模型只修错误 → 重新检查（最多 2 轮；某轮改坏会回退到错误更少的版本）。
> 非交互用法：`python app.py --review <路径> [--auto-fix] [--no-ai] [--json]`（退出码 0=通过，1=有错误，2=路径/模型错误）。

PDF 转代码：

```
/pdf "D:\资料\实验3-Verilog层次化文件设计.pdf" 读取这篇PDF生成代码
```

常用命令：

| 命令 | 说明 |
|---|---|
| `/agent <要求>` | 全自动：生成→编译→改错→仿真→波形 |
| `/edit <要求>` | 修改当前/指定工程：备份→模型改代码→补引脚→编译→仿真→波形（别名 `/modify`） |
| `/check <路径>` | 代码语法检查 + 修改意见 + 询问自动修改（别名 `/review` `/lint` `/syntax`；`--no-ai` 只看规则建议，`--fix` 直接自动修） |
| `/code <要求>` | 只生成工程文件 |
| `/pdf <文件> [页码] [要求]` | 读 PDF（支持引号/空格/中文/目录）并总结或转代码 |
| `/compile [目录]` / `/sim [目录]` / `/wave <vcd>` | 手动编译 / 仿真 / 渲染波形 |
| `/skill list\|on\|off\|show\|ref` | 技能管理 |
| `/model <名称>` / `/models` | 切换 / 列出本地模型 |
| `/env` / `/tools` / `/proj` `/cd` `/pwd` | 环境、工具、工程目录 |
| `/help` | 全部命令 |

## 架构

```
┌──────────────────────── TUI（prompt_toolkit + ANSI）────────────────────────┐
│  deai/tui.py：对话 / 自然语言路由（生成·修改） / 斜杠命令 / 会话历史 / 流式渲染 │
│     ├── deai/agent.py     run_pipeline 生成；run_modify 修改；编译改错→仿真→波形  │
│     ├── deai/review.py    代码检查：静态 lint + vlog + Quartus map + 意见/自动修改  │
│     ├── deai/edit.py      修改意图识别 + 目标工程定位（路径/工程名/当前工程）        │
│     ├── deai/skills.py    技能加载 + 按需求检索（SKILL.md / references）             │
│     ├── deai/pdf.py       PDF 提取（PyMuPDF）                                        │
│     └── deai/scaffold.py  端口解析 + qpf/qsf/sim.do 生成 + 新端口补引脚              │
└───────────────┬───────────────────────────────┬─────────────────────────────┘
                │ HTTP localhost                │ subprocess
                ▼                               ▼
        Ollama :11434                   Quartus / ModelSim
        qwen2.5-coder:7b                tools/eda：编译错误解析、仿真、VCD→PNG
```

关键设计：
- **技能即上下文**：技能是 Markdown，按需求检索注入，小模型无需 RAG 框架；
- **编译器闭环**：Quartus/ModelSim 错误回喂模型 + 确定性修复（reg/wire 冲突、qsf 语法、
  器件型号、下划线断言、未声明变量、顶层 output reg 连子模块输出…），修不好再用按端口生成的兜底 testbench；
- **检查模式**：`/check <路径>` → 静态 lint + `vlog` + Quartus map；问题映射为修改意见（规则 + AI），
  可一键自动修改（备份 → 模型只修错误 → 复查；改坏回退）；单文件/工程目录都支持；
- **修改模式**：`/edit` 或自然语言修改 → 先备份到 `_backups/`，只改受影响文件，保留模块名/端口/引脚，
  新端口自动补引脚并按需求文字（SW3/LED2 等）重锁；改完重新编译+仿真+出波形，可连续多轮改；
- **模型可替换**：`/model` 可切换任意本地 Ollama 模型。

更细的说明见 `docs/architecture.md`、`docs/eda.md`、`docs/model.md`。

## 技能

### verilog-codegen

从 8 个真实 Quartus 工程蒸馏而来（含 2026 新增的 **exp8 外星萤火虫**）：

- `SKILL.md`：读要求 → 端口/时序拆解 → 命名 → 选模板 → 可综合 RTL → testbench → qsf → 自检；
- `references/projects.md`：8 个项目「要求→端口→写法→坑」；
- `references/patterns.md`：P1~P12 模板（含 P12 边沿检测 + 0.3ms/0.1ms 定宽脉冲 + 双/三脉冲序列）；
- `references/checklist.md`：提交前自检清单（含 exp8 专项检查点）；
- `references/real-projects.md`：UART 发送/接收、动态扫描、消抖等真实项目模板。

exp8 覆盖：6MHz 时钟换算（0.1ms=600、0.3ms=1800、0.5ms=3000 周期）、两级同步 + 上升沿检测、
f1 固定 0.3ms 重触发、哨虫 p/sta 与双脉冲/三脉冲序列、ECLK(PIN_23)、CLK0/CLK1 6MHz 引脚、6 阶段 testbench。

### pdf-reader

- `SKILL.md` + `scripts/pdf_extract.py`（独立 CLI）；
- 支持 `--pages / --md / --json / --images`；
- 路径鲁棒：引号、空格、中文、目录、模糊搜索；
- 平台 `/pdf` 支持“读取这篇 PDF 生成代码”，自动转入 Agent。

## EDA 自动化（加分项）

- `quartus_compile(project_dir)`：全编译 + 错误/警告解析（文件/行号）；
- `modelsim_sim(srcs, top)`：vlog + vsim -c → VCD/WLF；
- `render_waveform(vcd, png)`：纯 Python VCD 解析 + matplotlib 数字波形；
- 中文路径自动暂存到 ASCII 路径执行（Quartus/ModelSim 不支持中文路径）。

参考自检：

```bat
python tools\eda\selftest.py             :: 仿真 + 波形
python tools\eda\selftest.py --quartus   :: 再加 Quartus 全编译
```

## 模型能力与边界

用独立参考 testbench（先由 golden 设计验证）对 7 类任务打分：

| 任务 | 编译 | 接口 | 功能 |
|---|---|---|---|
| 2选1 选择器 / 可逆计数器 / 分频器 / UART 发送器 | ✔ | ✔ | ✔ |
| 3 位动态扫描显示 | ✔ | ✔ | ✘（位选/编码理解错） |
| 按键消抖 FSM + 计数器 | ✔ | ✔ | ✘（时钟路由/极性） |
| exp8 外星萤火虫（新） | ✘ | ✔ | ✘（7B 生成子模块重复驱动同一 reg、哨虫漏接 f1，超出自动修复范围） |

**功能 4/7，编译 6/7，接口 7/7**。结论：7B + 本平台适合课程实验与小模块的全自动流程，
复杂多约束项目（如 exp8 的双模块定时/多脉冲序列）仍需人工 review 或更强模型；
技能已把 exp8 的完整模板与坑写进去，配合 `/edit` 可以「先自动生成、再按你的要求逐轮改」。
详见 `docs/capability-eval.md`。另做了 1.5B 小规模后训练验证（见 `training/README.md`）：基座 3/7 → 微调 0/7，
结论是 28 条数据 + 1.5B 的 SFT 不划算，保留作工具链验证与负结果记录。

复现：

```bat
python tests\validate_ref_tb.py      :: 先验证评测 testbench 正确（golden 设计，7 任务）
python tests\eval_capability.py      :: 跑 7 任务评测（含 exp8）
python tests\eval_capability.py exp8 :: 只跑 exp8
```

## 后训练 / 微调实验（1.5B 小规模验证 + 数据扩充，2026-12-21）

第一轮用 28 条课程数据（exp1/2/3/4/5/7/8 + full_adder + 2 个修改样例；exp6/uart 留出）做了一次 **QLoRA 小规模验证**，
完整报告、数据、曲线与指标在 [`training/README.md`](training/README.md)：

- 训练：Qwen2.5-Coder-1.5B-Instruct 4-bit QLoRA，28×4 epoch（56 步，531s），train loss **0.8067 → 0.0880**，峰值显存 4.23GB（8GB 卡可跑）；
- 合并/导入：LoRA 合并为 3.09GB safetensors → Ollama `qwen-coder-1.5b-ft:latest`（F16）；
- 评测（7 任务、参考 TB）：基座 1.5B **3/7**（exp4/exp5/uart）→ 微调 **0/7**；LM loss 训练内 0.61→0.13、留出 0.75→0.52；
- 结论：**28 条数据 + 1.5B 的 SFT 未能提升端到端通过率，反而退化/串题**；`qwen-coder-1.5b-ft` 仅作实验产物，**不推荐设为默认模型**。
  原因：数据太少/过拟合、训练（精简 system）与推理（技能全文）分布不一致、评审/修复 prompt 不在训练分布、1.5B 容量与灾难性遗忘；
- 附带修复：定位到 2D `attention_mask` 触发 SDPA math 路径 → 长序列显存 6.8GB 超卖（前两次机器异常的触发点），
  改为「不传 mask + hidden 分块 lm_head + checkpoint + 显存上限」后峰值 4.23GB、稳定完成；
  对 `-ft` 模型自动切精简 system 并关闭评审轮（默认 7B 行为不变）。

**第二轮数据扩充（已整理，待重训）**：`training/data/sft_train_v2.jsonl` 共 **205 条**：
课程 28 + 课程学号变体 48 + VerilogEval v2（MIT）156→**91** + RTLLM v2.0（MIT）50→**38**。
外部样本统一转成平台文件束（`===FILE: …===`）、用 scaffold 生成 `.qsf`，并经 **Quartus 18.1 编译 + ModelSim 10.5b vlog** 实测筛选；
来源/许可/转换/未采用候选见 [`training/data/EXTERNAL_SOURCES.md`](training/data/EXTERNAL_SOURCES.md)。

- **小 batch / 省显存**：训练 micro-batch 已固定 = 1（最小），`--grad-accum` 只影响优化步数、不降峰值；峰值由 `--max-len` 决定：
  实测 `--max-len 4864` → 4.23GB、`--max-len 2048` → **3.19GB**（8GB 卡余 3.5GB）。7B 4-bit 在 8GB 上仍约需 6GB+，建议 ≥16GB 显存。详见 `training/README.md` §3.2。
- 重训命令（尚未运行）：`python training\train_qlora.py --data training\data\sft_train_v2.jsonl --epochs 2 --grad-accum 2 --max-len 4864 --loss-chunk 512`。

![微调损失曲线](docs/images/finetune_loss_1.5b.png)

## 目录结构

```
├── app.py                  # 入口
├── deai/                   # 平台核心（edit.py = 修改意图/目标定位）
├── skills/                 # 技能（verilog-codegen / pdf-reader）
├── tools/                  # 模型下载器、EDA 自动化、安装器构建
├── installer/              # 一键安装器逻辑
├── tests/                  # 单元测试、参考 TB、golden 设计（含 exp8）、能力评测
├── training/               # 后训练实验（数据/训练/合并/导入/评测；模型权重不入库）
├── docs/                   # 架构 / 模型 / EDA / 技能 / 评测
├── examples/full_adder/    # 平台一句话生成的示例工程
├── config/                 # settings.example.json、pins.json、models.json
└── requirements.txt
```

## 一键部署到新机器

```bat
python tools\build_installer.py       :: 生成 dist/数电Agent平台-安装器-*.zip
```

把 zip 拷到新机器，解压后双击 `安装.bat`：自动装依赖、部署 Agent、下载 Ollama 运行时、
下载/导入模型、探测 Quartus/ModelSim、自检、创建桌面快捷方式。

## 测试

```bat
python -m compileall -q deai tools app.py installer
python tests\test_units.py            :: 纯单元测试（CI 可跑）
python tests\validate_ref_tb.py       :: 需要 ModelSim
python app.py --check                 :: 需要 Ollama + 模型（7 项，含代码检查自检）
python app.py --review examples\full_adder --no-ai  :: 非交互代码检查（vlog+Quartus map+lint）
```

## License

[MIT](LICENSE)

## 声明

- 本项目生成的 Verilog/工程文件由本地小模型产出，**不保证功能语义 100% 正确**，请人工复核；
- Quartus / ModelSim 为 Intel 商业软件，本项目仅调用本机已安装版本，不包含其任何文件；
- 技能内容蒸馏自本人课程实验，已做学号/路径脱敏。
