`timescale 1ns/1ns

module pulse_detect_tb;

// === Global Sync Signal ===
reg llm_go_signal = 1;

  reg clk;
  reg rst_n;
  reg data_in;
  wire data_out;

  // Instantiate the DUT
  pulse_detect dut (
    .clk(clk),
    .rst_n(rst_n),
    .data_in(data_in),
    .data_out(data_out)
  );

  // Generate clock
  initial begin
    clk = 0;
    forever #5 clk = ~clk;
  end

  integer error = 0;

  initial begin

    wait(llm_go_signal == 0);

    #10;
    rst_n = 0;
    data_in = 0;

    #28;
    rst_n = 1;

    #10 data_in = 0;
    #10 data_in = 0;
    #10 data_in = 0;
    #10 data_in = 1;
    #10 data_in = 0;
    #10 data_in = 1;
    #10 data_in = 0;
    #10 data_in = 1;
    #10 data_in = 1;
    #10 data_in = 0;

    #10;

    $finish;
  end

  initial begin

    wait(llm_go_signal == 0);

    // FIXED: Sample before rising clock edge
    #4;

    #10;
    error = (data_out === 0) ? error : error+1;

    #10;
    error = (data_out === 0) ? error : error+1;

    #10;
    error = (data_out === 0) ? error : error+1;

    #10;
    error = (data_out === 0) ? error : error+1;

    #10;
    error = (data_out === 0) ? error : error+1;

    #10;
    error = (data_out === 0) ? error : error+1;

    #10;
    error = (data_out === 0) ? error : error+1;

    #10;
    error = (data_out === 0) ? error : error+1;

    #10;
    error = (data_out === 1) ? error : error+1;

    #20;
    error = (data_out === 1) ? error : error+1;

    #10;

    if (error == 0) begin
        $display("===========Your Design Passed===========");
    end
    else begin
        $display("===========Error===========");
    end

  end

        ///////////////////added
        integer file_mantra;
        initial begin

          file_mantra = $fopen("output.txt");

          $fwrite(file_mantra, "time, ");
          $fwrite(file_mantra, "data_out,");
          $fwrite(file_mantra, "\n");

          forever begin
            #1;
            $fstrobe(file_mantra, "%0d, %h, ",
                     $time, data_out);
          end

        end

// ============================================
// === LLM Enhanced Stimuli (Phase 1) ===

initial begin

    wait(llm_go_signal == 1);

    $display("LLM: Starting Deterministic Mutation Stimuli...");

    // Initialize Inputs
    rst_n = 0;
    data_in = 0;

    // Reset Sequence
    #20;

    // FIXED: Ensure deterministic reset release
    @(posedge clk);
    @(negedge clk);

    rst_n = 1;

    // ------------------------------------------------------------
    // Sequence 1: Basic Pulse Detection (0 -> 1 -> 0)
    // ------------------------------------------------------------

    @(negedge clk);
    data_in = 1;

    @(negedge clk);
    data_in = 0;

    @(negedge clk);
    data_in = 0;

    @(negedge clk);
    data_in = 1;

    @(negedge clk);
    data_in = 0;

    @(negedge clk);
    data_in = 0;

    // ------------------------------------------------------------
    // Sequence 2: False Path / Branch Coverage
    // ------------------------------------------------------------

    @(negedge clk);
    data_in = 1;

    @(negedge clk);
    data_in = 1;

    // ------------------------------------------------------------
    // Sequence 3: s3 State Transitions
    // ------------------------------------------------------------

    @(negedge clk); data_in = 0;
    @(negedge clk); data_in = 1;
    @(negedge clk); data_in = 0;

    @(negedge clk);
    data_in = 1;

    // ------------------------------------------------------------
    // Sequence 4: Glitch / Combinational Logic Stress
    // ------------------------------------------------------------

    @(negedge clk);

    data_in = 0;

    #2;
    data_in = 1;

    #2;
    data_in = 0;

    // ------------------------------------------------------------
    // Sequence 5: Async Reset Check
    // ------------------------------------------------------------

    @(negedge clk);

    // FIXED: Assert reset away from rising edge
    #2;
    rst_n = 0;

    #10;
    rst_n = 1;
    data_in = 0;

    // Cleanup
    #20;

    // FIXED: Align handover with falling edge
    @(negedge clk);

    $display("LLM: Stimuli Finished. Handing over to Original TB...");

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