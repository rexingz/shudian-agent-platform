# 后训练 / 小规模微调验证（Qwen2.5-Coder-1.5B-Instruct · QLoRA）

> 目标：在不动默认 7B 模型的前提下，用课程数据（8 个实验 + 修改样例）做一次 **端到端小规模验证**：
> 训练 → 合并 → 导入 Ollama → 用现有 7 任务参考 testbench 评测，回答「微调到底有没有用」。
> 结论先行：**工具链跑通了，但这次 28 条数据 + 1.5B 的 SFT 没有提升端到端任务通过率（基座 3/7 → 微调 0/7），
> 反而出现退化/串题；因此不推荐把 `qwen-coder-1.5b-ft` 当默认模型用。** 失败原因、数据、曲线与指标都在本文档。

## 1. 结果摘要

| 指标 | 基座 `qwen2.5-coder:1.5b` | 微调 `qwen-coder-1.5b-ft`（匹配 system + 关闭评审） | 微调 + 平台完整 system（不匹配） |
|---|---|---|---|
| 7 任务功能正确（参考 TB） | **3/7**（exp4 / exp5 / uart） | **0/7** | 0/7 |
| 7 任务 Quartus 编译 | 5/7 | 4/7 | 3/7 |
| 7 任务接口契约 | 7/7 | 7/7 | 4/7 |
| 平台流水线自洽 | 5/7 | 2/7 | — |
| 训练内 4 条 assistant-token LM loss | 0.6081 | **0.1298**（−0.4783） | — |
| 留出 2 条（exp6/uart）assistant-token LM loss | 0.7498 | **0.5176**（−0.2322） | — |

- **训练拟合成功**：train loss **0.8067 → 0.0880**（56 步，4 epoch，531s）；LM loss 在训练内/留出样本上都下降了。
- **端到端生成退化**：匹配 system、关闭评审轮后仍 0/7；典型错误：exp2 被写成 32 位加法器、exp4 出现未声明 `data_in`、
  exp8/uart 顶层端口名不对（缺 `clk`）、exp6 缺 `d`；基座原本能过的 exp4/exp5/uart 在微调后也丢了。
- 不匹配 system 时更差：微调模型在平台完整 skill system（~10.9k 字符）下会输出空/截断（`===`）或串题（exp2 输出里夹带 exp5 文件）。

> **第二轮（数据扩充）**：已额外整理 **282 条候选 → 验证后 205 条**训练集 `sft_train_v2.jsonl`（28 课程 + 48 课程学号变体 + 91 VerilogEval v2 + 38 RTLLM，
> 外部样本经 Quartus 18.1 / ModelSim 10.5b 实测筛选，见 §2.2 与 `training/data/EXTERNAL_SOURCES.md`）；本轮尚未用它重训，
> 仅完成数据/验证/小显存配置，是否重训见 §6。

### 训练损失曲线

![loss curve](../docs/images/finetune_loss_1.5b.png)

- 28 条样本 × 4 epoch，batch=1、grad_accum=2 → 56 个优化步；lr 2e-4（cosine + 6% warmup）；LoRA r=16/α=32；4-bit NF4。
- 前 10 步从 0.81 快速降到 ~0.35，之后在 0.0–0.3 间波动下行，第 56 步 0.0880。
- 显存：**峰值 4.23GB**（总 8.5GB，剩余 2.15GB）；训练 531s，无异常/无崩溃。
- 逐 step 数据：`training/outputs/loss_log.jsonl`；曲线脚本：`training/plot_loss.py`。

### 7 任务逐项对比（`training/eval/compare_1.5b.md`）

单元格 = 编译/接口/功能（✔/✘）；完整失败原因见 compare 文件。

| 任务 | 划分 | 基座 1.5B | 微调 1.5B（匹配 system） | 微调（完整 system） |
|---|---|---|---|---|
| exp2 2选1选择器 | seen | ✔/✔/✘ | ✔/✔/✘ | ✔/✔/✘ |
| exp4 十进制可逆计数器 | seen | ✔/✔/**✔** | ✔/✔/✘ | ✘/✘/✘ |
| exp5 可控分频器 | seen | ✔/✔/**✔** | ✘/✔/✘ | ✘/✔/✘ |
| exp6 3位动态扫描 | held-out | ✔/✔/✘ | ✔/✔/✘ | ✘/✘/✘ |
| exp7 按键消抖+计数器 | seen | ✘/✔/✘ | ✘/✔/✘ | ✔/✔/✘ |
| exp8 外星萤火虫 | seen | ✘/✔/✘ | ✘/✔/✘ | ✘/✘/✘ |
| uart UART发送器 | held-out | ✔/✔/**✔** | ✔/✔/✘ | ✔/✔/✘ |

> 口径：全部走平台 `/agent` 完整流程（生成 → 编译修复 → 参考 TB 独立验证）。基座用平台完整 skill system + 评审；
> 微调模型因训练分布不含 skill 全文/评审 prompt，使用 `-ft` 分支：精简 system（与训练一致）+ 关闭评审轮，仍保留编译修复。
> 不匹配 system 的对照结果单独列在 `ft_1.5b_fullsys.json`。

## 2. 训练数据（`training/data/`）

- `sft_train.jsonl`：**28 条**（生成 24 + 修改 4），244KB；字段与格式见 `data/README.md`，样例见 `data/samples_preview.md`。
  - 生成：exp1/2/3/4/5/7/8 + full_adder，各 3 种要求措辞（其中 exp2/4/5/7/8 含评测要求原文，属于 in-distribution）。
  - 修改：full_adder 加使能 en、mux2 加使能 en，各 2 种措辞（`modify_prompt` 格式）。
  - 留出（不参与训练）：**exp6 动态扫描、uart 发送器**。
- 训练 system 为**精简 183 字符**（训练时为了压序列长度/显存）；推理时对 `-ft` 模型自动切到同一精简 system
  （`deai/prompt.py::FT_SYSTEM`），默认 7B 不受影响。
- token：min 1824 / median 2690 / max 4627（含 ChatML 模板）；完整统计 `data/stats.json`。

### 2.2 扩充数据集 v2（282 条，2026-12-21 晚）

`sft_train_v2.jsonl`（默认不改变第一轮实验；用 `--data training\data\sft_train_v2.jsonl` 启用）：

| 来源 | 许可 | 条数 | 内容 / 转换方式 |
|---|---|---|---|
| 课程原始 | 本仓库 | 28 | 原 `sft_train.jsonl`（含 exp2/4/5/7/8 评测要求原文；exp6/uart 仍留出） |
| 课程学号变体 | 本仓库 | 48 | 24 条生成 × 学号 2025000001 / 2025000002（模块/文件名/工程名同步替换） |
| VerilogEval v2 spec→RTL | **MIT** | 156→**91** | prompt 作需求（英文）；`RefModule`→`TopModule`；TB 用平台 `tbgen`；qsf 用 `scaffold` |
| RTLLM v2.0 | **MIT** | 50→**38** | `design_description.txt` 作需求（英文）；`verified_*` 改名题目模块名；原始 `testbench.v` 改名 `<top>_test.v`；qsf 用 `scaffold` |
| 合计 | — | **282→205** | 外部队列经 **Quartus 18.1 编译 + ModelSim 10.5b vlog** 双重验证后过滤 |

- 合并集（验证后 205 条）token：min 1309 / median 1874 / max 4627；外部 129 条 token 中位 1671、最大 4167；
  **≤2048 的样本 120 条、≤2816 的 169 条、≤3072 的 183 条、≤3840 的 186 条、≤4096 的 186 条、≤4864 的 205 条**（详见 `stats_v2.json`）。
- 外部样本的设计/TB/qsf 都通过本机 Quartus/ModelSim 验证（验证清单 `external_validation.json`；未通过原因见 `EXTERNAL_SOURCES.md`）；
  qsf 引脚是 scaffold 启发式（非真实板级），VerilogEval 的 TB 是平台 tbgen 生成（非原 harness），RTLLM 保留原 TB。
- 来源、许可、验证统计、未采用候选（SCORE / verilog-instruct-60k / Verilog_GitHub 等）见 `training/data/EXTERNAL_SOURCES.md`。

## 3. 训练/合并/导入流程

| 步骤 | 命令 | 产物 |
|---|---|---|
| 造数据 | `python training/build_dataset.py` | `training/data/sft_train.jsonl` 等 |
| 训练（4-bit QLoRA） | `python training/train_qlora.py --epochs 4 --grad-accum 2 --max-len 4864 --loss-chunk 512` | `training/outputs/adapter_1.5b/`（72MB）、`loss_log.jsonl` |
| 画曲线 | `python training/plot_loss.py` | `training/outputs/loss_curve.png`、`docs/images/finetune_loss_1.5b.png` |
| 合并 | `python training/merge_adapter.py` | `D:\models\Qwen2.5-Coder-1.5B-Instruct-ft`（3.09GB safetensors） |
| 导入 Ollama | `python training/import_ollama.py --name qwen-coder-1.5b-ft` | `qwen-coder-1.5b-ft:latest`（Ollama 转为 F16 GGUF） |
| 评测 | `python tests/eval_capability.py --model qwen-coder-1.5b-ft:latest` | `training/eval/ft_1.5b.json` |
| 对比 | `python training/eval_compare.py` | `training/eval/compare_1.5b.md` |
| LM loss | `python training/eval_lm_loss.py` | `training/eval/lm_loss.json` |

### 3.2 小 batch 与省显存（重点）

**结论：训练已经是「小 batch 极限」——micro-batch 固定 = 1，`--grad-accum` 只控制多少个样本累积一次优化步，不改变峰值显存。**
显存峰值主要由 **序列长度 `--max-len`**（以及模型大小/词表 logits 分块）决定，不是 batch 大小。

| 配置（1.5B，4-bit，hidden+chunk+checkpoint，无 attention_mask） | 峰值显存 | 剩余 | 备注 |
|---|---|---|---|
| `--max-len 4864`（第一轮实际训练，seq 4627） | **4.23GB** | 2.15GB | 28 条 ×4 epoch 531s，稳定 |
| `--max-len 2048`（v2 冒烟，seq ~1824） | **3.19GB** | 3.51GB | `smoke_v2_2048.log`；120/205 条 ≤2048（长课程题会被 `--drop-overlong` 丢掉） |
| 更短（探针 seq 512/1024/2048） | 2.74 / 2.84 / 3.04GB | — | `probe_gc.py`（带 mask 时数据；无 mask 会更低） |

可用的省显存开关（`train_qlora.py` 已有）：

```bat
:: 小显存/短样本：只保留 <=2048 的样本（120 条；会丢 exp4/7/8 等长课程题）
python training\train_qlora.py --data training\data\sft_train_v2.jsonl --max-len 2048 --drop-overlong --grad-accum 2
:: 半精度回退 / 更小 LoRA / 更小 CE 分块（chunk 主要影响 CE 临时量，影响较小）
python training\train_qlora.py --data training\data\sft_train_v2.jsonl --max-len 2816 --drop-overlong --lora-r 8 --loss-chunk 256
:: 显存上限保护：超过 0.62×8.5GB 直接 OOM 报错，不让 WDDM 超卖换页
python training\train_qlora.py ... --mem-fraction 0.62
```

- **想更省**：`--max-len` 降到 2048（+`--drop-overlong`）→ 峰值约 3.0–3.2GB；或只用外部短样本（VerilogEval 86/91 ≤2048）；
  `--grad-accum` 从 2 调到 1 只省时间/不减显存，调到 4 不增显存但更慢。
- **7B 在 8GB 上**：4-bit 权重本身约 4.5GB，加上 hidden/注意力/logits 临时量，即使 `--max-len 1024` 也约 6GB+；
  关掉桌面应用后可能勉强跑，但不稳、且 `--mem-fraction` 容易 OOM；**建议 7B 用 ≥16GB 显存**（或只做 1.5B 验证）。
- 真正的「小 batch」能省的只有 batch 内并行那部分；我们batch=1，已经省无可省。**要省内存 → 减序列长度 / 拆短样本 / 换小模型 / 换大卡**。

环境：RTX 5060 Laptop 8GB（驱动 616.56）、torch 2.11.0+cu128、transformers 4.57.1、peft 0.17.1、accelerate 1.16.0、bitsandbytes 0.51.0；
数据/脚本/权重在 D 盘本地，未上传模型权重。

## 4. 关键工程问题：显存超卖 → 机器崩溃（已定位并修复）

这是本次实验最大的工程收获，也是前两次异常（12/20 看门狗、12/21 HYPERVISOR_ERROR 0x20001）的最可能触发点：

1. **现象**：第一版训练（`attention_mask=torch.ones_like(x)` + 全量 logits/分块 CE）在 8GB 卡上实测
   `peak 6.8GB / free 0.0GB`（桌面还占 ~2.9GB）→ 显存超卖；训练启动 1–2 分钟内整机重启（12/21 18:45 事件 1001 记录 0x20001）。
2. **定位**（`probe_gc.py`/`probe_long.py`/`probe_attn.py`/`probe_attn2.py`，均在 `training_review/`）：
   - `transformers` 收到 2D all-ones `attention_mask` 会构造成 4D additive mask，SDPA 在 Blackwell 上退回 **math 路径**，
     注意力临时量随 `seq²` 增长（4096/3072 的平方关系吻合），seq=4096 时反向直接 OOM（进程上限 4.92GB 仍要 768MB）；
   - **不传 attention_mask**（batch=1、无 padding）时走 `is_causal` 的 flash/mem-efficient 路径：seq 4627 峰值 **4.03GB**（free 2.39GB）。
3. **修复**（`train_qlora.py` v3）：
   - 去掉 `attention_mask`；用 hidden states + 分块 `lm_head` + `torch.utils.checkpoint`（不再物化全量 logits / 保留 fp32 分块图）；
   - `torch.cuda.set_per_process_memory_fraction(0.62)`（≈4.92GB 上限，超限抛 OOM 而不是 WDDM 超卖）；
   - 每步记录 `peak_vram_gb`/`free_vram_gb`，`training/outputs/runbook.log` 记录每次运行的时间/GPU/进程/事件。
4. **验证**：修复后完整训练（28×4 epoch）峰值 **4.23GB / free 2.15GB**，531s 正常结束；合并、导入、基座评测、微调评测、LM loss 全部无异常。
   CPU 不是原因（训练只 4 线程、当时无并发 Quartus/Ollama；事件日志无 CPU/WHEA/过热错误）。

> 仍有 20% 不确定性：minidump（`C:\Windows\Minidump\122126-14921-01.dmp`）需要管理员用 WinDbg `!analyze -v` 才能最终确认
> 是否还叠加了 bnb/sm_120/驱动 616.56/VBS 因素；但显存超卖是实测存在、且修复后不再复现的明确风险。

## 5. 为什么微调没带来提升（分析）

1. **数据量太小 & 过拟合**：28 条（且 5 个评测任务的要求原文就在训练集里）→ loss 降到 0.088，但模型只是记住了训练样本的表面形式，
   换随机性/换细节就写错；还出现**串题**（exp2 提示输出 exp5 文件、exp8 提示生成 clk/rst_n/din/dout 的无关模块）。
2. **训练/推理 prompt 分布不一致**：训练 system 是 183 字符精简版；平台推理默认注入 ~10k 字符技能全文。
   1.5B 微调模型在完整 system 下直接崩坏（输出 `===`/空/串题），LM loss 改善只在精简 system 下成立。
   因此为 `-ft` 增加了精简 system 分支；但这只是「训练分布匹配」，不代表模型真的学会了复杂 spec。
3. **平台流水线的其它 prompt 不在训练分布**：需求评审 prompt（复述需求+检查清单+当前文件）和编译修复 prompt 没参与训练；
   实测评审轮会把原本正确的 exp2 改成 `clk/rst_n/q<=42`（`training_review/logs` 与项目 archive 可复现），
   所以对 `-ft` 关闭了评审轮；编译修复仍保留，但它同样可能把输出改坏。
4. **1.5B 容量 & 灾难性遗忘**：基座 1.5B 3/7（exp4/exp5/uart），微调后连这三题都丢了；说明 28 条 SFT 足以把通用能力拉偏。
5. **合并/导入本身没问题**：LM loss 在训练内 0.61→0.13、留出 0.75→0.52；合并后 safetensors 3.09GB，Ollama 导入 F16 成功，模板/生成正常。

## 6. 结论与建议

- **本次验证结论**：在 8GB 笔记本 + 1.5B + 28 条数据上，QLoRA 后训练**不划算**：
  端到端 7 任务从 3/7 降到 0/7；`qwen-coder-1.5b-ft` 仅保留作实验产物，**不要设为默认模型**（默认仍是 `qwen2.5-coder:7b` + 技能 + `/edit`）。
- **如果要做真正有效的 7B 后训练**（需要更强硬件）：
  1. 数据至少 **200–500+ 条**、覆盖变体/边界/错误修复轨迹（把平台 review/fix prompt 也纳入训练），并留出真正的 held-out 任务；
  2. 用**推理同分布的 system prompt**（含技能检索结果）训练；或明确给微调模型定义独立精简 system（本次的 `-ft` 分支，但需要更多数据才有效）；
  3. 显存：7B 4-bit + seq 4.6k 在本机 8GB 上即使修掉 mask 问题也不够（权重 4.5GB + 计算 ~4GB），需要 ≥16GB 显存；
     或把样本拆短（≤1536–2048 tokens）再训；
  4. 训练后除 7 任务参考 TB 外，加「格式合规率 / 文件完整率 / 编辑任务通过率」等更细指标，避免只看 train loss。
- **当前推荐组合不变**：`qwen2.5-coder:7b` + `verilog-codegen` 技能 + 参考 TB 评测（4/7）+ `/edit` 按需修改。
- **第二轮建议（数据已就绪，尚未重训）**：用 `sft_train_v2.jsonl`（205 条）重训 1.5B（建议 2–3 epoch、`--max-len 4864`，约 15–22 分钟；
  或 `--max-len 2048 --drop-overlong` 约 10–15 分钟，但会丢长课程题）；同时保留「匹配 system + 关闭评审」的 `-ft` 用法，
  并把「评审/修复」轨迹加入训练（目前不在训练分布）。若 1.5B 仍不行，结论就是**本机 8GB 不适合做有效 SFT**，应转向 7B + 16GB 或继续用技能/`/edit`。

## 7. 文件清单

```
training/
├── README.md                 本文件
├── build_dataset.py          28 条数据构造（读取 demo/golden/评测要求）
├── fetch_external.py         下载 VerilogEval v2 / RTLLM（MIT）到 data/external_raw
├── build_expanded.py         外部数据→文件束 + 课程学号变体 + 合并 sft_train_v2（--valid-json 过滤）
├── validate_external.py      Quartus 18.1 + ModelSim 10.5b 批量验证外部样本（生成 external_validation.json）
├── train_qlora.py            4-bit QLoRA 训练（hidden-chunk loss / 无 mask / 显存上限 / runbook 指标）
├── merge_adapter.py          LoRA → bf16 合并 → safetensors
├── import_ollama.py          Modelfile（ChatML 模板）+ ollama create + 冒烟
├── plot_loss.py              loss 曲线（动态读取 train_config）
├── eval_compare.py           基座 vs 微调 对比表（含 fullsys 对照列）
├── eval_lm_loss.py           训练内 / 留出样本 assistant-token LM loss
├── data/
│   ├── sft_train.jsonl       28 条训练数据
│   ├── stats.json            逐条 token 统计
│   ├── holdout.json          seen / held-out 划分
│   ├── sft_train_v2.jsonl    扩充集 282 条（课程 28 + 学号变体 48 + 外部 200→验证后）
│   ├── course_aug.jsonl      课程学号变体 48 条
│   ├── external_rtl.jsonl    外部转换样本（验证过滤后）
│   ├── external_validation.json  Quartus/ModelSim 逐条验证清单（含失败原因）
│   ├── stats_v2.json / holdout_v2.json
│   ├── EXTERNAL_SOURCES.md   外部数据来源/许可/转换/验证/未采用候选
│   ├── samples_preview.md    样例（exp8 生成、exp4 生成、full_adder 修改）
│   └── README.md             字段/组成/复现
├── eval/
│   ├── base_1.5b.json        基座 7 任务结果（3/7）
│   ├── ft_1.5b.json          微调（匹配 system + 关评审）结果（0/7）
│   ├── ft_1.5b_fullsys.json  微调 + 完整 system 结果（0/7）
│   ├── ft_1.5b_review_off.json 同上 ft_1.5b 的副本
│   ├── lm_loss.json          训练内/留出 LM loss
│   └── compare_1.5b.md       对比报告
└── outputs/
    ├── loss_log.jsonl        56 步逐 step loss/lr/峰值/空闲显存
    ├── loss_curve.png        损失曲线（同步到 docs/images/finetune_loss_1.5b.png）
    ├── train_1.5b.log / smoke.log / runbook.log / import_ft.log / lm_loss.log
    ├── smoke_v2_2048.log      v2 数据 + max_len=2048 冒烟（峰值 3.19GB）
    ├── validate_external.log  外部验证日志
    ├── adapter_1.5b/         LoRA adapter（72MB，gitignore）
    └── Modelfile.ft          Ollama Modelfile（gitignore）
```

> 模型权重在 `D:\models\Qwen2.5-Coder-1.5B-Instruct`（2.89GB）与 `D:\models\Qwen2.5-Coder-1.5B-Instruct-ft`（3.09GB），
> 未放进仓库；Ollama 中模型名 `qwen-coder-1.5b-ft:latest`（F16）。相关调试探针（`probe_*.py`）在工作区
> `training_review/`，未进仓库主目录。

## 8. 复现（本机，约 10 分钟训练 + 15 分钟评测）

```bat
:: 0) 依赖（已有 torch cu128）：pip install transformers==4.57.1 peft==0.17.1 accelerate bitsandbytes==0.51.0
:: 1) 数据（仓库已含 sft_train.jsonl，可跳过；重建需本地 demo 目录）
python training\build_dataset.py
:: 1b) 扩充数据 v2（仓库已含转换结果，可跳过；重建步骤）
python training\fetch_external.py
python training\build_expanded.py
python training\validate_external.py --workers 6 --tmp-dir C:\Users\Public\shudian_val_tmp
python training\build_expanded.py --valid-json training\data\external_validation.json
:: 2) 训练（先停 Ollama/关掉占显存应用；冒烟可加 --smoke）
python training\train_qlora.py --epochs 4 --grad-accum 2 --max-len 4864 --loss-chunk 512
:: 第二轮（数据扩充；未跑，命令如下）
python training\train_qlora.py --data training\data\sft_train_v2.jsonl --epochs 2 --grad-accum 2 --max-len 4864 --loss-chunk 512
python training\plot_loss.py
:: 3) 合并 + 导入（需先 ollama serve）
python training\merge_adapter.py
python training\import_ollama.py --name qwen-coder-1.5b-ft
:: 4) 评测（基座 / 微调；-ft 会自动用精简 system + 关闭评审）
python tests\eval_capability.py --model qwen2.5-coder:1.5b
python tests\eval_capability.py --model qwen-coder-1.5b-ft:latest
python training\eval_compare.py
python training\eval_lm_loss.py
```
