# 可复用模板（占位符直接替换）

占位符约定：

- `<P>`：`W<周>C<讲>_<10位学号>`，例 `W4C4_2025000000`；
- `<sn>`：10 位学号；`<N>`：实验序号；`<MOD>`：模块名；`<TB>`：testbench 模块名；
- `<f_in>`、`<f_out>`、`<D>`：输入频率、输出频率、占空比；`<TH>`、`<CNT>`：高电平计数、总计数；
- `<...>` 之外的内容按原样抄，注释里的「改这里」是要替换的位置。

每段模板都是**可综合/可仿真**的最小完整结构，复制后先替换占位符再编译。

---

## P1 模块头与顶层例化

### P1.1 单模块头（ANSI 端口，推荐新代码用）

```verilog
// <MOD>：<一句话功能>；学号 <sn>
module <MOD> (
    input  wire       clk,        // 时钟，来自 <CLK源/PIN>
    input  wire       rst_n,      // 异步复位，低有效
    input  wire [3:0] din,        // 数据输入
    output reg  [7:0] dout        // 译码输出，位序 {dp,g,f,e,d,c,b,a}
);
    // ... 逻辑
endmodule
```

### P1.2 层次化顶层（exp3/exp6/exp7 结构）

```verilog
module <P>_exp<N> (
    input  wire       clk,
    input  wire       en,
    output wire [2:0] Q,          // 中间信号引出，便于仿真/引脚观察
    output wire [6:0] codeout
);
    // 子模块例化：一律具名端口，实例名 u_xxx
    <P>_exp<N>_1 u_counter (
        .clk (clk),
        .en  (en),
        .Q   (Q)
    );
    <P>_exp<N>_2 u_decoder (
        .din  (Q),
        .dout (codeout)
    );
endmodule
```

> 子模块 `output reg` 在顶层接 `wire`；不要在顶层再对 Q 赋值（多驱动）。

---

## P2 组合逻辑：case 译码器（七段/灯效）

### P2.1 七段译码器（共阴，位序 {dp,g,f,e,d,c,b,a}）

```verilog
module <MOD>_seg7 (
    input  wire [3:0] din,
    output reg  [7:0] dout        // dout[7]=dp, dout[6]=g ... dout[0]=a
);
always @(*) begin
    case (din)
        4'd0: dout = 8'b00111111;   // 0
        4'd1: dout = 8'b00000110;   // 1
        4'd2: dout = 8'b01011011;   // 2
        4'd3: dout = 8'b01001111;   // 3
        4'd4: dout = 8'b01100110;   // 4
        4'd5: dout = 8'b01101101;   // 5
        4'd6: dout = 8'b01111101;   // 6
        4'd7: dout = 8'b00000111;   // 7
        4'd8: dout = 8'b01111111;   // 8（要带小数点改成 11111111）
        4'd9: dout = 8'b01101111;   // 9
        4'd10: dout = 8'b01011111;  // A
        4'd11: dout = 8'b01111100;  // b
        4'd12: dout = 8'b00111001;  // C
        4'd13: dout = 8'b01011110;  // d
        4'd14: dout = 8'b01111001;  // E
        4'd15: dout = 8'b11110001;  // F
        default: dout = 8'd0;       // 必须有，防 latch
    endcase
end
endmodule
```

共阳：整表 `~`，或把每个常量按位取反后替换（1 表示熄灭）。
只驱动 7 段（无 dp）时把宽度改 `[6:0]`、位序 `{g,f,e,d,c,b,a}`，表值整体右移一位即可。

### P2.2 灯效译码（exp3，1=亮，输出 7 位）

```verilog
module <MOD>_lamp (
    input  wire [2:0] din,
    output reg  [6:0] dout          // dout[6]→LED16 ... dout[0]→LED10
);
always @(*) begin
    case (din)
        3'd0: dout = 7'b1111100;
        3'd1: dout = 7'b0111110;
        3'd2: dout = 7'b0011111;
        3'd3: dout = 7'b0001111;
        3'd4: dout = 7'b0000111;
        3'd5: dout = 7'b0000011;
        3'd6: dout = 7'b0000001;
        default: dout = 7'b0000000;
    endcase
end
endmodule
```

---

## P3 数据选择器

### P3.1 2 选 1（四种描述任选；testbench 相同）

```verilog
// 门级
module <MOD>_mux_gate(input wire A, B, SEL, output wire L);
    wire selnot, A1, B1;
    not U1(selnot, SEL);
    and U2(A1, A, selnot);
    and U3(B1, B, SEL);
    or  U4(L, A1, B1);
endmodule

// 三态
module <MOD>_mux_tri(input wire A, B, SEL, output wire L);
    tri L;
    bufif0 U1(L, A, SEL);
    bufif1 U2(L, B, SEL);
endmodule

// 数据流
module <MOD>_mux_df(input wire A, B, SEL, output wire L);
    assign L = SEL ? B : A;
endmodule

// 行为级
module <MOD>_mux_bh(input wire A, B, SEL, output reg L);
    always @(*) begin
        if (SEL) L = B;
        else     L = A;
    end
endmodule
```

### P3.2 4 选 1

```verilog
module <MOD>_mux4 (
    input  wire [3:0] data0, data1, data2, data3,
    input  wire [1:0] sel,
    output reg  [3:0] Y
);
always @(*) begin
    case (sel)
        2'd0: Y = data0;
        2'd1: Y = data1;
        2'd2: Y = data2;
        2'd3: Y = data3;      // 只用 3 位显示时 data3 给 0
        default: Y = 4'd0;
    endcase
end
endmodule
```

---

## P4 时序电路：计数器（可逆/带 clr/load/en）

```verilog
module <MOD>_counter (
    input  wire       clk,
    input  wire       clr,      // 异步清零，低有效（改高有效看注释）
    input  wire       en,       // 同步使能，高有效
    input  wire       load,     // 同步置数，低有效
    input  wire       upd,      // 1 加，0 减
    output reg  [3:0] Q,
    output wire       CO
);
    // 进位/借位：加计数到 10、减计数到 1 时输出 1
    assign CO = upd ? (Q == 4'd10) : (Q == 4'd1);

    always @(posedge clk or negedge clr) begin
        if (clr == 1'b0)            // 高有效改成 posedge clr / if (clr)
            Q <= 4'd0;
        else if (load == 1'b0)      // 同步置数
            Q <= 4'd1;
        else if (en == 1'b1) begin
            if (upd == 1'b1) begin
                if (Q == 4'd10 || Q == 4'd0) Q <= 4'd1;
                else                         Q <= Q + 1'b1;
            end else begin
                if (Q == 4'd1 || Q == 4'd0)  Q <= 4'd10;
                else                         Q <= Q - 1'b1;
            end
        end
        // 省略 else 即保持；如需显式：else Q <= Q;
    end
endmodule
```

改模值/范围：把 `1..10` 换成 `0..MAX` 时，边界改成 `Q==MAX` 与 `Q==0` 即可；
只做加法时删掉 `upd` 分支，`CO` 改成 `assign CO = (Q == 4'd10);`。

---

## P5 可控分频器（参数计算 + 代码）

### P5.1 常数计算（Python，写完代码前先跑）

```python
# 输入：f_in=25e6, f0=学号后4位, f1=学号后3位, D=0.70, w=16
f_in = 25_000_000
for name, f in [("N_SEL0", 2497), ("N_SEL1", 497)]:
    exact = f_in / f
    n = round(exact)
    th = round(0.70 * n)
    print(f"{name}: exact={exact:.9f} N={n} TH={th} "
          f"f_act={f_in/n:.6f} duty={th/n*100:.6f}% "
          f"err_f={(f_in/n-f)/f*100:.6f}%")
# 输出（学号 2025000000）：
# N_SEL0: exact=10012.014417301 N=10012 TH=7008 f_act=2497.003596 duty=69.996005%
# N_SEL1: exact=50301.810865191 N=50302 TH=35211 f_act=496.998131 duty=69.999205%
```

注意 `round` 用 Python 的银行家舍入时对 `.5` 会取偶；误差要求 <1% 时影响可忽略，
但报告里应写「四舍五入到最近整数」。

### P5.2 Verilog 模板

```verilog
module <MOD>_div (
    input  wire clk_in,        // <f_in>，例 25MHz
    input  wire sel,           // 0: <f0>Hz, 1: <f1>Hz
    output reg  clk_out        // 占空比 <D>
);
    // N = round(f_in/f_out)；TH = round(D*N)；位宽 w 满足 2**w > max(N)-1
    localparam [15:0] N_SEL0  = 16'd10012;
    localparam [15:0] N_SEL1  = 16'd50302;
    localparam [15:0] TH_SEL0 = 16'd7008;
    localparam [15:0] TH_SEL1 = 16'd35211;

    wire [15:0] N  = sel ? N_SEL1  : N_SEL0;
    wire [15:0] TH = sel ? TH_SEL1 : TH_SEL0;
    reg  [15:0] Q;

    initial begin
        Q = 16'd0;
        clk_out = 1'b0;
    end

    always @(posedge clk_in) begin
        if (Q == N - 16'd1) Q <= 16'd0;   // 计数 0..N-1
        else                Q <= Q + 16'd1;
        if (Q < TH) clk_out <= 1'b1;      // 0..TH-1 为高 → 占空比 TH/N
        else        clk_out <= 1'b0;
    end
endmodule
```

若用「sel 变化时清零」的稳妥版：`reg sel_d; always @(posedge clk_in) sel_d<=sel;`
再在计数块里 `if (sel != sel_d) Q <= 0;`（demo 未做，属可选增强）。

---

## P6 动态扫描显示（3 位学号）

```verilog
module <MOD>_scan (
    input  wire       clk,          // 扫描时钟 CLK1(PIN_89)，建议 1kHz
    output wire [7:0] seg,          // 位选，高有效，只用 [2:0]
    output wire       a,b,c,d,e,f,g
);
    // 学号后 3 位：<d2><d1><d0>，例如 497 → DATA2=4, DATA1=9, DATA0=7
    localparam [3:0] DATA0 = 4'd7;   // 个位
    localparam [3:0] DATA1 = 4'd9;   // 十位
    localparam [3:0] DATA2 = 4'd4;   // 百位
    localparam [3:0] DATA3 = 4'd0;   // 保留

    wire [1:0] sel;
    wire [3:0] Y;
    wire [6:0] seg7;

    // 2-3 线译码（one-hot）；未用位恒 0
    assign seg[0]   = ~sel[1] & ~sel[0];
    assign seg[1]   = ~sel[1] &  sel[0];
    assign seg[2]   =  sel[1] & ~sel[0];
    assign seg[7:3] = 5'b00000;
    assign {g,f,e,d,c,b,a} = seg7;      // 位序固定 {g,f,e,d,c,b,a}

    <MOD>_1 u_scan  (.clk(clk), .Q(sel));              // 模 3 计数器
    <MOD>_2 u_mux   (.data0(DATA0), .data1(DATA1),
                     .data2(DATA2), .data3(DATA3),
                     .sel(sel), .Y(Y));                 // 4 选 1
    <MOD>_3 u_decode(.din(Y), .dout(seg7));            // 7 段译码
endmodule
```

子模块：模 3 计数器

```verilog
module <MOD>_1 (input wire clk, output reg [1:0] Q);
initial Q = 2'd0;
always @(posedge clk)
    Q <= (Q == 2'd2) ? 2'd0 : Q + 2'd1;
endmodule
```

---

## P7 有限状态机（两段式 Moore，按键消抖模板）

```verilog
module <MOD>_debounce (
    input  wire clk,       // 1ms 采样时钟（1kHz）
    input  wire sw,        // 原始按键
    output wire out        // 去抖输出
);
    // 1) 两级同步
    reg sw_meta, sw_sync;
    always @(posedge clk) begin
        sw_meta <= sw;
        sw_sync <= sw_meta;
    end

    localparam [1:0] S0 = 2'd0, S1 = 2'd1, S2 = 2'd2, S3 = 2'd3;
    reg [1:0] state, next_state;
    reg [4:0] cnt;                         // 0..STABLE-1，STABLE=30 → 5 位
    localparam [4:0] STABLE = 5'd29;

    initial begin
        sw_meta = 0; sw_sync = 0; state = S0; cnt = 0;
    end

    // 2) 组合：次态（每个状态都列 + default）
    always @(*) begin
        case (state)
            S0: next_state =  sw_sync ? S1 : S0;
            S1: next_state = !sw_sync ? S0 : (cnt == STABLE ? S2 : S1);
            S2: next_state =  sw_sync ? S2 : S3;
            S3: next_state =  sw_sync ? S2 : (cnt == STABLE ? S0 : S3);
            default: next_state = S0;
        endcase
    end

    // 3) 时序：状态寄存器 + 稳定计数
    always @(posedge clk) begin
        if (next_state != state)            cnt <= 5'd0;
        else if (state == S1 || state == S3) cnt <= cnt + 5'd1;
        state <= next_state;
    end

    // 4) 摩尔输出
    assign out = (state == S2) || (state == S3);
endmodule
```

三段式（输出也打一拍，时序更好）把 `assign out` 换成：

```verilog
reg out_r;
always @(posedge clk) out_r <= (next_state == S2) || (next_state == S3);
assign out = out_r;   // 注意会滞后 1 个采样周期
```

课程示例 4.7 的通用 Moore 两段式格式（状态转移 + case 输出）见 `_exp7_spec.txt`；
若老师要求「状态图」，优先两段式（next_state 可被 Quartus State Machine Viewer 识别）。

---

## P8 Testbench 模板

### P8.1 组合电路自检（穷举 + 随机 + task 比对）

```verilog
`timescale 1ns / 1ps
module <TB>;
    reg  A, B, SEL;
    wire L;
    integer i, checks, errors;
    reg expected;

    <MOD> dut(.A(A), .B(B), .SEL(SEL), .L(L));

    task check_vector;
        input a_in, b_in, sel_in;
        begin
            A = a_in; B = b_in; SEL = sel_in;
            expected = sel_in ? b_in : a_in;
            #10;
            checks = checks + 1;
            if (L !== expected) begin
                errors = errors + 1;
                $display("FAIL t=%0t A=%b B=%b SEL=%b L=%b exp=%b",
                         $time, A, B, SEL, L, expected);
            end
        end
    endtask

    initial begin
        checks = 0; errors = 0;
        for (i = 0; i < 8; i = i + 1)
            check_vector(i[0], i[1], i[2]);                    // 穷举 8 组
        for (i = 0; i < 42; i = i + 1)
            check_vector({$random}%2, {$random}%2, {$random}%2); // 随机
        $display("checks=%0d errors=%0d", checks, errors);
        if (errors == 0) $display(">>> TEST PASSED <<<");
        else             $display(">>> TEST FAILED <<<");
        $finish;
    end

    initial begin
        #100000;
        $display("ERROR: timeout at %0t", $time);
        $finish;
    end
endmodule
```

### P8.2 时序电路激励（复位 + 使能 + 方向 + 边界）

```verilog
`timescale 1ns / 1ps
module <TB>;
    reg clk, clr, en, load, upd;
    wire [3:0] Q;
    wire CO;

    <MOD> dut(.clk(clk), .clr(clr), .en(en), .load(load),
              .upd(upd), .Q(Q), .CO(CO));

    initial clk = 1'b0;
    always #5 clk = ~clk;                 // 100MHz 等效；按实验改 #20/#500

    initial begin
        clr = 0; en = 0; load = 1; upd = 1;   // 先异步清零
        #12 clr = 1;
        #8  en = 1;                            // 加计数 1→10→1
        #110 en = 0;                           // 观察同步使能保持
        #20 en = 1; upd = 0;                   // 减计数 10→1
        #60 en = 0;
        #20 load = 0; #10 load = 1;            // 同步置数 Q=1
        #20 en = 1;                            // 继续
        #20 clr = 0; #20 clr = 1;              // 中途异步清零
        #30 $finish;
    end
endmodule
```

### P8.3 分频器测量 tb（打印跳变时刻，手算周期/占空比）

```verilog
`timescale 1ns / 1ps
module <TB>;
    reg clk_in, sel;
    wire clk_out;

    <MOD> dut(.clk_in(clk_in), .sel(sel), .clk_out(clk_out));

    initial clk_in = 1'b0;
    always #20 clk_in = ~clk_in;          // 40ns = 25MHz

    always @(clk_out)
        $display("t = %0d ns : clk_out = %b (sel=%b)", $time, clk_out, sel);

    initial begin
        sel = 0;
        #1201450;        // 约 3 个 2497Hz 周期后切换
        sel = 1;
        #4098550;        // 总长 5.3ms，约 2 个 497Hz 周期
        $finish;
    end
endmodule
```

### P8.4 VCD 导出（供平台渲染波形图）

```verilog
initial begin
    $dumpfile("<TB>.vcd");
    $dumpvars(0, <TB>);       // 0 = 全部层次
end
```

wlf 导出则是 sim.do 的参数（见 P10）；两者不要同时强求，平台用 VCD 更通用。

---

## P9 .qsf 模板（EP4CE6E22C8）

```tcl
# ---- 器件与顶层 ----
set_global_assignment -name FAMILY "Cyclone IV E"
set_global_assignment -name DEVICE EP4CE6E22C8
set_global_assignment -name TOP_LEVEL_ENTITY <P>_exp<N>
set_global_assignment -name ORIGINAL_QUARTUS_VERSION 18.1.0
set_global_assignment -name LAST_QUARTUS_VERSION "18.1.0 Lite Edition"
set_global_assignment -name PROJECT_OUTPUT_DIRECTORY output_files
set_global_assignment -name MIN_CORE_JUNCTION_TEMP 0
set_global_assignment -name MAX_CORE_JUNCTION_TEMP 85
set_global_assignment -name DEVICE_FILTER_PACKAGE TQFP
set_global_assignment -name DEVICE_FILTER_PIN_COUNT 144
set_global_assignment -name DEVICE_FILTER_SPEED_GRADE 8
set_global_assignment -name ERROR_CHECK_FREQUENCY_DIVISOR 1
set_global_assignment -name NOMINAL_CORE_SUPPLY_VOLTAGE 1.2V

# ---- 源文件：子模块在前、顶层在后（testbench 不加入综合工程）----
set_global_assignment -name VERILOG_FILE <P>_exp<N>_1.v
set_global_assignment -name VERILOG_FILE <P>_exp<N>_2.v
set_global_assignment -name VERILOG_FILE <P>_exp<N>.v

# ---- 引脚（按实验要求逐条替换；总线按位写；注释单独成行）----
# clk -> CLK0(PIN_88)
set_location_assignment PIN_88 -to clk
# en -> SW1(PIN_31)
set_location_assignment PIN_31 -to en
# Q[3:0] -> LED3..LED0
set_location_assignment PIN_54 -to Q[3]
set_location_assignment PIN_52 -to Q[2]
set_location_assignment PIN_50 -to Q[1]
set_location_assignment PIN_46 -to Q[0]
# CO -> LED4(PIN_58)
set_location_assignment PIN_58 -to CO

# ---- 双功能引脚必须设置（PIN_6/8/13 作为普通 IO）----
set_global_assignment -name RESERVE_DATA1_AFTER_CONFIGURATION "Use as regular IO"
set_global_assignment -name RESERVE_FLASH_NCE_AFTER_CONFIGURATION "Use as regular IO"

# ---- 综合/分区（Quartus 自动生成，保留即可）----
set_instance_assignment -name PARTITION_HIERARCHY root_partition -to | -section_id Top
set_global_assignment -name PARTITION_NETLIST_TYPE SOURCE -section_id Top
set_global_assignment -name PARTITION_FITTER_PRESERVATION_LEVEL PLACEMENT_AND_ROUTING -section_id Top
set_global_assignment -name PARTITION_COLOR 16764057 -section_id Top
```

引脚速查（`pins.txt`，EP4CE6E22C8）：

| 功能 | PIN |
|---|---|
| SW0~SW4（Key0~Key4） | 24, 31, 30, 33, 32 |
| SW9/SW10/SW12（双功能 13/6/8） | 13, 6, 8 |
| LED0~LED7 | 46, 50, 52, 54, 58, 53, 51, 49 |
| LED8~LED16 | 24, 31, 30, 33, 32, 42, 39, 44, 43 |
| CLK0 / CLK1 | 88 / 89 |
| 段 a,b,c,d,e,f,g,dp | 112,100,104,111,106,110,103,105 |
| 位选 SEG0~SEG7 | 119,126,115,125,114,121,113,120 |

注意：LED8~LED16 与 SW0~SW4 是**同一批引脚**（复用），同一工程里不能既当输入又当输出。

---

## P10 ModelSim 脚本模板

### P10.1 sim.do（批处理 + 保留 wlf）

```tcl
# 用法：工程目录下  vsim -c -do sim.do
if {[file exists work]} { vdel -all -lib work }
vlib work
vmap work work

# 子模块在前、顶层/测试平台在后
vlog -work work <P>_exp<N>_1.v
vlog -work work <P>_exp<N>_2.v
vlog -work work <P>_exp<N>.v
vlog -work work <P>_exp<N>_test.v

vsim -c -nowlfdeleteonquit -wlf <P>_exp<N>_test.wlf \
     -do "log -r /<TB>/*; run -all; quit -f" work.<TB>
```
（`-nowlfdeleteonquit` 必须加，否则 `-c` 退出时 wlf 会被删。）

### P10.2 wave_view.do（GUI 看波形）

```tcl
# 用法：vsim -gui -do "do wave_view.do" work.<TB>
delete wave *
configure wave -namecolwidth 200
configure wave -valuecolwidth 70
configure wave -timelineunits ns

add wave -divider "输入"
add wave -label clk sim:/<TB>/clk
add wave -label en  sim:/<TB>/en
add wave -divider "输出"
add wave -label Q   -radix unsigned sim:/<TB>/dut/Q
add wave -label CO  sim:/<TB>/dut/CO
run -all
wave zoom full
```

### P10.3 一次性 VCD 生成（无 GUI）

```tcl
vsim -c work.<TB> -do "run -all; quit -f"
```
配合 tb 里的 `$dumpfile/$dumpvars` 即得到可直接给平台渲染的 VCD。

---

## P11 文件清单自检（生成完对照）

```
<P>_exp<N>.v            顶层/单模块（module 名 = 文件名 = TOP_LEVEL_ENTITY）
<P>_exp<N>_1.v          子模块 1（如有）
<P>_exp<N>_2.v          子模块 2（如有）
<P>_exp<N>_3.v          子模块 3（如有）
<P>_exp<N>_test.v       testbench（module <P>_exp<N>_test）
<P>_exp<N>.qpf          由 Quartus 新建工程生成
<P>_exp<N>.qsf          引脚/文件/顶层约束
sim.do                  ModelSim 批处理
wave_view.do            ModelSim 波形查看（可选）
<P>_exp<N>_test.wlf     仿真结果（提交要求）
```

---

## P12 边沿检测 + 定宽脉冲 + 多脉冲序列（exp8 外星萤火虫）

**适用**：要求「检测输入上升沿 → 输出固定宽度脉冲」「与输入同频同相、脉宽固定」
「双脉冲/三脉冲序列」；输入信号频率/占空比可变，输出脉宽由系统时钟定时。

### P12.1 时间↔周期换算（先算再做）

| 系统时钟 | 0.1ms | 0.3ms | 0.5ms | 1ms |
|---|---|---|---|---|
| 6MHz（exp8） | 600 | 1800 | 3000 | 6000 |
| 50MHz（通用） | 5000 | 15000 | 25000 | 50000 |

`N = round(T_pulse × f_clk)`；计数范围 `0..N-1`，判 `cnt == N-1` 归零。

### P12.2 两级同步 + 沿检测（所有异步输入都先过）

```verilog
reg sig_t1, sig_t2;
always @(posedge clk) begin
    sig_t1 <= sig;       // 上一拍
    sig_t2 <= sig_t1;    // 上上拍
    // 上升沿: sig_t2==0 && sig_t1==1  下降沿: sig_t2==1 && sig_t1==0
    if (sig_t2 == 1'b0 && sig_t1 == 1'b1) begin
        // 检测到上升沿，执行动作
    end
end
```

延迟 ≈ 3 个系统时钟（2 级同步 + 1 级状态更新）；需要更小延迟就提高系统时钟。

### P12.3 定宽脉冲发生器（输出与输入同频同相、宽度固定）

```verilog
localparam integer W = 1800;   // 0.3ms @ 6MHz
reg [10:0] cnt;
reg out_pulse;
always @(posedge clk) begin
    in_t1 <= in;  in_t2 <= in_t1;
    if (in_t2 == 1'b0 && in_t1 == 1'b1) begin   // 每次输入上升沿都重触发
        out_pulse <= 1'b1;
        cnt <= 11'd0;
    end
    else if (out_pulse) begin
        if (cnt == W - 1) begin
            out_pulse <= 1'b0;
            cnt <= 11'd0;
        end
        else cnt <= cnt + 1'b1;
    end
end
```

- 脉宽 = W 个时钟周期（高电平从检测沿后的那一拍算起，共 W 拍）；
- 输入周期 > 输出脉宽时每个输入周期都产生一个固定宽脉冲；
- 输入周期 < 输出脉宽时会被下一次重触发「续上」，脉宽仍由最后一次沿决定。

### P12.4 多脉冲序列（双脉冲 / 三脉冲）

用「相位计数 + 分段比较」：每段 600 拍（0.1ms）高/低交替。

```verilog
// 启动：f1 上升沿 → gen=1, cnt=0, f2=1
// 双脉冲（总 1800 拍：高 0.1ms + 低 0.1ms + 高 0.1ms）
if (cnt == 12'd1799) begin gen <= 1'b0; f2 <= 1'b0; end
else begin
    cnt <= cnt + 1'b1;
    f2 <= (cnt < 12'd600) || (cnt >= 12'd1200);
end
// 三脉冲（总 3000 拍：高/低/高/低/高 各 600 拍）
if (cnt == 12'd2999) begin gen <= 1'b0; f2 <= 1'b0; end
else begin
    cnt <= cnt + 1'b1;
    f2 <= (cnt < 12'd600) || (cnt >= 12'd1200 && cnt < 12'd1800)
          || (cnt >= 12'd2400);
end
```

- 脉冲串进行中忽略新的启动沿（`gen` 标志）；结束后等待下一个上升沿；
- 模式选择（sta）用同步后的值；若要求启动时锁存模式，在启动沿把 `sta_t2` 存入 `mode`；
- 「离开边界变信虫」= 模式优先：`if (p_sync == 0) f2 <= f1_d; else ...`。

### P12.5 testbench 测量要点（脉宽/相位/脉冲个数）

- 6MHz 时钟：``always #83.333 clk = ~clk;``（周期 166.666ns）；
- 用 `time` 记录上升沿时刻：`@(posedge f1); t1=$time;` 或每 10ns 轮询；
- 测脉宽：`t_rise=$time; @(negedge f1); width=$time-t_rise;`，断言
  `width` 在 300µs±5µs（或 100µs±2µs）内；
- 测相位：`t0=$time`（f0 上升沿）→ `@(posedge f1)` 得到 `t1`，断言 `t1-t0 <= 3µs`；
- 测双/三脉冲：在 f2 上升沿后按 50µs 间隔采样（+50→1, +150→0, +250→1, +350→0；
  三脉冲再加 +450→1, +550→0）；
- 分段激励：`task f0_pulse(high_ns, period_ns);` 依次跑
  0.3ms/1ms、0.5ms/1ms、0.1ms/1.25ms，再切 p/sta 重跑；总时长约 18ms 覆盖 6 阶段。

### P12.6 exp8 顶层模板

```verilog
module W4C4_2025000000_exp8 (
    input  wire clk,   // 6MHz, CLK0(PIN_88) 或 CLK1(PIN_89)
    input  wire f0,    // 虫后信号, ECLK(PIN_23)
    input  wire p,     // 0=不在边界, SW0(PIN_24)
    input  wire sta,   // 0=安全/1=敌人, SW1(PIN_31)
    output wire f1,    // 信虫发光, LED0(PIN_46)
    output wire f2     // 防卫信号, LED1(PIN_50)
);
    W4C4_2025000000_exp8_1 u_worm (.clk(clk), .f0(f0), .f1(f1));
    W4C4_2025000000_exp8_2 u_sentinel (.clk(clk), .f1(f1), .p(p), .sta(sta), .f2(f2));
endmodule
```
