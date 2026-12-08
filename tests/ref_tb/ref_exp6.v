`timescale 1ns / 1ps
// 参考 testbench：3 位动态扫描显示（学号后三位 497，SEG2=4 SEG1=9 SEG0=7）
module ref_tb_exp6;
    reg clk;
    wire [7:0] seg;
    wire a, b, c, d, e, f, g;
    integer errors, seen0, seen1, seen2, k;
    reg [6:0] code;

    W4C4_2025000000_exp6 uut (
        .clk(clk), .seg(seg), .a(a), .b(b), .c(c), .d(d), .e(e), .f(f), .g(g)
    );

    initial begin
        clk = 1'b0;
        forever #500000 clk = ~clk;   // 1kHz 扫描时钟
    end

    task chk7;
        input [6:0] exp;
        input [6:0] got;
        input [8*32-1:0] msg;
        begin
            if (exp !== got) begin
                errors = errors + 1;
                $display("FAIL: %0s exp=%b got=%b", msg, exp, got);
            end
        end
    endtask

    initial begin
        errors = 0; seen0 = 0; seen1 = 0; seen2 = 0;
        repeat (12) begin
            @(posedge clk);
            #1000;
            if (seg[7:3] !== 5'b00000) begin
                errors = errors + 1;
                $display("FAIL: seg[7:3] should be 0, got %b", seg[7:3]);
            end
            code = {g, f, e, d, c, b, a};
            case (seg[2:0])
                3'b001: begin chk7(7'b0000111, code, "SEG0 digit 7"); seen0 = 1; end
                3'b010: begin chk7(7'b1101111, code, "SEG1 digit 9"); seen1 = 1; end
                3'b100: begin chk7(7'b1100110, code, "SEG2 digit 4"); seen2 = 1; end
                default: begin
                    errors = errors + 1;
                    $display("FAIL: seg one-hot expected, got seg=%b", seg);
                end
            endcase
        end
        if (!(seen0 && seen1 && seen2)) begin
            errors = errors + 1;
            $display("FAIL: not all 3 digits scanned (seen=%b%b%b)", seen2, seen1, seen0);
        end
        if (errors == 0) $display("TEST PASSED");
        else $display("TEST FAILED: %0d errors", errors);
        #1000 $finish;
    end
endmodule
