---
name: verilog-codegen
description: 当用户给出数字电子技术实验要求（端口/功能/引脚/命名），需要生成或修改可在 Quartus 18.1 + ModelSim 中编译、仿真、下载的 Verilog 工程时使用；覆盖组合译码/数据选择器、层次化顶层、可逆计数器、可控分频器、数码管动态扫描、按键消抖 FSM、外星萤火虫（脉冲同步/边沿检测/定宽与多脉冲序列），以及配套 testbench、.qsf 引脚与提交前自检。
---

# Verilog 实验代码生成（数电 TUI Agent）

本技能把「实验要求文档 / 老师口头要求 / 一段不完整代码」转成一套**能直接编译仿真**的
Verilog 工程：RTL + testbench + 引脚约束（.qsf）+ sim.do/wave.do。内容蒸馏自
`D:\design\mywork\lab\demo\code1..code8` 八个真实 Quartus 工程与实验报告，
与通用教科书教程不同之处都标了「本课程约定」。

## 0. 何时用、先要什么

用户出现下列任意一种请求时加载本技能：

- 「按这个实验要求写 Verilog / 写顶层 / 写 testbench / 分配引脚」；
- 「这段代码编译报错 / 仿真不出波形 / 显示乱码 / 分频频率不对」；
- 「Quartus 工程怎么命名、W4C4 是什么、子模块怎么编号」；
- 「实现外星萤火虫 / 检测上升沿产生定宽脉冲 / 双脉冲三脉冲序列」。

开工前必须拿到（缺一项就问或从上下文推断并显式声明假设）：

| 信息 | 例子 | 备注 |
|---|---|---|
| 实验序号 N、周次/讲次 | exp5、W4C4 | 决定文件名前缀 |
| 学号（10 位） | 2025000000 | 决定十进制常数（分频、学号显示） |
| 顶层端口表 | clk_in/sel/clk_out | 方向、位宽、有效电平 |
| 功能语义 | sel=0→2497Hz，sel=1→497Hz | 边界、初值、循环范围 |
| 时钟来源/频率 | CLK0=PIN_88≈1~2Hz、CLK1=PIN_89、25MHz、6MHz | 决定分频常数与仿真时长 |
| 引脚锁定表 | en→SW1(PIN_31)、f0→ECLK(PIN_23) | 见 `references/projects.md` 各实验 |
| 提交命名规则 | `W4C4_<学号>_exp<N>.v` | 见 §2 |

输出目录约定：RTL、testbench 放同一工程目录；禁止写 D 盘原始 demo（只读）。

## 1. 读要求 → 拆端口与时序（先纸面，后代码）

### 1.1 抽端口表

逐条把要求转成表格再动手，避免漏信号：

```
信号名 | 方向 | 位宽 | 有效电平/编码 | 连接对象(引脚/模块)
clk    | in   | 1    | 上升沿         | CLK0 PIN_88
Q      | out  | [3:0]| 1..10 循环     | LED3..LED0
```

### 1.2 判断组合还是时序

| 要求里的关键词 | 电路类型 | 写法 |
|---|---|---|
| 译码、编码、选择、比较、显示段码 | 组合 | `always @(*)` + `case`，阻塞赋值 `=` |
| 计数、分频、扫描、状态、消抖、移位 | 时序 | `always @(posedge clk ...)`，非阻塞 `<=` |
| 「异步清零」 | 时序 + 异步复位 | `always @(posedge clk or negedge clr)`；低有效写 `if(!clr)`，高有效写 `if(clr)` |
| 「同步置数/同步使能」 | 同步控制 | 放在 `posedge clk` 块内、复位条件之后 |
| 「任意时刻只有一位亮」「占空比 70%」 | 时序 + 组合输出 | 计数器定相位/周期，比较或 case 定输出 |
| 「按键抖动 1~30ms、持续稳定 30ms」 | 有限状态机 | 两段式 FSM + 稳定计数器（见 §4.5） |
| 「检测到上升沿产生固定宽度脉冲」「同频同相」「双脉冲/三脉冲序列」 | 同步 + 边沿检测 + 计数比较 | 两级同步 + 上升沿检测 + 定宽计数（见 §4.7 / §P12） |

判断口诀：**输出只由当前输入决定 → 组合；输出与历史状态有关 → 时序。**
拿不准时问自己「需要时钟沿吗」，需要就一定有时序 always 块。

### 1.3 时钟与时间预算（决定仿真跑多久）

- 仿真时长 ≥ 3 个完整输出周期。分频/扫描类先算：`T_out = N × T_clk`。
  例：25MHz、N=10012 → T=400.48µs，测 3 个周期需 ≥1.2ms（demo 跑 5.3ms 覆盖两种 sel）。
- 低频时钟（1~2Hz）在 RTL 仿真里太慢：用 testbench 内可改变量做**分段仿真**
  （先 1MHz 看相位，再切 1Hz 看逐位），或直接给一个 1kHz 等效时钟。
- 脉冲/脉宽类（exp8）：先按系统时钟把时间换算成周期数再写计数器：
  **6MHz → 0.1ms = 600 个周期、0.3ms = 1800 个周期、0.5ms = 3000 个周期**；
  f0 取 1kHz（周期 1ms、高电平 0.3ms）时，每个阶段仿真 ≥ 3 个 f0 周期（≥3ms），
  6 个阶段总时长约 18ms（demo 的 testbench 即如此）。

## 2. 命名与文件结构（本课程硬约定）

```
W4C4_2025000000_exp5.v        顶层/单模块，模块名 = 文件名 = TOP_LEVEL_ENTITY
W4C4_2025000000_exp5_1.v      第 1 个子模块（模块名同名）
W4C4_2025000000_exp5_2.v      第 2 个子模块
W4C4_2025000000_exp5_test.v   testbench，模块名 = 设计名 + _test
W4C4_2025000000_exp5.qpf/.qsf Quartus 工程/引脚约束
sim.do / wave_view.do         ModelSim 批处理 / 波形查看脚本
```

- `W4C4` = 周 4 第 4 讲（W<周>C<讲>），`2025000000` = 10 位学号，`expN` = 第 N 个实验；
  不要写成 `W4C4_exp5_2025000000` 或 `exp5`。
- 层次化实验（exp3/exp6/exp7/exp8）**必须**拆子文件：子模块单独 `.v`、单独 module，
  顶层只做例化和连线；子模块顺序编号 `_1/_2/_3`，在 qsf 里**子模块在前、顶层在后**。
  exp8：`_1` = 信虫（f0→f1），`_2` = 哨虫（f1/p/sta→f2）。
- testbench 顶层无端口；例化名统一 `uut`（或 `u_xxx`），qsf 中**不要**把 `_test.v` 加入综合
  （演示工程有把 testbench 写进 qsf 的情况，虽 0 error 但不规范；交付前建议剔除）。
- 端口一行一个，注释写清「接什么、什么极性」。

## 3. 选模板（详见 `references/patterns.md`）

| 实验类型 | 选用的模板 | 关键点 |
|---|---|---|
| 七段译码（exp1/exp6 子模块） | §P2 组合 case 译码器 | 段码位序、共阴/共阳、`default` 全灭 |
| 2 选 1 / 4 选 1 数据选择器（exp2/exp6） | §P3 组合 MUX | 敏感表 `@(*)`；`sel` 位宽 = log2(路数) |
| 计数器 + 译码器层次化（exp3） | §P1 顶层例化 + §P4 计数器 | 子模块端口名与顶层连线一致 |
| 十进制可逆计数器（exp4/exp7） | §P4 时序计数器 | clr 异步低有效、load/en 同步、CO 边界 |
| 可控分频（exp5） | §P5 分频器 | N=round(f_in/f_out)、TH=round(0.7N)、位宽足够 |
| 动态扫描显示（exp6） | §P6 扫描显示 | 模 3 计数、one-hot 位选、单译码器 + MUX |
| 按键消抖 FSM（exp7） | §P7 两段式 FSM | 1ms 采样、计满 30、摩尔输出 |
| 外星萤火虫（exp8） | §P12 边沿检测 + 定宽/多脉冲 | 两级同步、上升沿检测、0.3ms=1800、0.1ms=600 周期 |

当同一实验给多段代码（如 exp2 四段）时，**每段一个文件 + 一个 testbench**，
在 qsf 里全部 `VERILOG_FILE`，`TOP_LEVEL_ENTITY` 指向要综合的那一个（demo 指向 `_1`）。

## 4. 写可综合 RTL 的硬规则

### 4.1 位宽与常量

- 每个常量带位宽和进制：`4'd10`、`16'd10012`、`7'b0000111`；不要裸写 `10` 当总线常量。
- 先算最大值再定位宽：十进制 1..10 用 `[3:0]`；N=50302 需 16 位（`2^16=65536`）；
  计数 0..29 用 `[4:0]`。位宽不够会高位截断，Quartus 只给 warning 不报错。
- 常数用 `localparam`（`parameter` 也行），不要魔法数字散落在 always 里；
  同组常数命名统一 `N_SEL0/N_SEL1/TH_SEL0/TH_SEL1`。

### 4.2 组合 always

```verilog
always @(*) begin
    case (sel)
        2'd0: Y = data0;
        ...
        default: Y = 4'd0;   // 必写，防 latch
    endcase
end
```

- 敏感表用 `@(*)`（老代码 `@(din)` 也可，但新增一律 `@(*)`）；块内**阻塞赋值**。
- 每个分支赋同一组信号；漏赋值 → 综合出 latch（Quartus 报 Warning 171）。
- 输出在 always 里赋值 → 声明 `output reg`；纯 `assign` → `output wire`。

### 4.3 时序 always

```verilog
always @(posedge clk or negedge clr) begin
    if (!clr)          Q <= 4'd0;
    else if (!load)    Q <= 4'd1;
    else if (en)       Q <= next;
end
```

- 块内**非阻塞赋值 `<=`**；不要在同一 always 里混用 `=` 和 `<=`。
- 异步复位信号必须写进敏感表（`or negedge clr`）；同步复位不要写。
- 「保持」可以写 `Q <= Q;`，也可以省略 else 分支；显式写更符合本课程代码风格。
- 需要上电确定初值时，demo 用 `initial Q = 0;`（Quartus 可综合成寄存器初值，ModelSim 直接生效）。
  正式设计优先用复位；**仿真必需初值**时 initial 是好习惯。

### 4.4 进位/借位与边界

- CO 是纯组合：`assign CO = upd ? (Q == 4'd10) : (Q == 4'd1);`
- 可逆计数序列是 **1..10**，不是 0..9：`Q==10` 加→1；`Q==1` 减→10；
  `Q==0`（仅复位后）加→1、减→10；用 `if (Q==10 || Q==0)` 统一处理。
- 分频/计数器边界：计数范围 `0..N-1`，判 `Q == N-1` 归零，不是 `Q == N`；
  占空比 `Q < TH` 输出高，`TH = round(D*N)`（D=0.7 时 TH=7008@N=10012）。
  忘记 0 值会让分频比多 1、占空比偏 1 个计数。

### 4.5 FSM（按键消抖 exp7）

采用**两段式**（本课程示例 4.7 的格式，最稳）：

1. 一段 `always @(*)` 写 `next_state = ...`（`case(state)` 枚举全部状态 + `default`）；
2. 一段 `always @(posedge clk)` 写 `state <= next_state`，并更新稳定计数器；
3. 输出用 `assign` 直接由 state 译码（摩尔型），或第二段 `always @(*)` 译码。

- 输入先过两级同步 `sw_meta/sw_sync`（防亚稳态），FSM 只看 `sw_sync`。
- 稳定计数用「`next_state != state` 就清零，否则在观察状态自增」的写法，
  比在 case 里分散清零更不容易漏；计满 30（`cnt==5'd29`）才迁移。
- 计数阈值与采样时钟必须配套：1ms 采样 × 30 = 30ms > 最大抖动 30ms（临界，实测可过）。

### 4.6 顶层例化

```verilog
W4C4_2025000000_exp3_1 u_counter(.clk(clk), .en(en), .Q(Q));
W4C4_2025000000_exp3_2 u_decoder(.din(Q), .dout(codeout));
```

- 用**具名端口** `.port(sig)`，不要按位置连接；信号名与子模块端口名一致最省错。
- 子模块的 `output reg` 在顶层接 `wire`（顶层不赋值）；中间信号（Q、sel、Y、seg7）
  故意引出便于仿真观察和引脚锁定。
- 多驱动检查：同一 wire 只能一个 assign/一个输出端口驱动。

### 4.7 边沿检测 + 定宽/多脉冲（exp8 外星萤火虫）

**系统时钟 6MHz（T=166.67ns）→ 时间↔周期换算先算好：**

| 时间 | 6MHz 周期数 | 用途 |
|---|---|---|
| 0.1ms | 600 | f2a/f2b 每个脉冲宽度、脉冲间隔 |
| 0.3ms | 1800 | f1 固定高电平宽度；f2a 总长（高+低+高） |
| 0.5ms | 3000 | f2b 总长（高/低交替三段高，末段高到 3000 结束） |

**两级同步 + 上升沿检测（所有外部输入 f0/f1/p/sta 都要先同步）：**

```verilog
reg f0_t1, f0_t2;
always @(posedge clk) begin
    f0_t1 <= f0;        // 第一级
    f0_t2 <= f0_t1;     // 第二级；t1=上一拍, t2=上上拍
    // 上升沿：上一拍(t1)=1 且上上拍(t2)=0；下降沿：t1=0 且 t2=1
    if (f0_t2 == 1'b0 && f0_t1 == 1'b1) begin
        f1  <= 1'b1;    // 检测到 f0 上升沿 → 立刻拉高 f1
        cnt <= 11'd0;
    end else if (f1) begin
        if (cnt == 11'd1799) begin f1 <= 1'b0; cnt <= 11'd0; end
        else cnt <= cnt + 1'b1;
    end
end
```

**定宽脉冲要点：**
- f1 在 **f0 的每个上升沿重新触发**（retrigger），高电平固定 1800 个周期 = 0.3ms；
  f0 的占空比/周期怎么变都不影响 f1 脉宽（f0 0.5~1.2kHz、占空比 1%~40% 都适用）。
- 脉宽从「检测沿之后」开始计数：`cnt` 0..1799 共 1800 拍；判 `cnt==1799` 归零，
  不是 `==1800`，也不是 `==1799` 才拉高（差 1 拍 = 166.7ns）。
- 延迟：两级同步 + 状态更新 ≈ 3T_sys ≈ 0.5µs（f1 相对 f0 上升沿）；要求「同频同相」
  指同周期、上升沿对齐（允许 µs 级数字延迟），不要试图用组合逻辑直通。

**哨虫多脉冲序列（p/sta 同步后）：**
- `p==0`（不在边界）→ 变信虫：f2 跟随 f1（`f2 <= f1_t1`），不产生脉冲串；
- `p==1`：在 **f1 上升沿**启动脉冲串，用计数器分段比较输出：
  - `sta==0`（安全）→ 双脉冲 f2a：高 0.1ms + 低 0.1ms + 高 0.1ms（cnt 0..1799），
    高电平区间 `cnt < 600 || cnt >= 1200`；
  - `sta==1`（敌人来犯）→ 三脉冲 f2b：高/低交替，高电平区间
    `cnt < 600 || (cnt >= 1200 && cnt < 1800) || cnt >= 2400`（cnt 0..2999，共 0.5ms）；
  - 脉冲串运行期间忽略新的 f1 上升沿（`gen` 标志），结束后等下一个 f1 上升沿。
- 开关输入 p/sta 与 f1 一样先两级同步；`sta` 在脉冲串中途变化按当前值输出（demo 行为），
  若老师要求「沿启动时锁存 sta」需在启动时把 sta 存入锁存器——按题目措辞决定。
- 输出寄存器初值：f0_t1/f0_t2/f1/cnt/gen 等在 `initial` 里清 0，否则仿真开头是 x。

### 4.8 修改已有代码（按用户要求改工程）

当用户不是「从零生成」，而是对**已有工程**提修改要求（加端口/改极性/改常数/改行为）：
1. 先读当前工程的所有设计 `.v`、`_test.v`、`.qsf`（以及顶层端口表），列出**保持不变**的约束
   （模块名/端口名/引脚/命名规则）；只有用户明确要求才改接口；
2. 只重写受影响的文件，输出**完整文件**（`===FILE: 文件名=== … ===END===`），不要只给 diff；
3. 若端口/行为变化：同步更新 testbench（激励+期望）与 `.qsf` 引脚（新端口必须锁引脚）；
4. 改完必须重新编译 + 仿真 + 出波形；旧版工程由平台自动备份到 `workspace/projects/_archive/`；
5. 提醒用户改了哪些文件、哪些行为变化、验证结果。

## 5. 写 testbench（`_test.v`）

必备骨架（可直接抄 `references/patterns.md` §P8）：

1. `` `timescale 1ns / 1ps `` 第一行；
2. 时钟：`initial clk=0; always #5 clk=~clk;`（或按实验频率 `always #20`）；
3. 例化 `dut`，端口全接；
4. `initial` 给激励：先复位，再覆盖**全部分支与边界**（见下表）；
5. `$display` 打印关键节点 + 期望值比对；错误数 `errors` 统计，最后打印 PASS/FAIL；
6. 超时保护：`initial begin #<T>; $display("timeout"); $finish; end`；
7. 波形：`$dumpfile/$dumpvars` 或 `vsim -wlf`（见 §5.2）；
8. 用 `$finish` 正常结束，不要靠 GUI 停止。

### 5.1 激励覆盖表（按实验）

| 实验 | 必须覆盖 |
|---|---|
| exp1 译码 | 0~F 全部 16 个输入 + 非法输入看 default |
| exp2 MUX | SEL=0/1 × A/B=0/1 全 8 组；可加随机 `$random` |
| exp3 转向灯 | en=0 保持、en=1 连续 ≥2 轮 0→6→0 |
| exp4 计数器 | 异步 clr（计数中途拉低立即归 0）、同步 load、en 暂停、upd 切换、10→1 与 1→10 两个边界、CO 在 Q=10/Q=1 |
| exp5 分频 | sel=0 与 sel=1 各 ≥2 个完整周期；打印 clk_out 跳变时刻用于手算周期/占空比 |
| exp6 扫描 | 高频（如 1MHz）看 3 个相位轮换、seg one-hot；低频（1Hz）看逐位 |
| exp7 消抖 | 短脉冲（<30ms）被滤除、按下/松开的抖动串、输出只跳变 1 次、延迟 ≤40ms |
| exp8 萤火虫 | f0 高 0.3ms/0.5ms/0.1ms 三种；f1 脉宽恒 0.3ms 且跟随 f0 上升沿；p=0 时 f2 跟随 f1；p=1 时 sta=0 双脉冲（高/低/高各 0.1ms）、sta=1 三脉冲（高/低/高/低/高）；p/sta 切换后再测 |

### 5.2 波形导出

- 批处理：`vsim -c -do sim.do`；sim.do 里 `vsim -c -nowlfdeleteonquit -wlf xxx.wlf -do "log -r /tb/*; run -all; quit -f" work.tb`
  （demo code6/code7 用这种写法，默认 `vsim -c` 退出会删 wlf）。
- VCD：testbench 里 `initial begin $dumpfile("xxx.vcd"); $dumpvars(0, tb); end`，
  顶层平台用 VCD 渲染波形图更通用。
- GUI 看波形：`vsim -gui -do "do wave_view.do" work.<tb>`（注意必须是 `do wave_view.do`，
  不能把路径直接当 -do 参数）。wave_view.do 里 `add wave -r sim:/<tb>/*` 或具名信号。

## 6. 写 .qsf 引脚（模板见 `references/patterns.md` §P9）

必须包含：

```tcl
set_global_assignment -name FAMILY "Cyclone IV E"
set_global_assignment -name DEVICE EP4CE6E22C8
set_global_assignment -name TOP_LEVEL_ENTITY W<周>C<讲>_<学号>_exp<N>
set_global_assignment -name PROJECT_OUTPUT_DIRECTORY output_files
set_global_assignment -name VERILOG_FILE <每个设计文件一行，子模块在前>
set_location_assignment PIN_xx -to <信号或总线位>
```

- 引脚号只从 `pins.txt`/实验要求查，**不要猜**：LED0..7=PIN_46/50/52/54/58/53/51/49，
  SW0..4=PIN_24/31/30/33/32，CLK0=PIN_88、CLK1=PIN_89，ECLK=PIN_23（外部时钟输入，**仅输入**），
  数码管段 a~g=PIN_112/100/104/111/106/110/103，
  SEG0..7=PIN_119/126/115/125/114/121/113/120。
- exp8 引脚：clk→CLK0/CLK1(PIN_88/89，6MHz)、f0→ECLK(PIN_23)、p→SW0(PIN_24)、
  sta→SW1(PIN_31)、f1→LED0(PIN_46)、f2→LED1(PIN_50)。f0 接 ECLK 时是**输入专用脚**，
  不能配成输出；函数发生器幅度 3.3V、偏置 1.65V、1kHz 方波。
- 双功能引脚 `PIN_6/PIN_8/PIN_13`（SW10/SW12/SW9）必须加：
  `set_global_assignment -name RESERVE_DATA1_AFTER_CONFIGURATION "Use as regular IO"`
  和 `RESERVE_FLASH_NCE_AFTER_CONFIGURATION`，否则下载后不工作。
- 总线按位锁定：`-to Q[3]`、`-to codeout[6]`；顺序千万别整体对调（Q[3] 接哪位要一致）。
- 引脚冲突：一个 PIN 不能给两个信号；同一信号不能锁两个 PIN。
- qsf 里保留 `TOP_LEVEL_ENTITY`、`VERILOG_FILE` 与 `set_location_assignment` 三类即可；
  其余 Quartus 自动生成的段可保留，不影响编译。

## 7. 编译/仿真排错顺序

1. Quartus 报 Error 先看第一条，常见：模块名与文件名不一致、端口位宽不匹配、
   `reg` 未声明（在 always 里赋值）、同一信号多次赋值、`endmodule` 缺失、中文全角分号。
2. ModelSim `vlog` 报错：先编译子模块再顶层；`` `timescale `` 只写在 testbench 开头。
3. 编译过但仿真全 x：检查复位是否一直有效、时钟是否真的翻转、testbench 是否例化错模块名。
4. 仿真对但下载不对：90% 是引脚/双功能引脚/时钟源（CLK0 vs CLK1）问题，按 §6 复核。
5. 显示乱码/乱亮：段码位序 `{g,f,e,d,c,b,a}`、共阴共阳、位选有效电平（本实验箱位选经
   NPN 反相，FPGA 侧按高有效设计）逐项核对。
6. 脉冲类（exp8）：脉宽差 1 拍（0.167µs）先核对计数范围 0..N-1；f1 跟错边沿看
   `f0_t2/f0_t1` 的沿判据（上升沿 = t2=0 且 t1=1）；f2 不出双/三脉冲看 `gen` 是否被
   f1 上升沿启动、p 是否已同步；ECLK 锁错脚（PIN_23 输入专用）看下载后 f0 无信号。

## 8. 交付前自检

逐条过 `references/checklist.md`（位宽/非阻塞/敏感表/latch/异步复位/case default/
testbench 覆盖/引脚冲突/命名/波形验证点）。自检不通过不要交付，先修。

## 9. 参考文件

- `references/projects.md`：八个真实项目的「要求摘要 → 端口表 → 关键写法 → 踩坑点」，
  写新实验前先找最接近的一个抄结构（exp8 见文末「外星萤火虫」）。
- `references/patterns.md`：组合 case、时序计数器、分频常数、FSM、testbench、qsf、
  sim.do/wave_view.do 模板，以及 §P12 边沿检测/定宽脉冲/多脉冲序列，占位符用 `<...>` 标出。
- `references/checklist.md`：提交前逐项打勾的自检清单（含 exp8 专项检查点）。
- `references/real-projects.md`：UART / 常见组合逻辑等真实项目型模板。
