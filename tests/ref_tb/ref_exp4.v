`timescale 1ns / 1ps
// 参考 testbench：十进制可逆计数器（复位=0、load=1、1..10 循环、CO 组合输出）
module ref_tb_exp4;
    reg clk, clr, en, load, upd;
    wire [3:0] Q;
    wire CO;
    integer errors;

    W4C4_2025000000_exp4 uut (
        .clk(clk), .clr(clr), .en(en), .load(load), .upd(upd), .Q(Q), .CO(CO)
    );

    initial clk = 1'b0;
    always #5 clk = ~clk;

    task chk;
        input [3:0] exp;
        input [3:0] got;
        input [8*40-1:0] msg;
        begin
            if (exp !== got) begin
                errors = errors + 1;
                $display("FAIL: %0s exp=%0d got=%0d", msg, exp, got);
            end
        end
    endtask

    task chk1;
        input exp;
        input got;
        input [8*40-1:0] msg;
        begin
            if (exp !== got) begin
                errors = errors + 1;
                $display("FAIL: %0s exp=%b got=%b", msg, exp, got);
            end
        end
    endtask

    initial begin
        errors = 0;
        clr = 1'b0; en = 1'b0; load = 1'b1; upd = 1'b1;
        #20;
        chk(4'd0, Q, "async clear -> 0");
        clr = 1'b1; @(posedge clk); #1;

        load = 1'b0; @(posedge clk); #1; load = 1'b1;
        chk(4'd1, Q, "sync load -> 1");

        en = 1'b1; upd = 1'b1;
        repeat (9) begin @(posedge clk); #1; end
        chk(4'd10, Q, "up count 1..10");
        chk1(1'b1, CO, "CO=1 at Q=10 (up)");

        @(posedge clk); #1;
        chk(4'd1, Q, "wrap 10 -> 1");

        upd = 1'b0; #1;
        chk1(1'b1, CO, "CO=1 at Q=1 (down mode)");
        @(posedge clk); #1;
        chk(4'd10, Q, "down 1 -> 10");

        @(posedge clk); #1;
        chk(4'd9, Q, "down 10 -> 9");

        en = 1'b0; @(posedge clk); #1;
        chk(4'd9, Q, "en=0 hold");

        en = 1'b1; clr = 1'b0; #5;
        chk(4'd0, Q, "async clear again");
        clr = 1'b1;

        if (errors == 0) $display("TEST PASSED");
        else $display("TEST FAILED: %0d errors", errors);
        #20 $finish;
    end
endmodule
