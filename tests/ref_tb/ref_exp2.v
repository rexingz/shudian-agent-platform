`timescale 1ns / 1ps
// 参考 testbench：2 选 1 数据选择器 真值表
module ref_tb_exp2;
    reg a, b, sel;
    wire y;
    integer errors, i;

    W4C4_2025000000_exp2 uut (.a(a), .b(b), .sel(sel), .y(y));

    task chk;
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
        for (i = 0; i < 8; i = i + 1) begin
            {a, b, sel} = i[2:0];
            #10;
            chk(sel ? b : a, y, "mux2 truth table");
        end
        if (errors == 0) $display("TEST PASSED");
        else $display("TEST FAILED: %0d errors", errors);
        #20 $finish;
    end
endmodule
