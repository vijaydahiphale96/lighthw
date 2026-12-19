"""PRD-02 AC-2: the derived-metric functions match hand-computed values on the fixtures.

Every expected value below is worked out by hand in the comment beside it.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from paperc import metrics as m

FIX = Path(__file__).parent / "fixtures" / "rows" / "valid"
approx = pytest.approx


def load(name):
    return json.loads((FIX / f"{name}.json").read_text())


def test_asic_present():
    r = load("asic-present")
    # 64 bits × 0.1 MHz / 32 cycles = 0.2 Mbps, at the stated throughput clock
    assert m.recompute_throughput(r) == (approx(0.2), "throughput_freq_mhz")
    assert m.recompute_gap(r) == approx(0.0)                      # 0.2 reported
    assert m.throughput_at_fmax(r) == approx(1000.0)              # 0.2 × 500 / 0.1
    assert m.tpa_fmax(r) == approx(625.0)                         # 1000 Mbps / 1.6 kGE
    assert m.bits_per_cycle_per_area(r) == approx(1.25)           # 64/32 = 2 bits/cycle / 1.6 kGE
    assert m.energy_per_bit(r) == approx(20.0)                    # 4.0 µW / 0.2 Mbps at 100 kHz
    assert m.group(r) == m.Group("block-cipher", "asic", "65", False, "kGE")


def test_fpga_simon():
    r = load("fpga-simon")
    # no throughput clock, so fmax: 64 × 300 / 44 = 436.3636…
    assert m.recompute_throughput(r) == (approx(436.363636), "fmax_mhz")
    assert m.recompute_gap(r) == approx(0.036364 / 436.4, rel=1e-3)   # |436.3636 − 436.4| / 436.4
    assert m.tpa_fmax(r) == approx(2.182)                          # 436.4 / 200 LUTs
    assert m.bits_per_cycle_per_area(r) == approx(64 / 44 / 200)   # 0.0072727
    assert m.energy_per_bit(r) == approx(82.4931, rel=1e-5)        # 12000 µW / (436.4 × 100/300 = 145.4667 Mbps)
    assert m.group(r) == m.Group("block-cipher", "fpga", "Artix-7", False, "LUT")



def test_a8_alut_unit_on_adaptive_lut_families():
    """Amendment A8: `luts` on Stratix II+/Arria/Cyclone V is in ALUTs; Cyclone IV and Xilinx stay LUT."""
    base = dict(load("fpga-simon"), device_or_node=None)
    for fam, unit in (("Stratix II", "ALUT"), ("Stratix IV", "ALUT"), ("Arria II GX", "ALUT"),
                      ("Cyclone V", "ALUT"), ("Cyclone IV", "LUT"), ("Stratix", "LUT"), ("Artix-7", "LUT")):
        r = dict(base, device_family=fam)
        assert m.area(r) == (unit, 200.0), fam
        assert m.group(r, loose=True).area_unit == unit, fam

def test_masked_row_is_its_own_group_and_has_no_clock():
    r = load("masked-present-ti")
    assert m.recompute_throughput(r) is None                      # no throughput clock and no fmax
    assert m.tpa_fmax(r) is None and m.energy_per_bit(r) is None
    assert m.bits_per_cycle_per_area(r) == approx(64 / 547 / 3.5)  # 0.033429 bits/cycle/kGE
    assert m.group(r) == m.Group("block-cipher", "asic", "90", True, "kGE")


def test_ascon_aead128():
    r = load("ascon-aead128")
    assert m.recompute_throughput(r) == (approx(4000.0), "throughput_freq_mhz")   # 128-bit rate × 250 / 8
    assert m.recompute_gap(r) == approx(110 / 3890)               # 2.83 %: under the 10 % rule
    assert m.tpa_fmax(r) == approx(3890 / 1200)                   # 3.2417 Mbps per LUT
    assert m.bits_per_cycle_per_area(r) == approx(128 / 8 / 1200)
    assert m.energy_per_bit(r) is None                            # no power reported
    assert m.group(r).primitive_type == "ascon"                   # never grouped with block ciphers


def test_bare_permutation_and_message_latency_are_not_recomputed():
    r = load("ascon-aead128") | {"variant": "permutation", "block_bits": None}
    assert m.recompute_throughput(r) is None
    r = load("ascon-aead128") | {"latency_basis": "message"}
    assert m.recompute_throughput(r) is None and m.bits_per_cycle_per_area(r) is None


@pytest.mark.parametrize("nm,bucket", [
    (350, "≥130"), (180, "≥130"), (130, "≥130"), (110, "90"), (90, "90"), (80, "90"), (65, "65"),
    (55, "65"), (45, "45/40"), (40, "45/40"), (32, "45/40"), (28, "≤28"), (22, "≤28"), (7, "≤28"), (None, None),
])
def test_node_buckets(nm, bucket):
    assert m.node_bucket(nm) == bucket


@pytest.mark.parametrize("part,family,expect", [
    ("xc7a100t-1csg324", None, "Artix-7"),
    ("xc7z020clg484-1", "Zynq-7000", "Artix-7"),
    ("XC7Z010", None, "Artix-7"),
    ("xc7z045ffg900-2", None, "Kintex-7"),
    ("xc6slx16-3csg324", None, "Spartan-6"),
    ("xc3s500e-4fg320", None, "Spartan-3E"),
    ("xc3s1000-5", None, "Spartan-3"),
    ("xc5vlx50t", None, "Virtex-5"),
    ("xcku040", None, "UltraScale"),
    ("xczu9eg", None, "UltraScale+"),
    ("iCE40UP5K", None, "iCE40"),
    ("LFE5U-85F", None, "ECP5"),
    ("EP4CE115F29C7", None, "Cyclone IV"),
    ("5CSEMA5F31C6", None, "Cyclone V"),
    (None, "Virtex 7", "Virtex-7"),
    (None, "spartan-6", "Spartan-6"),
    (None, "Some New FPGA", "Some New FPGA"),
    (None, None, None),
])
def test_fpga_family(part, family, expect):
    assert m.fpga_family(part, family) == expect


def _asic(rid, tpa, **kw):
    # 1 kGE at fmax 1 MHz with throughput reported at fmax, so the main TPA equals `tpa`.
    r = {"row_id": rid, "primitive_type": "block-cipher", "platform": "asic", "node_nm": 65, "area_ge": 1000,
         "fmax_mhz": 1, "throughput_mbps": tpa, "protection": "none", "latency_basis": None}
    r.update(kw)
    return r


def test_outlier_rule_iqr_on_log10():
    # log10 TPA = 1.0 … 1.6 and 4.0. Median 1.35; Q1 = 1.175, Q3 = 1.525 (type 7), IQR 0.35.
    # 3 × IQR = 1.05: only 4.0 (2.65 from the median) is out; 1.0 (0.35 away) is not.
    rows = [_asic(f"a{i}", 10 ** x) for i, x in enumerate([1.0, 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 4.0])]
    rep = m.outliers(rows)
    assert rep.outliers == {"a7": ["tpa-iqr"]}
    assert rep.small_groups == {} and rep.no_group == []
    assert m.quartiles([1.0, 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 4.0]) == (approx(1.175), approx(1.525))


def test_small_group_skips_iqr_and_is_reported():
    rows = [_asic(f"b{i}", 10 ** x) for i, x in enumerate([1.0, 1.1, 1.2, 1.3, 1.4, 1.5, 4.0])]  # 7 rows
    rep = m.outliers(rows)
    assert rep.outliers == {}
    assert rep.small_groups == {m.Group("block-cipher", "asic", "65", False, "kGE"): 7}


def test_recompute_gap_over_ten_percent_is_an_outlier_in_any_group():
    # 64 bits × 1 MHz / 32 cycles = 2 Mbps recomputed vs 2.3 reported: gap 0.3/2.3 = 13.0 %
    r = _asic("c0", 2.3, block_bits=64, latency_cycles=32, latency_basis="block")
    rep = m.outliers([r])
    assert rep.outliers == {"c0": ["recompute-gap 13.0%"]}
    ok = _asic("c1", 2.1, block_bits=64, latency_cycles=32, latency_basis="block")   # 4.8 %
    assert m.outliers([ok]).outliers == {}


def test_ascon_and_block_ciphers_never_share_a_group():
    rows = [_asic(f"d{i}", 10 ** x) for i, x in enumerate([1.0, 1.1, 1.2, 1.3, 1.4, 1.5, 1.6])]
    rows.append(_asic("d7", 10 ** 4.0, primitive_type="ascon"))
    rep = m.outliers(rows)
    assert rep.outliers == {}            # 7 block-cipher rows (small) and 1 Ascon row (small)
    assert sorted(rep.small_groups.values()) == [1, 7]


@pytest.mark.parametrize("part,family,expect", [
    # PRD-07 edit N12 (Dec 18): family and part in one audit value; names followed by more text
    (None, "Xilinx xc7a35tfgg484-2", "Artix-7"),
    (None, "Zynq UltraScale+ xczu9eg-ffvb1156-2", "UltraScale+"),
    (None, "Zynq UltraScale+", "UltraScale+"),
    (None, "Cyclone II (EP2C20)", "Cyclone II"),
    (None, "Cyclone II EP2C20F484C7", "Cyclone II"),
    (None, "Cyclone IV E", "Cyclone IV"),
    (None, "Cyclone III LS", "Cyclone III"),
    (None, "Spartan-3AN", "Spartan-3A"),
    ("Xilinx Spartan-6 XC6SLX9", None, "Spartan-6"),
    (None, "Kintex", "Kintex"),
])
def test_fpga_family_loose(part, family, expect):
    """PRD-07 edit N12: family and part in one field; a family name followed by more text."""
    assert m.fpga_family(part, family, loose=True) == expect


@pytest.mark.parametrize("part,family", [
    ("Spartan-6", None), ("VIRTEX-403", None), (None, "Zynq UltraScale+"), (None, "Cyclone IV E")])
def test_fpga_family_default_is_frozen(part, family):
    """The default keeps PRD-02's rule, so PRD-04's no-device-family flags rebuild unchanged."""
    expect = None if family is None else family
    assert m.fpga_family(part, family) == expect
