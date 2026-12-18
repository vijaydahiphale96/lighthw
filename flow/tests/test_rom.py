"""Edit R16: in a design with a read-only memory, the ECP5 and Xilinx scripts map ROMs to logic
just before their memory-mapping stage; RAMs are still mapped by the target; a design with no ROM
keeps its old scripts. Runs in the image."""
import sys
from pathlib import Path

import pytest

FLOW = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FLOW))
import resynth as R  # noqa: E402

pytestmark = pytest.mark.skipif(not Path(R.LIBERTY).exists(), reason="needs the PRD-01 image")

ROM = """
module romtop(input clk, input [3:0] a, output reg [3:0] y);
  reg [3:0] t [0:15];
  initial begin
    t[0]=4'h6; t[1]=4'h5; t[2]=4'hC; t[3]=4'hA; t[4]=4'h1; t[5]=4'hE; t[6]=4'h7; t[7]=4'h9;
    t[8]=4'hB; t[9]=4'h0; t[10]=4'h3; t[11]=4'hD; t[12]=4'h8; t[13]=4'hF; t[14]=4'h4; t[15]=4'h2;
  end
  always @(posedge clk) y <= t[a];
endmodule
"""
RAM = """
module ramtop(input clk, input we, input [3:0] a, input [3:0] d, output [3:0] y);
  reg [3:0] m [0:15];
  always @(posedge clk) if (we) m[a] <= d;
  assign y = m[a];
endmodule
"""


def _read(tmp_path, name, text):
    f = tmp_path / f"{name}.v"
    f.write_text(text)
    return f"read_verilog {f}"


def test_rom_is_found(tmp_path):
    assert R.has_rom(_read(tmp_path, "romtop", ROM), "romtop", tmp_path)


def test_ram_is_not_a_rom(tmp_path):
    assert not R.has_rom(_read(tmp_path, "ramtop", RAM), "ramtop", tmp_path)


def test_split_maps_rom_to_logic_and_keeps_ram(tmp_path):
    """With R16 the Xilinx script maps the ROM to LUT logic and still maps the RAM to LUT-RAM."""
    out = tmp_path / "cells.txt"
    for name, text, expect_ram in (("romtop", ROM, False), ("ramtop", RAM, True)):
        cmd = R._split(f"synth_xilinx -family xc7 -top {name} -noiopad -noclkbuf -flatten", "map_memory", True)
        p = R.sh(["yosys", "-q", "-p", f"{_read(tmp_path, name, text)}; hierarchy -top {name}; {cmd}; "
                  f"tee -q -o {out} select -list t:RAM* t:$mem*"], tmp_path)
        assert p.returncode == 0, p.stderr[-300:]
        has_ram = any(l.strip() for l in out.read_text().splitlines())
        assert has_ram == expect_ram, name


def test_no_rom_keeps_old_script():
    assert R._split("synth_ecp5 -top t", "map_ram", False, " -json s.json") == "synth_ecp5 -top t -json s.json"
