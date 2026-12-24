`timescale 1ns / 1ps
module freq_divbyfrac_tb;

// === Global Sync Signal ===
reg llm_go_signal = 1;

    // Inputs
    reg clk;
    reg rst_n;

    // Outputs
    wire clk_div;

    // Instantiate the Unit Under Test (UUT)
    freq_divbyfrac uut (
        .clk(clk),
        .rst_n(rst_n),
        .clk_div(clk_div)
    );

    always #5 clk = ~clk;

    integer error = 0;
    reg expected_value = 1;
    integer i;

    initial begin

        // Initialize Clock
        clk = 1;

        wait(llm_go_signal == 0);

        // FIXED: Reset after handover
        rst_n = 0;

        #10 rst_n = 1;
        #120;

        $finish;
    end

    initial begin

        wait(llm_go_signal == 0);

        #15;

        for (i = 0; i < 20; i = i + 1) begin

            if (clk_div !== expected_value) begin
                error = error + 1;

                $display("Failed at %d: clk=%d, clk_div=%d (expected %d)",
                         i, clk, clk_div, expected_value);
            end

            if (i < 2) expected_value = 1;
            else if (i < 6) expected_value = 0;
            else if (i < 9) expected_value = 1;
            else if (i < 13) expected_value = 0;
            else if (i < 16) expected_value = 1;
            else if (i < 20) expected_value = 0;
            else expected_value = 1;

            #5;
        end

        if (error == 0) begin
            $display("=========== Your Design Passed ===========");
        end
        else begin
            $display("=========== Test completed with %d/20 failures ===========", error);
        end
    end

        ///////////////////added
        integer file_mantra;
        initial begin

          file_mantra = $fopen("output.txt");

          $fwrite(file_mantra, "time, ");
          $fwrite(file_mantra, "clk_div,");
          $fwrite(file_mantra, "\n");

          forever begin
            #1;
            $fwrite(file_mantra, "%0d, ", $time);
            $fwrite(file_mantra, "%h, ", clk_div);
            $fwrite(file_mantra, "\n");
          end

        end

// ============================================
// === LLM Enhanced Stimuli (Phase 1) ===

initial begin : llm_phase

    integer i;

    wait(llm_go_signal == 1);

    $display("LLM: Starting Mutation Tests...");

    // Initialize Inputs
    rst_n = 0;

    // Wait for stabilization
    #20;

    // ------------------------------------------------------------
    // Test Case 1: Normal Operation & Period Verification
    // ------------------------------------------------------------

    @(negedge clk);

    // FIXED: Avoid changing reset directly on clock edge
    #1 rst_n = 1;

    for (i = 0; i < 25; i = i + 1) begin
        @(posedge clk);
    end

    // ------------------------------------------------------------
    // Test Case 2: Asynchronous Reset Verification
    // ------------------------------------------------------------

    @(posedge clk);

    #2;
    rst_n = 0;

    #2;
    rst_n = 1;

    #10;

    // ------------------------------------------------------------
    // Test Case 3: Reset Priority & Recovery
    // ------------------------------------------------------------

    @(posedge clk);
    @(posedge clk);

    // FIXED: Avoid reset race
    #1 rst_n = 0;

    #15;
    rst_n = 1;

    for (i = 0; i < 15; i = i + 1) begin
        @(posedge clk);
    end

    // 4. Handover

    // FIXED: Align handover with original verification timing
    @(negedge clk);
    #1;

    $display("LLM Tests Finished. Handing over to Original TB...");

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