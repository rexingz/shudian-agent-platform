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
