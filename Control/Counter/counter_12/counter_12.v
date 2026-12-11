`timescale 1ns/1ps 
module counter_12 (
  input rst_n,
  input clk,
  input valid_count,

  output reg [3:0] out
);

  reg [3:0] cnt;         // 原始计数值
  reg [3:0] delay1, delay2; // 两级 pipeline 寄存器，模拟输出传播延迟

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      cnt <= 4'b0000;
    end else if (valid_count) begin
      if (cnt == 4'd11)
        cnt <= 4'b0000;
      else
        cnt <= cnt + 1;
    end
  end

  // 模拟传播延迟：两级输出缓冲
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      delay1 <= 4'b0000;
      delay2 <= 4'b0000;
      out    <= 4'b0000;
    end else begin
      delay1 <= cnt;
      delay2 <= delay1;
      out    <= delay2;
    end
  end

endmodule

