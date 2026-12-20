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
