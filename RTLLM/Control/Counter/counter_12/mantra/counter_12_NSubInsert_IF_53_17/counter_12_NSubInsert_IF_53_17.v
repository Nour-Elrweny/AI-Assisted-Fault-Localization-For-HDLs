

module counter_12
(
  input rst_n,
  input clk,
  input valid_count,
  output reg [3:0] out
);

  reg [3:0] cnt;
  reg [3:0] delay1;reg [3:0] delay2;

  always @(posedge clk or negedge rst_n) begin
    if(!rst_n) begin
      cnt <= 4'b0000;
    end else if(valid_count) begin
      if(cnt == 4'd11) begin
        cnt <= 4'b0000;
        delay2 <= 4'b0000;
      end else cnt <= cnt + 1;
    end 
  end


  always @(posedge clk or negedge rst_n) begin
    if(!rst_n) begin
      delay1 <= 4'b0000;
      delay2 <= 4'b0000;
      out <= 4'b0000;
    end else begin
      delay1 <= cnt;
      delay2 <= delay1;
      out <= delay2;
    end
  end


endmodule

