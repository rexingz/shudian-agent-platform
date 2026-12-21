# Qwen2.5-Coder-1.5B：基座 vs 课程 QLoRA 微调（7 任务评测对比）

- 基座：`qwen2.5-coder:1.5b`；微调：`qwen-coder-1.5b-ft:latest`
- 单元格 = 编译/接口/功能（✔/✘）；功能以 `tests/ref_tb` 独立参考 testbench PASS 为准
- 训练集覆盖（seen）：exp2(2选1选择器)、exp4(十进制可逆计数器)、exp5(可控分频器)、exp7(按键消抖+计数器)、exp8(外星萤火虫)
- 留出（held-out）：exp6(3位动态扫描)、uart(UART发送器)

| 任务 | 划分 | 基座 1.5B 编译/接口/功能 | 微调 1.5B（匹配 system）编译/接口/功能 | 微调失败原因 | 微调（平台完整 system） |
|---|---|---|---|---|---|
| exp2 2选1选择器 | seen | ✔/✔/✘ | ✔/✔/✘ | (vsim-3389) ref_exp2.v(8): Port 'sel' not found in the connected module (3rd con | ✔/✔/✘ |
| exp4 十进制可逆计数器 | seen | ✔/✔/✔ | ✔/✔/✘ | W4C4_2025000000_exp4.v(9): (vlog-2730) Undefined variable: 'data_in'.; (vlog-130 | ✘/✘/✘ |
| exp5 可控分频器 | seen | ✔/✔/✔ | ✘/✔/✘ | (vsim-3389) ref_exp5.v(11): Port 'clk_in' not found in the connected module (1st | ✘/✔/✘ |
| exp6 3位动态扫描 | held-out | ✔/✔/✘ | ✔/✔/✘ | W4C4_2025000000_exp6.v(10): (vlog-2730) Undefined variable: 'd'.; compiler repor | ✘/✘/✘ |
| exp7 按键消抖+计数器 | seen | ✘/✔/✘ | ✘/✔/✘ | (vsim-3389) ref_exp7.v(10): Port 'sw' not found in the connected module (2nd con | ✔/✔/✘ |
| exp8 外星萤火虫 | seen | ✘/✔/✘ | ✘/✔/✘ | (vsim-3389) ref_exp8.v(14): Port 'clk' not found in the connected module (1st co | ✘/✘/✘ |
| uart UART发送器 | held-out | ✔/✔/✔ | ✔/✔/✘ | (vsim-3063) ref_uart.v(14): Port 'clk' not found in the connected module (1st co | ✔/✔/✘ |

## 汇总

- **全部**（7 题）：功能 基座 3/7 → 微调 0/7；编译 5/7 → 4/7；接口 7/7 → 7/7；平台流水线自洽 5/7 → 2/7；耗时 515s → 500s
- **训练集覆盖（seen）**（5 题）：功能 基座 2/5 → 微调 0/5；编译 3/5 → 2/5；接口 5/5 → 5/5；平台流水线自洽 3/5 → 1/5；耗时 352s → 386s
- **留出（held-out）**（2 题）：功能 基座 1/2 → 微调 0/2；编译 2/2 → 2/2；接口 2/2 → 2/2；平台流水线自洽 2/2 → 1/2；耗时 163s → 114s
- **微调 1.5B + 平台原始 system（含技能全文，与训练不匹配）**（7 题）：功能 0/7；编译 3/7；接口 4/7

> 口径说明：7 任务评测走平台完整 `/agent` 流程（技能检索 + 生成 + Quartus 自动修复 + 评审 + 参考 TB 独立验证），因此对比的是「模型 + 平台」端到端效果；编译/接口/功能互相独立（编译过、接口对但不代表功能对）。
