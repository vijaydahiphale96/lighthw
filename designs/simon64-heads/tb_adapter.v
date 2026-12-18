// PRD-06 FR-3: simulation-only adapter; maps ports and timing, never the datapath.
module tb_adapter (input clk, input start, input [127:0] key, input [63:0] pt, output [63:0] ct, output done);
  reg rst = 1'b1;
  initial #7 rst = 1'b0;               // one reset edge before the first vector
  simon u (   // n = 32, m = 4 are set by design.yaml parameters (chparam) before simulation and synthesis
            .clk(clk), .rst(rst), .en(start), .plaintext(pt), .key(key), .ciphertext(ct), .done(done));
endmodule
