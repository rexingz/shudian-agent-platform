# 本地模型说明

## 1. 选型结论

| 候选 | 大小 | 代码特化 | 是否采用 | 说明 |
|---|---|---|---|---|
| **Qwen2.5-Coder-7B-Instruct (Q4_K_M)** | 4.7GB | ✔ | **✔ 默认** | 千问 9B 以下**最新一代代码专用模型**，Ollama 官方库有 `qwen2.5-coder:7b` |
| Qwen2.5-Coder-1.5B / 0.5B | 1.0GB / 0.4GB | ✔ | 备选 | 更小更快，复杂工程能力弱 |
| Qwen3-Coder-30B-A3B | 18.6GB | ✔ | ✘ | 超过 9B 上限，8GB 显存跑不动 |
| Qwen3.5-9B（本机 `asukachan:latest`） | 5.3GB | ✘（通用） | 备选 | 通用对话模型，可 `/model asukachan:latest` 切换 |
| 其他 coder 7B 微调（HuggingFace/ModelScope） | ~4.7GB | ✔ | 可选 | 需要自行下载 GGUF 后 `ollama create` |

> 结论：**Qwen2.5-Coder-7B-Instruct** 是当前「千问 + 9B 以下 + 代码特化」的交集最优解。
> 它通过 Ollama 全 GPU 运行（RTX 5060 Laptop 8GB，实测 ~35-45 tok/s）。

## 2. 下载与导入

### 2.1 一键脚本（推荐）
```bat
python tools\setup_model.py
```
流程：ModelScope 多线程下载 GGUF → 启动 Ollama（默认模型目录）→ `POST /api/create` 导入
→ 发一条 Verilog 请求验证。幂等，可重复执行。

### 2.2 手动步骤
```bat
:: 1) 下载（ModelScope，国内可直连）
python tools\download_gguf.py "https://www.modelscope.cn/models/Qwen/Qwen2.5-Coder-7B-Instruct-GGUF/resolve/master/qwen2.5-coder-7b-instruct-q4_k_m.gguf" "D:\Ollama_Models\gguf\qwen2.5-coder-7b-instruct-q4_k_m.gguf" --chunks 8

:: 2) 启动服务
ollama serve

:: 3) 导入（Modelfile 由脚本自动生成；也可手写）
ollama create qwen2.5-coder:7b -f Modelfile.qwen2.5-coder
```

手写 Modelfile 模板（脚本内置同样的 ChatML 模板）：
```
FROM D:/Ollama_Models/gguf/qwen2.5-coder-7b-instruct-q4_k_m.gguf
TEMPLATE """{{- if .System }}<|im_start|>system
{{ .System }}<|im_end|>
{{ end }}{{- range .Messages }}<|im_start|>{{ .Role }}
{{ .Content }}<|im_end|>
{{ end }}<|im_start|>assistant
"""
PARAMETER stop "<|im_end|>"
PARAMETER num_ctx 8192
PARAMETER temperature 0.2
```

### 2.3 使用本机已有的 Qwen3.5-9B
```bat
ollama create qwen3.5-9b:q4 -f D:\Ollama_Models\modelscope\models\unsloth\Qwen3.5-9B-GGUF\Modelfile.txt
```
平台内 `/model qwen3.5-9b:q4` 或 `/model asukachan:latest` 切换。

## 3. 运行参数

| 参数 | 值 | 位置 |
|---|---|---|
| num_ctx | 8192 | `config/settings.json → generation`（8GB 显存可降 4096） |
| temperature | 0.2 | 代码生成需要确定性 |
| top_p | 0.9 | |
| 模型目录 | Ollama 默认 `%USERPROFILE%\.ollama\models` | `ollama.models_dir` 留空即默认 |
| 服务地址 | `http://127.0.0.1:11434` | 平台自动检测/拉起 |

## 4. 实测性能（本机 RTX 5060 Laptop 8GB）

| 指标 | Qwen2.5-Coder-7B Q4_K_M | Qwen3.5-9B Q4_K_M（本机 asukachan） |
|---|---|---|
| 显存占用 | ~4.7GB 模型 + KV（12K ctx）≈ 5.8GB 全 GPU | ~5.7GB 模型 + KV ≈ 6.6GB（较紧） |
| 生成速度 | 48–52 tok/s | 34–46 tok/s |
| 同题生成耗时（实验4 工程） | 约 35s / 1300 tokens | 约 63–77s / 2200–2400 tokens |
| 生成文件 | 顶层 .v + testbench + qsf | 顶层 .v + testbench + qsf |
| 平台端到端（生成→编译→仿真→波形） | **PASS**（53s） | 见 `docs/requirements-mapping.md` |

结论：**7B 代码模型更快、更贴代码格式**；9B 通用模型会写更多解释、token 更多、速度更慢，
但平台（技能注入 + 确定性修复 + 自动改错）对两者都兼容。默认用 Coder-7B，9B 作备选。

## 5. 本机已完成的模型环境（交付状态）

```bat
ollama list
:: qwen2.5-coder:7b        4.7 GB   ← 平台默认（Qwen2.5-Coder-7B-Instruct Q4_K_M）
:: qwen-coder-7b:latest    4.7 GB   ← 同一 blob 的短名（导入时创建）
:: qwen2.5-coder:1.5b      1.1 GB   ← 极速备用（下载器实测全链路通过）
:: asukachan:latest        5.7 GB   ← 本机原有 Qwen3.5-9B（通用）
```

模型目录：`D:\Ollama_Models\ollama-models`（已从 C 盘迁移，C 盘腾出约 20GB）。

> 说明：本机 Ollama 0.30.4 的 `POST /api/create` 对 `qwen2.5-coder:7b` 这种带点号的名字会报
> `invalid model name`，所以 `tools/setup_model.py` 改用 **CLI** `ollama create qwen-coder-7b -f Modelfile`
> 再 `ollama cp` 出 `qwen2.5-coder:7b` 别名（同一份 blob，不额外占空间）。

## 6. 能力边界（实测）

`python tests/eval_capability.py` 用独立参考 testbench 评测 6 类任务：**功能正确 4/6**
（选择器/计数器/分频器/UART 通过；动态扫描、消抖 FSM 因语义细节未通过），
Quartus 编译 6/6、接口契约 6/6。完整方法与失败分析见 `docs/capability-eval.md`。

结论：7B 适合课程实验与小模块的「生成 + 编译 + 仿真」自动化，复杂多约束项目需人工 review；
要更强保证可换 Q5 量化（`--model coder7b-q5`）或更大模型（Qwen3-Coder-30B-A3B / 云端）。

