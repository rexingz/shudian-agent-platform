// 4 选 1 数据选择器：按扫描相位 sel 选择送入 7 段译码器的 BCD 数据
// 3 位显示只使用 data0~data2，data3 保留未使用
module W4C4_2025000000_exp6_2 (
    input  wire [3:0] data0, data1, data2, data3,
    input  wire [1:0] sel,
    output reg  [3:0] Y
);

always @(*) begin
    case (sel)
        2'd0:    Y = data0;   // SEG0：个位
        2'd1:    Y = data1;   // SEG1：十位
        2'd2:    Y = data2;   // SEG2：百位
        default: Y = data3;
    endcase
end

endmodule
