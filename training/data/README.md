# 训练数据说明（小规模验证集）

文件：`sft_train.jsonl`（28 条，244 KB，UTF-8 JSONL）

## 字段

```json
{
  "messages": [
    {"role": "system",  "content": "训练用精简 system（≤~120 tokens）"},
    {"role": "user",    "content": "与平台推理一致的 prompt（deai.prompt.generation_prompt / modify_prompt）"},
    {"role": "assistant","content": "文件束：===FILE: 文件名=== … ===END===（完整文件内容，不是 diff）"}
  ],
  "meta": {"id": "gen_exp8_v0", "task": "exp8", "kind": "generate", "variant": 0, "split": "train", "files": ["…"]}
}
```

- `messages` 可直接用于 `apply_chat_template`（Qwen ChatML）；训练只在 **assistant 段** 计算 loss。
- `meta.kind`：`generate`（从要求生成完整工程）或 `modify`（按修改要求只输出受影响文件）。
- 生成任务的 `assistant` 含：设计 `.v`（层次化含 `_1/_2`）+ `_test.v` + `.qsf`；
  修改任务的 `assistant` 只含改动的文件（`full_adder.v` / `_test.v` / `.qsf`）。

## 组成（28 条）

| 类型 | 任务 | 条数 | 要求措辞 |
|---|---|---|---|
| 生成 | exp1 七段译码 | 3 | 详细 / 简洁 / 口语 |
| 生成 | exp2 2选1选择器 | 3 | **评测要求原文** / 简洁 / 口语 |
| 生成 | exp3 层次化转向灯 | 3 | 详细 / 简洁 / 口语 |
| 生成 | exp4 十进制可逆计数器 | 3 | **评测要求原文** / 简洁 / 口语 |
| 生成 | exp5 可控分频器 | 3 | **评测要求原文** / 简洁 / 口语 |
| 生成 | exp7 按键消抖+计数器 | 3 | **评测要求原文** / 简洁 / 口语 |
| 生成 | exp8 外星萤火虫 | 3 | **评测要求原文** / 简洁 / 口语 |
| 生成 | full_adder 全加器 | 3 | 详细 / 简洁 / 口语 |
| 修改 | full_adder 加使能 en | 2 | 详细 / 口语 |
| 修改 | mux2 加使能 en | 2 | 详细 / 口语 |

- **训练覆盖（seen）**：exp1/2/3/4/5/7/8 + full_adder + 两个修改样例（5 个评测任务 exp2/4/5/7/8 在训练集内）。
- **留出（held-out，不参与训练）**：**exp6 动态扫描**、**uart 发送器**（`holdout.json`）——用于观察微调后的泛化边界。
- 生成数据来自本仓库 golden/demo 工程（已脱敏：学号 `2025000000`、无个人路径）；修改样例是确定性构造的正确版本（设计+TB+qsf 同步修改）。
- 训练用 system 是精简版（控制序列长度，最长样本 4627 tokens）；推理时平台 system 还会注入技能全文，
  但 user 消息与文件束格式完全一致。

## Token 统计（Qwen2.5-Coder tokenizer，含 ChatML 模板）

| 指标 | tokens |
|---|---|
| 最小 total | 1824 |
| 中位 total | 2690 |
| 最大 total | 4627（gen_exp7_v0） |
| 最大 prompt | 1510（gen_exp8_v0） |
| 最大 answer | 3246（exp7 设计+TB+qsf） |

完整逐条统计见 `stats.json`；留出划分见 `holdout.json`。

## 复现

```bat
python training\build_dataset.py      :: 重新生成 sft_train.jsonl / holdout.json（依赖本仓库+本地 demo）
```

> 注：`build_dataset.py` 会读取 `tests/ref_design`、`examples/full_adder` 与本地 `D:\design\mywork\lab\demo\code1..code8`；
> 数据文件本身已随仓库提交，不需要 demo 目录也能直接训练。

## 扩充集 v2（2026-12-21 晚，282 → 205 条）

`sft_train_v2.jsonl`（默认不改变第一轮 28 条实验；训练时用 `--data training\data\sft_train_v2.jsonl`）：

| 来源 | 许可 | 候选 | 验证后保留 | 说明 |
|---|---|---|---|---|
| 课程原始 | 本仓库 | 28 | 28 | 原 `sft_train.jsonl`；exp6/uart 仍留出 |
| 课程学号变体 | 本仓库 | 48 | 48 | 24 条生成 × 学号 2025000001/2025000002 |
| VerilogEval v2 spec→RTL | MIT | 156 | **91** | 英文 prompt 作需求；`RefModule`→`TopModule`；平台 tbgen TB + scaffold qsf |
| RTLLM v2.0 | MIT | 50 | **38** | 英文 description 作需求；原始 TB 改名；scaffold qsf |
| 合计 | — | 282 | **205** | 外部样本经 Quartus 18.1 编译 + ModelSim 10.5b vlog 双重验证 |

- 文件：`sft_train_v2.jsonl`（合并集）、`course_aug.jsonl`、`external_rtl.jsonl`、`external_validation.json`（逐条验证结果）、`stats_v2.json`、`holdout_v2.json`；
- 来源/许可/转换/验证/未采用候选：`EXTERNAL_SOURCES.md`；
- 外部数据为英文需求，qsf 引脚由平台 scaffold 启发式生成（非真实板级）；VerilogEval 的 TB 是平台 tbgen 生成（非原 harness）；RTLLM 保留原 TB；
- 旧 28 条统计（`stats.json`）不变；v2 的 token 统计见 `stats_v2.json`（min 1309 / median 1831 / max 4627；≤2048 有 180 条、≤2816 有 242 条）。
