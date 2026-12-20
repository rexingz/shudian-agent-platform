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
