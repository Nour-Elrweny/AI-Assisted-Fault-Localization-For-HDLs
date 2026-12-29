`timescale 1ns/1ns

module tb_signal_generator;

// === Global Sync Signal ===
reg llm_go_signal = 1;

reg clk, rst_n;
wire [4:0] wave;

signal_generator uut (
    .clk(clk),
    .rst_n(rst_n),
    .wave(wave)
);

reg [31:0] reference [0:99];

integer i = 0;
integer error = 0;

initial begin

    // Generate the original 100 values from tri_gen.txt
    for (i = 0; i < 100; i = i + 1) begin

        if ((i % 64) < 32)
            reference[i] = i % 64;
        else
            reference[i] = 63 - (i % 64);

    end

    clk = 0;

    // FIXED: Wait for LLM tests to finish
    wait(llm_go_signal == 0);

    // FIXED: Reset before starting original tests
    rst_n = 0;

    #10;
    rst_n = 1;

    i = 0;

    repeat (100) begin

        error = ({27'b0, wave} === reference[i])
                ? error : error+1;

        #10;

        i = i+1;

    end

    if (error == 0) begin
        $display("===========Your Design Passed===========");
    end
    else begin
        $display("===========Error===========");
        $display("Failed %0d / 100 checks", error);
    end

    $finish;

end

always #5 clk = ~clk;

        ///////////////////added
        integer file_mantra;

        initial begin

          file_mantra = $fopen("output.txt");

          $fwrite(file_mantra, "time, ");
          $fwrite(file_mantra, "wave,");
          $fwrite(file_mantra, "\n");

          forever begin

            #1;

            $fstrobe(file_mantra, "%0d, %h, ",
                     $time, wave);

          end

        end

// ============================================
// === LLM Enhanced Stimuli (Phase 1) ===

initial begin

    wait(llm_go_signal == 1);

    // Initialization
    rst_n = 0;

    repeat(5) @(posedge clk);

    @(negedge clk);
    rst_n = 1;

    // ------------------------------------------------------------
    // Phase 1: Full Triangle Wave Traversal
    // ------------------------------------------------------------

    // FIXED: Peak is expected after 31 rising edges
    repeat(31) @(posedge clk);

    // FIXED: Valley is expected after 32 additional rising edges
    repeat(32) @(posedge clk);

    // ------------------------------------------------------------
    // Phase 2: Asynchronous Reset Sensitivity Test
    // ------------------------------------------------------------

    repeat(10) @(posedge clk);

    #2;
    rst_n = 0;

    #7;
    rst_n = 1;

    // ------------------------------------------------------------
    // Phase 3: Boundary Condition Interruption (Peak)
    // ------------------------------------------------------------

    repeat(31) @(posedge clk);

    @(negedge clk);
    rst_n = 0;

    @(negedge clk);
    rst_n = 1;

    // ------------------------------------------------------------
    // Phase 4: Boundary Condition Interruption (Valley)
    // ------------------------------------------------------------

    // Allow a complete traversal after the peak reset
    repeat(63) @(posedge clk);

    @(negedge clk);
    rst_n = 0;

    @(negedge clk);
    rst_n = 1;

    // ------------------------------------------------------------
    // Phase 5: Rapid Toggling / Glitch Test
    // ------------------------------------------------------------

    repeat(5) @(posedge clk);

    // FIXED: Avoid asserting reset directly on rising edge
    #1;
    rst_n = 0;

    #2; rst_n = 1;
    #2; rst_n = 0;
    #2; rst_n = 1;

    // Stabilize before handing over control
    repeat(20) @(posedge clk);

    @(negedge clk);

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