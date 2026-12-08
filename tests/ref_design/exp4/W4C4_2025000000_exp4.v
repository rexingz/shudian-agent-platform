module W4C4_2025000000_exp4(clk, clr, en, load, upd, Q, CO);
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
