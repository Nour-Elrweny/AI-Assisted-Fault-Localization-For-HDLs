`timescale 1ns/1ns

module tb_traffic_light;

// === Global Sync Signal ===
reg llm_go_signal = 1;

  reg clk;
  reg rst_n;
  reg pass_request;

  wire [7:0] clock;
  wire red;
  wire yellow;
  wire green;

  // Instantiate the module
  traffic_light uut (
    .clk(clk),
    .rst_n(rst_n),
    .pass_request(pass_request),
    .clock(clock),
    .red(red),
    .yellow(yellow),
    .green(green)
  );

  // Clock generation
  always begin
    #5 clk = ~clk;
  end

  integer error = 0;
  reg [7:0] clock_cnt;

  // Test sequence
  initial begin

    clk = 0;

    wait(llm_go_signal == 0);

    // FIXED: Reset after LLM handover
    pass_request = 0;
    rst_n = 0;

    #10;
    rst_n = 1;

    #30;

    // Test red
    $display("At time %t, clock = %d, red = %b, yellow = %b, green = %b",
             $time, clock, red, yellow, green);

    error = ({red,yellow,green} === 3'b100) ? error : error+1;

    #100;

    // Test green
    $display("At time %t, clock = %d, red = %b, yellow = %b, green = %b",
             $time, clock, red, yellow, green);

    error = ({red,yellow,green} === 3'b001) ? error : error+1;

    #600;

    // Test yellow
    $display("At time %t, clock = %d, red = %b, yellow = %b, green = %b",
             $time, clock, red, yellow, green);

    error = ({red,yellow,green} === 3'b010) ? error : error+1;

    #150;

    $display("At time %t, clock = %d, red = %b, yellow = %b, green = %b",
             $time, clock, red, yellow, green);

    clock_cnt = clock;

    // Test pass_request
    #30;

    $display("At time %t, clock = %d, red = %b, yellow = %b, green = %b",
             $time, clock, red, yellow, green);

    // FIXED: Counter should decrease by 3
    if ((^clock_cnt === 1'bx) || (clock !== clock_cnt - 8'd3))
        error = error + 1;

    pass_request = 1;

    #10;

    $display("At time %t, clock = %d, red = %b, yellow = %b, green = %b",
             $time, clock, red, yellow, green);

    error = ((clock === 8'd10) && (green === 1'b1))
            ? error : error+1;

    if (error == 0) begin
      $display("===========Your Design Passed===========");
    end
    else begin
      $display("===========Failed: %0d errors===========", error);
    end

    $finish;

  end

        ///////////////////added
        integer file_mantra;

        initial begin

          file_mantra = $fopen("output.txt");

          $fwrite(file_mantra, "time, clock,red,yellow,green,\n");

          forever begin

            #1;

            $fstrobe(file_mantra, "%0d, %h, %h, %h, %h, ",
                     $time, clock, red, yellow, green);

          end

        end

// ============================================
// === LLM Enhanced Stimuli (Phase 1) ===

initial begin

    wait(llm_go_signal == 1);

    // Initialize inputs
    pass_request = 0;
    rst_n = 0;

    // Wait for clock to stabilize
    repeat(5) @(posedge clk);

    // FIXED: Release reset on falling edge
    @(negedge clk);
    rst_n = 1;

    // --- Test Phase 1: Red State & Invalid Pass Request ---

    repeat(2) @(posedge clk);

    @(negedge clk);
    pass_request = 1;

    repeat(2) @(posedge clk);

    @(negedge clk);
    pass_request = 0;

    // Wait for Red state to complete
    repeat(10) @(posedge clk);

    // --- Test Phase 2: Green State & Valid Pass Request ---

    repeat(5) @(posedge clk);

    @(negedge clk);
    pass_request = 1;

    @(posedge clk);

    @(negedge clk);
    pass_request = 0;

    // --- Test Phase 3: Shortened Green & Yellow State ---

    repeat(15) @(posedge clk);

    // --- Test Phase 4: Async Reset ---

    @(negedge clk);
    rst_n = 0;

    repeat(3) @(posedge clk);

    @(negedge clk);
    rst_n = 1;

    // Allow some time to restart and stabilize
    repeat(5) @(posedge clk);

    // Handover to Original Testbench
    @(negedge clk);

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