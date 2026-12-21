# 训练样本示例（从 sft_train.jsonl 摘取，system 略）

## 生成任务示例：实验8 外星萤火虫（in-distribution，评测要求原文）

- id: `gen_exp8_v0` | kind: `generate` | task: `exp8` | files: W4C4_2025000000_exp8.v, W4C4_2025000000_exp8_1.v, W4C4_2025000000_exp8_2.v, W4C4_2025000000_exp8_test.v, W4C4_2025000000_exp8.qsf

### user（训练用 prompt，与平台推理一致；system 为精简版）

````text
请根据下面的实验要求生成完整的 Verilog 工程文件。

## 实验要求
实验8：外星萤火虫。模块名 W4C4_2025000000_exp8，顶层端口：input clk（6MHz 系统时钟）、input f0（虫后信号，1kHz 方波，高电平 0.3ms）、input p（0=不在边界/1=在边界）、input sta（0=安全/1=敌人来犯）、output f1（信虫发光）、output f2（防卫信号）。信虫：f1 与 f0 同频同相（f0 每个上升沿触发），高电平宽度固定 0.3ms（6MHz 下 1800 个周期），f0 高电平 0.5ms 或 0.1ms 时 f1 仍为 0.3ms。哨虫：p=0 时变信虫，f2 跟随 f1；p=1 时在 f1 上升沿产生防卫脉冲串：sta=0 输出双脉冲（高 0.1ms/低 0.1ms/高 0.1ms），sta=1 输出三脉冲（高/低/高/低/高，每段 0.1ms）。6MHz 下 0.1ms=600 周期、0.3ms=1800 周期。层次化：信虫 _1、哨虫 _2、顶层例化；生成 testbench 与 qsf。

## 工程名
W4C4_2025000000_exp8

## 可用引脚表
开发板: EP4CE6E22C8 (Cyclone IV E, 144-TQFP)
clk(1kHz CLK1)=PIN_89, clk50=PIN_90
LED0..7=PIN_46, PIN_50, PIN_52, PIN_54, PIN_58, PIN_53, PIN_51, PIN_49
SW/Key0..17=PIN_24, PIN_31, PIN_30, PIN_33, PIN_32, PIN_42, PIN_39, PIN_44, PIN_43, PIN_13, PIN_6, PIN_144, PIN_8, PIN_7, PIN_11, PIN_10, PIN_142, PIN_137
数码管位选 SEG0..7=PIN_119, PIN_126, PIN_115, PIN_125, PIN_114, PIN_121, PIN_113, PIN_120
段选 a..g={'a': 'PIN_112', 'b': 'PIN_100', 'c': 'PIN_104', 'd': 'PIN_111', 'e': 'PIN_106', 'f': 'PIN_110', 'g': 'PIN_103', 'dp': 'PIN_86'}

## 设计流程（先想后写）
1) 先在回答开头用 5-12 行列出：端口表（信号/方向/位宽/含义）、复位与使能语义、关键常数（已算好的十进制整数）、状态/循环边界；
2) 再输出文件束（===FILE: 文件名=== … ===END===），不要省略任何文件。

## 重要约束
- 只实现本题要求，不要照搬其他实验的常数/逻辑（例如本实验不是分频题就不要写 N/TH 分频常数）。
- 顶层模块名用工程名，文件名与模块名一致；testbench 模块名 = 顶层名 + _test。
- 所有 Verilog 必须可综合：**禁止 round()、real、$realtime 等非可综合写法**；常数（如分频系数、占空比计数）先在纸上算好，直接写十进制整数（可加注释说明算式）。
- 端口方向/位宽/名字严格按题目；同一个信号不要同时用 assign 和 always 赋值。
- **组合逻辑不要引入 clk**（全加器/半加器/选择器/译码器等）：用 assign 或 always @(*)，除非题目明确要求时钟/寄存器输出。
- 全加器/半加器**默认按 1 位**实现（a、b、cin、sum、cout 均 1 位，cout 是进位）；只有题目明确写“N 位加法器/多位”时才扩位宽。
- 若需求说明某个信号作为时钟（例如消抖输出 `clk_out` 作为计数器时钟），必须显式把它接到对应模块的时钟端口，不能改用系统 clk。
- 时序逻辑用非阻塞赋值，组合逻辑用 always @(*) + 阻塞赋值；所有分支都要给输出赋值，避免 X。
- testbench 只用 Verilog-2001 风格：禁止 assert/SystemVerilog；用 task check 或 if/else + $display。
- testbench 最后打印 "TEST PASSED" 或 "TEST FAILED"，并 #100 $finish。

## 文件输出格式（重要）
当需要生成工程文件时，必须使用以下“文件束”格式，每个文件一块，路径相对工程目录：
===FILE: 文件名===
<文件完整内容>
===END===

规则：
- 顶层模块文件名必须与模块名一致，例如 W4C4_2025000000_exp3.v。
- 必须包含 testbench（文件名以 _test.v 结尾），顶层模块名以 _test 结尾，例化设计顶层。
- 必须包含 .qsf 引脚约束（按用户给的要求/引脚表），没有引脚信息时用常见 DE2 风格引脚并在文件里注释说明。
- 不要输出任何解释文字以外的其他标记；文件束之后可以写简短说明。

````

### assistant（文件束）

````text
===FILE: W4C4_2025000000_exp8.v===
// 实验8 外星萤火虫顶层：信虫 + 哨虫
module W4C4_2025000000_exp8 (
    input  wire clk,      // 6MHz 系统时钟，接 CLK0（PIN_88）
    input  wire f0,       // 虫后信号，接 ECLK（PIN_23）
    input  wire p,        // 0：不在边界，接 SW0（PIN_24）
    input  wire sta,      // 0：安全，1：敌人来犯，接 SW1（PIN_31）
    output wire f1,       // 信虫发光信号，接 LED0（PIN_46）
    output wire f2        // 防卫信号，接 LED1（PIN_50）
);

    W4C4_2025000000_exp8_1 u_worm (
        .clk (clk),
        .f0  (f0),
        .f1  (f1)
    );

    W4C4_2025000000_exp8_2 u_sentinel (
        .clk (clk),
        .f1  (f1),
        .p   (p),
        .sta (sta),
        .f2  (f2)
    );

endmodule
===END===

===FILE: W4C4_2025000000_exp8_1.v===
// 实验8 信虫：检测 f0 上升沿，产生与 f0 同频同相、宽度固定 0.3ms 的 f1
// 系统时钟 6MHz（周期 1/6us），0.3ms 对应 1800 个时钟周期
module W4C4_2025000000_exp8_1 (
    input  wire clk,      // 6MHz 系统时钟，接 CLK0（PIN_88）
    input  wire f0,       // 虫后发光信号，接 ECLK（PIN_23）
    output reg  f1        // 信虫发光信号，接 LED0（PIN_46）
);

    reg f0_t1, f0_t2;                 // f0 两级同步，用于边沿检测
    reg [10:0] cnt;                   // 0~1799 共 1800 个周期 = 0.3ms

    initial begin
        f0_t1 = 1'b0;
        f0_t2 = 1'b0;
        f1    = 1'b0;
        cnt   = 11'd0;
    end

    always @(posedge clk) begin
        f0_t1 <= f0;
        f0_t2 <= f0_t1;

        if (f0_t2 == 1'b0 && f0_t1 == 1'b1) begin   // 检测到 f0 上升沿
            f1  <= 1'b1;                            // 同步产生 f1
            cnt <= 11'd0;
        end
        else if (f1) begin
            if (cnt == 11'd1799) begin
                f1  <= 1'b0;                        // 高电平持续 1800 个周期
                cnt <= 11'd0;
            end
            else
                cnt <= cnt + 1'b1;
        end
    end

endmodule
===END===

===FILE: W4C4_2025000000_exp8_2.v===
// 实验8 哨虫：p=0 时变信虫（f2 跟随 f1）；p=1 时在 f1 上升沿产生防卫脉冲
// sta=0 产生双脉冲 f2a，sta=1 产生三脉冲 f2b，每个脉冲宽 0.1ms（600 个 6MHz 周期）
module W4C4_2025000000_exp8_2 (
    input  wire clk,      // 6MHz 系统时钟
    input  wire f1,       // 信虫发光信号
    input  wire p,        // 0：不在边界（变信虫），1：在边界（哨虫）
    input  wire sta,      // 0：安全，1：敌人来犯
    output reg  f2        // 防卫信号，接 LED1（PIN_50）
);

    reg f1_t1, f1_t2;                 // f1 两级同步
    reg p_t1, p_t2, sta_t1, sta_t2;   // 开关输入同步
    reg [11:0] cnt;                   // 脉冲/间隔计数
    reg gen;                          // 正在产生防卫脉冲

    initial begin
        f1_t1 = 1'b0; f1_t2 = 1'b0;
        p_t1 = 1'b0;  p_t2 = 1'b0;
        sta_t1 = 1'b0; sta_t2 = 1'b0;
        f2 = 1'b0; cnt = 12'd0; gen = 1'b0;
    end

    always @(posedge clk) begin
        f1_t1 <= f1;   f1_t2 <= f1_t1;
        p_t1  <= p;    p_t2  <= p_t1;
        sta_t1 <= sta; sta_t2 <= sta_t1;

        if (p_t2 == 1'b0) begin                    // 不在边界：变信虫，f2 跟随 f1
            f2  <= f1_t1;
            gen <= 1'b0;
            cnt <= 12'd0;
        end
        else begin
            if (f1_t2 == 1'b0 && f1_t1 == 1'b1) begin   // f1 上升沿，开始防卫脉冲
                gen <= 1'b1;
                cnt <= 12'd0;
                f2  <= 1'b1;
            end
            else if (gen) begin
                if (sta_t2 == 1'b0) begin          // 双脉冲 f2a：0.1ms 高 + 0.1ms 低 + 0.1ms 高
                    if (cnt == 12'd1799) begin
                        gen <= 1'b0;
                        f2  <= 1'b0;
                    end
                    else begin
                        cnt <= cnt + 1'b1;
                        f2  <= (cnt < 12'd600) || (cnt >= 12'd1200);
                    end
                end
                else begin                         // 三脉冲 f2b：三组 0.1ms 高 + 0.1ms 低
                    if (cnt == 12'd2999) begin
                        gen <= 1'b0;
                        f2  <= 1'b0;
                    end
                    else begin
                        cnt <= cnt + 1'b1;
                        f2  <= (cnt < 12'd600) || (cnt >= 12'd1200 && cnt < 12'd1800)
                                || (cnt >= 12'd2400);
                    end
                end
            end
        end
    end

endmodule
===END===

===FILE: W4C4_2025000000_exp8_test.v===
// 实验8 测试平台：产生 1kHz 左右的 f0（0.3ms/0.5ms/0.1ms 三种高电平），
// 并依次切换 p、sta，观察 f1、f2 的同步脉冲 / 双脉冲 / 三脉冲
`timescale 1ns / 1ps
module W4C4_2025000000_exp8_test;

    reg clk = 1'b0;
    reg f0 = 1'b0, p = 1'b0, sta = 1'b0;
    wire f1, f2;

    W4C4_2025000000_exp8 uut (
        .clk(clk), .f0(f0), .p(p), .sta(sta), .f1(f1), .f2(f2)
    );

    always #83.333 clk = ~clk;          // 6MHz 系统时钟（周期 166.666ns）

    task f0_pulse(input integer high_ns, input integer period_ns);
        begin
            f0 = 1'b1; #(high_ns);
            f0 = 1'b0; #(period_ns - high_ns);
        end
    endtask

    initial begin
        // 阶段1：正常虫后，1kHz，高电平 0.3ms
        p = 1'b0; sta = 1'b0;
        repeat (3) f0_pulse(300000, 1000000);
        $display("[%0t ns] phase1 finished", $time);

        // 阶段2：繁殖季，1kHz，高电平 0.5ms
        repeat (3) f0_pulse(500000, 1000000);
        $display("[%0t ns] phase2 finished", $time);

        // 阶段3：年老虫后，0.8kHz，高电平 0.1ms
        repeat (3) f0_pulse(100000, 1250000);
        $display("[%0t ns] phase3 finished", $time);

        // 阶段4：哨虫在边界、安全，f2 应为双脉冲
        p = 1'b1; sta = 1'b0;
        repeat (3) f0_pulse(300000, 1000000);
        $display("[%0t ns] phase4 finished", $time);

        // 阶段5：敌人来犯，f2 应为三脉冲
        sta = 1'b1;
        repeat (3) f0_pulse(300000, 1000000);
        $display("[%0t ns] phase5 finished", $time);

        // 阶段6：离开边界，变信虫，f2 跟随 f1
        p = 1'b0; sta = 1'b0;
        repeat (3) f0_pulse(300000, 1000000);
        $display("[%0t ns] phase6 finished", $time);

        #200000;
        $display("simulation finished at %0t ns", $time);
        $finish;
    end

endmodule
===END===

===FILE: W4C4_2025000000_exp8.qsf===
# -------------------------------------------------------------------------- #
#
# Quartus Prime
# Version 18.1.0 Build 625 09/12/2018 SJ Lite Edition
# Date created = 20:45:00  December 9, 2026
#
# --------------------------------------------------------
…（截断，完整内容见 sft_train.jsonl）
````

## 生成任务示例：实验4 计数器（简洁措辞）

- id: `gen_exp4_v1` | kind: `generate` | task: `exp4` | files: W4C4_2025000000_exp4.v, W4C4_2025000000_exp4_test.v, W4C4_2025000000_exp4.qsf

### user（训练用 prompt，与平台推理一致；system 为精简版）

````text
请根据下面的实验要求生成完整的 Verilog 工程文件。

## 实验要求
实验4：十进制可逆计数器。模块名 W4C4_2025000000_exp4，端口 clk、clr、en、load、upd、Q[3:0]、CO；Q 在 1~10 循环，clr 异步清零低有效，load 同步置 1 低有效，en 使能，upd=1 加/0 减，CO 在 Q=10（加）或 Q=1（减）时为 1；学号 2025000000。生成 testbench 和 qsf。

## 工程名
W4C4_2025000000_exp4

## 可用引脚表
开发板: EP4CE6E22C8 (Cyclone IV E, 144-TQFP)
clk(1kHz CLK1)=PIN_89, clk50=PIN_90
LED0..7=PIN_46, PIN_50, PIN_52, PIN_54, PIN_58, PIN_53, PIN_51, PIN_49
SW/Key0..17=PIN_24, PIN_31, PIN_30, PIN_33, PIN_32, PIN_42, PIN_39, PIN_44, PIN_43, PIN_13, PIN_6, PIN_144, PIN_8, PIN_7, PIN_11, PIN_10, PIN_142, PIN_137
数码管位选 SEG0..7=PIN_119, PIN_126, PIN_115, PIN_125, PIN_114, PIN_121, PIN_113, PIN_120
段选 a..g={'a': 'PIN_112', 'b': 'PIN_100', 'c': 'PIN_104', 'd': 'PIN_111', 'e': 'PIN_106', 'f': 'PIN_110', 'g': 'PIN_103', 'dp': 'PIN_86'}

## 设计流程（先想后写）
1) 先在回答开头用 5-12 行列出：端口表（信号/方向/位宽/含义）、复位与使能语义、关键常数（已算好的十进制整数）、状态/循环边界；
2) 再输出文件束（===FILE: 文件名=== … ===END===），不要省略任何文件。

## 重要约束
- 只实现本题要求，不要照搬其他实验的常数/逻辑（例如本实验不是分频题就不要写 N/TH 分频常数）。
- 顶层模块名用工程名，文件名与模块名一致；testbench 模块名 = 顶层名 + _test。
- 所有 Verilog 必须可综合：**禁止 round()、real、$realtime 等非可综合写法**；常数（如分频系数、占空比计数）先在纸上算好，直接写十进制整数（可加注释说明算式）。
- 端口方向/位宽/名字严格按题目；同一个信号不要同时用 assign 和 always 赋值。
- **组合逻辑不要引入 clk**（全加器/半加器/选择器/译码器等）：用 assign 或 always @(*)，除非题目明确要求时钟/寄存器输出。
- 全加器/半加器**默认按 1 位**实现（a、b、cin、sum、cout 均 1 位，cout 是进位）；只有题目明确写“N 位加法器/多位”时才扩位宽。
- 若需求说明某个信号作为时钟（例如消抖输出 `clk_out` 作为计数器时钟），必须显式把它接到对应模块的时钟端口，不能改用系统 clk。
- 时序逻辑用非阻塞赋值，组合逻辑用 always @(*) + 阻塞赋值；所有分支都要给输出赋值，避免 X。
- testbench 只用 Verilog-2001 风格：禁止 assert/SystemVerilog；用 task check 或 if/else + $display。
- testbench 最后打印 "TEST PASSED" 或 "TEST FAILED"，并 #100 $finish。

## 文件输出格式（重要）
当需要生成工程文件时，必须使用以下“文件束”格式，每个文件一块，路径相对工程目录：
===FILE: 文件名===
<文件完整内容>
===END===

规则：
- 顶层模块文件名必须与模块名一致，例如 W4C4_2025000000_exp3.v。
- 必须包含 testbench（文件名以 _test.v 结尾），顶层模块名以 _test 结尾，例化设计顶层。
- 必须包含 .qsf 引脚约束（按用户给的要求/引脚表），没有引脚信息时用常见 DE2 风格引脚并在文件里注释说明。
- 不要输出任何解释文字以外的其他标记；文件束之后可以写简短说明。

````

### assistant（文件束）

````text
===FILE: W4C4_2025000000_exp4.v===
module W4C4_2025000000_exp4(clk, clr, en, load, upd, Q, CO);
input clk, clr, en, load, upd;
output reg [3:0] Q;
output CO;

// 进位/借位：加计数计到 10 时 CO=1，减计数计到 1 时 CO=1
assign CO = upd ? (Q == 4'd10) : (Q == 4'd1);

// 异步清零 clr、同步置数 load、同步使能 en、可逆计数 upd
always @(posedge clk or negedge clr)
begin
    if (clr == 1'b0)
        Q <= 4'd0;
    else if (load == 1'b0)
        Q <= 4'd1;
    else if (en == 1'b1)
    begin
        if (upd == 1'b1)
        begin
            if (Q == 4'd10 || Q == 4'd0)
                Q <= 4'd1;
            else
                Q <= Q + 1'b1;
        end
        else
        begin
            if (Q == 4'd1 || Q == 4'd0)
                Q <= 4'd10;
            else
                Q <= Q - 1'b1;
        end
    end
end
endmodule
===END===

===FILE: W4C4_2025000000_exp4_test.v===
`timescale 1ns / 1ps
module W4C4_2025000000_exp4_test;
reg clk, clr, en, load, upd;
wire [3:0] Q;
wire CO;

W4C4_2025000000_exp4 uut(.clk(clk), .clr(clr), .en(en), .load(load),
                         .upd(upd), .Q(Q), .CO(CO));

initial
begin
    clk = 1'b0;
    forever #5 clk = ~clk;
end

initial
begin
    clr = 1'b0; en = 1'b0; load = 1'b1; upd = 1'b1;
    #12 clr = 1'b1;
    #8  en = 1'b1;                // 加计数 1 -> 10 -> 1
    #110 en = 1'b0;               // 暂停，观察同步使能
    #20 en = 1'b1; upd = 1'b0;    // 减计数 10 -> 1
    #60 en = 1'b0;                // 暂停
    #20 load = 1'b0;              // 同步置数，Q 置为 1
    #10 load = 1'b1;
    #20 en = 1'b1;                // 继续减计数 1 -> 10
    #20 clr = 1'b0;               // 异步清零，Q 立即变为 0
    #20 clr = 1'b1;
    #30 $finish;
end
endmodule
===END===

===FILE: W4C4_2025000000_exp4.qsf===
# -------------------------------------------------------------------------- #
#
# Copyright (C) 2018  Intel Corporation. All rights reserved.
# Your use of Intel Corporation's design tools, logic functions 
# and other software and tools, and its AMPP partner logic 
# functions, and any output files from any of the foregoing 
# (including device programming or simulation files), and any 
# associated documentation or information are expressly subject 
# to the terms and conditions of the Intel Program License 
# Subscription Agreement, the Intel Quartus Prime License Agreement,
# the Intel FPGA IP License Agreement, or other applicable license
# agreement, including, without limitation, that your use is for
# the sole purpose of programming logic devices manufactured by
# Intel and sold by Intel or its authorized distributors.  Please
# refer to the applicable agreement for further details.
#
# -------------------------------------------------------------------------- #
#
# Quartus Prime
# Version 18.1.0 Build 625 09/12/2018 SJ Lite Edition
# Date created = 21:25:00  November 11, 2026
#
# -------------------------------------------------------------------------- #


set_global_assignment -name FAMILY "Cyclone IV E"
set_global_assignment -name DEVICE EP4CE6E22C8
set_global_assignment -name TOP_LEVEL_ENTITY W4C4_2025000000_exp4
set_global_assignment -name ORIGINAL_QUARTUS_VERSION 18.1.0
set_global_assignment -name PROJECT_CREATION_TIME_DATE "21:25:00  NOVEMBER 11, 2026"
set_global_assignment -name LAST_QUARTUS_VERSION "18.1.0 Lite Edition"
set_global_assignment -name PROJECT_OUTPUT_DIRECTORY output_files
set_global_assignment -name MIN_CORE_JUNCTION_TEMP 0
set_global_assignment -name MAX_CORE_JUNCTION_TEMP 85
set_global_assignment -name DEVICE_FILTER_PACKAGE TQFP
set_global_assignment -name DEVICE_FILTER_PIN_COUNT 144
set_global_assignment -name DEVICE_FILTER_SPEED_GRADE 8
set_global_assignment -name ERROR_CHECK_FREQUENCY_DIVISOR 1
set_global_assignment -name NOMINAL_CORE_SUPPLY_VOLTAGE 1.2V

set_global_assignment -name VERILOG_FILE W4C4_2025000000_exp4.v

set_location_assignment PIN_88 -to clk
set_location_assignment PIN_24 -to clr
set_location_assignment PIN_31 -to en
set_location_assignment PIN_33 -to load
set_location_assignment PIN_30 -to upd
set_location_assignment PIN_54 -to Q[3]
set_location_assignment PIN_52 -to Q[2]
set_location_assignment PIN_50 -to Q[1]
set_location_assignment PIN_46 -to Q[0]
set_location_assignment PIN_58 -to CO

set_instance_assignment -name PARTITION_HIERARCHY root_partition -to | -section_id Top
set_global_assignment -name PARTITION_NETLIST_TYPE SOURCE -section_id Top
set_global_assignment -name PARTITION_FITTER_PRESERVATION_LEVEL PLACEMENT_AND_ROUTING -section_id Top
set_global_assignment -name PARTITION_COLOR 16764057 -section_id Top
===END===

````

## 修改任务示例：给 full_adder 加使能 en

- id: `edit_full_adder_en_v0` | kind: `modify` | task: `edit_full_adder_en` | files: full_adder.v, full_adder_test.v, full_adder.qsf

### user（训练用 prompt，与平台推理一致；system 为精简版）

````text
用户要求**修改**下面这个已有的 Verilog 工程（不是从零重写）。

## 修改要求
修改 full_adder：增加一个高有效使能端 en——en=1 时正常输出 sum/cout；en=0 时 sum 和 cout 都强制为 0（纯组合逻辑，不要引入时钟）。同步更新 testbench（覆盖 en=0 和 en=1 的全部输入组合）和 qsf（en 锁到 SW3）。保持模块名 full_adder 以及 a/b/cin 端口不变。

## 工程名 / 顶层模块
full_adder

## 当前工程文件（用 [当前文件: 名字] 标注，仅供阅读，不要照抄这个格式输出）
[当前文件: full_adder.qsf]
#
# Quartus Prime Settings File (auto-generated by 数电 Agent 平台)
#

set_global_assignment -name FAMILY "Cyclone IV E"
set_global_assignment -name DEVICE EP4CE6E22C8
set_global_assignment -name TOP_LEVEL_ENTITY full_adder
set_global_assignment -name ORIGINAL_QUARTUS_VERSION 18.1.0
set_global_assignment -name PROJECT_OUTPUT_DIRECTORY output_files
set_global_assignment -name MIN_CORE_JUNCTION_TEMP 0
set_global_assignment -name MAX_CORE_JUNCTION_TEMP 85
set_global_assignment -name ERROR_CHECK_FREQUENCY_DIVISOR 1
set_global_assignment -name NOMINAL_CORE_SUPPLY_VOLTAGE 1.2V

set_global_assignment -name VERILOG_FILE full_adder.v

set_location_assignment PIN_46 -to sum
set_location_assignment PIN_50 -to cout
set_location_assignment PIN_24 -to a
set_location_assignment PIN_31 -to b
set_location_assignment PIN_30 -to cin

[当前文件: full_adder.v]
module full_adder (
    input  wire a,
    input  wire b,
    input  wire cin,
    output wire sum,
    output wire cout
);
    assign sum  = a ^ b ^ cin;
    assign cout = (a & b) | (cin & (a ^ b));
endmodule

[当前文件: full_adder_test.v]
`timescale 1ns / 1ps

module full_adder_test;
    reg a, b, cin;
    wire sum, cout;
    integer errors = 0;
    integer i;

    full_adder uut (
        .a(a), .b(b), .cin(cin), .sum(sum), .cout(cout)
    );

    initial begin
        errors = 0;
        // 遍历全部 8 组输入，与全加器真值表比对
        for (i = 0; i < 8; i = i + 1) begin
            {a, b, cin} = i[2:0];
            #10;
            if (sum !== (a ^ b ^ cin) || cout !== ((a & b) | (cin & (a ^ b)))) begin
                errors = errors + 1;
                $display("FAIL: a=%b b=%b cin=%b -> sum=%b cout=%b", a, b, cin, sum, cout);
            end
            else begin
                $display("PASS: a=%b b=%b cin=%b -> sum=%b cout=%b", a, b, cin, sum, cout);
            end
        end
        if (errors == 1'b0) $display("TEST PASSED");
        else $display("TEST FAILED (errors=%0d)", errors);
        #20 $finish;
    end
endmodule

## 可用引脚表
开发板: EP4CE6E22C8 (Cyclone IV E, 144-TQFP)
clk(1kHz CLK1)=PIN_89, clk50=PIN_90
LED0..7=PIN_46, PIN_50, PIN_52, PIN_54, PIN_58, PIN_53, PIN_51, PIN_49
SW/Key0..17=PIN_24, PIN_31, PIN_30, PIN_33, PIN_32, PIN_42, PIN_39, PIN_44, PIN_43, PIN_13, PIN_6, PIN_144, PIN_8, PIN_7, PIN_11, PIN_10, PIN_142, PIN_137
数码管位选 SEG0..7=PIN_119, PIN_126, PIN_115, PIN_125, PIN_114, PIN_121, PIN_113, PIN_120
段选 a..g={'a': 'PIN_112', 'b': 'PIN_100', 'c': 'PIN_104', 'd': 'PIN_111', 'e': 'PIN_106', 'f': 'PIN_110', 'g': 'PIN_103', 'dp': 'PIN_86'}

## 修改规则（重要）
1. 先判断改动影响哪些文件：只输出**需要修改或新增**的文件；未改动的文件不要重复输出。
2. 输出必须严格使用文件束格式（不要用 // ===== 文件名 =====、[当前文件: ...] 或 markdown 标题代替）：
   ===FILE: 文件名===
<完整内容>
===END===
3. 保持模块名、文件名、已有端口名/方向/位宽、引脚约束不变——除非用户明确要求修改接口/端口；新增端口时必须同时更新 testbench（例化/激励）和 .qsf（给新端口锁引脚，别与已有引脚冲突，引脚按上方引脚表选）。
4. 若改了行为，必须同步更新 testbench 的激励与期望值，使其仍然能验证新功能。
5. 全部保持可综合；testbench 只用 Verilog-2001（禁止 assert/SystemVerilog）。
6. 若按用户要求逐条核对后确认当前代码已经满足、无需改动，只输出一行：OK。
7. 不要输出解释文字；不要省略任何文件内容。

````

### assistant（文件束）

````text
===FILE: full_adder.v===
module full_adder (
    input  wire a,
    input  wire b,
    input  wire cin,
    input  wire en,
    output wire sum,
    output wire cout
);
    assign sum  = en ? (a ^ b ^ cin) : 1'b0;
    assign cout = en ? ((a & b) | (cin & (a ^ b))) : 1'b0;
endmodule
===END===

===FILE: full_adder_test.v===
`timescale 1ns / 1ps

module full_adder_test;
    reg a, b, cin, en;
    wire sum, cout;
    integer errors = 0;
    integer i;

    full_adder uut (
        .a(a), .b(b), .cin(cin), .en(en), .sum(sum), .cout(cout)
    );

    initial begin
        errors = 0;
        for (i = 0; i < 8; i = i + 1) begin
            {a, b, cin} = i[2:0];
            en = 1'b0;
            #10;
            if (sum !== 1'b0 || cout !== 1'b0) begin
                errors = errors + 1;
                $display("FAIL: en=0 a=%b b=%b cin=%b -> sum=%b cout=%b", a, b, cin, sum, cout);
            end
            en = 1'b1;
            #10;
            if (sum !== (a ^ b ^ cin) || cout !== ((a & b) | (cin & (a ^ b)))) begin
                errors = errors + 1;
                $display("FAIL: en=1 a=%b b=%b cin=%b -> sum=%b cout=%b", a, b, cin, sum, cout);
            end
        end
        if (errors == 1'b0) $display("TEST PASSED");
        else $display("TEST FAILED (errors=%0d)", errors);
        #20 $finish;
    end
endmodule
===END===

===FILE: full_adder.qsf===
#
# Quartus Prime Settings File (auto-generated by 数电 Agent 平台)
#

set_global_assignment -name FAMILY "Cyclone IV E"
set_global_assignment -name DEVICE EP4CE6E22C8
set_global_assignment -name TOP_LEVEL_ENTITY full_adder
set_global_assignment -name ORIGINAL_QUARTUS_VERSION 18.1.0
set_global_assignment -name PROJECT_OUTPUT_DIRECTORY output_files
set_global_assignment -name MIN_CORE_JUNCTION_TEMP 0
set_global_assignment -name MAX_CORE_JUNCTION_TEMP 85
set_global_assignment -name ERROR_CHECK_FREQUENCY_DIVISOR 1
set_global_assignment -name NOMINAL_CORE_SUPPLY_VOLTAGE 1.2V

set_global_assignment -name VERILOG_FILE full_adder.v

set_location_assignment PIN_46 -to sum
set_location_assignment PIN_50 -to cout
set_location_assignment PIN_24 -to a
set_location_assignment PIN_31 -to b
set_location_assignment PIN_30 -to cin
set_location_assignment PIN_33 -to en
===END===

````
