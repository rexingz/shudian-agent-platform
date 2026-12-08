---
name: pdf-reader
description: 当任务需要读取 PDF（实验指导书、预习/实验报告、论文、扫描资料）并交给模型分析时使用；提供可运行的 pdf_extract.py 按页/分块提取文本、Markdown、JSON 与页面 PNG，含分页策略、长文分块总结流程和扫描件处理建议。
---

# PDF 阅读技能（数电 TUI Agent）

把 PDF 变成模型可消费的文本/图片，并给出**先探测、后分页、再分块总结**的固定流程，
避免一次性把几十页 PDF 塞进上下文导致关键信息被淹没。

## 1. 何时使用

- 用户给了一个 `.pdf` 路径，要求「读实验要求 / 总结报告 / 提取引脚表 / 看论文」；
- 需要把预习报告、实验指导书、扫描的实验记录转成文字再喂给模型；
- 需要定位「第几页写了什么」，或要把某几页导出成图片查看版式/波形截图。

不适用：纯图片扫描件（脚本只能导出 PNG 并提示 OCR，不能直接识别文字）；
Office 文档请用 docx/xlsx 工具，不要走本技能。

## 2. 脚本位置与依赖

```
数电agent平台/skills/pdf-reader/scripts/pdf_extract.py
```

- Python 3.12；依赖 PyMuPDF（`import pymupdf`，兼容 `fitz`）。
- 本环境已把 PyMuPDF 放在 `C:\Users\user\Documents\deepseek-harness\default-workspace\.pylibs`，
  脚本会**自动探测**：先正常 `import pymupdf`，失败则把 `.pylibs` 插入 `sys.path` 再试；
  也可用环境变量 `PDF_PYLIBS` 指定额外目录。**不要 pip 安装（本环境不通 PyPI）**。
- `--md` 优先用 `pymupdf4llm`；本机该包虽在 `.pylibs`，但缺少 `tabulate`/`onnxruntime`，
  实际会降级为「原文 ```text 代码块」（保留行结构）。JSON 的 `meta.md_engine` 会写明
  `pymupdf4llm` 或 `text-fence-fallback`，下游不要假设一定有语义化 Markdown。
- 表格识别（`page.find_tables`）同样依赖 `onnxruntime`，本环境不可用；表格会以逐行文本出现，
  关键数字（分频常数、引脚号、学号）要回原文页人工复核。

## 3. 快速开始（Windows，路径含中文必须加引号）

> **路径鲁棒性（新版）**：脚本与平台 `/pdf` 都支持
> ① 引号包裹的路径（含空格/中文）；② 直接传**目录**（自动选其中最新 PDF）；
> ③ `/pdf"C:\...\x.pdf"` 这种命令与路径**无空格**的写法；
> ④ 找不到文件时在 当前目录/项目目录/桌面/下载/文档 中按文件名模糊搜索。
> 路径后可追加要求（如 `读取这篇 pdf 生成代码`），平台会自动转入 Agent 生成 Verilog 工程。

```powershell
$PY = "C:\Users\user\Documents\deepseek-harness\default-workspace\数电agent平台\skills\pdf-reader\scripts\pdf_extract.py"
$PDF = "D:\design\mywork\lab\demo\code3\W4C4_2025000000_exp3_pr.pdf"

python $PY $PDF                                  # 全部页纯文本
python $PY $PDF --pages 1-2                      # 先看前 2 页（推荐的第一步）
python $PY $PDF --pages 1,3,5-7                  # 指定页/页段
python $PY $PDF --pages 1-2 --json pages.json    # 另存结构化 JSON
python $PY $PDF --pages 2 --md --max-chars 3000  # Markdown（不可用时降级 text 代码块）
python $PY $PDF --pages 1 --images pages_png     # 页面 PNG（150 DPI）
```

平台内调用建议用绝对路径的子进程，分别取 stdout/stderr：

```python
import subprocess, sys
cmd = [sys.executable, SCRIPT, PDF, "--pages", "1-3", "--json", out_json]
r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=120)
text, err, code = r.stdout, r.stderr, r.returncode   # code==0 成功
```

## 4. 参数

| 参数 | 说明 | 默认 |
|---|---|---|
| `<pdf>` | PDF 路径（必填，含空格/中文用引号） | — |
| `--pages SPEC` | 页码范围：`1-5`、`1,3,7-9`、`4`、`2-`；页码从 1 开始 | 全部页 |
| `--md` | 输出 Markdown；`pymupdf4llm` 可用时语义化，否则原文 fenced code block | 关 |
| `--json OUT` | 另存 `{pages:[{n,text}], meta}`，UTF-8 | 不写 |
| `--images OUTDIR` | 所选页导出 `page_001.png`（150 DPI） | 不导出 |
| `--max-chars N` | 每页最多输出 N 字符（0=不限）；超出追加 `...[已截断 X 字符，原长 Y 字符]` | 0 |
| `-h/--help` | 用法 | — |

输出位置约定：**正文 → stdout**（便于管道/模型直接读），**提示/警告/完成统计 → stderr**。
退出码：`0` 成功；`1` 提取失败（损坏/异常）；`2` 用法或文件错误（不存在、页码越界、加密）。

## 5. 输出格式约定

### 5.1 纯文本 / Markdown（stdout）

```
===== PAGE 1 =====
<第 1 页文本>
===== PAGE 2 =====
<第 2 页文本>
```

- 页分隔符固定为 `===== PAGE n =====`，**保留它**：后续分块总结、引用页码都靠它。
- 空页/无文本层页会输出 `[本页无可提取文本，可能是图片/扫描页]`，不要当成正文。
- `--md` 时页分隔符不变；内容为 Markdown（或降级为 ```text 代码块）。

### 5.2 JSON

```json
{
  "pages": [
    {"n": 1, "text": "西南交通大学 ..."},
    {"n": 2, "text": "..."}
  ],
  "meta": {
    "file": "D:\\...\\x.pdf", "file_name": "x.pdf", "size_bytes": 517656,
    "page_count": 7, "selected_pages": [1, 2],
    "format": "text", "md_engine": "", "text_layer": "yes", "total_chars": 1248,
    "max_chars": 0, "images": [], "images_dpi": null,
    "title": "...", "author": "...", "subject": "...", "creator": "...", "producer": "...",
    "pymupdf_module": "pymupdf", "pymupdf_version": ["2.1", "1.28.6", null]
  }
}
```

`meta.text_layer == "no_or_sparse"` 说明可能是扫描件；`meta.images` 列出导出的 PNG 路径。

### 5.3 页面图片

`--images DIR` 生成 `DIR\page_001.png`、`page_002.png`…（150 DPI，命名补零，页号与 `--pages` 对应）。
用于查看版式、波形截图、手写记录；需要文字时再 OCR。

## 6. 分页策略（先判断，再决定读多少）

1. **第一步只读元数据 + 前 2 页**：`--pages 1-2`（或 `--pages 1`）。
   看 `title/author` 与首页内容，判断是「实验指导书 / 预习报告 / 实验记录 / 论文」。
2. **短文档（≤10 页）**：整本提取，配 `--max-chars 8000` 防止单页过长。
3. **长文档（>10 页）**：按 5~10 页一块提取（`--pages 1-10`、`11-20`…），每块单独总结，
   最后合并；不要一次 `cat` 几十页。
4. **报告类 PDF 的读法**：先读「实验要求 / 引脚分配 / 常数计算 / 代码 / 仿真波形说明」，
   封面、页脚、模板说明可跳过；引用结论时写清「第 n 页」。
5. **扫描件**：脚本会警告 `text_layer=no_or_sparse`；先用 `--images` 导出页面，
   再走 OCR（PaddleOCR/Tesseract）；平台暂无 OCR 时明确告知用户「这是扫描件，需要 OCR 或截图」。
6. **只需要某几页**时优先精确 `--pages`，不要整本提取后再截断（省时间省 token）。

## 7. 长文分块总结流程（推荐给 TUI Agent）

```
① 探测：--pages 1-2 --json meta.json
② 分块：按 5~10 页一块，--json chunk_N.json（meta.selected_pages 记录页范围）
③ 提炼：每块输出「本块要点 + 关键数字 + 来源页码」
④ 合并：把所有块的要点汇总成结构化摘要（要求/端口/引脚/常数/步骤/坑）
⑤ 复核：涉及数字/引脚/学号的结论回原文页核对（PDF 提取可能丢表格列）
```

注意事项：

- 只把**当前块**的文本传给模型，块间用「之前摘要」衔接，避免重复消耗上下文。
- 表格类内容（引脚表、段码表）逐行读，列之间可能只剩空格；先按页截图核对再下结论。
- 同一份 PDF 多次提取时复用 `--json` 文件，不要重复解析大文件。
- 长文 `--max-chars` 只截输出，不改变 `meta.total_chars`；判断是否被截断看 `max_chars` 与文本尾部标记。

## 8. 实测记录（本机真实 PDF）

测试对象：`D:\design\mywork\lab\demo\code3\W4C4_2025000000_exp3_pr.pdf`
（7 页，517,656 字节，作者 张三，title「数字电子技术实验3 汽车流动转向灯电路设计 预习报告」）。

### 8.1 纯文本（`--pages 1-2`）

```powershell
python $PY $PDF --pages 1-2
```

stdout 片段（节选）：

```
===== PAGE 1 =====
西南交通大学                                        数字电子技术实验
第   页/共   页
实验名称
汽车流动转向灯电路设计
姓    名
张三
...
本实验采用 Verilog 层次化设计方法：顶层模块 W4C4_2025000000_exp3
内例化 7 进制计数器和译码器两个子模块。计数器在 clk 上升沿、en=1 时使
Q 加 1，Q 在 0～6 之间循环；译码器把 Q 译成 7 位 codeout，驱动
LED16～LED10，形成图 2 所示的流动灯效。
...
===== PAGE 2 =====
西南交通大学                                           数字电子技术实验（附页）
...
代码 2：译码器模块 W4C4_2025000000_exp1.v（Q 译成 7 位灯效码）
```

stderr：`完成：W4C4_2025000000_exp3_pr.pdf 共 7 页，输出 2 页，1248 字符`
退出码 0。

### 8.2 JSON（`--pages 1-2 --json`）

```powershell
python $PY $PDF --pages 1-2 --json .\pdf_pages.json
```

结果：`pages` 2 条、`meta.page_count=7`、`meta.total_chars=1248`、
`meta.text_layer="yes"`、`meta.pymupdf_version=["2.1","1.28.6",null]`；
中文正常（UTF-8），页内换行保留。

### 8.3 Markdown 降级（`--pages 2 --md`）

```powershell
python $PY $PDF --pages 2 --md --max-chars 300
```

stdout 片段（原样输出，页内是 text 代码块标记，这里缩进展示）：

    ===== PAGE 2 =====
    ```text
    西南交通大学                                           数字电子技术实验（附页）
    第   页/共   页
    2、电路设计代码
    代码 1：顶层模块 W4C4_2025000000_exp3.v（7 进制计数器 + 译码器例化）
    代码 2：译码器模块 W4C4_2025000000_exp1.v（Q 译成 7 位灯效码）
    ```

stderr：`提示：pymupdf4llm 不可用，--md 降级为原文 text 代码块...`（本机缺 tabulate/onnxruntime）。

### 8.4 页面 PNG（`--pages 1 --images`）

```powershell
python $PY $PDF --pages 1 --images .\pages_png
```

结果：生成 `pages_png\page_001.png`（约 256 KB，150 DPI），可用于查看封面/版式/图表。

### 8.5 错误处理实测

| 命令 | 结果 |
|---|---|
| `python $PY D:\no_such_file.pdf` | stderr `错误：找不到 PDF 文件：D:\no_such_file.pdf`，退出码 2 |
| `python $PY $PDF --pages 99` | stderr `错误：页码超出范围：'99'（本文档共 7 页，页码从 1 开始）`，退出码 2 |
| 扫描件模拟（纯图片 PDF） | stdout `[本页无可提取文本，可能是图片/扫描页]` + stderr 扫描件警告；`--images` 仍能导出 PNG |

## 9. 已知坑与规避

1. **PowerShell 的 `>` 重定向可能是 UTF-16LE**：要保存 stdout 请用 `--json`（脚本直接写 UTF-8），
   或 `python ... | Out-File -Encoding utf8 out.txt`；否则读文件工具会报 binary。
2. **含中文/空格的路径必须加引号**；脚本内部用 `pathlib`，支持 Windows 反斜杠。
3. **`--max-chars` 是每页截断**，不是总量；长文要分块，不要靠调大 N 硬塞。
4. **多栏排版/表格**：PyMuPDF 按阅读顺序输出行，表格可能变成「每列一行」；引脚表、段码表务必回原页核对。
5. **扫描件没有文本层**：不会报错，但只能导出图片；`meta.text_layer` 与 stderr 警告会提示。
6. **加密 PDF**：直接报「需要密码」退出码 2；不要反复重试。
7. **超大 PDF**：`--images` 会按 150 DPI 生成较大 PNG，只导出需要的页；解析大文件可用 `--pages` 限页。
8. **编码**：脚本把 stdout/stderr 重配为 UTF-8；平台侧读取请按 UTF-8 解码（`text=True, encoding="utf-8"`）。
9. **PDF 文本顺序**：页眉页脚、图注会混在正文中；摘要时按「页 + 上下文」判断，不要盲目拼接。
