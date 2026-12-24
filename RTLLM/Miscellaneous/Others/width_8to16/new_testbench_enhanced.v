`timescale 1ns/1ns
module testbench();

// === Global Sync Signal ===
reg llm_go_signal = 1;

    reg rst, valid_in;
    reg clk = 1;
    reg [7:0] data_in;
    wire valid_out;
    wire [15:0] data_out;

    width_8to16 dut (
        .clk(clk),
        .rst_n(rst),
        .valid_in(valid_in),
        .data_in(data_in),
        .valid_out(valid_out),
        .data_out(data_out)
    );

    always #5 clk = ~clk;

    integer error = 0;

    initial begin

        wait(llm_go_signal == 0);

        // FIXED: Initialize after handover
        rst = 0;
        valid_in = 0;
        data_in = 0;

        #10 rst = 1; valid_in = 1; data_in = 8'b10100000;

        error = (valid_out === 1'b0) ? error : error+1;

        #10 data_in = 8'b10100001;

        #10 data_in = 8'b10110000;

        error = ((data_out === 16'b1010000010100001) &&
                 (valid_out === 1'b1)) ? error : error+1;

        #10 valid_in = 0;

        #20 valid_in = 1; data_in = 8'b10110001;

        #10 valid_in = 0;

        error = ((data_out === 16'b1011000010110001) &&
                 (valid_out === 1'b1)) ? error : error+1;

        #30;

        if (error == 0) begin
            $display("===========Your Design Passed===========");
        end
        else begin
            $display("===========Test completed with %d / 3 failures===========", error);
        end

        $finish;
    end

        ///////////////////added
        integer file_mantra;

        initial begin

          file_mantra = $fopen("output.txt");

          $fwrite(file_mantra, "time, ");
          $fwrite(file_mantra, "valid_out,");
          $fwrite(file_mantra, "data_out,");
          $fwrite(file_mantra, "\n");

          forever begin
            #1;

            $fstrobe(file_mantra, "%0d, %h, %h, ",
                     $time, valid_out, data_out);
          end

        end

// ============================================
// === LLM Enhanced Stimuli (Phase 1) ===

initial begin

    wait(llm_go_signal == 1);

    $display("LLM: Starting deterministic test patterns...");

    // Initialize Inputs
    rst = 0;
    valid_in = 0;
    data_in = 8'h00;

    // Apply Reset
    #20;

    // FIXED: Release reset away from rising edge
    @(negedge clk);
    rst = 1;

    #20;

    // -------------------------------------------------------
    // Test 1: Basic Functionality (0xAA, 0x55 -> 0xAA55)
    // -------------------------------------------------------

    @(posedge clk);
    #1;
    valid_in = 1;
    data_in = 8'hAA;

    @(posedge clk);
    #1;
    data_in = 8'h55;

    @(posedge clk);
    #1;
    valid_in = 0;
    data_in = 8'h00;

    #20;

    // -------------------------------------------------------
    // Test 2: Back-to-Back Transactions (Burst Mode)
    // -------------------------------------------------------
    // Pair 1: 0xFF, 0x00 -> 0xFF00
    // Pair 2: 0x0F, 0xF0 -> 0x0FF0

    @(posedge clk);
    #1;
    valid_in = 1;
    data_in = 8'hFF;

    @(posedge clk);
    #1;
    data_in = 8'h00;

    @(posedge clk);
    #1;
    data_in = 8'h0F;

    @(posedge clk);
    #1;
    data_in = 8'hF0;

    @(posedge clk);
    #1;
    valid_in = 0;
    data_in = 0;

    #20;

    // -------------------------------------------------------
    // Test 3: Interrupted Valid (Gaps)
    // -------------------------------------------------------

    @(posedge clk);
    #1;
    valid_in = 1;
    data_in = 8'h12;

    @(posedge clk);
    #1;
    valid_in = 0;
    data_in = 8'h00;

    @(posedge clk);
    @(posedge clk);
    #1;
    valid_in = 1;
    data_in = 8'h34;

    @(posedge clk);
    #1;
    valid_in = 0;

    #20;

    // -------------------------------------------------------
    // Test 4: Reset in the middle (Partial sequence abort)
    // -------------------------------------------------------

    @(posedge clk);
    #1;
    valid_in = 1;
    data_in = 8'hA5;

    @(posedge clk);
    #1;

    rst = 0;
    valid_in = 0;

    #20;
    rst = 1;

    #20;

    // Send a complete pair after reset

    @(posedge clk);
    #1;
    valid_in = 1;
    data_in = 8'hCC;

    @(posedge clk);
    #1;
    data_in = 8'hDD;

    @(posedge clk);
    #1;
    valid_in = 0;

    #20;

    // -------------------------------------------------------
    // Test 5: Walking 1s (Bit-level check)
    // -------------------------------------------------------

    // Pair: 0x01, 0x80 -> 0x0180

    @(posedge clk);
    #1;
    valid_in = 1;
    data_in = 8'h01;

    @(posedge clk);
    #1;
    data_in = 8'h80;

    @(posedge clk);
    #1;
    valid_in = 0;

    #20;

    // Pair: 0x80, 0x01 -> 0x8001

    @(posedge clk);
    #1;
    valid_in = 1;
    data_in = 8'h80;

    @(posedge clk);
    #1;
    data_in = 8'h01;

    @(posedge clk);
    #1;
    valid_in = 0;

    #20;

    // Cleanup / Handover
    $display("LLM: Tests Finished. Handing over to Original TB...");

    rst = 0;
    valid_in = 0;
    data_in = 0;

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