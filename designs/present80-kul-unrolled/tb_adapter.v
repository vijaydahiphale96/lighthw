// PRD-06 FR-3: simulation-only adapter; maps ports and timing, never the datapath.
module tb_adapter (input clk, input start, input [79:0] key, input [63:0] pt, output [63:0] ct, output done);
  present u (.key(key), .plaintext(pt), .ciphertext(ct));
  assign done = 1'b0;   // combinational: edit R12 rule
endmodule
