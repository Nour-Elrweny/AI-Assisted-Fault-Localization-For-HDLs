module example(input logic a, b, en, output logic y);
  logic tmp;
  assign tmp = a &
               b;
  always_comb begin
    if (en) y = tmp;
    else y = 0;
  end
endmodule
