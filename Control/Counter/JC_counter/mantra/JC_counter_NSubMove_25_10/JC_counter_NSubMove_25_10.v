

module JC_counter
(
  input clk,
  input rst_n,
  output reg [63:0] Q
);


  always @(posedge clk or negedge rst_n) begin
    if(!rst_n) begin
    end else begin
      if(!Q[0]) Q <= { 1'b1, Q[63:1] }; 
      else Q <= { 1'b0, Q[63:1] };
      Q <= 'd0;
    end
  end


endmodule

