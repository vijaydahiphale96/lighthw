// PRD-06 FR-3: simulation-only adapter; maps ports and timing, never the datapath.
module tb_adapter (input clk, input start, input [127:0] key, input [63:0] pt, output [63:0] ct, output done);
  ANU_V3_TOP u (.clk(clk), .rst(start), .msb_in(pt[63:32]), .lsb_in(pt[31:0]), .key_in(key), .data_out(ct));
  assign done = 1'b0;   // no done output: latency by the edit R12 rule
endmodule
