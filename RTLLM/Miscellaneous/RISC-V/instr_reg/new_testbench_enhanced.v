`timescale 1ns / 1ps

module instr_reg_tb;

// === Global Sync Signal ===
reg llm_go_signal = 1;

reg clk;
reg rst;
reg [1:0] fetch;
reg [7:0] data;

wire [2:0] ins;
wire [4:0] ad1;
wire [7:0] ad2;

instr_reg uut (
    .clk(clk),
    .rst(rst),
    .fetch(fetch),
    .data(data),
    .ins(ins),
    .ad1(ad1),
    .ad2(ad2)
);

integer error;
reg [2:0] expected_ins;
reg [4:0] expected_ad1;
reg [7:0] expected_ad2;

initial begin

    clk = 0;

    wait(llm_go_signal == 0);

    // FIXED: Initialize and reset after handover
    rst = 0;
    fetch = 2'b00;
    data = 8'h00;
    error = 0;

    #100;

    // De-assert reset
    rst = 1;
    #10;

    // Perform fetch operation 1 from register
    fetch = 2'b01;

    // FIXED: Avoid changing data on rising edge
    #4;

    data = 8'b01011100;

    expected_ins = 3'b010;
    expected_ad1 = 5'b11100;
    expected_ad2 = 8'h00;

    #20;

    // Check the values
    if (ins !== expected_ins) begin
        error = error + 1;
        $display("Failed at fetch operation 1: clk=%d, ins=%b (expected %d)",
                 clk, ins, expected_ins);
    end

    if (ad1 !== expected_ad1) begin
        error = error + 1;
        $display("Failed at fetch operation 1: clk=%d, ad1=%b (expected %d)",
                 clk, ad1, expected_ad1);
    end

    if (ad2 !== expected_ad2) begin
        error = error + 1;
        $display("Failed at fetch operation 1: clk=%d, ad2=%b (expected %d)",
                 clk, ad2, expected_ad2);
    end

    if (error == 0) begin
        $display("=========== Your Design Passed ===========");
    end
    else begin
        $display("=========== Test completed with %d failures ===========", error);
    end

    $finish;

end

always #5 clk = ~clk;

        ///////////////////added
        integer file_mantra;

        initial begin

          file_mantra = $fopen("output.txt");

          $fwrite(file_mantra, "time, ");
          $fwrite(file_mantra, "ins,");
          $fwrite(file_mantra, "ad1,");
          $fwrite(file_mantra, "ad2,");
          $fwrite(file_mantra, "\n");

          forever begin
            #1;

            $fstrobe(file_mantra, "%0d, %h, %h, %h, ",
                     $time, ins, ad1, ad2);
          end

        end

// ============================================
// === LLM Enhanced Stimuli (Phase 1) ===

initial begin : llm_phase

    integer i;

    wait(llm_go_signal == 1);

    $display("LLM: Starting Mutation Testing Stimuli...");

    // Initialize Inputs
    rst = 0;
    fetch = 2'b00;
    data = 8'h00;

    // Hold Reset for initialization
    #20;
    rst = 1;
    #10;

    // ------------------------------------------------------------
    // TEST CASE 1: Fetch 01 (Load ins_p1)
    // ------------------------------------------------------------

    fetch = 2'b01;

    // All Zeros
    data = 8'h00;
    #10;

    // All Ones
    data = 8'hFF;
    #10;

    // Boundary Check - Bit 5
    data = 8'h20;
    #10;

    // Boundary Check - Bit 4
    data = 8'h10;
    #10;

    // Alternating Bits
    data = 8'hAA;
    #10;

    data = 8'h55;
    #10;

    // Walking 1s on ins_p1
    for (i = 0; i < 8; i = i + 1) begin
        data = 8'b1 << i;
        #10;
    end

    // ------------------------------------------------------------
    // TEST CASE 2: Fetch 10 (Load ins_p2)
    // ------------------------------------------------------------

    fetch = 2'b10;

    for (i = 0; i < 8; i = i + 1) begin
        data = 8'b1 << i;
        #10;
    end

    data = 8'hFF;
    #10;

    // ------------------------------------------------------------
    // TEST CASE 3: Fetch 00 & 11 (Hold State)
    // ------------------------------------------------------------

    fetch = 2'b00;
    data = 8'h00;
    #10;

    data = 8'hAA;
    #10;

    fetch = 2'b11;
    data = 8'h55;
    #10;

    // ------------------------------------------------------------
    // TEST CASE 4: Reset Dominance
    // ------------------------------------------------------------

    fetch = 2'b01;
    data = 8'hFF;

    // FIXED: Assert reset between clock edges
    #2;
    rst = 0;

    #10;

    rst = 1;
    #10;

    // ------------------------------------------------------------
    // TEST CASE 5: Rapid Switching (Control Flow)
    // ------------------------------------------------------------

    // Write p1
    fetch = 2'b01;
    data = 8'hF0;
    #10;

    // Write p2
    fetch = 2'b10;
    data = 8'h0F;
    #10;

    // Write p1 again
    fetch = 2'b01;
    data = 8'hCC;
    #10;

    // FIXED: Synchronize handover
    @(negedge clk);

    $display("LLM: Tests Finished. Handing over to Original TB...");

    llm_go_signal = 0;

end

// ============================================

// === Global Safety Watchdog (Injected) ===
initial begin

    #200000;

    $display("\n[Watchdog] Timeout triggered at %t!", $time);

    if (file_mantra != 0)
        $fclose(file_mantra);

    $finish;

end

endmodule