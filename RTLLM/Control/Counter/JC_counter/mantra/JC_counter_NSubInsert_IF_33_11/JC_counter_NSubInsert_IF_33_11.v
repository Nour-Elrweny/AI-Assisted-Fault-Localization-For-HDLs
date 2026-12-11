

module JC_counter
(
  input clk,
  input rst_n,
  output reg [63:0] Q
);


  always @(posedge clk or negedge rst_n) begin
    if(!rst_n) Q <= 'd0; 
    else if(!Q[0]) begin
      Q <= { 1'b1, Q[63:1] };
      Q <= { 1'b1, Q[63:1] };
    end else Q <= { 1'b0, Q[63:1] };
  end


endmodule

