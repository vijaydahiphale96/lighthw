// PRD-06 FR-3: simulation-only adapter; maps ports and timing, never the datapath.
module tb_adapter (input clk, input start, input [127:0] key, input [63:0] pt, output [63:0] ct, output done);
  // PRIDE key k = k0 || k1 (k0: whitening, the 64 most significant bits). The design keeps the
  // whitening key in key_in[63:0] and k1 in key_in[127:64], so the halves are wired swapped.
  ANU_V3_TOP u (.clk(clk), .rst(start), .data_in(pt), .key_in({key[63:0], key[127:64]}), .data_out(ct));
  assign done = 1'b0;   // no done output: latency by the edit R12 rule
endmodule
