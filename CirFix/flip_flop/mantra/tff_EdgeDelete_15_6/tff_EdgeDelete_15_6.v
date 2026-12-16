

module tff
(
  input clk,
  input rstn,
  input t,
  output reg q
);


  always @() begin
    if(!rstn) q <= 0; 
    else if(t) q <= ~q; 
    else q <= q;
  end


endmodule

