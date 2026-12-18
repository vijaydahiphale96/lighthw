// PRD-06 FR-3: simulation-only adapter; maps ports and timing, never the datapath.
// The core's own comment: "Take 2 clock cycle for initialization (since we route key through RAM)":
// rst = 1 for two edges per block (the first loads the key, the second runs the first round); enc = 0.
// Its round index toggles between 0 and 1 while rst is held, so one rst edge at power-up, before the
// first block (the testbench's edge at t = 5 ns), moves it off 0, as after every finished block.
module tb_adapter (input clk, input start, input [127:0] key, input [63:0] pt, output [63:0] ct, output done);
  reg pwr = 1'b1, start_q = 1'b0;
  always @(posedge clk) begin pwr <= 1'b0; start_q <= start; end
  wire rst = pwr | start | start_q;
  simon u (.clk(clk), .rst(rst), .enc(1'b0), .key(key), .block_in(pt), .block_out(ct));
  reg armed = 1'b0;
  always @(posedge clk) if (start) armed <= 1'b1;
  // The round keys come through the RAM's registered read, so the block is out one edge after the
  // core's last-round index (8'h2b); the core keeps running rounds, so it is valid for that edge only.
  reg last_q = 1'b0, done_seen = 1'b0;
  always @(posedge clk) last_q <= armed & ~rst & (u.r_s == 8'h2b) & ~last_q & ~done_seen;
  always @(posedge clk) if (rst) done_seen <= 1'b0; else if (last_q) done_seen <= 1'b1;
  assign done = last_q;
endmodule
