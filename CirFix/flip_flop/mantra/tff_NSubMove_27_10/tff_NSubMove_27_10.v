

module tff
(
  input clk,
  input rstn,
  input t,
  output reg q
);


  always @(posedge clk) begin
    if(!rstn) q <= 0; 
    else if(t) begin
      q <= ~q;
      q <= q;
    end else begin
    end
  end


endmodule

