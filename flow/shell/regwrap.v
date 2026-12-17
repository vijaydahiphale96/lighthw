// PRD-06 FR-1.3: one input and one output register stage, applied by the same rule to every
// design that has a path from an input to an output with no register on it. Synthesis only.
module regwrap_reg #(parameter W = 1) (input clk, input [W-1:0] d, output reg [W-1:0] q);
  always @(posedge clk) q <= d;
endmodule
