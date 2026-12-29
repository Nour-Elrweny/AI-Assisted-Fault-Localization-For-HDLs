`timescale 1ns/1ns

module testbench;

    // Global synchronization signal
    reg llm_go_signal = 1;

    parameter CLK_PERIOD = 10;

    // FIX 1: Initialize the clock before enhanced testing
    reg clk = 0;
    reg rst_n = 1;

    wire [63:0] Q;

    integer error = 0;
    integer file_mantra;

    // Instantiate the DUT
    JC_counter uut (
        .clk(clk),
        .rst_n(rst_n),
        .Q(Q)
    );

    // Clock generation
    always #(CLK_PERIOD/2) clk = ~clk;


    // ============================================
    // Original Testbench
    // ============================================

    initial begin

        wait(llm_go_signal == 0);

        // FIX 2: Do not reinitialize the running clock
        rst_n = 1;

        #(CLK_PERIOD * 2);

        // Assert reset
        rst_n = 0;

        #(CLK_PERIOD * 2);

        // Release reset
        rst_n = 1;

        // Check after 20 clock cycles
        #(CLK_PERIOD * 20);

        // FIX 3: Use case inequality to detect X/Z values
        if (Q !== 64'hFFFFF00000000000)
            error = error + 1;

        // Check after 64 clock cycles
        #(CLK_PERIOD * 44);

        if (Q !== 64'hFFFFFFFFFFFFFFFF)
            error = error + 1;

        // Check after 65 clock cycles
        #(CLK_PERIOD * 1);

        if (Q !== 64'h7FFFFFFFFFFFFFFF)
            error = error + 1;

        // Check after 127 clock cycles
        #(CLK_PERIOD * 62);

        if (Q !== 64'h0000000000000001)
            error = error + 1;

        if (error == 0) begin
            $display("===========Your Design Passed===========");
        end
        else begin
            $display("===========Error===========");
        end

        $finish;

    end


    // ============================================
    // Output Logging
    // ============================================

    initial begin

        file_mantra = $fopen("output.txt", "w");

        if (file_mantra == 0) begin
            $display("Error opening output.txt");
            $finish;
        end

        $fwrite(file_mantra, "time, Q,\n");

        forever begin
            #1;

            // FIX 4: Sample after nonblocking assignments
            $fstrobe(file_mantra, "%0d, %h,", $time, Q);
        end

    end


    // ============================================
    // Enhanced Stimuli
    // ============================================

    initial begin

        integer i;

        wait(llm_go_signal == 1);

        $display("LLM: Starting Mutation Tests for JC_counter...");

        // Initialize inputs
        rst_n = 1;

        #10;

        // ----------------------------------------
        // Test Case 1: Global Reset Verification
        // ----------------------------------------

        rst_n = 0;

        #20;

        rst_n = 1;


        // ----------------------------------------
        // Test Case 2: Full Johnson Counter Sequence
        // ----------------------------------------

        // A 64-bit Johnson counter has 128 states.
        // Run for 140 cycles to cover the full sequence.

        for (i = 0; i < 140; i = i + 1) begin
            @(posedge clk);
        end


        // ----------------------------------------
        // Test Case 3: Asynchronous Reset Sensitivity
        // ----------------------------------------

        @(negedge clk);

        rst_n = 0;

        #2;

        rst_n = 1;


        // ----------------------------------------
        // Test Case 4: Recovery Check
        // ----------------------------------------

        for (i = 0; i < 20; i = i + 1) begin
            @(posedge clk);
        end


        // ----------------------------------------
        // Handover to Original Testbench
        // ----------------------------------------

        // FIX 5: Perform handover away from the rising edge
        @(negedge clk);

        $display("LLM: Tests Finished. Handing over...");

        llm_go_signal = 0;

    end


    // ============================================
    // Global Safety Watchdog
    // ============================================

    initial begin

        #200000;

        $display("\n[Watchdog] Timeout triggered at %t!", $time);

        if (file_mantra != 0)
            $fclose(file_mantra);

        $finish;

    end

endmodule