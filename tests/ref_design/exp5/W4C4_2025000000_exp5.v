// 实验 5  可控分频器设计：25MHz 输入，sel=0 输出 2497Hz，sel=1 输出 497Hz，占空比 70%
module W4C4_2025000000_exp5 (clk_in, sel, clk_out);

input       clk_in;    // 25MHz 时钟输入
input       sel;       // 0：2497Hz；1：497Hz
output reg  clk_out;   // 分频输出，占空比 70%

// 分频系数 N = round(25MHz/f)，高电平计数长度 TH = round(0.7N)
localparam [15:0] N_SEL0  = 16'd10012;  // 25MHz / 2497Hz
localparam [15:0] N_SEL1  = 16'd50302;  // 25MHz / 497Hz
localparam [15:0] TH_SEL0 = 16'd7008;
localparam [15:0] TH_SEL1 = 16'd35211;

wire [15:0] N  = sel ? N_SEL1  : N_SEL0;
wire [15:0] TH = sel ? TH_SEL1 : TH_SEL0;

reg [15:0] Q;   // 分频计数器，计数范围 0 ~ N-1

// 上电初始化
initial
begin
    Q       = 16'd0;
    clk_out = 1'b0;
end

// 计满 N 个时钟为一个输出周期，Q < TH 时输出高电平
always @(posedge clk_in)
begin
    if (Q == N - 16'd1)
        Q <= 16'd0;
    else
        Q <= Q + 16'd1;

    if (Q < TH)
        clk_out <= 1'b1;
    else
        clk_out <= 1'b0;
end

endmodule
