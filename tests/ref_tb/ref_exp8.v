// 实验8 参考 testbench：独立验证 信虫 f1（同步、0.3ms 定宽）与 哨虫 f2（跟随/双脉冲/三脉冲）
// 用法：与 golden 或被测设计一起 vlog，顶层 ref_tb_exp8
`timescale 1ns / 1ps
module ref_tb_exp8;

    reg clk = 1'b0;
    reg f0 = 1'b0, p = 1'b0, sta = 1'b0;
    wire f1, f2;

    integer errors = 0;
    integer checks = 0;
    time t0, t1, t2, tw;

    W4C4_2025000000_exp8 uut (
        .clk(clk), .f0(f0), .p(p), .sta(sta), .f1(f1), .f2(f2)
    );

    always #83.333 clk = ~clk;   // 6MHz（周期 166.666ns）

    task chk;
        input cond;
        input [8*80-1:0] msg;
        begin
            checks = checks + 1;
            if (!cond) begin
                errors = errors + 1;
                $display("FAIL [%0t ns] %0s", $time, msg);
            end
            else begin
                $display("PASS [%0t ns] %0s", $time, msg);
            end
        end
    endtask

    task wait_f1_high;
        input integer timeout_ns;
        integer k;
        begin
            k = 0;
            while (f1 !== 1'b1 && k * 10 < timeout_ns) begin #10; k = k + 1; end
        end
    endtask

    task wait_f1_low;
        input integer timeout_ns;
        integer k;
        begin
            k = 0;
            while (f1 !== 1'b0 && k * 10 < timeout_ns) begin #10; k = k + 1; end
        end
    endtask

    task wait_f2_high;
        input integer timeout_ns;
        integer k;
        begin
            k = 0;
            while (f2 !== 1'b1 && k * 10 < timeout_ns) begin #10; k = k + 1; end
        end
    endtask

    // p=0：f1 相对 f0 上升沿同步、高电平 0.3ms；f2 跟随 f1
    task test_follow;
        input integer high_ns;
        begin
            p = 1'b0;
            sta = 1'b0;
            t0 = $time;
            f0 = 1'b1;
            fork
                begin #(high_ns); f0 = 1'b0; end
                begin
                    wait_f1_high(5000);
                    t1 = $time;
                    chk(f1 === 1'b1, "p=0: f1 rises after f0 rising edge");
                    chk((t1 - t0) <= 3000, "f1 sync delay <= 3us");
                    fork
                        begin
                            wait_f1_low(400000);
                            tw = $time - t1;
                        end
                        begin
                            #150000;
                            chk(f2 === 1'b1, "p=0: f2 follows f1 high");
                            #200000;
                            chk(f2 === 1'b0, "p=0: f2 follows f1 low");
                        end
                    join
                    chk(tw >= 295000 && tw <= 305000, "f1 high width = 0.3ms (+/-5us)");
                end
            join
        end
    endtask

    // 只测 f1 脉宽（f0 高电平 0.5ms / 0.1ms 时都应为 0.3ms）
    task test_f1_width;
        input integer high_ns;
        begin
            p = 1'b0;
            sta = 1'b0;
            t0 = $time;
            f0 = 1'b1;
            fork
                begin #(high_ns); f0 = 1'b0; end
                begin
                    wait_f1_high(5000);
                    t1 = $time;
                    chk(f1 === 1'b1, "f1 rises after f0 rising edge");
                    wait_f1_low(400000);
                    tw = $time - t1;
                    chk(tw >= 295000 && tw <= 305000, "f1 high width = 0.3ms (+/-5us)");
                end
            join
        end
    endtask

    // p=1, sta=0：双脉冲 f2a（高/低/高，各 0.1ms）
    task test_double;
        begin
            p = 1'b1;
            sta = 1'b0;
            f0 = 1'b1;
            fork
                begin #300000; f0 = 1'b0; end
                begin
                    wait_f1_high(5000);
                    t1 = $time;
                    wait_f2_high(5000);
                    t2 = $time;
                    chk(f2 === 1'b1, "p=1 sta=0: f2 rises with f1");
                    chk((t2 - t1) <= 1000, "f2 starts within 1us of f1 rise");
                    #50000;
                    chk(f2 === 1'b1, "f2a pulse1 high @0.05ms");
                    #100000;
                    chk(f2 === 1'b0, "f2a gap low @0.15ms");
                    #100000;
                    chk(f2 === 1'b1, "f2a pulse2 high @0.25ms");
                    #100000;
                    chk(f2 === 1'b0, "f2a done low @0.35ms");
                end
            join
        end
    endtask

    // p=1, sta=1：三脉冲 f2b（高/低/高/低/高，各 0.1ms）
    task test_triple;
        begin
            p = 1'b1;
            sta = 1'b1;
            f0 = 1'b1;
            fork
                begin #300000; f0 = 1'b0; end
                begin
                    wait_f1_high(5000);
                    t1 = $time;
                    wait_f2_high(5000);
                    t2 = $time;
                    chk(f2 === 1'b1, "p=1 sta=1: f2 rises with f1");
                    chk((t2 - t1) <= 1000, "f2 starts within 1us of f1 rise");
                    #50000;
                    chk(f2 === 1'b1, "f2b pulse1 high @0.05ms");
                    #100000;
                    chk(f2 === 1'b0, "f2b gap1 low @0.15ms");
                    #100000;
                    chk(f2 === 1'b1, "f2b pulse2 high @0.25ms");
                    #100000;
                    chk(f2 === 1'b0, "f2b gap2 low @0.35ms");
                    #100000;
                    chk(f2 === 1'b1, "f2b pulse3 high @0.45ms");
                    #100000;
                    chk(f2 === 1'b0, "f2b done low @0.55ms");
                end
            join
        end
    endtask

    initial begin
        $display("=== ref_tb_exp8 start ===");
        // phase1: 正常虫后（f0 高 0.3ms / 1kHz），p=0 -> f1 0.3ms 同步，f2 跟随 f1
        test_follow(300000);
        #700000;
        // phase2: 繁殖季（f0 高 0.5ms），f1 仍应为 0.3ms
        test_f1_width(500000);
        #700000;
        // phase3: 年老（f0 高 0.1ms / 0.8kHz），f1 仍应为 0.3ms
        test_f1_width(100000);
        #700000;
        // phase4: 哨虫在边界、安全 -> 双脉冲
        test_double;
        #700000;
        // phase5: 哨虫在边界、敌人来犯 -> 三脉冲
        test_triple;
        #700000;
        // phase6: 离开边界（p=0）-> 变信虫，f2 跟随 f1
        test_follow(300000);
        #1000;
        $display("checks=%0d errors=%0d", checks, errors);
        if (errors == 0) $display("TEST PASSED");
        else $display("TEST FAILED");
        $finish;
    end

    // 超时保护（仿真最长 9.5ms）
    initial begin
        #9500000;
        $display("TIMEOUT: simulation did not finish in time");
        $display("TEST FAILED");
        $finish;
    end

endmodule
