"""AC-2: a known-good design passes simulation; the same design with one S-box entry changed
fails. Uses a copy of designs/present80-saiedhk in a temporary folder; the design itself is
never edited. Simulation only (no targets). Runs in the image (tool mode)."""
import shutil
import sys
from pathlib import Path

import pytest

FLOW = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FLOW))
import resynth as R  # noqa: E402

DESIGN = FLOW.parent / "designs" / "present80-saiedhk"
pytestmark = pytest.mark.skipif(not (DESIGN / "src" / "present_encrypt_sbox.v").exists() or shutil.which("iverilog") is None,
                                reason="needs the fetched design and the PRD-01 image")


def _copy(tmp_path) -> Path:
    d = tmp_path / "present80-saiedhk"
    shutil.copytree(DESIGN, d)
    return d


def test_known_good_passes(tmp_path):
    rep = R.run(_copy(tmp_path), tmp_path / "out", targets=())
    assert rep["sim"]["pass"] and rep["sim"]["official"] == 4 and rep["sim"]["passed"] == rep["sim"]["vectors"]


def test_one_sbox_entry_changed_fails(tmp_path):
    d = _copy(tmp_path)
    sbox = d / "src" / "present_encrypt_sbox.v"
    text = sbox.read_text()
    assert text.count("4'h0 : odat = 4'hC;") == 1
    sbox.write_text(text.replace("4'h0 : odat = 4'hC;", "4'h0 : odat = 4'hD;"))   # S(0) = C becomes D
    rep = R.run(d, tmp_path / "out", targets=())
    assert rep["status"] == "sim-fail" and not rep["sim"]["pass"]
    assert rep["targets"] == {}          # a design that fails simulation is not synthesized (FR-1.1)
