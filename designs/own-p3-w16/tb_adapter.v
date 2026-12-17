// PRD-06 FR-3: simulation-only adapter; maps ports and timing, never the datapath.
module tb_adapter (input clk, input start, input [127:0] key, input [63:0] pt, output [63:0] ct, output done);
  // RECTANGLE state rows: row j = bits 16j+15..16j of the block; key row j = bits 32j+31..32j.
  ANU_V3_TOP u (.clk(clk), .rst(start),
    .data_in_0(pt[15:0]), .data_in_1(pt[31:16]), .data_in_2(pt[47:32]), .data_in_3(pt[63:48]),
    .key_in_0(key[31:0]), .key_in_1(key[63:32]), .key_in_2(key[95:64]), .key_in_3(key[127:96]),
    .data_out(ct));
  assign done = 1'b0;   // no done output: latency by the edit R12 rule
endmodule
