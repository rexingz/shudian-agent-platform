# EDA 自动化模块（`tools/eda`）

给「数电 TUI Agent 平台」用的 EDA 工具封装：**Quartus 全编译查错**、**ModelSim 批处理仿真**、
**VCD → PNG 数字波形渲染**。平台直接 `import` 即可，命令行自检一行跑通。

- 代码：`tools/eda/__init__.py`（实现 + 纯 Python VCD 解析器）
- 自检：`tools/eda/selftest.py`
- 本文档：`docs/eda.md`

已在 demo 工程 `code3`（层次化 3 位计数器 + 7 段译码）与 `code7`（按键消抖 + 十进制可逆计数器）
上实测通过，产物路径见下文「实测结果」。

---

## 1. 环境事实（本机实测）

| 工具 | 路径 | 版本 | 说明 |
|---|---|---|---|
| Quartus Prime Shell | `D:\quartus\quartus\bin64\quartus_sh.exe` | 18.1.0 Build 625 Lite Edition | 另有 `quartus_map/fit/asm.exe` |
| ModelSim | `D:\quartus\modelsim_ase\win32aloem\{vsim,vlog,vlib,vmap}.exe` | 10.5b ALTERA **Starter** Edition | 需 `D:\quartus\modelsim_ase\modelsim.ini` |
| Python | `python` | 3.12.10 | 无需第三方 VCD 库 |
| matplotlib | 已安装 | 3.10.8 | 有 `Microsoft YaHei` / `SimHei`，中文标题可正常渲染（无 CJK 字体时自动降级为 ASCII 标题） |
| numpy | 已安装 | 2.4.1 | 渲染未依赖 |

demo 工程（只读参考）：`D:\design\mywork\lab\demo\code1 … code7`，`code3` 的 testbench 为
`W4C4_2025000000_exp3_test.v`，`code7` 为 `W4C4_2025000000_exp7_test.v`。

---

## 2. 快速开始

在项目根目录（`数电agent平台/`）执行：

```bash
python tools/eda/selftest.py             # 仿真 + 出波形图，约 6 s
python tools/eda/selftest.py --quartus   # 额外跑一次 Quartus 全编译，约 22 s
```

在 Python 中：

```python
from tools.eda import env_report, quartus_compile, modelsim_sim, vlog_check, render_waveform

print(env_report())
# {'quartus': {'bin': 'D:\\quartus\\quartus\\bin64', 'exe': '...\\quartus_sh.exe',
#              'version': '18.1.0', ...},
#  'modelsim': {'bin': 'D:\\quartus\\modelsim_ase\\win32aloem', 'version': '10.5b',
#               'edition': 'Starter', ...},
#  'ok': True}

# 1) Quartus 全编译 + 错误解析（project_dir 里要有 .qpf）
r = quartus_compile(r"workspace\projects\exp3")
print(r["ok"], r["errors"], r["warnings"], r["output_dir"], r["artifacts"].get("sof"))

# 快速语法检查（只跑 Analysis & Synthesis，约 9 s，不全编译）
r = quartus_compile(r"workspace\projects\exp3", flow="map")
print(r["ok"], r["errors"])

# 2) ModelSim 仿真（srcs 含 testbench；top 用 testbench 模块名）
r = modelsim_sim(
    srcs=[r"exp3\W4C4_2025000000_exp3.v", r"exp3\W4C4_2025000000_exp3_1.v",
          r"exp3\W4C4_2025000000_exp3_2.v", r"exp3\W4C4_2025000000_exp3_test.v"],
    top="W4C4_2025000000_exp3_test",
    project_dir=r"exp3",
    run_time="1 ms",
)
print(r["ok"], r["vcd"], r["wlf"], r["test_passed"], r["errors"])

# 3) 波形渲染（signals=None 自动选 testbench 顶层信号；也可显式指定）
r = render_waveform(r["vcd"], r"exp3\wave.png",
                    signals=["clk", "en", "Q", "codeout"],
                    title="exp3: 3位计数器 + 7段译码")
print(r["ok"], r["png"], r["signals"])
```

### 与平台 `deai.eda` 的对接

平台 `deai/eda.py` 会延迟加载本模块（`import eda`，`tools/` 在 `sys.path` 中），并转发
`quartus_compile(..., flow=...)`、`modelsim_sim(..., wave_signals=...)`、
`render_waveform(...)`。本模块已支持这些可选参数（`flow` 快检、`top` 可空自动推断、
`wave_signals` 指定信号），实测：

```python
from deai import eda
assert eda.available() is True
print(eda.env_report()["ok"])       # True
```

---

## 3. 接口签名与返回字段

### `env_report() -> dict`

```python
{"quartus":  {"bin": <bin64 目录|None>, "bin_dir": ..., "exe": <quartus_sh.exe|None>,
              "version": "18.1.0"|None, "quartus_sh": ..., "quartus_map": ...,
              "quartus_fit": ..., "quartus_asm": ...},
 "modelsim": {"bin": <win32aloem 目录|None>, "bin_dir": ..., "exe": <vsim.exe|None>,
              "version": "10.5b"|None, "edition": "Starter"|None,
              "vsim": ..., "vlog": ..., "vlib": ..., "vmap": ..., "vcom": ...,
              "ini": <modelsim.ini|None>},
 "ok": bool}
```

约定：`bin`/`bin_dir` 是**工具目录**（bin 的自然含义），可执行文件路径在 `exe` 与各 `*_sh` /
`*sim` 等键里。`ok` 仅表示两个工具的可执行文件都找到了（版本探测失败不置 False）。
结果有进程内缓存。

### `quartus_compile(project_dir, top=None, timeout=600, flow="compile") -> dict`

用 `quartus_sh --flow <flow> <project>.qpf` 跑 Quartus 流程。默认 `flow="compile"`
= **Analysis&Synthesis + Fitter + Assembler + Timing Analyzer** 全流程；平台做快速语法检查时
可传 `flow="map"`（只跑 Analysis & Synthesis，实测 code3 约 9 s，仍是 scratch 拷贝口径）。
解析 log 里的 `Error/Warning/Critical Warning (码): ...`，把 `output_files/` 拷回项目目录。

```python
{"ok": bool, "log": str,
 "errors":   [{"file": str|None, "line": int|None, "message": str,
               "code": str|None, "severity": "Error"}],
 "warnings": [同上, severity "Warning"/"Critical Warning"],
 "output_dir": str, "project": str, "flow": str,   # project = .qpf 文件名（不含扩展名）
 "log_path": str,                                  # <project_dir>/_quartus_compile.log
 "artifacts": {"sof":..., "pof":..., "map_report":..., "fit_report":...,
               "asm_report":..., "sta_report":..., "flow_report":...},
 "elapsed": float, "work_dir": str}
```

- `ok = (退出码 0 且 errors 为空)`。Quartus 返回非 0 时会附带 `[quartus_sh exited with code N]`。
- `file/line` 从消息里的 `at file.v(N)` / `File: ... Line: N` 提取，并归一化为**相对
  project_dir 的路径**；无法定位时 `file=None`。
- 多条重复消息按 `(file,line,message)` 去重，所以 `len(warnings)` 会小于 Quartus 汇总里的
  warning 次数（code3 实测 11 次 → 5 条唯一 warning）。
- `top` 可选：仅在本次编译前临时改写 `.qsf` 的 `TOP_LEVEL_ENTITY`，编译后恢复原文件。
- 实编译输出（`.sofm/.sof`、报告等）在 `<project_dir>/output_files/`。

### `modelsim_sim(srcs, top, project_dir, run_time="1 ms", timeout=300, wave_signals=None) -> dict`

流程：`vlib work` → `vmap work work` → `vlog -work work +incdir+. <srcs...>` →
`vsim -c -nowlfdeleteonquit -wlf <top>.wlf -do "vcd file wave.vcd; vcd add ...; log ...;
run <run_time>; vcd flush; quit -f" work.<top>`。

```python
{"ok": bool, "log": str,
 "errors":   [{"file","line","message","severity"}], "warnings": [...],
 "vcd": <project_dir/wave.vcd|None>,
 "wlf": <project_dir/<top>.wlf|None>,
 "transcript": str,                  # transcript 全文
 "transcript_path": <project_dir/transcript|None>,
 "test_passed": True|False|None,     # 解析 testbench 打印的 TEST PASSED / TEST FAILED
 "finished": bool,                   # 日志里出现 `** Note: $finish`
 "elapsed": float, "sim_dir": str, "top": str}
```

- `top`：testbench 模块名（可带 `work.` 前缀）。传空/`None` 时自动扫描 `srcs` 里的
  `module` 声明，优先选 `*_test` / `*_tb` / `*test` 结尾的模块并回填，返回里带
  `top_guessed=True`（平台工具参数 `top` 是可选时很实用）。
- `run_time`：`"1 ms"`、`"200 ns"`、`"250 ms"` 之类的 Verilog 时间，或 `"all"`（跑到 `$finish`）。
  **注意**：过小的 `run_time` 会在 testbench 结束前停止，仿真本身仍 ok，但测试没跑完；
  code7 的 demo testbench 需要约 178 ms，所以自检用 `"250 ms"` / 或 `run_time="all"`。
- testbench 打印 `TEST FAILED` 时 `ok=False, test_passed=False`（便于 Agent 循环修正）。
- `vlog` 编译失败时不会启动 `vsim`，`errors` 里给出 `file(line)` 定位。
- `wave_signals` 可选：只记录/渲染指定信号（名字可用 `Q`、`uut.state` 或完整层次路径；
  自动补全为 `/top/...`）。`None` = `vcd add -r /top/*` 记录 testbench 顶层及其子层全部信号。
- 产物直接落在 `project_dir`：`wave.vcd`、`<top>.wlf`、`transcript`、`_sim.do`。
- 没有 `$dumpfile` 的 testbench 也能出 VCD：模块通过 `vcd file/add` 让 vsim 主动 dump。

### `vlog_check(srcs, project_dir=None, timeout=120) -> dict`

只跑 ModelSim `vlib work` + `vlog -work work`（**不仿真**），用于 `/check` 的语法检查。
源文件会复制到短 ASCII 临时目录（不修改调用方工程；非 ASCII 源名会映射回原名），返回：

```python
{"ok": True, "log": "...", "errors": [{"file", "line", "message", "severity"}],
 "warnings": [...], "elapsed": 0.6, "tool": "modelsim-vlog",
 "source_map": {"staged_name": "original_name"}}
```

- 只编译不仿真：不生成 VCD/WLF/transcript，不占用仿真时间；
- 临时目录不可写时回退到工程最近 ASCII 祖先下的 `.eda_work/vlog/`；
- 平台封装：`deai.eda.vlog_check(files, project_dir=None, timeout=120)`。

### `render_waveform(vcd_path, out_png, signals=None, title="") -> dict`

纯 Python 解析 VCD（自写解析器，不依赖第三方库），matplotlib Agg 画方波阶梯图。

```python
{"ok": bool, "png": str, "signals": [完整信号名...], "error": str|None,
 "timescale": "ps", "duration": <秒>, "elapsed": float, "size": <PNG 字节数>}
```

- 解析 `$timescale`（ModelSim 输出常见的 `1ps`），时间轴自动选 `s/ms/us/ns/ps` 单位。
- `$scope/$var` 层次路径完整保留；**bit-blasted 端口**（VCD 里拆成 `Q [3] Q [2] Q [1] Q [0]`
  的 4 个 1 位变量）会被重新合并成 `Q [3:0]` 一条多 bit 总线。
- 多 bit 信号在每段上方标注十六进制值；`x/z` 段画 0.5 电平并标灰/标 `x`；未知段淡红底。
- `signals=None` 自动选 VCD 顶层 testbench 作用域的信号，并过滤 `MS/errors/rises/falls/t_*`
  之类的 testbench 统计变量（避免计数器/消抖波形图被 tb 内部变量淹没）。
- `signals=["clk","Q","uut.state"]` 显式指定：支持完整名、点分层级后缀、斜杠路径或短名。
- 标题含中文时优先用 `Microsoft YaHei`（本机已装）；找不到 CJK 字体时自动去除非 ASCII 字符，
  不会出现方块乱码。PNG 用 dpi=150 保存，测试图约 50–70 KB（要求 >20 KB）。

---

## 4. 自检脚本 `selftest.py`

```bash
cd 数电agent平台
python tools/eda/selftest.py            # code3 / code7 / code7 counter 三组仿真+出图
python tools/eda/selftest.py --quartus  # 再加 code3 的 Quartus 全编译
python tools/eda/selftest.py --keep     # 保留工作目录（默认其实也保留，便于查看）
```

它做的事：把 `D:\design\mywork\lab\demo\code{3,7}` 的源码/QSF/QPF 复制到
`workspace/eda_selftest/<case>/` → 仿真 → 渲染 PNG → 校验「PNG 存在且 ≥ 20 KB」→ 打印
PASS/FAIL 与全部产物绝对路径；`--quartus` 时对 code3 副本做全编译并校验 errors=0、`.sof`
与 `output_files`。退出码 0 = 全过。

补充说明：demo 的 code7 testbench **只测按键消抖、从不复位计数器**，所以顶层 `Q/CO`
在仿真里一直是 `X`（这是设计+激励的真实结果，不是仿真失败）。因此 selftest 额外内嵌了一个
只针对 `W4C4_2025000000_exp7_counter` 的小 testbench（复位 → 加计数到 10 → 减计数 → 同步置数），
生成 `counter_wave.png` 展示十进制可逆计数行为。

---

## 5. 实测结果（本机，2026-12-07）

`python tools/eda/selftest.py --quartus` 总耗时 21.7 s，全部 PASS。

| 用例 | 结果 | 耗时 | 产物（绝对路径前缀 `C:\Users\user\Documents\deepseek-harness\default-workspace\数电agent平台\workspace\eda_selftest\`） |
|---|---|---|---|
| code3 仿真 | ok, 0 errors | 1.3–1.5 s | `code3\wave.vcd`（2726 B，1ps 精度，240 ns）、`code3\W4C4_2025000000_exp3_test.wlf`（57344 B） |
| code3 波形 | ok | 0.5 s | `code3\wave_code3.png`（57389 B）、自动选信号 `code3\wave_code3_auto.png`（51451 B） |
| code7 仿真 | ok, tb `TEST PASSED`（10 项 check 全 PASS） | 1.2–1.6 s | `code7\wave.vcd`（13300 B，178.2 ms）、`code7\W4C4_2025000000_exp7_test.wlf`（57344 B） |
| code7 波形（消抖 FSM、`uut.state/uut.cnt`） | ok | 0.2 s | `code7\wave_code7.png`（58995 B） |
| code7 counter 补充 testbench | ok, Q: 3→10→1 加计数、1→10 减计数、load→1 | 1.2 s | `code7_counter\wave.vcd`（3436 B）、`counter_wave.png`（68643 B） |
| code3 Quartus 全编译 | ok, **0 errors**, 11 warning 次（去重后 5 条唯一） | 16.5 s（含拷贝） | `code3\_quartus_compile.log`（16990 B）、`code3\output_files\W4C4_2025000000_exp3.sof`（358743 B）及 map/fit/asm/sta 报告 |
| code3 Quartus `flow="map"` 快速检查 | ok, 0 errors, 1 warning | 9.3 s（含拷贝） | 同目录 `_quartus_compile.log` + `*.map.rpt` |

Quartus 的 11 次 warning 典型内容（不影响 ok）：
`Warning (18236) 未设置并行处理器数`、`Warning (292013) LogicLock 需订阅 license`、
`Warning (15714) 部分引脚未分配`、`Critical Warning (332012) 缺少 .sdc`、
`Critical Warning (332148) 时序不满足`。

错误路径实测（人为制造语法错误 `assign b = a + ;`）：
- ModelSim：`ok=False`，`errors=[{file:"bad_module.v", line:2, message:"(vlog-13069) ...syntax error..."}]`，
  不再启动 vsim。
- Quartus：`ok=False`，`errors=[{file:"bad_module.v", line:2, code:"10170",
  message:"Verilog HDL syntax error at bad_module.v(2) near text: \";\"..."}]`，
  `elapsed≈8.5 s`。

---

## 6. 已知限制 / 坑（重要）

1. **中文路径是这两个 EDA 工具的硬伤（已实测）**
   - ModelSim：在 `...\数电agent平台\...` 下直接 `vlog` 报
     `init_dbinfo() DATABASE ERROR: (sqlite3_open ... unable to open database file)` /
     `** Fatal: (vlog-9) Problem while writing token file`。
   - Quartus：`ERROR: Can't create project: ... Specify a legal project name.` /
     `Error (23031): Evaluation of Tcl script ... unsuccessful`（`quartus_sh -t` 实测
     `pwd` 都会变成 `/_eda_alias/...` 这种丢盘符的路径；junction 别名对 Quartus 无效）。
   - **模块的处理**：只要 `project_dir` 的绝对路径含非 ASCII 字符，就自动把工程**复制**到
     最近的纯 ASCII 祖先目录下 `<ascii-ancestor>/.eda_work/<tool>/<name>_<hash>/`，在那里跑
     工具，结束后把产物拷回 `project_dir`（`wave.vcd`/`*.wlf`/`transcript`/`output_files`/
     `_quartus_compile.log`），并删除暂存目录。本机的 ASCII 根是
     `C:\Users\user\Documents\deepseek-harness\default-workspace`，即暂存区为
     `default-workspace\.eda_work\`（在工作区内，不在 D 盘）。
   - 想要复现「直接跑 exe 会失败」的现象可在临时目录里手动执行；正常用模块即可。
   - 调试时可设环境变量 `EDA_KEEP_WORK=1` 保留暂存目录。
2. **`modelsim.ini` 只读属性**：从安装目录复制来的 `modelsim.ini` 带 ReadOnly 属性，
   `vmap` 会报 `(vmap-20) Cannot access for writing file "modelsim.ini"`。模块复制时用
   `copyfile` 并显式清掉只读位。
3. **`run_time` 要够大**：`vsim ... run 1 ms` 对 code7（需要 ~178 ms）会提前停，仿真 ok
   但测试没跑完。要么传 `run_time="250 ms"`/`"all"`，要么看 `finished`/`test_passed` 字段。
   `run -all` 遇到 testbench `$finish` 时 batch vsim 会直接结束，属于正常行为。
4. **VCD 时间精度**：`timescale 1ns/1ps` 的 testbench 会让 ModelSim 输出 `$timescale 1ps`，
   波形时间要按 `$timescale` 换算（模块已做，`duration` 单位是秒）。
5. **bit-blasted 端口**：ModelSim 对 testbench 顶层输出端口常拆成单 bit `$var`（`Q [2]`、
   `Q [1]`…），渲染器会按同名前缀合并成多 bit 总线；如果只想要单 bit 就显式指定 `signals`。
6. **code7 原 tb 不复位计数器**：顶层 `Q/CO` 全程为 `X`，不是工具问题；用显式 `signals`
   选 `clk/sw/clk_out/uut.state/uut.cnt`，或参考 selftest 里的补充 testbench。
7. **Quartus 全编译较慢**：小工程 ~16–36 s（含拷贝/首次编译），大工程用默认 `timeout=600`；
   超时会被 `taskkill /T` 干掉并返回 `ok=False` + `[TIMEOUT]` 日志。
8. **所有文件写入限制在会话工作区内**：暂存目录也在工作区内（ASCII 根下 `.eda_work`）；
   D 盘只读，`project_dir` 必须是工作区内的工程副本，否则工具写不进 `output_files`/`work`。

---

## 7. 文件清单

```
tools/eda/__init__.py     # env_report / quartus_compile / modelsim_sim / vlog_check / render_waveform
                          # + parse_vcd（导出，便于测试/二次开发）
tools/eda/selftest.py     # 一键自检（--quartus / --keep / --demo-root）
tools/eda/__pycache__/    # 运行时生成，可忽略
docs/eda.md               # 本文档
```
