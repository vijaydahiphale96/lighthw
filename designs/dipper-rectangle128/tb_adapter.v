// PRD-06 FR-3: simulation-only adapter; maps ports and timing, never the datapath.
// The core ignores start while done is high until it is reset, and the designers' testbench
// resets it between vectors; so the core is reset on the start edge and started one edge later.
module tb_adapter (input clk, input start, input [127:0] key, input [63:0] pt, output [63:0] ct, output done);
  reg go = 1'b0;
  always @(posedge clk) go <= start;
  rectangle_core_128 u (.clk(clk), .rst(start), .start(go), .plaintext(pt), .key(key), .ciphertext(ct), .done(done));
endmodule
