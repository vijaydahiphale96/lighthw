// PRD-06 FR-3: simulation-only adapter; maps ports and timing, never the datapath.
module tb_adapter (input clk, input start, input [127:0] key, input [127:0] pt, output [127:0] ct, output done);
  reg reset_n = 1'b0;
  initial #7 reset_n = 1'b1;           // one reset edge before the first vector
  wire ready;
  gift_core u (.clk(clk), .reset_n(reset_n), .encdec(1'b1), .next(start), .ready(ready),
               .key(key), .block(pt), .result(ct));
  reg armed = 1'b0;
  always @(posedge clk) if (start) armed <= 1'b1;
  assign done = armed & ready & ~start;
endmodule
