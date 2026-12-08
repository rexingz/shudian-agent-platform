// 参考设计（golden）：2 选 1 数据选择器
`timescale 1ns / 1ps
module W4C4_2025000000_exp2 (
    input  wire a,
    input  wire b,
    input  wire sel,
    output wire y
);
    assign y = sel ? b : a;
endmodule
