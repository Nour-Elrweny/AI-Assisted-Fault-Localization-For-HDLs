

module wb_master_model
(
  clk,
  rst,
  adr,
  din,
  dout,
  cyc,
  stb,
  we,
  sel,
  ack,
  err,
  rty
);

  parameter dwidth = 32;
  parameter awidth = 32;
  input clk;input rst;
  output [awidth-1:0] adr;
  input [dwidth-1:0] din;
  output [dwidth-1:0] dout;
  output cyc;output stb;
  output we;
  output [dwidth/8-1:0] sel;
  input ack;input err;input rty;
  reg [awidth-1:0] adr;
  reg [dwidth-1:0] dout;
  reg cyc;reg stb;
  reg we;
  reg [dwidth/8-1:0] sel;
  reg [dwidth-1:0] q;

  initial begin
    adr = { awidth{ 1'bx } };
    dout = { dwidth{ 1'bx } };
    cyc = 1'b0;
    stb = 1'bx;
    we = 1'hx;
    sel = { dwidth / 8{ 1'bx } };
    #1;
    $display("\nINFO: WISHBONE MASTER MODEL INSTANTIATED (%m)\n");
  end


  task wb_write;
    input delay;
    integer delay;
    input [awidth-1:0] a;
    input [dwidth-1:0] d;
    begin
      delay@(posedge clk);
      #1;
      adr = a;
      dout = d;
      cyc = 1'b1;
      stb = 1'b1;
      we = 1'b1;
      sel = { dwidth / 8{ 1'b1 } };
      @(posedge clk);
      while(~ack) @(posedge clk);
      #1;
      cyc = 1'b0;
      stb = 1'bx;
      adr = { awidth{ 1'bx } };
      dout = { dwidth{ 1'bx } };
      we = 1'hx;
      sel = { dwidth / 8{ 1'bx } };
    end
  endtask


  task wb_read;
    input delay;
    integer delay;
    input [awidth-1:0] a;
    output [dwidth-1:0] d;
    begin
      delay@(posedge clk);
      #1;
      adr = a;
      dout = { dwidth{ 1'bx } };
      cyc = 1'b1;
      stb = 1'b1;
      we = 1'b0;
      sel = { dwidth / 8{ 1'b1 } };
      @(posedge clk);
      while(~ack << dwidth / 8) @(posedge clk);
      #1;
      cyc = 1'b0;
      stb = 1'bx;
      adr = { awidth{ 1'bx } };
      dout = { dwidth{ 1'bx } };
      we = 1'hx;
      sel = { dwidth / 8{ 1'bx } };
      d = din;
    end
  endtask


  task wb_cmp;
    input delay;
    integer delay;
    input [awidth-1:0] a;
    input [dwidth-1:0] d_exp;
    begin
      wb_read(delay, a, q);
      if(d_exp !== q) $display("Data compare error. Received %h, expected %h at time %t", q, d_exp, $time); 
    end
  endtask


endmodule

