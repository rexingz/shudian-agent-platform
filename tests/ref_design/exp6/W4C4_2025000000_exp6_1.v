// 模 3 计数器：Q 按 0→1→2→0 循环，为 3 位数码管提供 3 个扫描相位
module W4C4_2025000000_exp6_1 (
    input  wire       clk,
    output reg  [1:0] Q
);

initial Q = 2'd0;

always @(posedge clk) begin
    if (Q == 2'd2)
        Q <= 2'd0;
    else
        Q <= Q + 2'd1;
end

endmodule
