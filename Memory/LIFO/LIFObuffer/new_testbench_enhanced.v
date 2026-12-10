`timescale 1ns / 1ps

module LIFObuffer_tb;

// === Global Sync Signal ===
reg llm_go_signal = 1;


// Inputs
reg [3:0] dataIn;
reg RW;
reg EN;
reg Rst;
reg Clk;

// Outputs
wire [3:0] dataOut;
wire EMPTY;
wire FULL;

// Instantiate the Unit Under Test (UUT)
LIFObuffer uut (
    .dataIn(dataIn),
    .dataOut(dataOut),
    .RW(RW),
    .EN(EN),
    .Rst(Rst),
    .EMPTY(EMPTY),
    .FULL(FULL),
    .Clk(Clk)
);
integer error = 0;
initial begin
    // Initialize Inputs
    dataIn = 4'h0;
    RW = 1'b0;
    EN = 1'b0;
    Rst = 1'b1;
    Clk = 1'b0;

    // Wait 100 ns for global reset to finish
    wait(llm_go_signal == 0); // [Auto] Handover from LLM to Original TB

    #100;

    // Add stimulus here
    EN = 1'b1;
    Rst = 1'b1;
    #40;
    Rst = 1'b0;
    RW = 1'b0;
    dataIn = 4'h0;
    #20;
    dataIn = 4'h2;
    #20;
    dataIn = 4'h4;
    #20;
    dataIn = 4'h6;
    #20;
    RW = 1'b1;
    #5;
    // $display(FULL,EMPTY);
    error = (FULL && !EMPTY) ? error : error+1;
    #20;
    // $display(dataOut);
    error = (dataOut==6) ? error : error+1;
    #20;
    // $display(dataOut);
    error = (dataOut==4) ? error : error+1;
    if (error == 0) begin
            $display("=========== Your Design Passed ===========");
            end
        else begin
            $display("=========== Test completed with %d/20 failures ===========", error);
    end
    $finish;
end

always #10 Clk = ~Clk;





        ///////////////////added
        integer file_mantra;
        initial begin
          file_mantra = $fopen("output.txt");//added
          $fwrite(file_mantra, "time, ");
      $fwrite(file_mantra, "dataOut,");
      $fwrite(file_mantra, "EMPTY,");
      $fwrite(file_mantra, "FULL,");

          $fwrite(file_mantra, "\n");//added
          forever begin
            #1
            $fwrite(file_mantra, "%0d, ", $time);
        $fwrite(file_mantra, "%h, ", dataOut);
        $fwrite(file_mantra, "%h, ", EMPTY);
        $fwrite(file_mantra, "%h, ", FULL);

            $fwrite(file_mantra, "\n");
          end
        end
        




// ============================================
// === LLM Enhanced Stimuli (Phase 1) ===
initial begin
    // [Auto-Moved Vars]
        integer i;

    // 1. DECLARE VARIABLES FIRST (Top of block)


    // 2. THEN WAIT for original tests
    wait(llm_go_signal == 1);

    // 3. THEN execute logic
    // Initialize Inputs
    dataIn = 4'h0;
    RW = 1'b0;
    EN = 1'b0;
    Rst = 1'b1;

    // Wait for global reset stabilization
    #100;

    // Sync to clock for deterministic behavior
    @(negedge Clk);

    // -------------------------------------------------------
    // Test Case 1: Reset Verification
    // -------------------------------------------------------
    // Assert Reset
    Rst = 1'b1;
    EN = 1'b1;
    @(negedge Clk);
    // Expect: EMPTY=1, FULL=0, SP=4

    // -------------------------------------------------------
    // Test Case 2: Enable Low (Write should be ignored)
    // -------------------------------------------------------
    Rst = 1'b0;
    EN = 1'b0;
    RW = 1'b0; // Write mode
    dataIn = 4'hA;
    @(negedge Clk);
    @(negedge Clk); // Hold to ensure no write happens
    // Expect: No change, EMPTY=1

    // -------------------------------------------------------
    // Test Case 3: Sequential Push (Fill Stack)
    // -------------------------------------------------------
    EN = 1'b1;
    RW = 1'b0; // Write

    // Push 0x1 (SP -> 3)
    dataIn = 4'h1;
    @(negedge Clk);

    // Push 0x2 (SP -> 2)
    dataIn = 4'h2;
    @(negedge Clk);

    // Push 0x4 (SP -> 1)
    dataIn = 4'h4;
    @(negedge Clk);

    // Push 0x8 (SP -> 0)
    dataIn = 4'h8;
    @(negedge Clk);

    // Stack should be FULL now (SP=0)

    // -------------------------------------------------------
    // Test Case 4: Overflow Protection
    // -------------------------------------------------------
    // Try to push 0xF into FULL stack
    dataIn = 4'hF;
    @(negedge Clk);
    // Expect: FULL=1, Internal Memory[0] should still be 0x8

    // -------------------------------------------------------
    // Test Case 5: Sequential Pop (Empty Stack)
    // -------------------------------------------------------
    RW = 1'b1; // Read

    // Pop (Expect 0x8, SP -> 1)
    @(negedge Clk);

    // Pop (Expect 0x4, SP -> 2)
    @(negedge Clk);

    // Pop (Expect 0x2, SP -> 3)
    @(negedge Clk);

    // Pop (Expect 0x1, SP -> 4)
    @(negedge Clk);

    // Stack should be EMPTY now (SP=4)

    // -------------------------------------------------------
    // Test Case 6: Underflow Protection
    // -------------------------------------------------------
    // Try to pop from EMPTY stack
    @(negedge Clk);
    // Expect: EMPTY=1, SP=4

    // -------------------------------------------------------
    // Test Case 7: Interleaved Operations & Data Patterns
    // -------------------------------------------------------
    RW = 1'b0; // Write

    // Push 0xA (Alternating 1010)
    dataIn = 4'hA;
    @(negedge Clk);

    // Push 0x5 (Alternating 0101)
    dataIn = 4'h5;
    @(negedge Clk);

    // Switch to Read
    RW = 1'b1;
    // Pop 0x5
    @(negedge Clk);

    // Switch to Write
    RW = 1'b0;
    // Push 0xC (1100)
    dataIn = 4'hC;
    @(negedge Clk);

    // -------------------------------------------------------
    // Test Case 8: Reset during operation
    // -------------------------------------------------------
    Rst = 1'b1;
    @(negedge Clk);
    // Expect: EMPTY=1, FULL=0, SP=4
    Rst = 1'b0;
    @(negedge Clk);

    // -------------------------------------------------------
    // Test Case 9: Boundary Values (0 and F)
    // -------------------------------------------------------
    RW = 1'b0; // Write
    dataIn = 4'h0;
    @(negedge Clk);

    dataIn = 4'hF;
    @(negedge Clk);

    RW = 1'b1; // Read
    @(negedge Clk); // Pop F
    @(negedge Clk); // Pop 0

    // 4. Cleanup / Handover
    #20;
    llm_go_signal = 0;
end
// ============================================


// === Global Watchdog ===

// === Global Safety Watchdog (Injected) ===
initial begin
    #200000;
    $display("\n[Watchdog] Timeout triggered at %t!", $time);
    if (file_mantra != 0) $fclose(file_mantra);
    $finish;
end

endmodule