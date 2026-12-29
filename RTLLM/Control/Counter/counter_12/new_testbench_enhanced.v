`timescale 1ns/1ps
module counter_12_tb;

  reg clk, rst_n, valid_count;
  wire [3:0] out;

  integer error, checks, file_mantra, i, round_id;
  reg [7:0] pattern;
  reg [3:0] count_now, prev1, prev2, expected;

  counter_12 dut (
    .clk(clk),
    .rst_n(rst_n),
    .valid_count(valid_count),
    .out(out)
  );

  // Clock generation
  initial clk = 1'b0;
  always #5 clk = ~clk;

  // Reference model with pipeline delay
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      count_now <= 0;
      prev1 <= 0;
      prev2 <= 0;
      expected <= 0;
    end else begin
      if (valid_count)
        count_now <= (count_now + 4'd1) % 4'd12;

      prev1 <= count_now;
      prev2 <= prev1;
      expected <= prev2;
    end
  end

  // Automatic output verification
  always @(posedge clk or negedge rst_n) begin
    if ($time > 0) begin
      #1;
      checks = checks + 1;

      if (out !== expected) begin
        error = error + 1;

        if (error <= 10)
          $display("Mismatch at %0d ns, round %0d, expected %0d, got %0d",
                   $time, round_id, expected, out);
      end
    end
  end

  // Output file generation
  initial begin
    file_mantra = $fopen("output.txt", "w");

    if (file_mantra == 0) begin
      $display("ERROR opening output.txt");
      $finish;
    end

    $fwrite(file_mantra, "time, out,\n");

    forever begin
      #1;
      $fstrobe(file_mantra, "%0d, %h, ", $time, out);
    end
  end

  // Run a specified number of clock cycles
  task run_cycles;
    input enabled;
    input integer cycles;
    begin
      valid_count = enabled;
      repeat (cycles) @(negedge clk);
    end
  endtask

  // Reset task
  task reset_counter;
    begin
      rst_n = 0;
      valid_count = 0;
      repeat (2) @(negedge clk);
      rst_n = 1;
      run_cycles(0, 1);
    end
  endtask

  // Main test sequence
  initial begin

    error = 0;
    checks = 0;
    round_id = 0;
    rst_n = 0;
    valid_count = 0;

    // ============================================
    // Phase 1 - LLM Enhanced Stimuli
    // ============================================

    $display("Phase 1 - deterministic stimuli");

    repeat (2) @(posedge clk);
    @(negedge clk);

    rst_n = 1;
    @(negedge clk);

    // Test 1: Full count sequence
    run_cycles(1, 20);

    // Test 2: Pause and resume
    run_cycles(0, 4);
    run_cycles(1, 4);

    // Test 3: Asynchronous reset glitch
    rst_n = 0;
    #2 rst_n = 1;
    #8;

    repeat (3) @(posedge clk);
    @(negedge clk);

    // Test 4: Boundary wrap-around
    rst_n = 0;
    @(negedge clk);
    rst_n = 1;

    run_cycles(1, 11);
    run_cycles(0, 2);
    run_cycles(1, 2);

    // Test 5: Rapid toggle
    for (i = 0; i < 6; i = i + 1)
      run_cycles(~valid_count, 1);

    run_cycles(0, 2);

    // Test 6: Pipeline flush
    run_cycles(1, 5);

    rst_n = 0;
    @(negedge clk);
    rst_n = 1;

    run_cycles(1, 2);

    // ============================================
    // Phase 2 - Original Testbench
    // ============================================

    $display("Phase 2 - rounds 4 through 12");

    // Round 4: Counter wrap test
    round_id = 4;
    reset_counter;

    run_cycles(1, 12);
    run_cycles(0, 3);

    // Round 5: Pseudo-random toggle test
    round_id = 5;
    reset_counter;

    pattern = 8'hA5;

    for (i = 0; i < 32; i = i + 1) begin
      run_cycles(pattern[0], 1);

      pattern = {
        pattern[6:0],
        pattern[7]^pattern[5]^pattern[4]^pattern[3]
      };
    end

    // Round 6: 11 -> 0 transition test
    round_id = 6;
    reset_counter;

    run_cycles(1, 14);
    run_cycles(1, 1);

    // Round 7: Continuous reset test
    round_id = 7;

    repeat (3) begin
      run_cycles(1, 5);
      reset_counter;
    end

    // Round 8: Long run test
    round_id = 8;
    reset_counter;

    run_cycles(1, 50);
    run_cycles(0, 3);

    // Round 9: Invalid hold test
    round_id = 9;
    reset_counter;

    run_cycles(1, 3);
    run_cycles(0, 3);
    run_cycles(0, 5);

    // Round 10: Asynchronous reset test
    round_id = 10;
    reset_counter;

    run_cycles(1, 6);

    #1 rst_n = 0;
    #2 rst_n = 1;

    run_cycles(0, 4);

    // Round 11: Reset hold test
    round_id = 11;

    rst_n = 0;
    run_cycles(1, 10);
    rst_n = 1;

    // Round 12: Timing edge test
    round_id = 12;
    reset_counter;

    #4 valid_count = 1;
    #2 valid_count = 0;

    @(negedge clk);
    run_cycles(0, 4);

    // ============================================
    // Final Check
    // ============================================

    #0.5;

    $fclose(file_mantra);

    if (error == 0 && checks > 0)
      $display("=========== TEST PASSED (%0d checks) ===========",
               checks);
    else
      $display("=========== TEST FAILED (%0d errors, %0d checks) ===========",
               error, checks);

    $finish;

  end

  // ============================================
  // Global Safety Watchdog
  // ============================================

  initial begin
    #200000;

    $display("TEST FAILED - watchdog timeout at %0t", $time);

    if (file_mantra != 0)
      $fclose(file_mantra);

    $finish;
  end

endmodule