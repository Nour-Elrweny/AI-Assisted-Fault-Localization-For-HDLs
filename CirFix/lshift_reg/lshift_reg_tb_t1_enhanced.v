module tb;

// === Global Sync Signal ===
reg llm_go_signal = 1;

  reg clk;
  reg instrumented_clk;
  reg rstn;
  reg [7:0] load_val;
  reg load_en;
  wire [7:0] op;
 
  // Setup DUT clock
  always #10 clk = ~clk;
  always #40 instrumented_clk = ~instrumented_clk;
 
  // Instantiate the design
  lshift_reg u0 ( .clk(clk),
                 .rstn (rstn),
                 .load_val (load_val),
                 .load_en (load_en),
                 .op (op));

  integer f;
  initial begin
    f = $fopen("output.txt");
    //$fwrite(f,"time,op[7],op[6],op[5],op[4],op[3],op[2],op[1],op[0]\n");
	$fwrite(f,"time,op[0]\n");
    //$monitor("%g, \t%b, \t%b, \t%b, \t%d, \t\t%b", $time, clk, rstn, load_val, load_en, op);
    forever begin
      //@(posedge clk);
      //#10
      
     #1
      //$fwrite(f,"%0d,%b,%b,%b,%b,%b,%b,%b,%b\n",$time,op[7],op[6],op[5],op[4],op[3],op[2],op[1],op[0]);
	  $fwrite(f,"%0d,%b\n",$time,op[0]);
    end
  end
 
  initial begin
    // 1. Initialize testbench variables
    clk <= 0;
    instrumented_clk <= 0;
    rstn <= 0;
    load_val <= 8'h01;
    load_en <= 0;
 
    // 2. Apply reset to the design
    repeat (2)
    wait(llm_go_signal == 0); // [Auto] Handover from LLM to Original TB
 @ (posedge clk);
    rstn <= 1;
    repeat (5) @ (posedge clk);
 
    // 3. Set load_en for 1 clk so that load_val is loaded
    load_en <= 1;
    repeat(1) @ (posedge clk);
    load_en <= 0;
 
    // 4. Let design run for 20 clocks and then finish
    repeat (20) @ (posedge clk);
    $finish;
  end
    initial begin
    wait(llm_go_signal == 0); // [Auto] Handover from LLM to Original TB

#2000000
$finish;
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
    
    // Initialize Inputs (Synchronize to negedge to avoid race with posedge DUT)
    rstn = 0;
    load_val = 8'h00;
    load_en = 0;
    
    // Wait for system to stabilize
    repeat(5) @(negedge clk);

    // ---------------------------------------------------------
    // Test Case 1: Synchronous Reset Priority
    // ---------------------------------------------------------
    // Assert reset (active low) while load_en is high. 
    // If priority logic is mutated, output might become load_val instead of 0.
    rstn = 0;
    load_en = 1;
    load_val = 8'hFF;
    @(negedge clk);
    
    // Release Reset
    rstn = 1;
    @(negedge clk);

    // ---------------------------------------------------------
    // Test Case 2: Load Functionality
    // ---------------------------------------------------------
    // Load 0xAA (Alternating 10101010)
    load_en = 1;
    load_val = 8'hAA;
    @(negedge clk);
    
    // Load 0x55 (Alternating 01010101)
    load_val = 8'h55;
    @(negedge clk);

    // ---------------------------------------------------------
    // Test Case 3: Left Rotate Logic (Walking 1)
    // ---------------------------------------------------------
    // Targets Bit-Level mutations (e.g., op[0] <= op[7] deletion)
    // Load 0x01
    load_val = 8'h01;
    @(negedge clk); 
    
    // Disable load, enable shift
    load_en = 0;
    
    // Shift 9 times. 
    // Expected Sequence: 01 -> 02 -> 04 -> 08 -> 10 -> 20 -> 40 -> 80 -> 01 -> 02
    // If it's a logical shift (mutation), it will become 00 after 8 shifts.
    repeat(9) @(negedge clk);

    // ---------------------------------------------------------
    // Test Case 4: Left Rotate Logic (Walking 0)
    // ---------------------------------------------------------
    // Targets inverse bit logic
    // Load 0xFE (11111110)
    load_en = 1;
    load_val = 8'hFE;
    @(negedge clk);
    
    load_en = 0;
    // Shift 9 times
    // Expected: FE -> FD -> FB -> F7 -> EF -> DF -> BF -> 7F -> FE -> FD
    repeat(9) @(negedge clk);

    // ---------------------------------------------------------
    // Test Case 5: Complex Pattern & Control Flow
    // ---------------------------------------------------------
    // Load 0xA5 (10100101)
    load_en = 1;
    load_val = 8'hA5;
    @(negedge clk);
    
    load_en = 0;
    // Shift 1: 01001011 (0x4B)
    @(negedge clk);
    // Shift 2: 10010110 (0x96)
    @(negedge clk);

    // ---------------------------------------------------------
    // Test Case 6: Boundary Values
    // ---------------------------------------------------------
    // All 0s
    load_en = 1;
    load_val = 8'h00;
    @(negedge clk);
    load_en = 0;
    @(negedge clk); // Should remain 00

    // All 1s
    load_en = 1;
    load_val = 8'hFF;
    @(negedge clk);
    load_en = 0;
    @(negedge clk); // Should remain FF

    // 4. Cleanup/Handover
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
