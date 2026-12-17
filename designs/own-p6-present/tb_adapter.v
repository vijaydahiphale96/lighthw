// PRD-06 FR-3: simulation-only adapter; maps ports and timing, never the datapath.
module tb_adapter (input clk, input start, input [127:0] key, input [63:0] pt, output [63:0] ct, output done);
  present u (.clk(clk), .rst(start), .data_in(pt), .key_in(key), .data_out(ct));
  assign done = 1'b0;   // no done output: latency by the edit R12 rule
endmodule
