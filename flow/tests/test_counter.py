"""AC-4: a hand-built 4-bit counter gives the GE, LUT and FF counts expected from the cell
library and from reading the netlist, on every target. Runs in the image (tool mode)."""
import json
import re
import sys
from pathlib import Path

import pytest

FLOW = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FLOW))
import resynth as R  # noqa: E402

COUNTER = FLOW / "tests" / "counter" / "counter4.v"
READ = f"read_verilog {COUNTER}"
pytestmark = pytest.mark.skipif(not Path(R.LIBERTY).exists(), reason="needs the PRD-01 image")


def instances(netlist: Path) -> dict[str, int]:
    """Count cell instances by type in a flat Verilog netlist (our own parser, not Yosys's stat)."""
    counts: dict[str, int] = {}
    text = re.sub(r"//.*", "", netlist.read_text())
    for m in re.finditer(r"^\s*([A-Za-z_][A-Za-z0-9_$]*)\s+(?:#\(.*?\)\s*)?\\?[A-Za-z0-9_$.\[\]\\]+\s*\(",
                         text, re.M | re.S):
        t = m.group(1)
        if t in ("module", "input", "output", "wire", "reg", "assign", "always", "if", "else", "begin", "end"):
            continue
        counts[t] = counts.get(t, 0) + 1
    return counts


def test_counter_simulates(tmp_path):
    tb = tmp_path / "tb.v"
    tb.write_text("""module tb; reg clk=0, rst=1, en=1; wire [3:0] q; counter4 u(clk,rst,en,q);
always #5 clk=~clk; integer i; initial begin @(posedge clk); #1 rst=0;
for (i=0;i<20;i=i+1) begin @(posedge clk); #1; end
if (q !== 4'd4) begin $display("FAIL %d", q); $fatal; end $display("PASS"); $finish; end endmodule""")
    p = R.sh(["iverilog", "-o", "s.vvp", str(tb), str(COUNTER)], tmp_path)
    assert p.returncode == 0, p.stderr
    assert "PASS" in R.sh(["vvp", "-n", "s.vvp"], tmp_path).stdout


def test_asic_ge_from_library(tmp_path):
    r = R.run_asic(READ, "counter4", tmp_path)
    assert r["status"] == "ok"
    inst = instances(tmp_path / "asic" / "netlist.v")
    areas = R.liberty_areas()
    expected_ge = sum(areas[c] * n for c, n in inst.items()) / areas["NAND2_X1"]
    assert inst == r["cells"]
    assert r["ge"] == pytest.approx(expected_ge, abs=0.01)
    assert inst.get("DFF_X1", 0) == 4 and r["ffs"] == 4      # four flip-flops by construction
    assert areas["NAND2_X1"] == pytest.approx(0.798)


def test_ecp5_luts_from_netlist(tmp_path):
    r = R.run_ecp5(READ, "counter4", tmp_path)
    assert r["status"] == "ok" and r["fmax_mhz"] > 0
    cells = [c["type"] for m in json.loads((tmp_path / "ecp5" / "synth.json").read_text())["modules"].values()
             for c in m.get("cells", {}).values()]
    luts = cells.count("LUT4") + 2 * cells.count("CCU2C")      # a CCU2C holds two LUT4s
    ffs = cells.count("TRELLIS_FF")
    assert (r["luts"], r["ffs"]) == (luts, ffs)
    assert ffs == 4


@pytest.mark.parametrize("family", ["xc7", "xc6s"])
def test_xilinx_luts_from_netlist(tmp_path, family):
    r = R.run_xilinx(READ, "counter4", tmp_path, family)
    assert r["status"] == "ok"
    inst = instances(tmp_path / family / "netlist.v")
    luts = sum(n for c, n in inst.items() if re.match(r"^(LUT[1-6]|INV)$", c))
    ffs = sum(n for c, n in inst.items() if c.startswith("FD"))
    assert (r["luts"], r["ffs"]) == (luts, ffs)
    assert ffs == 4
    assert "BUFG" not in inst and not any(c.startswith(("IBUF", "OBUF")) for c in inst)
