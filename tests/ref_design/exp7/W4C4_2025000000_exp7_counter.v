// 实验4 十进制可逆计数器（由 W4C4_2025000000_exp4.v 复制并更名为实验7子模块）
// clk 为计数器时钟（接防抖后的 clk_out），Q 在 1~10 之间可逆循环
module W4C4_2025000000_exp7_counter(clk, clr, en, load, upd, Q, CO);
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
