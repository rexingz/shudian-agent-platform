// 实验7 按键防抖动 + 实验4十进制可逆计数器（组合顶层），学号 2025000000
// 防抖输出 clk_out 作为计数器时钟：每按一次按键，计数器只加/减 1
module W4C4_2025000000_exp7 (
    input  wire clk,          // 1kHz 采样时钟，接 CLK1（PIN_89）
    input  wire sw,           // 按键/开关输入，接 SW0（PIN_24）
    input  wire clr,          // 计数器异步清零，低有效，接 SW1（PIN_31）
    input  wire en,           // 计数器同步使能，接 SW2（PIN_30）
    input  wire upd,          // 加/减计数选择：1 加，0 减，接 SW3（PIN_33）
    input  wire load,         // 计数器同步置数，低有效，接 SW4（PIN_32）
    output wire clk_out,      // 去抖输出，接 LED7（PIN_49）观察
    output wire [3:0] Q,      // 计数器输出，接 LED3~LED0
    output wire CO            // 计数器进位/借位，接 LED4（PIN_58）
);

    // ---------------- 按键防抖动（持续稳定判断法） ----------------
    reg sw_meta, sw_sync;
    always @(posedge clk) begin
        sw_meta <= sw;
        sw_sync <= sw_meta;
    end

    // S0/S2：稳定输出 0/1；S1/S3：分别观察输入稳定为 1/0
    localparam [1:0] S0 = 2'd0, S1 = 2'd1, S2 = 2'd2, S3 = 2'd3;
    reg [1:0] state, next_state;
    reg [4:0] cnt;                          // 0~29，共 30 个 1ms 采样

    initial begin                            // 上电初值
        sw_meta = 1'b0;
        sw_sync = 1'b0;
        state   = S0;
        cnt     = 5'd0;
    end

    always @(*) begin                        // 状态转移
        case (state)
            S0: next_state = sw_sync ? S1 : S0;
            S1: next_state = !sw_sync ? S0 : (cnt == 5'd29 ? S2 : S1);
            S2: next_state = sw_sync ? S2 : S3;
            S3: next_state = sw_sync ? S2 : (cnt == 5'd29 ? S0 : S3);
            default: next_state = S0;
        endcase
    end

    always @(posedge clk) begin              // 状态寄存器与稳定计数器
        if (next_state != state)             cnt <= 5'd0;
        else if (state == S1 || state == S3) cnt <= cnt + 5'd1;
        state <= next_state;
    end

    assign clk_out = (state == S2) || (state == S3);   // 摩尔型输出

    // ---------------- 实验4十进制可逆计数器：时钟用去抖后的 clk_out ----------------
    W4C4_2025000000_exp7_counter u_counter (
        .clk  (clk_out),
        .clr  (clr),
        .en   (en),
        .load (load),
        .upd  (upd),
        .Q    (Q),
        .CO   (CO)
    );

endmodule
