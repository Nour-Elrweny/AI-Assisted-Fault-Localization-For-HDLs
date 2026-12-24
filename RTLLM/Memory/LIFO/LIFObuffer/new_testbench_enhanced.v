`timescale 1ns/1ps

module LIFObuffer_tb;

  reg Clk, Rst, EN, RW;
  reg [3:0] dataIn;

  wire [3:0] dataOut;
  wire EMPTY, FULL;

  integer errors, checks, file_mantra;

  // FULL is not initialized during reset in the original RTL
  reg full_valid = 0;

  // Instantiate the Unit Under Test
  LIFObuffer uut (
    .Clk(Clk),
    .Rst(Rst),
    .EN(EN),
    .RW(RW),
    .dataIn(dataIn),
    .dataOut(dataOut),
    .EMPTY(EMPTY),
    .FULL(FULL)
  );

  // Clock generation
  initial Clk = 0;
  always #10 Clk = ~Clk;

  // Control bits: EN, Rst, RW
  localparam RESET  = 3'b110,
             PUSH   = 3'b100,
             POP    = 3'b101,
             OFF_WR = 3'b000,
             OFF_RD = 3'b001;

  // ============================================
  // Automatic Verification Task
  // ============================================

  task step;
    input [2:0] control;
    input [3:0] value;
    input integer depth;
    input check_data;
    input [3:0] expected;

    begin
      @(negedge Clk);

      {EN, Rst, RW} = control;
      dataIn = value;

      @(posedge Clk);
      #1;

      // FULL becomes valid after an enabled
      // non-reset operation
      if (Rst && EN)
        full_valid = 0;
      else if (EN)
        full_valid = 1;

      checks = checks + 1;

      if ((EMPTY !== (depth == 0)) ||
          (full_valid && FULL !== (depth == 4)) ||
          (check_data && dataOut !== expected)) begin

        errors = errors + 1;

        $display("FAIL at %0d ns: step=%0d depth=%0d EMPTY=%b FULL=%b dataOut=%h",
                 $time, checks, depth, EMPTY, FULL, dataOut);

        if (check_data)
          $display("Expected dataOut=%h", expected);

      end
    end
  endtask

  // ============================================
  // Push Task
  // ============================================

  task push;
    input [3:0] value;
    input integer depth;

    begin
      step(PUSH, value, depth, 0, 0);
    end
  endtask

  // ============================================
  // Pop Task
  // ============================================

  task pop;
    input [3:0] expected;
    input integer depth;

    begin
      step(POP, 0, depth, 1, expected);
    end
  endtask

  // ============================================
  // Main Test Sequence
  // ============================================

  initial begin

    errors = 0;
    checks = 0;
    full_valid = 0;

    {EN, Rst, RW} = RESET;
    dataIn = 0;

    // Test 1: Reset Verification
    step(RESET, 0, 0, 1, 0);

    // Test 2: Disabled Write
    step(OFF_WR, 4'hA, 0, 1, 0);

    // Test 3: Sequential Push
    push(1, 1);
    push(2, 2);
    push(4, 3);
    push(8, 4);

    // Test 4: Overflow Protection
    push(4'hF, 4);

    // Test 5: Sequential Pop
    pop(8, 3);

    // Disabled Read
    step(OFF_RD, 0, 3, 1, 8);

    pop(4, 2);
    pop(2, 1);
    pop(1, 0);

    // Test 6: Underflow Protection
    // dataOut is undefined during underflow
    step(POP, 0, 0, 0, 0);

    // Test 7: Interleaved Operations
    push(4'hA, 1);
    push(5, 2);
    pop(5, 1);
    push(4'hC, 2);
    pop(4'hC, 1);
    pop(4'hA, 0);

    // Test 8: Reset While Full
    push(1, 1);
    push(2, 2);
    push(3, 3);
    push(4, 4);

    step(RESET, 0, 0, 1, 0);

    // Test 9: Boundary Values
    push(0, 1);
    push(4'hF, 2);

    pop(4'hF, 1);
    pop(0, 0);

    // ============================================
    // Original Test Sequence
    // ============================================

    step(RESET, 0, 0, 1, 0);

    push(0, 1);
    push(2, 2);
    push(4, 3);
    push(6, 4);

    pop(6, 3);
    pop(4, 2);
    pop(2, 1);
    pop(0, 0);

    // ============================================
    // Final Check
    // ============================================

    #0.5;

    if (file_mantra != 0)
      $fclose(file_mantra);

    if (errors == 0)
      $display("TEST PASSED (%0d checks)", checks);
    else
      $display("TEST FAILED (%0d/%0d failed steps)",
               errors, checks);

    $finish;

  end

  // ============================================
  // Output File Generation
  // ============================================

  initial begin

    file_mantra = $fopen("output.txt", "w");

    if (file_mantra == 0) begin
      $display("ERROR opening output.txt");
      $finish;
    end

    $fwrite(file_mantra, "time, dataOut,EMPTY,FULL,\n");

    forever begin
      #1;

      $fstrobe(file_mantra, "%0d, %h, %h, %h, ",
               $time, dataOut, EMPTY, FULL);

    end
  end

  // ============================================
  // Global Safety Watchdog
  // ============================================

  initial begin

    #200000;

    $display("TEST FAILED - watchdog timeout");

    if (file_mantra != 0)
      $fclose(file_mantra);

    $finish;

  end

endmodule