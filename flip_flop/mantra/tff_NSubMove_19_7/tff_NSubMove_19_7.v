

module tff
(
  input clk,
  input rstn,
  input t,
  output reg q
);


  always @(posedge clk) begin
    if(!rstn) begin
    end else begin
      if(t) q <= ~q; 
      else q <= q;
      q <= 0;
    end
  end


endmodule

