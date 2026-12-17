# flow/: one open, pinned re-synthesis flow (PRD-06)

Self-contained (PRD-06 FR-0): Paper B copies this folder unchanged. Everything runs in the
PRD-01 image (`paperc:dev`), tool mode (no network), except `fetch.py` (net mode).

| File | What it does |
|---|---|
| `resynth.py` | Runner: reads `designs/<id>/design.yaml`, simulates, synthesizes, writes `report.json` |
| `tbgen.py` | Generic block-cipher testbench, Ascon vector format, `regwrap` wrapper |
| `check.py` | Checks simulation output; measured latency (done output, or the edit R12 rule) |
| `vectors.py` | Loads official vectors, self-checks the reference model (FR-5), adds 100 random vectors |
| `fetch.py` | Fetches third-party designs at their pinned commits (net mode) |
| `ref/` | Reference models: PRESENT, GIFT, SIMON/SPECK, Ascon (designers' pyascon, pinned) |
| `vectors/` | Official vectors with their pinned source (URL, SHA-256, page) |
| `shell/regwrap.v` | One input and one output register stage (FR-1.3) |
| `tests/` | AC-1 (vectors), AC-2 (S-box mutation), AC-4 (4-bit counter), latency rules |

## Steps for one design (`make resynth DESIGN=<id>`)

1. **Front end.** Verilog is read as is. VHDL (Yosys + GHDL plugin) and SystemVerilog (Yosys)
   become a Verilog netlist first; that netlist is what Icarus simulates and every target
   synthesizes.
2. **Simulation** (Icarus) against the official vectors plus 100 random vectors from the
   self-checked reference model. A design that fails is not synthesized.
   - Block ciphers: the per-design `tb_adapter.v` has the fixed interface
     `tb_adapter(clk, start, key, pt, ct, done)` and only maps ports and timing.
   - Ascon: the per-design adapter is the whole testbench; it prints `A <i> <ct||tag>` per
     vector and `C <blocks> <cycles>` for messages of 16 and 32 rate blocks (edit R6).
   - Latency: with a done output, the edge where done rises; without one (edit R12), the first
     edge after which the output is right and stays right for 8 more edges. Counted from the
     edge that loads the inputs (`load_edge`).
3. **`asic-nangate45`:** Yosys `synth -flatten`, `dfflibmap` and ABC (`+strash;dch,-f;map,-B,0.9;topo;stime,-p`)
   to the Nangate45 Open Cell Library; GE = area / NAND2_X1 area (0.798 µm²). The clock is an
   estimate: 1 / ABC's combinational delay (no flop, wire or clock overheads).
4. **`ecp5-25f-ooc`:** `synth_ecp5` and `nextpnr-ecp5 --25k --package CABGA256 --out-of-context
   --freq 200 --timing-allow-fail --threads 1`, seeds 1–5; LUTs and FFs from nextpnr
   (TRELLIS_COMB, TRELLIS_FF), Fmax the median of the five seeds (register-to-register).
5. **`xc7-synth`, `xc6s-synth`:** `synth_xilinx -family xc7|xc6s -noiopad -noclkbuf -flatten`,
   synthesis only: LUTs (LUT1–LUT6, INV, LUT RAM and SRL) and FFs; no Fmax.
6. **Wrapper:** a design with a combinational path from an input to an output is synthesized
   inside `regwrap_top` (one input and one output register stage); its latency is the core's
   measured latency plus one cycle.
7. **Derived:** throughput = block bits × Fmax / latency (Ascon: rate bits × Fmax / steady-state
   cycles per rate block); throughput per area in Mbps/kGE (ASIC) and Mbps/LUT (ECP5).

No per-design tuning: every design gets the same scripts, seeds and timing target. A design's
`design.yaml` may set only facts about the design itself: its files, top, language standard,
defines and parameters that select the published configuration, and its adapter.

## design.yaml

```yaml
id: present80-saiedhk          # folder name
kind: block                    # block | ascon
primitive_type: block-cipher   # block-cipher | ascon (never ranked together)
cipher: present
variant: PRESENT-80
vectors: present-80            # flow/vectors/<name>.json
block_bits: 64                 # Ascon: rate_bits
key_bits: 80
architecture: round-based
datapath_bits: 64
language: verilog              # verilog | systemverilog | vhdl (vhdl_std: "08" or "93c")
sources: [src/a.v, src/b.v]
top: PRESENT_ENCRYPT
include: [src]                 # optional
defines: [V1]                  # optional
parameters: {n: 32}            # optional
adapter: tb_adapter.v
load_edge: 0                   # edge (from the start pulse) that loads the inputs
has_done: true
expected_latency: 31           # optional; required by edit R12 for designs with no done
max_cycles: 80
paper_id: c...                 # Paper C only: the dataset paper, and the rows to compare with
published_row_ids: []
repo: {url: ..., commit: ..., licence: MIT, files: [...]}   # third-party designs (fetch.py)
```
