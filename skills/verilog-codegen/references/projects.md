# 八个真实实验项目蒸馏（requirements → ports → 写法 → 坑）

资料来源：`D:\design\mywork\lab\demo\code1..code8` 的 `.v`/`_test.v`/`.qsf`/`sim.do`/`wave_view.do`，
以及工作区根目录的实验要求 txt、`_exp7_spec.txt`、`_exp8_spec.txt`、`lab5.txt`、`exp3_doc/final_text.txt`、
`exp6_report/content_dump.txt`、`lab5_build/verify_notes.md`。所有引脚号均来自 demo 的 qsf
与 `pins.txt`（EP4CE6E22C8 / Cyclone IV E / TQFP144）。

## 总览

| 项目 | 目录 | 顶层实体 | 文件 | 类型 | 核心考点 |
|---|---|---|---|---|---|
| exp1 | code1 | `W4C4_<sn>_exp1` | 1 个 .v | 组合 | 七段译码、段码表 |
| exp2 | code2 | `W4C4_<sn>_exp2_1` | 4 设计 + 4 tb | 组合 | 同一 MUX 的 4 种描述 |
| exp3 | code3 | `W4C4_<sn>_exp3` | 顶层 + `_1` 计数器 + `_2` 译码器 | 层次化 | 例化、7 进制、7 位灯效码 |
| exp4 | code4 | `W4C4_<sn>_exp4` | 1 设计 + tb | 时序 | 可逆计数 1..10、clr/load/en/upd、CO |
| exp5 | code5 | `W4C4_<sn>_exp5` | 1 设计 + tb | 时序 | 25MHz→2497/497Hz、70% 占空比 |
| exp6 | code6 | `W4C4_<sn>_exp6` | 顶层 + `_1/_2/_3` | 层次化+时序 | 动态扫描、位选/段选、学号 |
| exp7 | code7 | `W4C4_<sn>_exp7` | 顶层 + `_counter` + tb | 时序/FSM | 按键消抖、摩尔输出、接 exp4 |
| exp8 | code8 | `W4C4_<sn>_exp8` | 顶层 + `_1` 信虫 + `_2` 哨虫 + tb | 层次化+时序 | 6MHz、两级同步、上升沿检测、0.3ms/0.1ms 定宽脉冲、双/三脉冲序列 |

`<sn>` = 10 位学号 2025000000；完整名如 `W4C4_2025000000_exp5`。下文为省篇幅写 `<P>` 代替前缀。

---

## exp1 七段译码器（code1）

### 原始要求摘要（按 demo 与报告反推）

- 实验 1 是组合逻辑入门：把 4 位 BCD/十六进制输入 `din[3:0]` 译成 8 位段码 `dout[7:0]`
  （含小数点 dp），驱动实验箱数码管显示 0~F。
- demo 顶层：`module W4C4_2025000000_exp1(din, dout, seg);`，`seg` 固定 `assign seg = 1'b1;`
  （demo 里当作公共端/使能脚处理；若老师不要求可删掉）。
- 段码默认按**共阴**（段码位为 1 = 点亮），`dout[7:0] = {dp,g,f,e,d,c,b,a}`，`dout[0]=a`。

### 端口表（demo code1）

| 信号 | 方向 | 位宽 | 说明 | demo 引脚 |
|---|---|---|---|---|
| din | in | [3:0] | 0~F 输入 | PIN_24/31/30/33（SW0~SW3） |
| dout | out | [7:0] | 段码 + dp | PIN_112/100/104/111/106/110/103/105（a,b,c,d,e,f,g,dp） |
| seg | out | 1 | demo 固定 1 | PIN_119 |

### 关键写法：共阴段码表（直接抄）

| din | dout | 显示 | din | dout | 显示 |
|---|---|---|---|---|---|
| 0000 | 8'b00111111 (3F) | 0 | 1000 | 8'b11111111 (FF) | 8（demo 把 dp 也点亮） |
| 0001 | 8'b00000110 (06) | 1 | 1001 | 8'b01101111 (6F) | 9 |
| 0010 | 8'b01011011 (5B) | 2 | 1010 | 8'b01011111 (5F) | A |
| 0011 | 8'b01001111 (4F) | 3 | 1011 | 8'b01111100 (7C) | b |
| 0100 | 8'b01100110 (66) | 4 | 1100 | 8'b00111001 (39) | C |
| 0101 | 8'b01101101 (6D) | 5 | 1101 | 8'b01011110 (5E) | d |
| 0110 | 8'b01111101 (7D) | 6 | 1110 | 8'b01111001 (79) | E |
| 0111 | 8'b00000111 (07) | 7 | 1111 | 8'b11110001 (71) | F |

- 共阳只需对整张表取反（`~`）并注意原本 dp 的处理；**同一工程里不要混用两种极性**。
- 位序口诀：`{dp,g,f,e,d,c,b,a}`，`a` 是最低位。`0` 的 g 段为 0，所以 0 的码是 `3F` 不是 `7F`。

### 容易错的地方

1. **8 写成 0xFF**：demo 把 dp 也点亮了；若只要求显示 8，正确值是 `8'b01111111`（7F）。
   抄这张表前先确认老师要「8.」还是「8」。
2. 位序反了（`{a,b,c,d,e,f,g}`）→ 显示乱码；统一用一个宏/注释声明顺序。
3. always 里赋值但 `dout` 没声明成 `reg`；或敏感表漏了 `din` 的某位。
4. 漏 `default` → 综合 latch（Quartus Warning 171）。default 给全灭 `8'd0`。
5. 引脚把 dout[7]（dp）锁到 a 段：demo 的 qsf 顺序是 a,b,c,d,e,f,g,dp，不是 dp 在前。

### exp3 里的复用（重要变体）

exp3 要求把实验 1 译码器「修改部分代码」复用为灯效译码器：输入 4 位→**3 位**，
输出 8 位→**7 位**（`codeout[6:0]` 直接驱动 LED16~LED10，1=亮）。改法：
`case (din)` 只枚举 0~6，每项给 7 位灯效码，default 全 0。历史工程
`exp3_compile/W4C4_2025000000_exp1.v` 就是这样一个文件（后被改名为 `_2.v`）。

---

## exp2 2 选 1 数据选择器四种描述（code2）

### 原始要求摘要（实验2 txt）

给四段代码，各建工程、改模块名、综合、看 RTL Viewer、写测试向量仿真、对比四种描述：

1. 门级：`not/and/and/or` 搭 2 选 1（`L = A·SEL' + B·SEL`）；
2. 门级三态：`bufif0`/`bufif1` 共用一个 `tri L`；
3. 数据流：`assign L = SEL ? B : A;`
4. 行为级：`always @(SEL or A or B)` + `if/else`，`L` 声明 `reg`。
   引脚要求：A/B/SEL 锁到 SW10~SW12，L 锁到 LED5。

### 端口表（四个文件相同）

| 信号 | 方向 | 位宽 | 说明 | demo 引脚（code2 顶层 `_1`） |
|---|---|---|---|---|
| A | in | 1 | 数据 A | PIN_6（SW10，双功能引脚） |
| B | in | 1 | 数据 B | PIN_144（SW11） |
| SEL | in | 1 | 1 选 B，0 选 A | PIN_8（SW12，双功能引脚） |
| L | out | 1 | 输出 | PIN_53（LED5） |

### 四个文件的写法对照

```verilog
// _1 门级：内部节点必须 wire
wire selnot, A1, B1;
not U1(selnot, SEL);
and U2(A1, A, selnot);
and U3(B1, B, SEL);
or  U4(L, A1, B1);

// _2 三态门：输出必须是 tri，两个 bufif 共驱动
output L; tri L;
bufif0 U1(L, A, SEL);   // SEL=0 导通
bufif1 U2(L, B, SEL);   // SEL=1 导通

// _3 数据流
assign L = SEL ? B : A;

// _4 行为级：L 必须 reg，敏感表三个信号一个不能少
reg L;
always @(SEL or A or B) begin
    if (SEL) L = B;
    else     L = A;
end
```

testbench 四份几乎相同：穷举 8 组 + 42 组 `$random`，用 task 比对 `L !== expected`，
统计 `checks/errors`，打印 `TEST PASSED/FAILED`，并有 `#100000` 超时保护。

### 容易错的地方

1. `_4` 敏感表只写 `@(SEL)` 或 `@(A or B)` → 仿真与综合不一致（仿真不触发）。
2. `_4` 的 `L` 忘声明 `reg` → Quartus Error（不能在 always 中给 wire 赋值）。
3. `_2` 把 `L` 声明成 `wire` 而不是 `tri`：Quartus/ModelSim 可能接受，但语义不规范；
   两个 `bufif` 同时输出冲突时结果是 x，testbench 要能发现。
4. SEL 极性：要求「SEL=1 选 B」，四段代码全部一致；写反了功能对但和 RTL 图不符。
5. qsf 的 `TOP_LEVEL_ENTITY` 要指向要综合的那个 `_1`（demo 只综合 `_1`），且 PIN_6/PIN_8
   双功能引脚要加 `RESERVE_DATA1_AFTER_CONFIGURATION`/`RESERVE_FLASH_NCE_AFTER_CONFIGURATION`。
6. 4 个设计文件 + 4 个 testbench 都写进 qsf 不会报错，但提交工程建议只留设计文件。

### 4 选 1 变体（exp6 子模块 `_2`）

```verilog
module <P>_exp6_2(input wire [3:0] data0,data1,data2,data3,
                  input wire [1:0] sel, output reg [3:0] Y);
always @(*) begin
    case (sel)
        2'd0: Y = data0;
        2'd1: Y = data1;
        2'd2: Y = data2;
        default: Y = data3;   // 3 位显示时 data3 保留 0
    endcase
end
endmodule
```

---

## exp3 层次化文件设计——汽车流动转向灯（code3）

### 原始要求摘要（实验3 txt + exp3_doc 报告）

用层次化方法设计彩灯控制器：计数器输出 `Q[2:0]` 接译码器输入，译码器输出
`codeout[6:0]` 驱动 LED16~LED10，按图 2 灯效循环（t0~t6，亮窗从左侧 5 灯逐步右移并熄灭）。
- 计数器：7 进制（0~6），`clk` 上升沿、`en=1` 时加 1；`en=0` 保持；
- 引脚：`en`→SW1(PIN_31)，`Q[2:0]`→LED20..18，`clk`→CLK0(PIN_88)，`codeout`→LED16..10；
- 仿真要看到 en 高时 Q 自动加、codeout 随之变化并循环；报告要比较 clk 接 PULSE/按键时的区别。

### 端口表

| 信号 | 方向 | 位宽 | 说明 | demo 引脚 |
|---|---|---|---|---|
| clk | in | 1 | 计数时钟，1~1024Hz 可调 | PIN_88（CLK0） |
| en | in | 1 | 高有效使能 | PIN_31（SW1） |
| Q | out | [2:0] | 计数状态，观测用 | PIN_8/144/6（LED20/19/18，双功能引脚） |
| codeout | out | [6:0] | 灯效码，1=亮 | PIN_43/44/39/42/32/33/30（LED16..10） |

### 关键写法

顶层只有例化（本课程层次化模板）：

```verilog
module <P>_exp3(clk, en, Q, codeout);
input clk, en;
output [2:0] Q;
output [6:0] codeout;
<P>_exp3_1 u_counter(.clk(clk), .en(en), .Q(Q));
<P>_exp3_2 u_decoder(.din(Q), .dout(codeout));
endmodule
```

计数器（`_1`）：`Q<=3'd0` 上电/循环；`if (en)` 内 `Q<6 ? Q+1 : 0`；`else Q<=Q;`
（demo 在 `always @(posedge clk)` 里直接写，无复位）。

译码器（`_2`，`always @(*)` + case）：码表**与图 2 一一对应**，`1=亮`：

| Q | codeout[6:0] | 点亮 LED | 亮灯数 |
|---|---|---|---|
| 0 | 7'b1111100 | LED16~LED12 | 5 |
| 1 | 7'b0111110 | LED15~LED11 | 5 |
| 2 | 7'b0011111 | LED14~LED10 | 5 |
| 3 | 7'b0001111 | LED13~LED10 | 4 |
| 4 | 7'b0000111 | LED12~LED10 | 3 |
| 5 | 7'b0000011 | LED11~LED10 | 2 |
| 6 | 7'b0000001 | LED10 | 1 |
| default | 7'b0000000 | 全灭 | 0 |

（`codeout[6]` 对应 LED16，`codeout[0]` 对应 LED10；RTL 里 `1` 表示点亮。）

### 容易错的地方

1. 把 LED 当共阳/低有效：本 demo 码表按「1=亮」写，和实验箱 LED 高有效驱动一致；
   若换板子先确认再取反。
2. 7 进制写成 0~7（`Q<7`）→ 多一个状态，default 全灭时会出现 1 个全暗相位，与图 2 不符。
3. `en=0` 忘记保持（写成 `Q<=0`）→ 波形上 en 低电平时 Q 被清零，报告分析对不上。
4. 子模块端口名和顶层连线不一致（`.din(Q)` vs `.d(Q)`）→ 编译报「端口不存在」。
5. `Q` 是 output 又是子模块 output，需要顶层用 wire（默认 output 即 wire，不能写 reg）。
6. PIN_6/PIN_8 是双功能配置引脚，必须设 USE AS REGULAR IO，否则 Q 的两位不输出。
7. 报告里 codeout 数组要与 Q 一一列出，不要只贴代码不贴对照表（本课程报告模板要求）。
8. 思考题「9 个灯」：Q 扩成 4 位、codeout 扩成 9 位，case 增加到 9 个状态。

---

## exp4 十进制可逆计数器（code4）

### 原始要求摘要（实验4 txt）

设计十进制可逆计数器，Q 在 **1~10** 循环：
- `upd==1` 加计数 1→10→1；`upd==0` 减计数 10→1→10；
- 异步清零 `clr`（低有效）、同步置数 `load`（低有效，置为 1）、同步使能 `en`（高有效）；
- 进位/借位 `CO`：加计数 Q==10 时 CO=1；减计数 Q==1 时 CO=1；
- 引脚：`load`→SW3、`upd`→SW2、`en`→SW1、`clr`→SW0；Q→LED3..0、CO→LED4；`clkin`→CLK0(PIN_88)。

### 端口表

| 信号 | 方向 | 位宽 | 说明 | demo 引脚 |
|---|---|---|---|---|
| clk | in | 1 | 计数时钟（1~2Hz / PULSE / 2048~8192Hz） | PIN_88 |
| clr | in | 1 | 异步清零，**低有效** | PIN_24（SW0） |
| en | in | 1 | 同步使能，高有效 | PIN_31（SW1） |
| load | in | 1 | 同步置数，**低有效**，置 Q=1 | PIN_33（SW3） |
| upd | in | 1 | 1=加，0=减 | PIN_30（SW2） |
| Q | out | [3:0] | 1~10 | PIN_54/52/50/46（LED3..0） |
| CO | out | 1 | 进位/借位 | PIN_58（LED4） |

### 关键写法（demo 原文结构，可直接改参数）

```verilog
assign CO = upd ? (Q == 4'd10) : (Q == 4'd1);

always @(posedge clk or negedge clr) begin
    if (clr == 1'b0)          Q <= 4'd0;
    else if (load == 1'b0)    Q <= 4'd1;
    else if (en == 1'b1) begin
        if (upd == 1'b1) begin
            if (Q == 4'd10 || Q == 4'd0) Q <= 4'd1;
            else                          Q <= Q + 1'b1;
        end else begin
            if (Q == 4'd1 || Q == 4'd0)  Q <= 4'd10;
            else                          Q <= Q - 1'b1;
        end
    end
end
```

- `Q==0` 只可能来自异步清零，不在 1~10 序列里；加/减都要把它送回有效序列。
- 异步复位低有效 → 敏感表 `or negedge clr` + `if (clr == 1'b0)`；高有效则 `posedge clr`+`if (clr)`。
- `CO` 用 `assign` 由当前 Q 组合产生，不需要寄存器；这样 Q=10 的整个周期 CO 都是 1。

### 容易错的地方

1. 把序列写成 0~9：要求是 **1~10**，`Q==10` 时 CO=1，不是 Q==9。
2. `load` 语义写反（高有效置数）→ 板上按下 SW3 反而正常计数。
3. 异步 clr 写进同步块（只在时钟沿生效）→ 与实验要求「异步」不符，波形验证会露馅。
4. 敏感表漏 `negedge clr` → 功能仿真里清零要等下一个时钟沿，异步性丢失。
5. `en=0` 时没有保持（漏 else）→ 综合成锁存/计数异常。
6. 方向切换后第一个数错：`upd` 从 1 切 0 时 Q 可能停在 10 或 1，两个边界都要覆盖。
7. testbench 只测加计数：必须覆盖 clr 中途拉低、load、en 暂停、upd 切换、两个 CO 边界。
8. 把 `Q` 连到 LED 时位序反了（Q[3]→LED0）→ 板上读数与仿真相反。

---

## exp5 可控分频器（code5 / lab5.txt）

### 原始要求摘要（lab5.txt）

- `clk_in`：25MHz，锁 PIN_89；`sel`：选择开关（demo PIN_24 / SW0）；`clk_out`：输出（demo PIN_46 / LED0）。
- `sel=0` → `clk_out = sn[3:0] Hz`；`sel=1` → `clk_out = sn[2:0] Hz`（sn 为十进制学号，
  sn[3:0] 取最后 4 位，sn[2:0] 取最后 3 位；若后几位为 0 按 12345 处理）。
- 占空比 **D=70%**；实测频率误差 <1%，占空比误差 <1%。
- 报告要求：用 ModelSim 标尺测周期/占空比，算取整误差，列引脚分配。

学号 2025000000 → `sn[3:0]=2497`、`sn[2:0]=497`。

### 端口表

| 信号 | 方向 | 位宽 | 说明 | demo 引脚 |
|---|---|---|---|---|
| clk_in | in | 1 | 25MHz | PIN_89（CLK1） |
| sel | in | 1 | 0→2497Hz，1→497Hz | PIN_24（SW0） |
| clk_out | out | 1 | 70% 占空比 | PIN_46（LED0） |

### 常数计算（必须写进报告）

| 项 | sel=0（2497Hz） | sel=1（497Hz） |
|---|---|---|
| 精确分频比 25e6/f | 10012.014417 | 50301.810865 |
| 四舍五入 N | **10012** | **50302** |
| 实际频率 25e6/N | 2497.0036 Hz（误差 ~1.4e-6） | 496.9981 Hz（误差 ~3.8e-6） |
| 0.7N | 7008.4 | 35211.4 |
| 取整 TH | **7008** | **35211** |
| 实际占空比 TH/N | 69.9960% | 69.9992% |

通式（任意学号）：`N = round(f_in / f_out)`，`TH = round(D × N)`，Q 位宽满足 `2^w > N-1`
（N=50302 需 16 位）。计数范围 `0..N-1`，`Q == N-1` 归零；`Q < TH` 输出高。

### 关键写法

```verilog
localparam [15:0] N_SEL0 = 16'd10012,  N_SEL1 = 16'd50302;
localparam [15:0] TH_SEL0= 16'd7008,   TH_SEL1= 16'd35211;
wire [15:0] N  = sel ? N_SEL1  : N_SEL0;
wire [15:0] TH = sel ? TH_SEL1 : TH_SEL0;
reg  [15:0] Q;
initial begin Q = 0; clk_out = 0; end
always @(posedge clk_in) begin
    if (Q == N - 16'd1) Q <= 16'd0;
    else                Q <= Q + 16'd1;
    if (Q < TH) clk_out <= 1'b1;
    else        clk_out <= 1'b0;
end
```

由于非阻塞赋值，`if (Q < TH)` 用的是**更新前**的 Q：Q=0..TH-1 时输出高，正好 TH 个时钟高、
N-TH 个低，占空比精确等于 TH/N。`sel` 可以异步切换（常数是 wire 选择）。

### 容易错的地方

1. 计数范围写成 `0..N` → 分频比多 1，频率误差约 0.01%（2497 变 2497.25），报告算不过。
2. Q 位宽不足（如 15 位）→ 50302 截断；Quartus 只 warning，输出频率全错。
3. 占空比把 0 值忘了：`Q < TH` 中 TH 也要含 Q=0 这一刻，否则高电平少 1 个时钟。
4. `TH = 0.7*N` 直接写浮点（Verilog 无浮点综合）→ 必须手算整数写 `localparam`。
5. 仿真时间太短：2497Hz 周期 400.48µs、497Hz 周期 2.012ms，`run 200ns` 什么都看不到；
   demo tb 跑 5.3ms（sel=0 约 3 个周期，sel=1 约 2 个周期）。
6. 在 sel 切换瞬间 Q 可能大于新 N-1，会先绕到 65535 再恢复（16 位约 2.62ms 瞬态）；
   严谨做法是 sel 变化时给 Q 清零，demo 在 Q=0 时切换所以看不到。
7. 报告里把「占空比误差 −0.004 个百分点」写成「−0.004%」会被理解为相对误差，
   建议表头写「占空比偏差/个百分点」。
8. 引脚：`clk_in` 是 PIN_89（CLK1），不是 PIN_88（CLK0）；频率设置要在实验箱上把 CLK1 设 25MHz。

---

## exp6 数码管动态扫描显示（code6）

### 原始要求摘要（按 exp6 报告/内容整理）

- 用动态扫描显示学号后 3 位（2025000000 → 497）：三位数码管共用一组段选 a~g，
  位选 `SEG2/SEG1/SEG0` 分时选通；要求**任意时刻恰有 1 位数码管被选通**，显示内容与学号一致。
- 结构：模 3 计数器产生扫描相位 → 4 选 1 数据选择器按相位选 BCD 数据 → 1 个 7 段译码器
  → 段选；位选用 2-3 译码（one-hot）。
- 扫描时钟：CLK1（PIN_89），实测常用 ~1kHz（刷新率 f_clk/3≈333Hz，不闪）；
  另观察 32768Hz/64/32/16/8/1/0.5Hz/6/25MHz 的现象。
- 引脚：seg[0..7]→SEG0..SEG7，a~g→同名引脚，clk→CLK1。

### 端口表

| 信号 | 方向 | 位宽 | 说明 | demo 引脚 |
|---|---|---|---|---|
| clk | in | 1 | 扫描时钟（CLK1，~1kHz） | PIN_89 |
| seg | out | [7:0] | 位选，高有效，只用 [2:0] | PIN_119/126/115/125/114/121/113/120 |
| a,b,c,d,e,f,g | out | 各 1 | 段选（共阴高有效） | PIN_112/100/104/111/106/110/103 |

### 数据分配（学号 497）

`DATA0=7`（个位，SEG0）、`DATA1=9`（十位，SEG1）、`DATA2=4`（百位，SEG2）、`DATA3=0`（保留）。

| sel | 选通 | Y | seg7[6:0]={g,f,e,d,c,b,a} | 显示 |
|---|---|---|---|---|
| 0 | SEG0 | 7 | 0000111 (07) | 7 |
| 1 | SEG1 | 9 | 1101111 (6F) | 9 |
| 2 | SEG2 | 4 | 1100110 (66) | 4 |

### 关键写法

```verilog
// 顶层：模3计数 + 4选1 + 7段译码；位选用 assign 直接写 one-hot
assign seg[0]   = ~sel[1] & ~sel[0];
assign seg[1]   = ~sel[1] &  sel[0];
assign seg[2]   =  sel[1] & ~sel[0];
assign seg[7:3] = 5'b00000;               // 未用位必须给 0
assign {g,f,e,d,c,b,a} = seg7;

// 模3计数器（_1）：0→1→2→0
always @(posedge clk)
    Q <= (Q == 2'd2) ? 2'd0 : Q + 2'd1;

// 7段译码（_3）：共阴高有效，默认全灭
case (din)
    4'd0: dout = 7'b0111111;  ...  4'd9: dout = 7'b1101111;
    default: dout = 7'b0000000;
endcase
```

### 容易错的地方

1. 用模 4 计数器（0~3）：sel=3 时没有数码管被选通，1Hz 观察会出现「全灭」空档，违反要求。
2. `seg[7:3]` 不赋值 → 未用数码管微亮/状态不定；必须 `assign seg[7:3]=5'b00000` 并锁引脚。
3. `{g,f,e,d,c,b,a}` 位序写反 → 显示乱码（demo 报告记录了这个坑：4→66H、9→6FH、7→07H）。
4. 位选有效电平搞反：本实验箱位选经 NPN 三极管反相，FPGA 侧按**高有效**（1=选通）设计。
5. 学号位数对应错：第一版 DATA0 当百位 → 显示「749」；个位必须给 SEG0/DATA0。
6. 扫描频率不是越高越好：6~25MHz 时每位只导通 40~167ns，三极管/数码管来不及响应，
   显示变暗发糊；1kHz 左右最稳。频率过低（<24~50Hz 刷新）会闪。
7. 仿真只跑高频：两个阶段都要跑（先 1MHz 看相位，再切 1Hz 看逐位），否则报告缺少
   「任意时刻恰有 1 位选通」的证据。

---

## exp7 按键消抖 FSM + exp4 计数器（code7）

### 原始要求摘要（_exp7_spec.txt）

- 用有限状态机实现按键防抖动（建议**持续稳定判断法**）：抖动时间约 1~30ms。
- 参考思路：s0 输出 0、计数器清零；检测输入 1 → s1；s1 若输入回 0 回 s0，否则对 1ms
  时钟计数，计到 30 → s2 输出 1；s2 检测到 0 → s3；s3 若回 1 回 s2，否则计数 30 → s0。
  状态可合并。
- 输入接 SW0，输出接实验 4 计数器的时钟输入，实现每按一次键计数器加/减 1，
  多次测试不出现抖动乱加减，响应无明显滞后。
- 报告：附代码、Quartus 状态图、仿真波形、问题与措施。

### 端口表（demo 组合了 exp4 计数器）

| 信号 | 方向 | 位宽 | 说明 | demo 引脚 |
|---|---|---|---|---|
| clk | in | 1 | 1kHz 采样时钟（1ms 周期） | PIN_89（CLK1） |
| sw | in | 1 | 按键/开关，经两级同步 | PIN_24（SW0） |
| clr | in | 1 | 计数器异步清零，低有效 | PIN_31（SW1） |
| en | in | 1 | 计数器同步使能 | PIN_30（SW2） |
| upd | in | 1 | 1 加 / 0 减 | PIN_33（SW3） |
| load | in | 1 | 同步置数，低有效 | PIN_32（SW4） |
| clk_out | out | 1 | 去抖输出（作计数器时钟） | PIN_49（LED7） |
| Q | out | [3:0] | 计数器输出 | PIN_54/52/50/46 |
| CO | out | 1 | 进位/借位 | PIN_58（LED4） |

### 关键写法

```verilog
// 1) 输入两级同步，防亚稳态
always @(posedge clk) begin sw_meta <= sw; sw_sync <= sw_meta; end

localparam [1:0] S0=2'd0, S1=2'd1, S2=2'd2, S3=2'd3;
reg [1:0] state, next_state;
reg [4:0] cnt;                       // 0~29，共 30 个 1ms 采样
initial begin sw_meta=0; sw_sync=0; state=S0; cnt=0; end

// 2) 两段式：第一段组合写 next_state
always @(*) begin
    case (state)
        S0: next_state = sw_sync ? S1 : S0;
        S1: next_state = !sw_sync ? S0 : (cnt == 5'd29 ? S2 : S1);
        S2: next_state = sw_sync ? S2 : S3;
        S3: next_state = sw_sync ? S2 : (cnt == 5'd29 ? S0 : S3);
        default: next_state = S0;
    endcase
end

// 3) 第二段时序寄存器 + 稳定计数
always @(posedge clk) begin
    if (next_state != state) cnt <= 5'd0;             // 状态变了就重新计数
    else if (state == S1 || state == S3) cnt <= cnt + 5'd1;
    state <= next_state;
end

// 4) 摩尔输出：稳定为 1（S2）或正在确认稳定为 0（S3）时输出高
assign clk_out = (state == S2) || (state == S3);
```

- 时序：按下并稳定 30ms 后 S1→S2，clk_out 上升沿 → 计数器 +1；松开并稳定 30ms 后
  S3→S0，clk_out 下降沿（不再计数）。因此**一次按下只产生 1 个计数沿**。
- 1kHz 时钟 × 30 = 30ms 稳定判据；抖动期间反复切状态会把 cnt 清零，短脉冲被完全滤除。
- demo 的 testbench 用 300k/500k/200k/600k/400k ns 模拟抖动串，自动检查 9 项：
  上电输出 0、短脉冲被滤、按下 30ms 后为 1、松开后为 0、延迟 ≤40ms、只 1 个上升/下降沿。

### 容易错的地方

1. 采样时钟必须是 **1ms**（1kHz）；用板上 50MHz 直接计数 30 个会变成 0.6µs 消抖，无效。
2. cnt 位宽：0~29 用 `[4:0]`，写成 4 位装不下 29。
3. 只在 `posedge clk` 里写一个 always（一段式）也可以，但两段式更贴合课程示例 4.7，
   且 next_state/state 分离便于 Quartus 生成状态图；`default` 两段都不能少。
4. 输出写成「S2 为 1、S3 为 0」→ 松开瞬间就掉电平，导致抖动期间多次计数；S3 必须保持高。
5. 把 `clk_out` 当计数器时钟属于「组合逻辑驱动时钟」，Quartus 会给时钟警告；
   实验要求如此，可接受；若老师不要求，可改成 `clk_out` 作为计数使能、计数器用系统时钟。
6. 上电初值：state/cnt/sw_sync 必须有 initial（或复位），否则仿真开头是 x。
7. 状态图：计数译码结构（计数器+case）可能无法用 Quartus State Machine Viewer 生成，
   报告要用两段式 FSM 结构才容易出图。
8. 响应滞后：稳定判据 30ms + 采样 1ms，最坏延迟约 31ms，满足「无明显滞后」；
   若把阈值改成 100 会明显迟钝。

---

## exp8 外星萤火虫（code8，2026 新增）

### 原始要求摘要（_exp8_spec.txt / 实验8-外星萤火虫-2026.pdf）

- **实验目的**：用 FPGA 产生脉冲信号；巩固 Verilog 层次化文件设计。
- **背景**：虫后发光信息 `f0` 控制族群（正常高 0.3ms/周期 1ms；繁殖季高 0.5ms/周期 1ms；
  年老占空比减小、周期增大直到死亡）。虫后死亡且无新虫后 → 族群逃散。
- **信虫**：看到虫后或其它信虫发光时同步自己的发光器，使 `f1` 与虫后 `f0` **同频同相**，
  且自动把脉冲宽度调整为 **0.3ms**（防止成员发现虫后衰老）。
- **哨虫**：在领地边界戍卫，看到信虫信号同步反馈防卫信号：
  - 安全 `sta==0` → 与 f1 同相的双脉冲 `f2a`（每个脉冲宽 0.1ms）；
  - 敌人来犯 `sta==1` → 三脉冲 `f2b`（每个脉冲宽 0.1ms）；
  - 离开边界 `p==0` → 自动变信虫（f2 跟随 f1）；`p==1` 在边界。
- **电路要求**：
  1. f0 频率 0.5kHz~1.2kHz、占空比 1%~40%，实验时由信号发生器产生（1kHz、3.3V、偏置 1.65V）；
  2. 信虫输入 f0、输出 f1，内部有 **6MHz** 高精度时钟源；
  3. 哨虫输入 f1、p、sta，输出 f2；
  4. 引脚：CLK 锁 CLK0/CLK1（6MHz）；f0 锁 ECLK（PIN_23）；p、sta 锁开关；f1、f2 锁 LED。
- **提示**：脉冲检测（两级寄存器 + 边沿判据）+ 脉冲产生（计数器 + 比较器）；f1 相对 f0
  约有 3 个系统时钟周期延迟（约 0.5µs）。
- 提高性：产生其它脉冲波形；测量 f0/f1/f2 延迟。

### 端口表（demo 顶层 `W4C4_<sn>_exp8`）

| 信号 | 方向 | 位宽 | 说明 | demo 引脚 |
|---|---|---|---|---|
| clk | in | 1 | 6MHz 系统时钟（CLK0 或 CLK1 设为 6MHz） | PIN_88（CLK0） |
| f0 | in | 1 | 虫后发光信号（函数发生器，1kHz 方波） | PIN_23（ECLK，仅输入） |
| p | in | 1 | 0=不在边界（变信虫）/ 1=在边界 | PIN_24（SW0） |
| sta | in | 1 | 0=安全 / 1=敌人来犯 | PIN_31（SW1） |
| f1 | out | 1 | 信虫发光（同频同相 f0、固定 0.3ms 宽） | PIN_46（LED0） |
| f2 | out | 1 | 防卫/跟随信号（双脉冲/三脉冲/跟随 f1） | PIN_50（LED1） |

子模块：`_1` 信虫（clk, f0 → f1），`_2` 哨虫（clk, f1, p, sta → f2），顶层只例化。

### 关键写法

```verilog
// 时间↔周期（6MHz, T=166.67ns）：0.1ms=600, 0.3ms=1800, 0.5ms=3000
// ---------- 信虫 _1：两级同步 + 上升沿检测 + 定宽 0.3ms ----------
always @(posedge clk) begin
    f0_t1 <= f0;
    f0_t2 <= f0_t1;
    if (f0_t2 == 1'b0 && f0_t1 == 1'b1) begin    // f0 上升沿
        f1  <= 1'b1;
        cnt <= 11'd0;
    end
    else if (f1) begin
        if (cnt == 11'd1799) begin f1 <= 1'b0; cnt <= 11'd0; end   // 1800 拍 = 0.3ms
        else cnt <= cnt + 1'b1;
    end
end

// ---------- 哨虫 _2：p 同步；p=1 时 f1 上升沿启动脉冲串 ----------
// sta=0：双脉冲 f2a，cnt 0..1799（高/低/高 各 600 拍 = 0.1ms）
//   f2 <= (cnt < 600) || (cnt >= 1200)
// sta=1：三脉冲 f2b，cnt 0..2999（高/低/高/低/高，每段 600 拍）
//   f2 <= (cnt < 600) || (cnt >= 1200 && cnt < 1800) || (cnt >= 2400)
if (p_t2 == 1'b0) begin              // 不在边界 → 变信虫，f2 跟随 f1
    f2 <= f1_t1; gen <= 1'b0; cnt <= 12'd0;
end else if (f1_t2 == 1'b0 && f1_t1 == 1'b1) begin   // f1 上升沿
    gen <= 1'b1; cnt <= 12'd0; f2 <= 1'b1;
end else if (gen) begin
    ...  // 按 sta_t2 分段比较（见上），cnt 到 1799/2999 结束
end
```

- **f1 波形**：f0 每个上升沿 → f1 拉高 0.3ms 后自动拉低；f0 周期 1ms 时 f1 为高 0.3ms/周期 1ms；
  f0 高 0.5ms 或 0.1ms 都不影响 f1 脉宽（只影响启动时刻）。
- **f2a（sta=0, p=1）**：f1 上升沿后约 2 拍 f2 拉高，随后 0.1ms 高 / 0.1ms 低 / 0.1ms 高，
  总长 0.3ms（cnt 0..1799）。
- **f2b（sta=1, p=1）**：0.1ms 高 / 0.1ms 低 / 0.1ms 高 / 0.1ms 低 / 0.1ms 高，总长 0.5ms
  （cnt 0..2999）；demo 注释写「三组高+低」实际为「三高两低」。
- **p=0**：f2 跟随 f1（`f2 <= f1_t1`），即哨虫变成信虫，不再发脉冲串。
- demo 的 testbench 分 6 阶段（每阶段 3 个 f0 脉冲）：正常 0.3ms → 繁殖季 0.5ms →
  年老 0.1ms/0.8kHz → p=1 安全（双脉冲）→ p=1 敌人（三脉冲）→ p=0 跟随 f1，总长约 18ms。

### 容易错的地方

1. **时间换算**：0.1ms=600、0.3ms=1800、0.5ms=3000（6MHz）；误用 50MHz 常数会差 8 倍以上。
2. **计数范围**：1800 拍写 `cnt==1799` 归零；写 `==1800` 会多 1 拍（0.167µs）。
3. **沿判据**：上升沿是 `t2==0 && t1==1`（上一拍 1、上上拍 0），别把 t1/t2 顺序写反；
   f0/f1/p/sta 都要先两级同步再使用，直接用异步输入会亚稳态/仿真出 x。
4. **f1 重触发**：每个 f0 上升沿都要重置 cnt（即使 f1 还高着）；只触发一次会丢周期。
5. **f2 启动**：必须在 f1 上升沿启动脉冲串，不是 f0 上升沿；跑串期间用 gen 标志忽略新沿。
6. **p/sta 极性**：p=0 是「不在边界→变信虫」，别写反；sta=0 安全→双脉冲，sta=1→三脉冲。
7. **引脚**：f0 接 ECLK（PIN_23）是输入专用脚；clk 的 6MHz 由实验箱 CLK0/CLK1 提供，
   不是 50MHz 晶振；f1/f2 接 LED0/LED1（PIN_46/50）。
8. **初值**：同步寄存器/cnt/gen/f1/f2 在 initial 里清 0，否则仿真起始 X 会传播。
9. **符号**：三脉冲的脉冲宽度是单脉冲 0.1ms，不是 0.3ms；f2a/f2b 都与 f1 上升沿同相
   （相对 f1 上升沿有约 2 拍数字延迟）。
