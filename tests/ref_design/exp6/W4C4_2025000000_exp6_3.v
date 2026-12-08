// 7 段译码器（共阴，a~g 高电平有效），dout[6:0] = {g,f,e,d,c,b,a}
module W4C4_2025000000_exp6_3 (
    input  wire [3:0] din,
    output reg  [6:0] dout
);

always @(*) begin
    case (din)
        4'd0:    dout = 7'b0111111;   // 0
        4'd1:    dout = 7'b0000110;   // 1
        4'd2:    dout = 7'b1011011;   // 2
        4'd3:    dout = 7'b1001111;   // 3
        4'd4:    dout = 7'b1100110;   // 4
        4'd5:    dout = 7'b1101101;   // 5
        4'd6:    dout = 7'b1111101;   // 6
        4'd7:    dout = 7'b0000111;   // 7
        4'd8:    dout = 7'b1111111;   // 8
        4'd9:    dout = 7'b1101111;   // 9
        default: dout = 7'b0000000;   // 熄灭
    endcase
end

endmodule
