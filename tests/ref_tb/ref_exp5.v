`timescale 1ns / 1ps
// 参考 testbench：可控分频器 25MHz -> 2497Hz / 497Hz，占空比 70%
module ref_tb_exp5;
    reg clk_in;
    reg sel;
    wire clk_out;
    integer errors, done0, done1;
    time t_rise, high_time;
    real period, ratio;

    W4C4_2025000000_exp5 uut (.clk_in(clk_in), .sel(sel), .clk_out(clk_out));

    initial begin
        clk_in = 1'b0;
        forever #20 clk_in = ~clk_in;   // 25MHz
    end

    task chk_near;
        input real got;
        input real exp;
        input real tol;
        input [8*48-1:0] msg;
        begin
            if ((got > exp + tol) || (got < exp - tol)) begin
                errors = errors + 1;
                $display("FAIL: %0s got=%0.1f exp=%0.1f", msg, got, exp);
            end
        end
    endtask

    always @(negedge clk_out) high_time = $time - t_rise;

    always @(posedge clk_out) begin
        if (t_rise > 0) begin
            period = ($time - t_rise) * 1.0;
            ratio = (high_time * 1.0) / period;
            if (sel == 1'b0) begin
                chk_near(period, 400480.0, 3000.0, "sel=0 period (~2497Hz)");
                done0 = done0 + 1;
            end else begin
                chk_near(period, 2012080.0, 8000.0, "sel=1 period (~497Hz)");
                done1 = done1 + 1;
            end
            chk_near(ratio, 0.70, 0.03, "duty 70%");
        end
        t_rise = $time;
    end

    initial begin
        errors = 0; done0 = 0; done1 = 0; sel = 1'b0; t_rise = 0; high_time = 0;
        wait (done0 >= 2);
        sel = 1'b1;
        wait (done1 >= 2);
        if (errors == 0) $display("TEST PASSED");
        else $display("TEST FAILED: %0d errors", errors);
        $finish;
    end
endmodule
