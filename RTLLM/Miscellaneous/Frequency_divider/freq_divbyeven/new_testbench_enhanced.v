`timescale 1ns / 1ps
module testb_div_even;

// === Global Sync Signal ===
reg llm_go_signal = 1;

    // Inputs
    reg clk;
    reg rst_n;

    // Outputs
    wire clk_div;

    // Instantiate the Unit Under Test (UUT)
    freq_divbyeven uut (
        .clk(clk),
        .rst_n(rst_n),
        .clk_div(clk_div)
    );

    // FIXED: Start clock only after LLM phase
    initial begin
        wait(llm_go_signal == 0);
        forever #5 clk = ~clk;
    end

    integer error = 0;
    reg expected_value = 0;
    integer i;

    initial begin

        // Handover from LLM to Original TB
        wait(llm_go_signal == 0);

        // FIXED: Reset after handover
        rst_n = 0;

        #10 rst_n = 1;
        #100;

        $finish;
    end

    initial begin

        wait(llm_go_signal == 0);

        // FIXED: Sample after clock edge
        #6;

        // FIXED: Perform exactly 20 checks
        for (i = 1; i <= 20; i = i + 1) begin

            if (clk_div !== expected_value) begin
                error = error + 1;

                $display("Failed at %0d: clk=%b, clk_div=%b (expected %b)",
                         i, clk, clk_div, expected_value);
            end

            if (i < 6) expected_value = 0;
            else if (i < 12) expected_value = 1;
            else if (i < 18) expected_value = 0;
            else expected_value = 1;

            #5;
        end

        if (error == 0) begin
            $display("=========== Your Design Passed ===========");
        end
        else begin
            $display("=========== Test completed with %0d/20 failures ===========", error);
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
            #1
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

    // Initialize Inputs
    clk = 0;
    rst_n = 0;

    // Hold Reset to ensure clean state
    #20;

    // Release Reset
    rst_n = 1;
    #10;

    // Test Sequence 1: Normal Operation
    // Verify frequency division (Divide by 6)

    for (i = 0; i < 24; i = i + 1) begin
        #5 clk = 1;
        #5 clk = 0;
    end

    // Test Sequence 2: Asynchronous Reset Verification

    #5 clk = 1;
    #5 clk = 0;

    #5 clk = 1;
    #5 clk = 0;

    // Assert Reset Asynchronously
    #2 rst_n = 0;
    #5 rst_n = 1;

    // Verify recovery
    for (i = 0; i < 12; i = i + 1) begin
        #5 clk = 1;
        #5 clk = 0;
    end

    // Test Sequence 3: Reset Sensitivity during Clock High

    #5 clk = 1;
    #2 rst_n = 0;
    #2 rst_n = 1;
    #1 clk = 0;

    // Run cycles to ensure DUT recovers

    for (i = 0; i < 6; i = i + 1) begin
        #5 clk = 1;
        #5 clk = 0;
    end

    // Test Sequence 4: Clock Duty Cycle Variation

    for (i = 0; i < 6; i = i + 1) begin
        #2 clk = 1;
        #8 clk = 0;
    end

    // Handover to Original Testbench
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