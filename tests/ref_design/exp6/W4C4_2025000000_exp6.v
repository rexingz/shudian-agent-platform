module W4C4_2025000000_exp6 (
    input  wire       clk,                    // 扫描时钟，接 CLK1（约 1kHz）
    output wire [7:0] seg,                    // 位选 SEG[7:0]，只用 SEG[2:0]
    output wire       a, b, c, d, e, f, g     // 段选 a~g
);
// 学号后 3 位 497：SEG2=4（百位）、SEG1=9（十位）、SEG0=7（个位）
localparam [3:0] DATA0 = 4'd7;   // 个位 7
localparam [3:0] DATA1 = 4'd9;   // 十位 9
localparam [3:0] DATA2 = 4'd4;   // 百位 4
localparam [3:0] DATA3 = 4'd0;   // 千位不使用
wire [1:0] sel;     // 扫描计数器输出，同时作为数据选择器的选择端
wire [3:0] Y;       // 数据选择器输出（中间信号，仿真时观察）
wire [6:0] seg7;    // 7 段译码器输出，seg7[6:0] = {g,f,e,d,c,b,a}
// 2-3 线译码器：只选通 SEG0/SEG1/SEG2，未用位 SEG[7:3] 保持 0
assign seg[0]   = ~sel[1] & ~sel[0];
assign seg[1]   = ~sel[1] &  sel[0];
assign seg[2]   =  sel[1] & ~sel[0];
assign seg[7:3] = 5'b00000;
// 7 段译码结果送到段选引脚
assign {g, f, e, d, c, b, a} = seg7;
// 子模块例化
W4C4_2025000000_exp6_1 u_scan (          // 模 3 计数器
    .clk (clk),
    .Q   (sel)
);
W4C4_2025000000_exp6_2 u_mux (           // 4 选 1 数据选择器
    .data0 (DATA0),
    .data1 (DATA1),
    .data2 (DATA2),
    .data3 (DATA3),
    .sel   (sel),
    .Y     (Y)
);
W4C4_2025000000_exp6_3 u_decoder (       // 7 段译码器
    .din  (Y),
    .dout (seg7)
);
endmodule
