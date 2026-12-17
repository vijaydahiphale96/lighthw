// PRD-06 FR-3: simulation-only adapter for rprimas/ascon-verilog (Ascon-AEAD128 encryption).
// It drives the core's own stream protocol as the repository's test_helpers.py does (key and
// data words little-endian by byte lane, handshake sampled before the clock edge); it only maps
// ports and timing. Prints "A <i> <ct||tag>" per vector and "C <blocks> <cycles>" for the
// edit R6 long messages (cycles from the edge that samples the mode to the last tag word).
`timescale 1ns/1ps
module tb;
`ifdef V4
  localparam CCW = 64;
`elsif V5
  localparam CCW = 64;
`elsif V6
  localparam CCW = 64;
`else
  localparam CCW = 32;
`endif
  localparam B = CCW / 8;
  reg clk = 1'b0;
  always #5 clk = ~clk;
  reg rst = 1'b1;
  reg [CCW-1:0] key = 0, bdi = 0;
  reg key_valid = 0, bdi_eot = 0, bdi_eoi = 0, bdo_ready = 0, bdo_eoo = 0;
  reg [B-1:0] bdi_valid = 0;
  reg [3:0] bdi_type = 0, mode = 0;
  wire key_ready, bdi_ready, bdo_valid, bdo_eot, auth, auth_valid;
  wire [CCW-1:0] bdo;
  wire [3:0] bdo_type;
  ascon_core u (.clk(clk), .rst(rst), .key(key), .key_valid(key_valid), .key_ready(key_ready),
    .bdi(bdi), .bdi_valid(bdi_valid), .bdi_ready(bdi_ready), .bdi_type(bdi_type), .bdi_eot(bdi_eot),
    .bdi_eoi(bdi_eoi), .mode(mode), .bdo(bdo), .bdo_valid(bdo_valid), .bdo_ready(bdo_ready),
    .bdo_type(bdo_type), .bdo_eot(bdo_eot), .bdo_eoo(bdo_eoo), .auth(auth), .auth_valid(auth_valid));

  reg [127:0] k, n;
  reg [4095:0] ad, msg;
  integer adlen, msglen, lng, fd, r, idx, i, d, cyc, t0;
  reg [8*544-1:0] out;   // ct || tag, up to 512 + 16 + 16 bytes
  integer outlen;
  reg hs;

  function [7:0] byte_of(input [4095:0] v, input integer len, input integer i);
    byte_of = v >> (8 * (len - 1 - i));
  endfunction

  always @(posedge clk) cyc <= cyc + 1;

  task send_key;
    integer kk, j;
    begin
      kk = 0;
      while (kk < 16) begin
        key = 0;
        for (j = 0; j < B; j = j + 1) if (kk + j < 16) key = key | ({{(CCW-8){1'b0}}, k[8*(15-kk-j) +: 8]} << (8*j));
        key_valid = 1;
        @(negedge clk); hs = key_ready;
        @(posedge clk); #1;
        mode = 0;
        if (hs) kk = kk + B;
      end
      key = 0; key_valid = 0;
    end
  endtask

  task send_data(input [4095:0] v, input integer len, input [3:0] typ, input br, input eoi);
    integer j;
    reg last;
    begin
      d = 0;
      while (d < len) begin
        bdi = 0; bdi_valid = 0;
        for (j = 0; j < B; j = j + 1)
          if (d + j < len) begin
            bdi = bdi | ({{(CCW-8){1'b0}}, byte_of(v, len, d + j)} << (8*j));
            bdi_valid[j] = 1'b1;
          end
        last = (d + B >= len);
        bdi_type = typ; bdi_eot = last; bdi_eoi = last && eoi; bdo_ready = br;
        @(negedge clk);
        hs = (bdi_valid != 0) && bdi_ready;
        if (hs && br && typ == 4'd3)
          for (j = 0; j < B; j = j + 1)
            if (bdi_valid[j]) begin out = (out << 8) | bdo[8*j +: 8]; outlen = outlen + 1; end
        @(posedge clk); #1;
        mode = 0;
        if (hs) d = d + B;
      end
      bdi = 0; bdi_valid = 0; bdi_type = 0; bdi_eot = 0; bdi_eoi = 0; bdo_ready = 0;
    end
  endtask

  task receive_tag;
    integer j, got;
    begin
      got = 0;
      while (got < 16) begin
        bdo_ready = 1;
        @(negedge clk);
        hs = bdo_valid && (bdo_type == 4'd4);
        if (hs) for (j = 0; j < B; j = j + 1) if (got + j < 16) begin out = (out << 8) | bdo[8*j +: 8]; outlen = outlen + 1; end
        @(posedge clk); #1;
        if (hs) got = got + B;
      end
      bdo_ready = 0;
    end
  endtask

  initial begin
    cyc = 0;
    fd = $fopen("vectors.hex", "r");
    repeat (2) @(posedge clk);
    #1 rst = 0;
    @(posedge clk); #1;
    idx = 0;
    while (!$feof(fd)) begin
      r = $fscanf(fd, "%h %h %h %h %h %h %h\n", k, n, adlen, ad, msglen, msg, lng);
      if (r == 7) begin
        out = 0; outlen = 0;
        t0 = cyc;
        mode = 4'd1;                        // M_AEAD128_ENC, sampled with the first key word
        send_key;
        send_data({3968'b0, n}, 16, 4'd1, 1'b0, (adlen == 0) && (msglen == 0));
        if (adlen > 0) send_data(ad, adlen, 4'd2, 1'b0, msglen == 0);
        if (msglen > 0) send_data(msg, msglen, 4'd3, 1'b1, 1'b1);
        receive_tag;
        $write("A %0d ", idx);
        for (i = outlen - 1; i >= 0; i = i - 1) $write("%02x", out[8*i +: 8]);
        $write("\n");
        if (lng != 0) $display("C %0d %0d", lng, cyc - t0);
        idx = idx + 1;
        repeat (2) @(posedge clk); #1;
      end
    end
    $finish;
  end
endmodule
