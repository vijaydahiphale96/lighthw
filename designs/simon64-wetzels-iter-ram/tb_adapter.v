// PRD-06 FR-3: simulation-only adapter; maps ports and timing, never the datapath.
// rst = 1 for one edge is the core's initialization clock (loads block and key); enc = 0.
module tb_adapter (input clk, input start, input [127:0] key, input [63:0] pt, output [63:0] ct, output done);
  simon u (.clk(clk), .rst(start), .enc(1'b0), .key(key), .block_in(pt), .block_out(ct));
  reg armed = 1'b0;
  always @(posedge clk) if (start) armed <= 1'b1;
  assign done = armed & ~start & (u.r_s == 8'h2b);   // the core's own last-round index
endmodule
