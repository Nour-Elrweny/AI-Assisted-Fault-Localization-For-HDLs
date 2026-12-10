`timescale 1ns/1ns

module testbench;

// === Global Sync Signal ===
reg llm_go_signal = 1;


    // Parameters
    parameter CLK_PERIOD = 10; // Clock period in simulation time units
    
    // Inputs
    reg clk;
    reg rst_n;
    
    // Outputs
    wire [63:0] Q;

    // Instantiate the module
    JC_counter uut (
        .clk(clk),
        .rst_n(rst_n),
        .Q(Q)
    );
    
    // Clock generation
    always #((CLK_PERIOD)/2) clk = ~clk;
    
    integer error=0;
    // Initial block for stimulus generation
    initial begin
    wait(llm_go_signal == 0); // [Auto] Handover from LLM to Original TB

        // Initialize inputs
        clk = 0;
        rst_n = 1;
        
        // Wait for a few clock cycles
        #((CLK_PERIOD) * 2);
        
        // Release reset
        rst_n = 0;
        #((CLK_PERIOD) * 2);
        rst_n = 1;
        
        // Simulate for a number of clock cycles
        #((CLK_PERIOD) * 20);
        error = (Q ==64'b 1111111111111111111100000000000000000000000000000000000000000000)? error : error+1;
        #((CLK_PERIOD) * 44);
        error = (Q ==64'b 1111111111111111111111111111111111111111111111111111111111111111)? error : error+1;
        #((CLK_PERIOD) * 1);
        error = (Q ==64'b 0111111111111111111111111111111111111111111111111111111111111111)? error : error+1;
        #((CLK_PERIOD) * 62);
        error = (Q ==64'b 0000000000000000000000000000000000000000000000000000000000000001)? error : error+1;

        if (error == 0) begin
            $display("===========Your Design Passed===========");
        end
        else begin
        $display("===========Error===========");
        end
        // $display("Q = %b", Q); 
        
        // Finish simulation
        $finish;
    end





        ///////////////////added
        integer file_mantra;
        initial begin
          file_mantra = $fopen("output.txt");//added
          $fwrite(file_mantra, "time, ");
      $fwrite(file_mantra, "Q,");

          $fwrite(file_mantra, "\n");//added
          forever begin
            #1
            $fwrite(file_mantra, "%0d, ", $time);
        $fwrite(file_mantra, "%h, ", Q);

            $fwrite(file_mantra, "\n");
          end
        end
        




// ============================================
// === LLM Enhanced Stimuli (Phase 1) ===
initial begin
    // [Auto-Moved Vars]
        integer i;

    // 1. DECLARE VARIABLES FIRST (Top of block)


    // 2. THEN WAIT for synchronization
    wait(llm_go_signal == 1);

    // 3. THEN execute logic
    $display("LLM: Starting Mutation Tests for JC_counter...");

    // Initialize Inputs
    rst_n = 1;
    #10;

    // ---------------------------------------------------------
    // Test Case 1: Global Reset Verification
    // ---------------------------------------------------------
    // Assert reset low for sufficient time to cover clock edges
    rst_n = 0;
    #20;
    rst_n = 1;

    // ---------------------------------------------------------
    // Test Case 2: Full Johnson Counter Sequence (State Coverage)
    // ---------------------------------------------------------
    // The 64-bit Johnson counter has a cycle length of 128 states.
    // Sequence: 0 -> 1..0 -> 1..1 -> 0..1 -> 0
    // We loop 140 times to ensure full coverage of:
    // - The 'if(!Q[0])' branch (filling with 1s)
    // - The 'else' branch (filling with 0s)
    // - All bit-shift positions [63:1]
    for (i = 0; i < 140; i = i + 1) begin
        @(posedge clk);
    end

    // ---------------------------------------------------------
    // Test Case 3: Asynchronous Reset Sensitivity (Corner Case)
    // ---------------------------------------------------------
    // Target: Sensitivity list faults and Sync/Async mutations.
    // Action: Assert reset on negedge (away from posedge) and release before next posedge.
    // Expectation: Q should clear immediately. If Sync reset, Q won't change.
    @(negedge clk);
    rst_n = 0;
    #2; // Short pulse between clock edges
    rst_n = 1;

    // ---------------------------------------------------------
    // Test Case 4: Recovery Check
    // ---------------------------------------------------------
    // Verify the counter resumes correct operation from 0 after async reset.
    for (i = 0; i < 20; i = i + 1) begin
        @(posedge clk);
    end

    // 4. Handover to Original Testbench
    $display("LLM: Tests Finished. Handing over...");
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