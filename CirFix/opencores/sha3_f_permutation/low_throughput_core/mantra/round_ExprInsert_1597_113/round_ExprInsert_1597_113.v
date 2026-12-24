

module round
(
  in,
  round_const,
  out
);

  input [1599:0] in;
  input [63:0] round_const;
  output [1599:0] out;
  wire [63:0] a [4:0][4:0];
  wire [63:0] b [4:0];
  wire [63:0] c [4:0][4:0];
  wire [63:0] d [4:0][4:0];
  wire [63:0] e [4:0][4:0];
  wire [63:0] f [4:0][4:0];
  wire [63:0] g [4:0][4:0];
  genvar x;
  genvar y;

  generate for(y=0; y<5; y=y+1) begin : L0
    for(x=0; x<5; x=x+1) begin : L1
      assign a[x][y] = in[1599-64*(5*y+x):1599-64*(5*y+x)-63];
    end
  end
  endgenerate


  generate for(x=0; x<5; x=x+1) begin : L2
    assign b[x] = a[x][0] ^ a[x][1] ^ a[x][2] ^ a[x][3] ^ a[x][4];
  end
  endgenerate


  generate for(y=0; y<5; y=y+1) begin : L3
    for(x=0; x<5; x=x+1) begin : L4
      assign c[x][y] = a[x][y] ^ b[(x == 0)? 4 : x - 1] ^ { b[(x == 4)? 0 : x + 1][62:0], b[(x == 4)? 0 : x + 1][63] };
    end
  end
  endgenerate

  assign d[0][0] = c[0][0];
  assign d[1][0] = { c[1][0][62:0], c[1][0][63] };
  assign d[2][0] = { c[2][0][63-62:0], c[2][0][63:63-62+1] };
  assign d[3][0] = { c[3][0][63-28:0], c[3][0][63:63-28+1] };
  assign d[4][0] = { c[4][0][63-27:0], c[4][0][63:63-27+1] };
  assign d[0][1] = { c[0][1][63-36:0], c[0][1][63:63-36+1] };
  assign d[1][1] = { c[1][1][63-44:0], c[1][1][63:63-44+1] };
  assign d[2][1] = { c[2][1][63-6:0], c[2][1][63:63-6+1] };
  assign d[3][1] = { c[3][1][63-55:0], c[3][1][63:63-55+1] };
  assign d[4][1] = { c[4][1][63-20:0], c[4][1][63:63-20+1] };
  assign d[0][2] = { c[0][2][63-3:0], c[0][2][63:63-3+1] };
  assign d[1][2] = { c[1][2][63-10:0], c[1][2][63:63-10+1] };
  assign d[2][2] = { c[2][2][63-43:0], c[2][2][63:63-43+1] };
  assign d[3][2] = { c[3][2][63-25:0], c[3][2][63:63-25+1] };
  assign d[4][2] = { c[4][2][63-39:0], c[4][2][63:63-39+1] };
  assign d[0][3] = { c[0][3][63-41:0], c[0][3][63:63-41+1] };
  assign d[1][3] = { c[1][3][63-45:0], c[1][3][63:63-45+1] };
  assign d[2][3] = { c[2][3][63-15:0], c[2][3][63:63-15+1] };
  assign d[3][3] = { c[3][3][63-21:0], c[3][3][63:63-21+1] };
  assign d[4][3] = { c[4][3][63-8:0], c[4][3][63:63-8+1] };
  assign d[0][4] = { c[0][4][63-18:0], c[0][4][63:63-18+1] };
  assign d[1][4] = { c[1][4][63-2:0], c[1][4][63:63-2+1] };
  assign d[2][4] = { c[2][4][63-61:0], c[2][4][63:63-61+1] };
  assign d[3][4] = { c[3][4][63-56:0], c[3][4][63:63-56+1] };
  assign d[4][4] = { c[4][4][63-14:0], c[4][4][63:63-14+1] };
  assign e[0][0] = d[0][0];
  assign e[0][2] = d[1][0];
  assign e[0][4] = d[2][0];
  assign e[0][1] = d[3][0];
  assign e[0][3] = d[4][0];
  assign e[1][3] = d[0][1];
  assign e[1][0] = d[1][1];
  assign e[1][2] = d[2][1];
  assign e[1][4] = d[3][1];
  assign e[1][1] = d[4][1];
  assign e[2][1] = d[0][2];
  assign e[2][3] = d[1][2];
  assign e[2][0] = d[2][2];
  assign e[2][2] = d[3][2];
  assign e[2][4] = d[4][2];
  assign e[3][4] = d[0][3];
  assign e[3][1] = d[1][3];
  assign e[3][3] = d[2][3];
  assign e[3][0] = d[3][3];
  assign e[3][2] = d[4][3];
  assign e[4][2] = d[0][4];
  assign e[4][4] = d[1][4];
  assign e[4][1] = d[2][4];
  assign e[4][3] = d[3][4];
  assign e[4][0] = d[4][4];

  generate for(y=0; y<5; y=y+1) begin : L5
    for(x=0; x<5; x=x+1) begin : L6
      assign f[x][y] = e[x][y] ^ ~e[(x == 4)? 0 : x + 1][y] & e[(x == 3)? 0 : 
                       (x == 4)? 1 : x + 2][y];
    end
  end
  endgenerate


  generate for(x=0; x<64; x=x+1) begin : L60
    if((x == 0) || (x == 1) || (x == 3) || (x == 7) || (x == 15) || (x == 31) || (x == 63)) assign g[0][0][x] = f[0][0][x] ^ round_const[x]; 
    else assign g[0][0][x] = f[0][0][x];
  end
  endgenerate


  generate for(y=0; y<5; y=y+1) begin : L7
    for(x=0; x<5; x=x+1) begin : L8
      if((x != 0) || ((y != 0) < ((x == 3)? 0 : 
      (x == 4)? 1 : x + 2))) assign g[x][y] = f[x][y]; 
    end
  end
  endgenerate


  generate for(y=0; y<5; y=y+1) begin : L99
    for(x=0; x<5; x=x+1) begin : L100
      assign out[1599-64*(5*y+x):1599-64*(5*y+x)-63] = g[x][y];
    end
  end
  endgenerate


endmodule

