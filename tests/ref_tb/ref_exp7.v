`timescale 1ns / 1ps
// 参考 testbench：按键消抖 + 十进制可逆计数器（消抖输出作为计数器时钟）
module ref_tb_exp7;
    reg clk, sw, clr, en, load, upd;
    wire clk_out;
    wire [3:0] Q;
    wire CO;
    integer errors, rises;

    W4C4_2025000000_exp7 uut (
        .clk(clk), .sw(sw), .clr(clr), .en(en), .upd(upd), .load(load),
        .clk_out(clk_out), .Q(Q), .CO(CO)
    );

    initial begin
        clk = 1'b0;
        forever #500000 clk = ~clk;   // 1kHz 采样时钟
    end

    initial begin
        clr = 1'b0; en = 1'b1; load = 1'b1; upd = 1'b1; sw = 1'b0;
    end

    always @(posedge clk_out) rises = rises + 1;

    task chk;
        input exp;
        input got;
        input [8*48-1:0] msg;
        begin
            if (exp !== got) begin
                errors = errors + 1;
                $display("FAIL: %0s exp=%b got=%b", msg, exp, got);
            end
        end
    endtask

    task chk4;
        input [3:0] exp;
        input [3:0] got;
        input [8*48-1:0] msg;
        begin
            if (exp !== got) begin
                errors = errors + 1;
                $display("FAIL: %0s exp=%0d got=%0d", msg, exp, got);
            end
        end
    endtask

    initial begin
        errors = 0; rises = 0;
        #(2*1000000); clr = 1'b1;
        #(3*1000000);

        // 1) 5ms 短脉冲应被滤除
        sw = 1'b1; #(2*1000000); sw = 1'b0; #(1*1000000);
        sw = 1'b1; #(2*1000000); sw = 1'b0;
        #(40*1000000);
        chk(1'b0, clk_out, "short pulse filtered");
        chk(1'b0, rises[0], "no edge on short pulse");

        // 2) 真实按下（带 4ms 抖动，之后稳定高 40ms）
        sw = 1'b1; #300000; sw = 1'b0; #500000;
        sw = 1'b1; #200000; sw = 1'b0; #600000; sw = 1'b1;
        #(40*1000000);
        chk(1'b1, clk_out, "stable press -> high");
        chk(1'b1, rises[0], "exactly one rising per press");
        chk4(4'd1, Q, "counter +1 after first press");

        // 3) 释放抖动后应回到低
        sw = 1'b0; #300000; sw = 1'b1; #500000;
        sw = 1'b0; #400000;
        #(40*1000000);
        chk(1'b0, clk_out, "release -> low");
        chk(1'b1, rises[0], "no extra edge on release");
        chk4(4'd1, Q, "counter hold after release");

        // 4) 第二次按下，计数再 +1
        sw = 1'b1; #(40*1000000);
        chk(1'b1, clk_out, "second press high");
        if (rises != 2) begin
            errors = errors + 1;
            $display("FAIL: expected 2 rising edges, got %0d", rises);
        end
        chk4(4'd2, Q, "counter +1 after second press");

        if (errors == 0) $display("TEST PASSED");
        else $display("TEST FAILED: %0d errors", errors);
        #(10*1000000) $finish;
    end
endmodule
