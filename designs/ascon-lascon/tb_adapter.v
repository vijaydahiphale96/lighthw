// PRD-06 FR-3: simulation-only adapter for IEEEYorkU/lascon-ip (Ascon-AEAD128 encryption).
// It drives the core as the repository's tb/lascon_nist_kat_tb.sv does: start_i pulse with
// mode_i = MODE_AEAD_ENC (3'b000), then key, nonce, AD (no beats when empty) and plaintext (one
// empty beat when empty) as 64-bit AXI4-Stream beats, byte 0 in tdata[7:0], tkeep per byte,
// tlast on the last beat of each segment; m_axis_tready is held high. It only maps ports and
// timing. Prints "A <i> <ct||tag>" per vector and "C <blocks> <cycles>" for the edit R6 long
// messages (cycles from the start_i edge to done_o).
`timescale 1ns/1ps
module tb;
  reg clk = 1'b0;
  always #5 clk = ~clk;
  reg rst = 1'b1, start = 1'b0, abort = 1'b0;
  reg [2:0] mode = 3'b000;
  reg [31:0] xof_len = 0;
  reg [63:0] s_data = 0;
  reg [7:0] s_keep = 0;
  reg [3:0] s_user = 0;
  reg s_last = 0, s_valid = 0;
  wire s_ready, busy, done, tag_fail, m_last, m_valid;
  wire [63:0] m_data;
  wire [7:0] m_keep;
  wire [3:0] m_user;
  lascon_top u (.clk(clk), .rst(rst), .mode_i(mode), .xof_len_i(xof_len), .start_i(start), .abort_i(abort),
    .busy_o(busy), .done_o(done), .tag_fail_o(tag_fail),
    .s_axis_tdata(s_data), .s_axis_tkeep(s_keep), .s_axis_tuser(s_user), .s_axis_tlast(s_last),
    .s_axis_tvalid(s_valid), .s_axis_tready(s_ready),
    .m_axis_tdata(m_data), .m_axis_tkeep(m_keep), .m_axis_tuser(m_user), .m_axis_tlast(m_last),
    .m_axis_tvalid(m_valid), .m_axis_tready(1'b1));

  localparam [3:0] U_KEY = 4'd1, U_NONCE = 4'd2, U_AD = 4'd3, U_PT = 4'd4, U_CT = 4'd5, U_TAG = 4'd6;
  reg [127:0] k, n;
  reg [4095:0] ad, msg;
  integer adlen, msglen, lng, fd, r, idx, i, b, cyc, t0;
  reg [8*544-1:0] ctout, tagout;
  integer ctlen, taglen;
  reg seen_done, hs;

  function [7:0] byte_of(input [4095:0] v, input integer len, input integer i);
    byte_of = v >> (8 * (len - 1 - i));
  endfunction

  always @(posedge clk) cyc <= cyc + 1;
  // Output stream monitor (as the repository's testbench: collect bytes by tkeep and tuser).
  always @(posedge clk) begin
    if (m_valid) begin
      for (b = 0; b < 8; b = b + 1)
        if (m_keep[b]) begin
          if (m_user == U_CT) begin ctout = (ctout << 8) | m_data[8*b +: 8]; ctlen = ctlen + 1; end
          else if (m_user == U_TAG) begin tagout = (tagout << 8) | m_data[8*b +: 8]; taglen = taglen + 1; end
        end
    end
    if (done) seen_done <= 1'b1;
  end

  task send_seg(input [4095:0] v, input integer len, input [3:0] typ, input emit_empty);
    integer off, j;
    begin
      if (len == 0 && emit_empty) begin
        s_data = 0; s_keep = 0; s_user = typ; s_last = 1; s_valid = 1;
        @(negedge clk); hs = s_ready;
        while (!hs) begin @(posedge clk); #1; @(negedge clk); hs = s_ready; end
        @(posedge clk); #1;
      end
      off = 0;
      while (off < len) begin
        s_data = 0; s_keep = 0;
        for (j = 0; j < 8; j = j + 1)
          if (off + j < len) begin
            s_data = s_data | ({56'b0, byte_of(v, len, off + j)} << (8*j));
            s_keep[j] = 1'b1;
          end
        s_user = typ; s_last = (off + 8 >= len); s_valid = 1;
        @(negedge clk); hs = s_ready;
        @(posedge clk); #1;
        if (hs) off = off + 8;
      end
      s_valid = 0; s_last = 0; s_keep = 0; s_user = 0; s_data = 0;
    end
  endtask

  initial begin
    cyc = 0;
    fd = $fopen("vectors.hex", "r");
    repeat (4) @(posedge clk);
    #1 rst = 0;
    repeat (2) @(posedge clk); #1;
    idx = 0;
    while (!$feof(fd)) begin
      r = $fscanf(fd, "%h %h %h %h %h %h %h\n", k, n, adlen, ad, msglen, msg, lng);
      if (r == 7) begin
        ctout = 0; tagout = 0; ctlen = 0; taglen = 0; seen_done = 0;
        mode = 3'b000;                    // MODE_AEAD_ENC
        @(posedge clk); #1;
        t0 = cyc;
        start = 1;
        @(posedge clk); #1;
        start = 0;
        send_seg({3968'b0, k}, 16, U_KEY, 1'b0);
        send_seg({3968'b0, n}, 16, U_NONCE, 1'b0);
        send_seg(ad, adlen, U_AD, 1'b0);
        send_seg(msg, msglen, U_PT, 1'b1);
        while (!seen_done) begin @(posedge clk); #1; end
        $write("A %0d ", idx);
        for (i = ctlen - 1; i >= 0; i = i - 1) $write("%02x", ctout[8*i +: 8]);
        for (i = taglen - 1; i >= 0; i = i - 1) $write("%02x", tagout[8*i +: 8]);
        $write("\n");
        if (lng != 0) $display("C %0d %0d", lng, cyc - t0);
        idx = idx + 1;
        @(posedge clk); #1;
      end
    end
    $finish;
  end
endmodule
