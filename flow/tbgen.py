"""Testbench and wrapper generation (PRD-06 FR-1.1, FR-1.3, FR-3)."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path


def block_vectors_hex(vectors: list[dict], d: dict) -> str:
    kw, bw = d["key_bits"], d["block_bits"]
    lines = []
    for v in vectors:
        k = int(v["key"], 16)
        p = int(v["plaintext"], 16)
        lines.append(f"{(k << bw) | p:0{(kw + bw) // 4}x}")
    return "\n".join(lines) + "\n"


def block_tb(d: dict, nv: int) -> str:
    """Generic block-cipher testbench. The per-design adapter (FR-3) has the fixed interface
    tb_adapter(clk, start, key, pt, ct, done): it only maps ports and timing.

    For each vector: key and plaintext are held, `start` is high for one clock edge (edge 0),
    and after every following edge up to max_cycles the testbench prints the output and `done`
    whenever either changes ("T <vector> <edge> <ct> <done>").
    """
    kw, bw, mc = d["key_bits"], d["block_bits"], int(d.get("max_cycles", 1000))
    return f"""`timescale 1ns/1ps
module tb;
  reg clk = 1'b0;
  always #5 clk = ~clk;
  reg start = 1'b0;
  reg [{kw - 1}:0] key;
  reg [{bw - 1}:0] pt;
  wire [{bw - 1}:0] ct;
  wire done;
  reg [{kw + bw - 1}:0] mem [0:{nv - 1}];
  reg [{bw - 1}:0] last_ct;
  reg last_done;
  integer v, c;
  tb_adapter dut (.clk(clk), .start(start), .key(key), .pt(pt), .ct(ct), .done(done));
  initial begin
    $readmemh("vectors.hex", mem);
    for (v = 0; v < {nv}; v = v + 1) begin
      {{key, pt}} = mem[v];
      @(negedge clk) start = 1'b1;
      @(posedge clk) #1;
      $display("T %0d 0 %h %b", v, ct, done);
      last_ct = ct; last_done = done;
      @(negedge clk) start = 1'b0;
      for (c = 1; c <= {mc}; c = c + 1) begin
        @(posedge clk) #1;
        if (ct !== last_ct || done !== last_done) $display("T %0d %0d %h %b", v, c, ct, done);
        last_ct = ct; last_done = done;
      end
      $display("E %0d {mc}", v);
    end
    $finish;
  end
endmodule
"""


def ascon_vectors_hex(vectors: list[dict], d: dict) -> str:
    """One line per vector for an Ascon adapter: key nonce adlen ad msglen msg long, all hex.
    An empty field is written as 0 with length 0; `long` is 16 or 32 for the edit R6 messages."""
    out = []
    for v in vectors:
        out.append(" ".join([v["key"], v["nonce"], f"{len(v['ad']) // 2:x}", v["ad"] or "0",
                             f"{len(v['pt']) // 2:x}", v["pt"] or "0", f"{v.get('long', 0):x}"]))
    return "\n".join(out) + "\n"


def regwrap_instance(d: dict, read_cmd: str, work: Path) -> str:
    """Wrapper top that registers every input and output of the design (FR-1.3)."""
    js = work / "ports.json"
    subprocess.run(["yosys", "-q", "-p", f"{read_cmd}; hierarchy -top {d['top']}; prep -top {d['top']}; "
                    f"write_json {js}"], cwd=work, check=True, capture_output=True)
    mod = json.loads(js.read_text())["modules"][d["top"]]
    clk = d.get("clock", "clk")
    ports = [(n, p["direction"], len(p["bits"])) for n, p in mod["ports"].items()]
    decl = [f"input {clk}"]
    body, conn = [], []
    for n, direction, w in ports:
        if n == clk:
            conn.append(f".{n}({clk})")
            continue
        rng = f"[{w - 1}:0] " if w > 1 else ""
        if direction == "input":
            decl.append(f"input {rng}{n}")
            body.append(f"  wire {rng}r_{n};\n  regwrap_reg #({w}) i_{n} (.clk({clk}), .d({n}), .q(r_{n}));")
            conn.append(f".{n}(r_{n})")
        else:
            decl.append(f"output {rng}{n}")
            body.append(f"  wire {rng}c_{n};\n  regwrap_reg #({w}) o_{n} (.clk({clk}), .d(c_{n}), .q({n}));")
            conn.append(f".{n}(c_{n})")
    return ("module regwrap_top (" + ", ".join(decl) + ");\n" + "\n".join(body) +
            f"\n  {d['top']} core ({', '.join(conn)});\nendmodule\n")
