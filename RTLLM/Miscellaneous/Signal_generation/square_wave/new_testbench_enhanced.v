`timescale 1ns / 1ps

module square_wave_tb;

    reg llm_go_signal = 1;

    reg clk_tb = 0;

    // CHANGED: Match the DUT's 8-bit frequency input.
    reg [7:0] freq_tb = 8'd4;

    wire wave_out_tb;

    integer ones_count = 0;
    integer error = 0;
    integer file_mantra;

    square_wave square_wave_inst (
        .clk(clk_tb),
        .freq(freq_tb),
        .wave_out(wave_out_tb)
    );

    // ============================================
    // Clock generation
    // ============================================

    always #5 clk_tb = ~clk_tb;

    // ============================================
    // Original Testbench
    // ============================================

    initial begin

        wait(llm_go_signal == 0);

        // CHANGED: Sample after clock-edge updates settle.
        #0.001;

        repeat (200) begin

            if (wave_out_tb == 1) begin

                ones_count = ones_count + 1;

                if (ones_count > 8 && error == 0) begin

                    $display(
                        "Error: More than 8 consecutive ones detected at time %0t",
                        $time
                    );

                    error = 1;

                    // CHANGED: Do not terminate early.
                    // Reference and mutants must run for
                    // the same simulation duration.

                end

            end else begin

                ones_count = 0;

            end

            #5;

        end

        if (error == 0) begin

            $display("=========== Your Design Passed ===========");

        end else begin

            // CHANGED: Explicit failure message.
            $display("=========== Error ===========");

        end

        if (file_mantra != 0)
            $fclose(file_mantra);

        $finish;

    end

    // ============================================
    // Output Logging
    // ============================================

    initial begin

        file_mantra = $fopen("output.txt", "w");

        $fwrite(file_mantra, "time, ");
        $fwrite(file_mantra, "wave_out_tb,");
        $fwrite(file_mantra, "\n");

        forever begin

            #1;

            // CHANGED: Record settled output values
            // after non-blocking assignments complete.

            $fstrobe(
                file_mantra,
                "%0d, %h, ",
                $time,
                wave_out_tb
            );

        end

    end

    // ============================================
    // LLM Enhanced Stimuli
    // ============================================

    initial begin

        wait(llm_go_signal == 1);

        $display(
            "LLM_TEST: Starting deterministic mutation patterns."
        );

        // CHANGED: Frequency transitions occur on
        // falling clock edges instead of rising edges,
        // avoiding races with the DUT.

        // ----------------------------------------
        // Test Case 1: Minimum Frequency
        // ----------------------------------------

        freq_tb = 8'h01;

        repeat (20) @(negedge clk_tb);

        // ----------------------------------------
        // Test Case 2: Small Frequency
        // ----------------------------------------

        freq_tb = 8'h02;

        repeat (20) @(negedge clk_tb);

        // ----------------------------------------
        // Test Case 3: Zero Frequency
        // ----------------------------------------

        freq_tb = 8'h00;

        // Exercise zero-frequency behavior without
        // assuming how subtraction underflow is handled.

        repeat (270) @(negedge clk_tb);

        // ----------------------------------------
        // Test Case 4: Maximum Frequency
        // ----------------------------------------

        freq_tb = 8'hFF;

        repeat (270) @(negedge clk_tb);

        // ----------------------------------------
        // Test Case 5: Alternating Bits
        // ----------------------------------------

        freq_tb = 8'hAA;

        repeat (180) @(negedge clk_tb);

        // ----------------------------------------
        // Test Case 6: Alternating Bits Inverse
        // ----------------------------------------

        freq_tb = 8'h55;

        repeat (100) @(negedge clk_tb);

        // ----------------------------------------
        // Restore State for Original Testbench
        // ----------------------------------------

        freq_tb = 8'd4;

        // CHANGED: Previously waited only 10 cycles.
        // Allow the 8-bit internal counter to wrap
        // around and stabilize at frequency 4.

        repeat (264) @(negedge clk_tb);

        // Handover to the original testbench

        $display(
            "LLM_TEST: Finished. Handing over control."
        );

        llm_go_signal = 0;

    end

    // ============================================
    // Global Safety Watchdog
    // ============================================

    initial begin

        #200000;

        $display(
            "\n[Watchdog] Timeout triggered at %t!",
            $time
        );

        if (file_mantra != 0)
            $fclose(file_mantra);

        $finish;

    end

endmodule