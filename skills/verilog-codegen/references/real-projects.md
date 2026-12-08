# 真实项目型模块模板（UART / 常见外设）

> 这些模板蒸馏自「实际项目」需求，与实验题不同：接口、时序、边界要按协议严格实现。
> 生成时优先复用结构与状态机骨架，再按题目要求改参数。

## 常见组合逻辑模板（全加器 / 半加器 / MUX）

**重要**：组合逻辑**不要引入 clk**（除非题目明确要求寄存器输出）。用 `assign` 或 `always @(*)`。

```verilog
// 半加器：a,b -> sum,cout（纯组合，无 clk）
module half_adder (
    input  wire a,
    input  wire b,
    output wire sum,
    output wire cout
);
    assign sum  = a ^ b;
    assign cout = a & b;
endmodule

// 全加器：a,b,cin -> sum,cout（纯组合，无 clk）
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

// 2 选 1 选择器
module mux2 (
    input  wire a,
    input  wire b,
    input  wire sel,
    output wire y
);
    assign y = sel ? b : a;
endmodule
```

若题目要求「带时钟的加法器/累加器」，才把 `sum/cout` 改成 `reg` 并放到 `always @(posedge clk)` 里。

## UART 发送器（9600 8N1，50MHz）

**接口契约**：`input clk, input start, input [7:0] data, output tx, output busy`
- 波特率 9600 → 分频常数 `CLKS_PER_BIT = 50_000_000 / 9600 = 5208`（取整即可，误差 0.006%）
- `start` 为单周期脉冲/上升沿启动；`busy` 发送期间为 1；`tx` 空闲为 1
- 帧格式：起始位 0 → 8 位数据（**LSB 先发**）→ 停止位 1
- 实现：4 状态 FSM（IDLE/START/DATA/STOP）+ 位计数器 `cnt` 计到 `CLKS_PER_BIT-1` 换相位

```verilog
`timescale 1ns / 1ps
module uart_tx_9600 (
    input  wire       clk,
    input  wire       start,
    input  wire [7:0] data,
    output reg        tx,
    output reg        busy
);
    localparam CLKS_PER_BIT = 5208;
    localparam IDLE = 2'd0, START = 2'd1, DATA = 2'd2, STOP = 2'd3;

    reg [1:0]  state;
    reg [12:0] cnt;
    reg [2:0]  bit_idx;
    reg [7:0]  shreg;

    always @(posedge clk) begin
        if (state == IDLE) begin
            busy <= 1'b0;
            tx   <= 1'b1;                 // 空闲高
            if (start) begin
                shreg   <= data;
                cnt     <= 13'd0;
                bit_idx <= 3'd0;
                state   <= START;
            end
        end else begin
            busy <= 1'b1;
            case (state)
                START: begin
                    tx <= 1'b0;           // 起始位
                    if (cnt == CLKS_PER_BIT - 1) begin cnt <= 13'd0; state <= DATA; end
                    else cnt <= cnt + 13'd1;
                end
                DATA: begin
                    tx <= shreg[0];       // LSB 先发
                    if (cnt == CLKS_PER_BIT - 1) begin
                        cnt   <= 13'd0;
                        shreg <= shreg >> 1;
                        if (bit_idx == 3'd7) state <= STOP;
                        else bit_idx <= bit_idx + 3'd1;
                    end else cnt <= cnt + 13'd1;
                end
                STOP: begin
                    tx <= 1'b1;           // 停止位
                    if (cnt == CLKS_PER_BIT - 1) begin cnt <= 13'd0; state <= IDLE; end
                    else cnt <= cnt + 13'd1;
                end
                default: state <= IDLE;
            endcase
        end
    end
endmodule
```

**易错点**：
- 忘记把 `tx` 空闲置 1 / 复位时置 1 → 从机收不到停止位；
- 数据位从 `data[7]` 开始右移（MSB 先发）→ 协议错，必须 `shreg[0]`、`shreg >> 1`；
- 起始位没有保持完整一个位周期（直接进 DATA）→ 采样错；
- 位计数用 `==` 而不是 `>=`，或复位未清 cnt/bit_idx。

## UART 接收器（8N1，16 倍过采样思路）

**接口契约**：`input clk, rx, output [7:0] data, output valid`
- 要点：两级同步防亚稳态 → 检测 rx 下降沿（起始位）→ 中点采样（1.5 位周期处采第 0 位）→ 每 1 位周期采一次 → 停止位校验 → `valid` 单周期脉冲
- 用 1 位周期计数器 + 采样点判断，不要用 `@(posedge rx)`（异步信号）

## 数码管动态扫描（通用写法）

- 位选 `seg[2:0]` one-hot 循环（模 3），段选 `a~g` 由当前位数据译码；
- 刷新率 = 扫描时钟 / 位数；1kHz 时钟扫 3 位 → 每位数码管 333Hz，不闪；
- 共阴段码（a~g 高有效）：`0:7'b0111111, 1:7'b0000110, 2:7'b1011011, 3:7'b1001111, 4:7'b1100110, 5:7'b1101101, 6:7'b1111101, 7:7'b0000111, 8:7'b1111111, 9:7'b1101111`
- 未使用的位选必须赋 0，避免多位数码管同时点亮。

## 按键消抖（两段式 FSM + 30ms 稳定计数）

- 1kHz 采样时钟，连续 30 次采样一致才认为稳定；
- 用 `next_state != state` 时清零计数器、否则在观察状态自增，避免漏清；
- 输出为摩尔型：稳定按下（S2/S3）输出高，保证一次按下只产生一个计数沿。
