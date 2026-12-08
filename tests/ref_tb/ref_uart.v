`timescale 1ns / 1ps
// 参考 testbench：UART 发送器 9600 8N1（50MHz 时钟，LSB 先发，TX 空闲为 1）
module ref_tb_uart;
    reg clk;
    reg start;
    reg [7:0] data;
    wire tx;
    wire busy;
    integer errors, i;
    integer got_start;
    time t_start, t_target;
    localparam integer BITPER = 104167;   // 1/9600 s = 104166.7 ns

    uart_tx_9600 uut (
        .clk(clk), .start(start), .data(data), .tx(tx), .busy(busy)
    );

    initial begin
        clk = 1'b0;
        forever #10 clk = ~clk;   // 50MHz
    end

    initial begin
        t_start = 0; got_start = 0;
    end

    always @(negedge tx) begin
        if (!got_start) begin
            got_start = 1;
            t_start = $time;
        end
    end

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

    initial begin
        errors = 0;
        start = 1'b0; data = 8'h55;   // 0101_0101，LSB 先发
        #200;
        start = 1'b1;
        #40;
        start = 1'b0;

        // 等待起始位（最多 200us）
        for (i = 0; i < 20000 && !got_start; i = i + 1) #10;
        if (!got_start) begin
            errors = errors + 1;
            $display("FAIL: no start bit (tx never went low)");
        end else begin
            // 采样 8 个数据位中心
            for (i = 0; i < 8; i = i + 1) begin
                t_target = t_start + BITPER * (3 + 2*i) / 2;
                if (t_target > $time) #(t_target - $time);
                chk(data[i], tx, "uart data bit LSB-first");
            end
            // 停止位中心
            t_target = t_start + BITPER * 19 / 2;
            if (t_target > $time) #(t_target - $time);
            chk(1'b1, tx, "uart stop bit = 1");
            // 发送结束后 busy 应释放、tx 空闲为 1
            #(BITPER);
            chk(1'b0, busy, "busy released after frame");
            chk(1'b1, tx, "tx idle high");
        end

        if (errors == 0) $display("TEST PASSED");
        else $display("TEST FAILED: %0d errors", errors);
        #2000 $finish;
    end
endmodule
