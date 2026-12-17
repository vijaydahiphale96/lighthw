// PRD-06 FR-3: simulation-only adapter; maps ports and timing, never the datapath.
module tb_adapter (input clk, input start, input [79:0] key, input [63:0] pt, output [63:0] ct, output done);
  PRESENT_ENCRYPT u (.odat(ct), .idat(pt), .key(key), .load(start), .clk(clk));
  reg armed = 1'b0;
  always @(posedge clk) if (start) armed <= 1'b1;
  assign done = armed & ~start & (u.round == 5'd0);   // the core's own end-of-encryption state
endmodule
