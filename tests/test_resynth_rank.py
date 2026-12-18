"""PRD-06 FR-9, FR-10, edits R4 and R13: published-side mapping, median, Kendall tau."""
import json

import pytest
import yaml

from paperc import resynth_rank as R


def row(**kw):
    base = {"row_id": "p-r01", "platform": "fpga", "primitive_type": "block-cipher", "protection": "none"}
    base.update(kw)
    return base


@pytest.mark.parametrize("dev,fam,expect", [
    ("xc6slx16", None, ("xc6s-synth", "same")),
    ("xc7a100t", None, ("xc7-synth", "same")),
    ("xc7z020", None, ("xc7-synth", "same")),        # Zynq-7020 fabric is Artix-7
    (None, "Virtex-5", ("xc7-synth", "nearest")),
    (None, "Spartan-3", None),                        # 4-input LUTs: no LUT ratio
    ("LFE5U-25F", None, ("ecp5-25f-ooc", "same")),    # edit R19: ECP5 against the ECP5 target
    ("ep4ce22", None, None),                          # other non-Xilinx: no LUT ratio
])
def test_ratio_target(dev, fam, expect):
    assert R.ratio_target(row(device_or_node=dev, device_family=fam, luts=100)) == expect


def test_units_and_rank_targets():
    assert R.published_unit(row(platform="asic", area_ge=1000)) == "GE"
    assert R.published_unit(row(slices=50)) == "slice"
    assert R.targets_for(row(platform="asic", area_ge=1000)) == ["asic-nangate45"]
    assert R.targets_for(row(slices=50, device_family="Spartan-6")) == ["ecp5-25f-ooc"]   # slices: no ratio
    assert R.targets_for(row(luts=50, device_family="Artix-7")) == ["ecp5-25f-ooc", "xc7-synth"]


def test_ranks_and_tau():
    assert R.ranks({"a": 3.0, "b": 1.0, "c": 2.0}) == {"a": 1, "c": 2, "b": 3}
    assert R.kendall_tau([1, 2, 3, 4], [1, 2, 3, 4]) == pytest.approx(1.0)
    assert R.kendall_tau([1, 2, 3, 4], [4, 3, 2, 1]) == pytest.approx(-1.0)
    a = R.bootstrap_ci([1, 2, 3, 4, 5], [1, 3, 2, 5, 4], n=500)
    assert a == R.bootstrap_ci([1, 2, 3, 4, 5], [1, 3, 2, 5, 4], n=500)      # fixed seed
    assert -1 <= a[0] <= a[1] <= 1


def _fixture(tmp_path, n_designs=4):
    rows = []
    for i in range(n_designs):
        did = f"d{i}"
        dd = tmp_path / "designs" / did
        dd.mkdir(parents=True)
        rid = f"c{i}-r01"
        rows.append({"row_id": rid, "paper_id": f"c{i}", "platform": "asic", "primitive_type": "block-cipher",
                     "area_ge": 1000 + 100 * i, "fmax_mhz": 100.0, "throughput_mbps": 100.0 + 10 * i,
                     "throughput_freq_mhz": 100.0, "node_nm": 65, "protection": "none"})
        rid2 = f"c{i}-r02"
        rows.append({**rows[-1], "row_id": rid2, "throughput_mbps": 300.0 + 10 * i})
        (dd / "design.yaml").write_text(yaml.safe_dump({"id": did, "primitive_type": "block-cipher", "cipher": "x",
                                                         "variant": "x", "architecture": "round-based",
                                                         "published_row_ids": [rid, rid2]}))
        rep = {"status": "ok", "sim": {"pass": True, "note": ""}, "regwrap_note": "", "targets": {
            t: {"status": "ok", "ge": 2000.0, "luts": 100, "ffs": 10, "fmax_mhz": 50.0, "latency_cycles": 10,
                "throughput_mbps": 1.0, "tput_per_area": float(n_designs - i), "area_unit": "kGE"} for t in R.TARGETS}}
        (tmp_path / "resynth" / did).mkdir(parents=True)
        (tmp_path / "resynth" / did / "report.json").write_text(json.dumps(rep))
    (tmp_path / "extract").mkdir()
    (tmp_path / "extract" / "rows-verified.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")


def test_build_lines_median_and_tau(tmp_path):
    _fixture(tmp_path)
    res = R.build(tmp_path)
    # edit R13: two published GE rows map to asic-nangate45, none to the other targets
    asic = [ln for ln in res["lines"] if ln["design_id"] == "d0" and ln["target"] == "asic-nangate45"]
    assert len(asic) == 2 and {ln["published_row_id"] for ln in asic} == {"c0-r01", "c0-r02"}
    other = [ln for ln in res["lines"] if ln["design_id"] == "d0" and ln["target"] == "xc7-synth"]
    assert len(other) == 1 and other[0]["published_row_id"] == ""
    g = res["rank"]["groups"][0]
    # median of (100, 300)/1.0 kGE = 200 Mbps/kGE for d0
    assert g["published_tput_per_area"]["d0"] == pytest.approx(200.0)
    # published (200 + 10i) / (1 + 0.1i) Mbps/kGE falls with i, as the re-synthesized n - i does
    assert g["kendall_tau"] == pytest.approx(1.0)
    assert g["papers"] == ["c0", "c1", "c2", "c3"]        # edit R19
    assert len(res["rank"]["area_ratios"]) == 8
    assert R.write_csv(res["lines"]) == R.write_csv(R.build(tmp_path)["lines"])


def test_small_group_has_no_tau(tmp_path):
    _fixture(tmp_path, n_designs=3)
    g = R.build(tmp_path)["rank"]["groups"][0]
    assert g["kendall_tau"] is None and "area ratios only" in g["note"]
