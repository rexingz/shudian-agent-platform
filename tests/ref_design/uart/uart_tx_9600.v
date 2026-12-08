// 参考设计（golden）：UART 发送器 9600 8N1（50MHz）
`timescale 1ns / 1ps
module uart_tx_9600 (
    input  wire       clk,
    input  wire       start,
    input  wire [7:0] data,
    output reg        tx,
    output reg        busy
);
    localparam CLKS_PER_BIT = 5208;   // 50MHz / 9600 ≈ 5208.33

    localparam IDLE = 2'd0, START = 2'd1, DATA = 2'd2, STOP = 2'd3;

    reg [1:0]  state;
    reg [12:0] cnt;
    reg [2:0]  bit_idx;
    reg [7:0]  shreg;

    always @(posedge clk) begin
        if (state == IDLE) begin
            busy <= 1'b0;
            tx   <= 1'b1;
            if (start) begin
                shreg   <= data;
                cnt     <= 13'd0;
                bit_idx <= 3'd0;
                state   <= START;
            end
        end else begin
            busy <= 1'b1;
            case (state)
                START: begin
                    tx <= 1'b0;
                    if (cnt == CLKS_PER_BIT - 1) begin
                        cnt   <= 13'd0;
                        state <= DATA;
                    end else begin
                        cnt <= cnt + 13'd1;
                    end
                end
                DATA: begin
                    tx <= shreg[0];
                    if (cnt == CLKS_PER_BIT - 1) begin
                        cnt   <= 13'd0;
                        shreg <= shreg >> 1;
                        if (bit_idx == 3'd7) begin
                            state <= STOP;
                        end else begin
                            bit_idx <= bit_idx + 3'd1;
                        end
                    end else begin
                        cnt <= cnt + 13'd1;
                    end
                end
                STOP: begin
                    tx <= 1'b1;
                    if (cnt == CLKS_PER_BIT - 1) begin
                        cnt   <= 13'd0;
                        state <= IDLE;
                    end else begin
                        cnt <= cnt + 13'd1;
                    end
                end
                default: state <= IDLE;
            endcase
        end
    end
endmodule
