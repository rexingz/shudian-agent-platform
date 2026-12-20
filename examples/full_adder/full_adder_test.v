`timescale 1ns / 1ps

module full_adder_test;
    reg a, b, cin;
    wire sum, cout;
    integer errors = 0;
    integer i;

    full_adder uut (
        .a(a), .b(b), .cin(cin), .sum(sum), .cout(cout)
    );

    initial begin
        errors = 0;
        // 遍历全部 8 组输入，与全加器真值表比对
        for (i = 0; i < 8; i = i + 1) begin
            {a, b, cin} = i[2:0];
            #10;
            if (sum !== (a ^ b ^ cin) || cout !== ((a & b) | (cin & (a ^ b)))) begin
                errors = errors + 1;
                $display("FAIL: a=%b b=%b cin=%b -> sum=%b cout=%b", a, b, cin, sum, cout);
            end
            else begin
                $display("PASS: a=%b b=%b cin=%b -> sum=%b cout=%b", a, b, cin, sum, cout);
            end
        end
        if (errors == 1'b0) $display("TEST PASSED");
        else $display("TEST FAILED (errors=%0d)", errors);
        #20 $finish;
    end
endmodule
