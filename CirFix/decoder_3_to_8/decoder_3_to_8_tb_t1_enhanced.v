//`timescale 1ns / 100ps
/**********************************************************************
 * Date: Aug. 28, 1999
 * File: Test Decoder 3 to 8.v   (440 Examples)
 *
 * Testbench to generate some stimulus and display the results for the
 * 3-to-8 decoder module.
 **********************************************************************/
//*********************************************************
  module Test_decoder_3to8;

// === Global Sync Signal ===
reg llm_go_signal = 1;

//*********************************************************  
     wire  Y7, Y6, Y5, Y4, Y3, Y2, Y1, Y0;
     reg   A, B, C;
     reg   en;
     reg   clk, instrumented_clk;
      
     reg [2:0] counter;      // 3位宽的计数器，用于计数时钟周期 mxk added
      
     // Instantiate the Decoder (named DUT {device under test})
     decoder_3to8  DUT(Y7,Y6,Y5,Y4,Y3,Y2,Y1,Y0, A, B, C, en);
  
     integer f;
     initial begin
        clk = 0;
        instrumented_clk = 0;
        f = $fopen("output.txt");
        $fwrite(f, "time,Y7,Y6,Y5,Y4,Y3,Y2,Y1,Y0\n");
        //$timeformat(-9, 1, " ns", 6);
    wait(llm_go_signal == 0); // [Auto] Handover from LLM to Original TB
 
        #1;
        A  = 1'b0;       // time = 0
        B  = 1'b0;
        C  = 1'b0;
        en = 1'b0;
        #9;
        en = 1'b1;      // time = 10
        #10;
        A  = 1'b0;
        B  = 1'b1; 
        C  = 1'b0;      // time = 20
        #10;
        A  = 1'b1;
        B  = 1'b0;      
        C  = 1'b0;      // time = 30
        #10;
        A  = 1'b1;
        B  = 1'b1;
        C  = 1'b0;      // time = 40
        #5;
        en = 1'b0;      // time = 45
        #10;
        $fclose(f);
	$finish;
     end

  always #1 begin
     $fwrite(f, "%0d,%b,%b,%b,%b,%b,%b,%b,%b\n", $time,Y7,Y6,Y5,Y4,Y3,Y2,Y1,Y0);
//     // 在时钟上升沿触发时执行以下代码
//     if (counter == 5'd4) begin
//       // 当计数器达到4时，重置计数器并输出信号
//       counter <= 0;
//       $fwrite(f, "%g,%b,%b,%b,%b,%b,%b,%b,%b\n", $time,Y7,Y6,Y5,Y4,Y3,Y2,Y1,Y0);
//     end
//     else begin
//       // 否则，递增计数器并保持输出为0
//       counter <= counter + 1;
//     end
  end
//      always @(A or B or C or en)
//       always @(posedge clk or negedge clk)
//      $fwrite(f, "%g,%b,%b,%b,%b,%b,%b,%b,%b\n", $time,Y7,Y6,Y5,Y4,Y3,Y2,Y1,Y0);

     always @(A or B or C or en)  
     $monitor("t=%t en=%b ABC=%b%b%b Y=%b%b%b%b%b%b%b%b",
$time,en,A,B,C,Y7,Y6,Y5,Y4,Y3,Y2,Y1,Y0);

    always #1 clk = ~clk;
    always #1 instrumented_clk = ~instrumented_clk;
    initial begin
    wait(llm_go_signal == 0); // [Auto] Handover from LLM to Original TB

#2000
$finish;
end

  

// ============================================
// === LLM Enhanced Stimuli (Phase 1) ===
initial begin
    // [Auto-Moved Vars]
        integer i;
        reg [2:0] abc_pattern;

    // 1. DECLARE VARIABLES FIRST (Top of block)



    // 2. THEN WAIT for original tests (llm_go_signal is initially 1)
    wait(llm_go_signal == 1);

    // 3. THEN execute logic
    // Initialize inputs to a known state
    en = 1'b0;
    A  = 1'b0;
    B  = 1'b0;
    C  = 1'b0;
    #10;

    // --- Phase 1: Exhaustive Truth Table (Enable Active) ---
    // Targets: Operator/Expression mutations in the ternary chain and Bit-Level part-selects.
    en = 1'b1;
    for (i = 0; i < 8; i = i + 1) begin
        abc_pattern = i;
        A = abc_pattern[2];
        B = abc_pattern[1];
        C = abc_pattern[0];
        #10;
    end

    // --- Phase 2: Exhaustive Truth Table (Enable Inactive) ---
    // Targets: Mutations affecting the 'else' branch (default state) and 'en' logic.
    en = 1'b0;
    for (i = 0; i < 8; i = i + 1) begin
        abc_pattern = i;
        A = abc_pattern[2];
        B = abc_pattern[1];
        C = abc_pattern[0];
        #10;
    end

    // --- Phase 3: Boundary Bit Transitions (Walking 1s/0s) ---
    // Targets: Bit-Level/Pointer mutations (e.g., swapping A and C or MSB/LSB errors).
    en = 1'b1;
    // Walking 1s
    A = 1'b1; B = 1'b0; C = 1'b0; #10; // 100
    A = 1'b0; B = 1'b1; C = 1'b0; #10; // 010
    A = 1'b0; B = 1'b0; C = 1'b1; #10; // 001
    // Walking 0s
    A = 1'b0; B = 1'b1; C = 1'b1; #10; // 011
    A = 1'b1; B = 1'b0; C = 1'b1; #10; // 101
    A = 1'b1; B = 1'b1; C = 1'b0; #10; // 110
    
    // --- Phase 4: Control Flow & Sensitivity (Rapid Transitions) ---
    // Targets: If-Else Move (NSubMove) and potential sensitivity list faults.
    // Toggle Enable at the highest address boundary
    A = 1'b1; B = 1'b1; C = 1'b1;
    en = 1'b1; #5;
    en = 1'b0; #5;
    en = 1'b1; #5;
    en = 1'b0; #5;

    // Toggle Address bits back-to-back to catch timing/blocking assignment mutations
    A = 1'b0; B = 1'b0; C = 1'b0; en = 1'b1; #2;
    A = 1'b1; B = 1'b1; C = 1'b1; #2;
    A = 1'b0; B = 1'b0; C = 1'b0; #2;

    // 4. Handover to Original Testbench
    #10;
    llm_go_signal = 0; 
end
// ============================================


// === Global Watchdog ===

// === Global Safety Watchdog (Injected) ===
initial begin
    #200000;
    $display("\n[Watchdog] Timeout triggered at %t!", $time);
    if (f != 0) $fclose(f);
    $finish;
end

endmodule
