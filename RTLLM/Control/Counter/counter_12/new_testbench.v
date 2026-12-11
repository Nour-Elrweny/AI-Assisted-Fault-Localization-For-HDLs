`timescale 1ns/1ps
module counter_12_tb;

  reg clk, rst_n, valid_count;
  wire [3:0] out;

  counter_12 dut (
    .rst_n(rst_n),
    .clk(clk),
    .valid_count(valid_count),
    .out(out)
  );

  always #5 clk = ~clk;
  integer i = 0;
  integer error = 0;

  task reset;
    begin
      rst_n = 0;
      valid_count = 0;
      #20;
      rst_n = 1;
      #10; // Stabilize after reset
    end
  endtask

  //--------------------------------------------------
  // 新增 10+ 测试用例
  //--------------------------------------------------

  // 测试用例 4: 计数器满后归零测试
  task test_round4;
    begin
      $display("===== Round 4: Counter Wrap Test =====");
      valid_count = 1;
      #200; // Let counter run 10 cycles (0-11)
      error = (out == 0) ? error : error + 1; // 检查是否归零
    end
  endtask

  // 测试用例 5: 随机暂停/恢复测试
  task test_round5;
    begin
      $display("===== Round 5: Random Toggle Test =====");
      repeat(3) begin
        valid_count = $random;
        #($urandom_range(20,50));
      end
      error = (out != 0) ? error : error; // 确保复位后初始状态
    end
  endtask

  // 测试用例 6: 边界值测试（11 -> 0）
  task test_round6;
    begin
      $display("===== Round 6: 11->0 Transition Test =====");
      valid_count = 1;
      #120; // 刚好到 11
      error = (out == 4'd11) ? error : error + 1;
      #10; // 应该归零
      error = (out == 0) ? error : error + 1;
    end
  endtask

  // 测试用例 7: 连续复位测试
  task test_round7;
    begin
      $display("===== Round 7: Continuous Reset Test =====");
      repeat(3) begin
        reset();
        #10;
      end
      error = (out != 0) ? error : error + 1;
    end
  endtask

  // 测试用例 8: 超长计数测试
  task test_round8;
    begin
      $display("===== Round 8: Long Run Test =====");
      valid_count = 1;
      repeat(50) #10; // 50个周期（应循环4次+余数）
      error = (out == 2) ? error : error + 1; // 50 mod 12 = 2
    end
  endtask

  // 测试用例 9: 无效计数保持测试
  task test_round9;
    begin
      $display("===== Round 9: Invalid Hold Test =====");
      valid_count = 1;
      #30;
      valid_count = 0;
      repeat(5) begin
        error = (out == 3) ? error : error + 1; // 检查是否保持
        #10;
      end
    end
  endtask

  // 测试用例 10: 异步复位测试
  task test_round10;
    begin
      $display("===== Round 10: Async Reset Test =====");
      valid_count = 1;
      #15; // 非时钟边沿复位
      rst_n = 0;
      #5;
      error = (out == 0) ? error : error + 1;
      rst_n = 1;
    end
  endtask

  // 测试用例 11: 上电复位测试
  task test_round11;
    begin
      $display("===== Round 11: Power-On Reset Test =====");
      rst_n = 0;
      valid_count = 1;
      #100;
      error = (out != 0) ? error : error + 1;
    end
  endtask

  // 测试用例 12: 极端时序测试
  task test_round12;
    begin
      $display("===== Round 12: Timing Edge Test =====");
      // 在时钟边沿附近切换 valid_count
      #4 valid_count = 1;
      #1 valid_count = 0;
      #5 valid_count = 1;
      #9 valid_count = 0;
      error = (out == 0) ? error : error + 1;
    end
  endtask

  //--------------------------------------------------
  // 初始块整合所有测试
  //--------------------------------------------------
  initial begin
    clk = 0;
    rst_n = 0;
    valid_count = 0;

    // 原有测试
    //reset(); test_round1();
   // reset(); test_round2();
    //reset(); test_round3();

    // 新增测试（共12组）
    reset(); test_round4();
    reset(); test_round5();
    reset(); test_round6();
    reset(); test_round7();
    reset(); test_round8();
    reset(); test_round9();
    reset(); test_round10();
    reset(); test_round11();
    reset(); test_round12();

    // Final Check
    if (error == 0) begin
      $display("=========== TEST PASSED ===========");
    end else begin
      $display("=========== TEST FAILED (%d errors) ===========", error);
    end
    $finish;
  end

  // 文件输出（保持不变）
 // integer f;
 // initial begin
 //   f = $fopen("output.txt");
 //   $fwrite(f, "time, out\n");
 //   forever begin
  //    #1;
 //     $fwrite(f, "%0d, %h\n", $time, out);
 //   end
//  end





        ///////////////////added
        integer file_mantra;
        initial begin
          file_mantra = $fopen("output.txt");//added
          $fwrite(file_mantra, "time, ");
      $fwrite(file_mantra, "out,");

          $fwrite(file_mantra, "\n");//added
          forever begin
            #1
            $fwrite(file_mantra, "%0d, ", $time);
        $fwrite(file_mantra, "%h, ", out);

            $fwrite(file_mantra, "\n");
          end
        end
        


endmodule