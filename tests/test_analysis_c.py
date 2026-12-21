"""PRD-07 AC-1, AC-3, AC-5 (and the AC-6 check) on a small fixture dataset built here.

Every expected value below was worked out by hand from the fixture rows, not by the code under test.
"""

from __future__ import annotations

import csv
import io
import json
import math
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from paperc import analyze as A
from paperc import analysis_c_tables as T
from paperc import compare as C
from paperc import macros as M

REPO = Path(__file__).resolve().parents[1]

PAPERS = [  # cand_id, year, access, primitive_type
    ("P1", 2014, "open", "block-cipher"), ("P2", 2018, "open", "block-cipher"), ("P3", 2023, "open", "ascon"),
    ("P4", 2010, "open", "block-cipher"), ("P5", 2019, "abstract-only", "block-cipher"),
    ("P6", 2020, "open", "block-cipher")]


def row(rid, paper, cipher, platform, **kw):
    r = {"row_id": rid, "paper_id": paper, "primitive_type": "block-cipher", "cipher": cipher, "variant": None,
         "platform": platform, "protection": "none", "provenance_type": "primary", "flags": [], "verified": False,
         "architecture": None, "provenance": {}}
    r.update(kw)
    return r


ROWS = [
    # ASIC, 65 nm: PRESENT cell (3 rows, one secondary), GIFT cell (2 rows -> n<3)
    row("a1", "P1", "PRESENT", "asic", node_nm=65, area_ge=1000, fmax_mhz=100, throughput_mbps=200,
        throughput_freq_mhz=100, block_bits=64, latency_cycles=32, latency_basis="block", power_uw=100,
        power_freq_mhz=100, power_type="total", architecture="round-based", tool="DC", tool_version="2019",
        provenance={"area_ge": {"quote": "1000 GE", "page": 3}}),
    row("a2", "P2", "PRESENT-80", "asic", node_nm=65, area_ge=2000, fmax_mhz=50, throughput_mbps=100,
        throughput_freq_mhz=50, architecture="unrolled"),
    row("a3", "P6", "PRESENT", "asic", node_nm=65, area_ge=4000, provenance_type="secondary", secondary_of="P6",
        quoted_in="P1"),
    row("a4", "P2", "GIFT", "asic", node_nm=65, area_ge=1500),
    row("a5", "P6", "GIFT-64", "asic", node_nm=65, area_ge=2500),
    row("a6", "P1", "PRESENT", "asic", node_nm=65, area_ge=5000, protection="masked"),
    row("a7", "P3", "ascon", "asic", primitive_type="ascon", variant="Ascon-128", node_nm=65, area_ge=8000,
        fmax_mhz=100, throughput_mbps=400, throughput_freq_mhz=100),
    row("a8", "P2", "PRESENT", "asic", node_nm=65, area_ge=999, flags=["duplicate"]),
    row("a9", "P5", "QARMA", "asic", node_nm=65, area_ge=3000),
    row("a10", "P6", "PRESENT", "asic", node_nm=65, area_ge=50, flags=["ge-out-of-range"]),
    row("d1", "P4", "PRESENT", "asic", node_nm=180, area_ge=1700),
    # FPGA
    row("f1", "P2", "PRESENT", "fpga", device_or_node="xc7a100t-1", luts=400, fmax_mhz=200, throughput_mbps=800,
        throughput_freq_mhz=200, tool="Vivado", tool_version="2018.3", provenance={"luts": {"quote": "400", "page": 5}}),
    row("f2", "P6", "PRESENT", "fpga", device_family="Xilinx xc7a35tfgg484-2", luts=300),
    row("f3", "P2", "PRESENT", "fpga", device_or_node="xc6slx16", luts=350),
    row("f4", "P1", "SIMON", "fpga", device_or_node="xc7a100t", luts=500),
    row("f5", "P6", "PRESENT", "fpga", device_or_node="xc7a50t", luts=900, protection="masked"),
    row("f6", "P6", "PRESENT", "fpga", device_or_node="xc7a50t", luts=20,
        flags=["quote-fail:luts:value-not-in-quote", "audit-checked:luts"]),
]
SCORES = [
    ("exact_match", "random", "all", "area_ge", 10, 9, "0.9000", "", "", ""),
    ("exact_match", "random", "all", "fmax_mhz", 10, 8, "0.8000", "", "", ""),
    ("kappa", "random", "all", "architecture", 10, "", "0.5000", "", "", ""),
    ("exact_match", "random", "all", "architecture", 10, 7, "0.7000", "", "", ""),
    ("exact_match", "random", "all", "row", 10, 9, "0.9000", "", "", ""),
    ("exact_match", "random", "all", "*all", 100, 90, "0.9000", "", "", ""),
    ("exact_match", "random", "ascon", "*all", 20, 18, "0.9000", "", "", ""),
    ("exact_match", "random", "block-cipher", "*all", 80, 72, "0.9000", "", "", ""),
    ("exact_match", "targeted:one-null", "all", "*all", 10, 6, "0.6000", "", "", ""),
    ("sided_with", "disagreement", "all", "*all", 10, 7, "0.7", "", "", "first"),
    ("sided_with", "disagreement", "all", "*all", 10, 2, "0.2", "", "", "second"),
    ("sided_with", "disagreement", "all", "*all", 10, 1, "0.1", "", "", "neither"),
    ("missed_implementation_rate", "random", "all", "implementations", 10, 1, "0.1", "", "", ""),
]
RANK = {
    "area_ratios": [{"design_id": "d-gift", "match": "same", "published": 300, "ratio": 0.75, "resynth": 400,
                     "row_id": "f1", "target": "ecp5-25f-ooc"}],
    "bootstrap": {"n": 10, "seed": 1, "interval": "percentile 95%"},
    "failed": [{"design_id": "d-bad", "reason": "1 of 5 vectors fail", "status": "sim-fail"},
               {"design_id": "own-x-orig", "reason": "5 of 10 vectors fail", "status": "sim-fail"}],
    "flow_only": [{"primitive_type": "block-cipher", "target": "asic-nangate45",
                   "rank": {"d1": 1, "d2": 2, "own-x-a": 3, "own-x-b": 4, "own-x-fixed": 5},
                   "tput_per_area": {"d1": 9.0, "d2": 3.0, "own-x-a": 2.0, "own-x-b": 1.0, "own-x-fixed": 0.5}}],
    # published order d1 > d2 > d3 > d4; re-synthesized d2 > d1 > d3 > d4: one discordant pair of 6
    "groups": [{"designs": 4, "kendall_tau": 0.6666666666666666, "papers": ["P2"], "primitive_type": "block-cipher",
                "published_unit": "LUT", "resynth_target": "ecp5-25f-ooc",
                "published_rank": {"d1": 1, "d2": 2, "d3": 3, "d4": 4},
                "resynth_rank": {"d1": 2, "d2": 1, "d3": 3, "d4": 4},
                "published_tput_per_area": {"d1": 4.0, "d2": 3.0, "d3": 2.0, "d4": 1.0},
                "resynth_tput_per_area": {"d1": 3.0, "d2": 4.0, "d3": 2.0, "d4": 1.0},
                "tau_ci95": [-0.5, 1.0]}],
    "left_out": [], "min_designs_for_tau": 4, "problems": []}


def write_csv(p: Path, header, rows):
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def make_base(tmp: Path) -> Path:
    b = tmp / "base"
    write_csv(b / "screen/included-final.csv", ["cand_id", "year", "access", "primitive_type", "title"],
              [(c, y, a, t, f"Title {c}") for c, y, a, t in PAPERS])
    (b / "extract").mkdir(parents=True)
    txt = "".join(json.dumps(r, sort_keys=True) + "\n" for r in ROWS)
    (b / "extract/rows-verified.jsonl").write_text(txt)
    (b / "extract/rows.jsonl").write_text(txt)
    (b / "extract/crosscheck.jsonl").write_text(json.dumps(
        {"row_id": "a1", "disagreements": [{"field": "fmax_mhz", "first": 100, "second": None}]}) + "\n")
    write_csv(b / "extract/secondary-pairs.csv", ["secondary_row", "primary_row", "fields", "agree"],
              [("a3", "a1", 3, 2)])
    write_csv(b / "audit/scores.csv", ["metric", "part", "subset", "field", "n", "k", "value", "ci_lo", "ci_hi", "note"],
              SCORES)
    write_csv(b / "audit/changes.csv", ["sheet_line", "row_id", "field", "ai_value", "new_value", "action",
                                        "ai_provenance"], [("L1", "f6", "luts", "20", "", "ambiguous", "")])
    (b / "resynth").mkdir()
    (b / "resynth/rank.json").write_text(json.dumps(RANK))
    write_csv(b / "resynth/results.csv", ["design_id", "cipher"], [("d-gift", "gift")])
    (b / "search").mkdir()
    shutil.copy(REPO / "search/prisma.json", b / "search/prisma.json")
    (b / "protocol").mkdir()
    shutil.copy(REPO / "protocol/ciphers.yaml", b / "protocol/ciphers.yaml")
    shutil.copy(REPO / "protocol/queries.yaml", b / "protocol/queries.yaml")   # N24
    shutil.copy(REPO / "protocol/amendments.md", b / "protocol/amendments.md")   # N29
    (b / "screen/agreement.json").write_text(json.dumps(                      # N24, made up for the fixture
        {"excludes_sampled": 20, "excludes_vijay_would_include": 1, "miss_estimate": 0.05,
         "miss_estimate_95ci_wilson": [0.0089, 0.2361], "ai_includes": 10, "ai_includes_vijay_excluded": 2,
         "maybes_resolved_include": 3, "maybes_resolved_exclude": 4, "included": 11}))
    (b / "config").mkdir()
    shutil.copy(REPO / "config/checklist.yaml", b / "config/checklist.yaml")
    ds = yaml.safe_load((REPO / "config/dataset.yaml").read_text())
    ds["doi"] = None                          # the "DOI: pending" footer is checked; a set DOI too (AC-5)
    (b / "config/dataset.yaml").write_text(yaml.safe_dump(ds))
    shutil.copy(REPO / "config/audit.yaml", b / "config/audit.yaml")   # N30: scoring tolerance
    own = {"own-x-a": {}, "own-x-b": {}, "own-x-orig": {}, "own-x-fixed": {"derived_from": {"design": "own-x-orig"}}}
    for did, extra in own.items():
        (b / "designs" / did).mkdir(parents=True)
        (b / "designs" / did / "design.yaml").write_text(json.dumps(
            {"id": did, "own": True, "variant": "XCIPHER-64", "architecture": "serialized", "datapath_bits": 8,
             "paper_id": "P2", **extra}))
    (b / "designs/d1").mkdir()
    (b / "designs/d1/design.yaml").write_text(json.dumps({"id": "d1", "variant": "PRESENT-80"}))
    write_csv(b / "refs/included-keys.csv", ["cand_id", "key", "id"], [(c, f"key{c}", "doi:x") for c, *_ in PAPERS])
    (b / "refs/included.bib").write_text("".join(
        f"@article{{key{c},\n  author = {{Author, A.}},\n  title = {{{{Title {c}}}}},\n  journal = {{J}},\n"
        f"  year = {{{y}}},\n}}\n\n" for c, y, *_ in PAPERS))
    return b


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("prd07")
    base = make_base(tmp)
    data = A.load(base)
    tables = T.build_all(data)
    return base, data, tables


def cell(t, **key):
    rs = [r for r in t.rows if all(r[k] == v for k, v in key.items())]
    assert len(rs) == 1, (key, t.rows)
    return rs[0]


def hand_wilson(k, n):
    z = 1.959963984540054
    p, z2 = k / n, z * z
    den = 1 + z2 / n
    c = (p + z2 / (2 * n)) / den
    h = z * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / den
    return f"{100 * max(0, c - h):.1f}", f"{100 * min(1, c + h):.1f}"


# --- AC-1: cells, Wilson intervals, Kendall tau by hand ---------------------------------------

def test_ac1_t2_cell_by_hand(built):
    _, _, t = built
    c = cell(t["T2"], cipher="PRESENT", node="65")
    # a1, a2, a3 (a6 masked, a8 duplicate, a10 area unusable): areas 1.0, 2.0, 4.0 kGE
    assert (c["n"], c["sec"], c["n_area"], c["area_best"], c["area_med"]) == ("3", "1", "3", "1.00", "2.00")
    # throughput per kGE at fmax: a1 200/1 = 200, a2 100/2 = 50 -> best 200, median 125
    assert (c["n_tpa"], c["tpa_best"], c["tpa_med"]) == ("2", "200", "125")
    # bits per cycle per kGE: a1 64/32/1 = 2.00; energy: a1 100 uW / 200 Mbps = 0.500 pJ/bit
    assert (c["n_bpc"], c["bpc_best"], c["n_e_total"], c["e_total_best"]) == ("1", "2.00", "1", "0.500")
    assert c["flags"] == ""


def test_ac1_t1_counts(built):
    _, _, t = built
    tot = cell(t["T1"], label="Total")
    assert tot["total"] == str(len(ROWS) - 1)                 # a8 duplicate left out
    assert cell(t["T1"], label=A.OFF_LIST)["total"] == "1"    # QARMA
    p = cell(t["T1"], label="PRESENT")
    # ASIC PRESENT: a1 round-based, a2 unrolled, a3 a6 a10 d1 not reported (a8 duplicate out); a3 secondary
    assert (p["asic_rb"], p["asic_unr"], p["asic_n/r"], p["sec"]) == ("1", "1", "4", "1")


def test_ac1_t4_share_and_wilson(built):
    _, _, t = built
    r = cell(t["T4"], item="5")
    # full-text papers with primary rows: P1, P2, P3, P4, P6; tool and version in a1 (P1) and f1 (P2)
    assert (r["papers_k"], r["papers_n"], r["papers_pct"]) == ("2", "5", "40.0")
    assert (r["lo"], r["hi"]) == hand_wilson(2, 5) == ("11.8", "76.9")
    assert r["p0_n"] == "1"                                    # P4 (2010) is its own column
    assert t["T4"].meta["not_assessable"] == 1                 # P5 abstract-only


def test_ac1_t6_wilson_and_expected_error(built):
    _, data, t = built
    r = cell(t["T6"], field="area_ge")
    assert (r["pct"], r["lo"], r["hi"]) == ("90.0", *hand_wilson(9, 10)) == ("90.0", "59.6", "98.2")
    ee = T.expected_error(data)
    # fmax unchecked in comparable rows a1 (one-null: 1 - 0.6), a2, a7, f1 (1 - 0.8 each)
    n, e = ee["per_field"]["fmax_mhz"]
    assert n == 4 and math.isclose(e, 0.4 + 3 * 0.2)


def test_ac1_kendall_tau_by_hand(built):
    _, _, t = built
    g = t["T5-rank"].meta["groups"][0]
    assert math.isclose(g["tau"], (5 - 1) / 6)                 # 5 concordant, 1 discordant pair
    assert math.isclose(A.kendall_tau_b({"a": 1, "b": 2, "c": 3}, {"a": 3, "b": 2, "c": 1}), -1.0)


def test_ac1_tau_mismatch_is_refused(tmp_path):
    base = make_base(tmp_path)
    bad = json.loads((base / "resynth/rank.json").read_text())
    bad["groups"][0]["kendall_tau"] = 1.0
    (base / "resynth/rank.json").write_text(json.dumps(bad))
    with pytest.raises(A.AnalyzeError, match="tau"):
        T.build_all(A.load(base))


# --- AC-3: masked and Ascon rows never in T2/T3; n<3 ---------------------------------------

def test_ac3_masked_and_ascon_never_in_t2_t3(built):
    _, data, t = built
    for name in ("T2", "T3", "T2-nosec", "T3-nosec", "T2a", "T3a"):
        ids = {r.row_id for r in T._sel(data, "asic" if name.startswith("T2") else "fpga", "block-cipher", False)}
        assert not ids & {"a6", "f5", "a7"}, name
        assert all(r.get("cipher") != "Ascon" for r in t[name].rows)
    assert cell(t["T2-protected"], cipher="PRESENT", node="65", protection="masked")["n"] == "1"
    assert cell(t["T7"], variant="Ascon-128", platform="asic", where="65", unit="kGE")["n"] == "1"


def test_ac3_two_rows_marked(built):
    _, _, t = built
    g = cell(t["T2"], cipher="GIFT", node="65")
    assert (g["n"], g["flags"]) == ("2", "n<3")


def test_n4_rules(built):
    _, data, t = built
    by = {r.row_id: r for r in data.rows}
    assert by["a10"].unusable == {"area_ge": "out-of-range"} and not by["a10"].comparable
    assert by["f6"].unusable == {"luts": "quote-fail"}        # audit-checked but answered ambiguous
    assert by["a8"].excluded == "duplicate"
    assert by["f2"].where == "Artix-7"                         # edit N12 loose family


# --- AC-5: compare -------------------------------------------------------------------------

def test_ac5_compare_rows_formats_and_bib(built, tmp_path):
    _, data, _ = built
    rs = C.rows(data, {"cipher": "PRESENT", "where": "Artix-7"})
    # Artix-7 PRESENT rows: f1, f2 (loose family), f5 (masked, shown with its protection); f6's only area
    # value is unusable so it has no group; f3 is Spartan-6 and f4 is SIMON.
    assert [r["row_id"] for r in rs] == ["f1", "f2", "f5"]
    files = C.render(data, rs)
    csv_rows = list(csv.reader(io.StringIO(files["compare.csv"].decode())))[1:]
    md_rows = [[c.strip() for c in line.strip("|").split("|")] for line in
               files["compare.md"].decode().splitlines()[2:2 + len(rs)]]
    assert csv_rows == md_rows == [[r[c[0]] for c in C.COLUMNS] for r in rs]
    tex = files["compare.tex"].decode()
    from paperc.analysis_c_tables import tex as esc
    for r in rs:
        line = next(x for x in tex.splitlines() if esc(r["row_id"]) in x)
        for c in C.COLUMNS:
            want = rf"\cite{{{r['ref']}}}" if c[0] == "ref" else esc(r[c[0]])
            assert want in line, (c, line)
    keys = set(re.findall(r"\\cite\{([^}]+)\}", tex))
    bibkeys = set(re.findall(r"@\w+\{([^,]+),", files["compare.bib"].decode()))
    assert keys and keys <= bibkeys
    assert "DOI: pending" in tex
    data.dataset["doi"] = "10.5281/zenodo.0000001"   # a minted DOI replaces "pending" in every format
    try:
        with_doi = C.render(data, rs)
        for f, want in (("compare.tex", esc("DOI: 10.5281/zenodo.0000001")),
                        ("compare.md", "DOI: 10.5281/zenodo.0000001")):
            assert want in with_doi[f].decode() and "DOI: pending" not in with_doi[f].decode()
    finally:
        data.dataset["doi"] = None
    if not shutil.which("latexmk"):
        pytest.skip("latexmk only in the image (make test)")
    for name, b in files.items():
        (tmp_path / name).write_bytes(b)
    (tmp_path / "doc.tex").write_text("\\documentclass{article}\\usepackage{booktabs,longtable}\\begin{document}\n"
                                      "\\input{compare}\n\\bibliographystyle{plain}\\bibliography{compare}\\end{document}\n")
    r = subprocess.run(["latexmk", "-pdf", "-interaction=nonstopmode", "-halt-on-error", "doc.tex"], cwd=tmp_path,
                       capture_output=True, text=True)
    log = (tmp_path / "doc.log").read_text(errors="replace")
    assert r.returncode == 0, r.stdout[-2000:]
    assert not re.search(r"Citation .* undefined", log), "undefined citation in the compare test build"
    assert "There were undefined references" not in log


def test_compare_paper_without_bibtex_entry(built):
    _, data, _ = built
    del data.keys["P6"]
    try:
        rs = C.rows(data, {"cipher": "PRESENT", "where": "Artix-7"})
        f2 = next(r for r in rs if r["row_id"] == "f2")
        assert f2["ref"] == "" and "no BibTeX entry" in f2["source"]
        assert "\\cite{}" not in C.render(data, rs)["compare.tex"].decode()
    finally:
        data.keys["P6"] = "keyP6"


# --- AC-6 check is not vacuous ---------------------------------------------------------------

def test_ac6_every_cell_has_a_macro_and_a_bad_cell_fails(built):
    _, data, tables = built
    files = {f"tables/{n}.tex": tb.tex_bytes() for n, tb in tables.items()}
    _, values = M.build(data, tables)
    assert M.check_tables(files, values) == []
    t2 = files["tables/T2.tex"].decode().replace("2.00", "2.01", 1)
    bad = M.check_tables({**files, "tables/T2.tex": t2.encode()}, values)
    assert bad and "2.01" in bad[0]


def test_outputs_name_no_author(built):
    """The submission is anonymous (venue.yaml): generated tables and macros never name the author."""
    _, data, tables = built
    text = b"".join(t.csv_bytes() + t.tex_bytes() for t in tables.values()) + M.build(data, tables)[0]
    from paperc import checklist as CL
    text += b"".join(CL.build(data, tables))
    assert b"Vijay" not in text and b"Dahiphale" not in text


def test_own_designs_get_neutral_labels(built):
    """Anonymity (PRD-06 FR-8, PRD-09 FR-3): the authors' own designs never appear by their own-... id
    or BibTeX key; they get variant, architecture and width, and the dataset id of their paper."""
    _, data, tables = built
    text = b"".join(t.csv_bytes() + t.tex_bytes() for t in tables.values()) + M.build(data, tables)[0]
    from paperc import analysis_c_figures as F
    text += b"".join(v for k, v in F.f4(data).items() if k.endswith(".csv"))
    assert b"own-x" not in text and b"keyP2" not in text
    labels = sorted(r["design"] for r in tables["T5b"].rows)
    assert labels == ["XCIPHER-64 (serialized, 8-bit)", "XCIPHER-64 (serialized, 8-bit), corrected copy",
                      "XCIPHER-64 (serialized, 8-bit), version 2", "d1", "d2"]
    assert {r["source"] for r in tables["T5b"].rows if r["design"].startswith("XCIPHER")} == {"P2"}
    assert cell(tables["T5-failed"], design="XCIPHER-64 (serialized, 8-bit), version 3")["status"] == "sim-fail"
    assert "source" not in (tables["T5b"].tex_cols or [])


# --- PRD-04 amendment A5: lwc_api_compliant ---------------------------------------------------

def test_a5_build_quote_check_and_merge(tmp_path, monkeypatch):
    from paperc import checks, lwcapi
    from paperc import extract as X
    txt = tmp_path / "text" / "P3"
    txt.mkdir(parents=True)
    (txt / "4.txt").write_text("Our core is fully compliant with the NIST LWC hardware API v1.1.\n")
    monkeypatch.setattr(checks, "TEXT", tmp_path / "text")
    monkeypatch.setattr(checks, "page_text", lambda p, n, text_dir=str(tmp_path / "text"):
                        ((tmp_path / "text" / p / f"{n}.txt").read_text(),) if (tmp_path / "text" / p / f"{n}.txt").exists() else None)
    psha = X.load_prompt(lwcapi.PROMPT)[2]
    calls = tmp_path / "calls.jsonl"
    reply = {"rows": [{"row_id": "a7", "lwc_api_compliant": True, "quote": "fully compliant with the NIST LWC hardware API", "page": 4},
                      {"row_id": "a7b", "lwc_api_compliant": False, "quote": "a custom interface", "page": 4},
                      {"row_id": "zz", "lwc_api_compliant": True, "quote": "x", "page": 4},
                      {"row_id": "a7c", "lwc_api_compliant": None, "quote": None, "page": None}]}
    calls.write_text(json.dumps({"kind": "lwc-api", "paper_id": "P3", "prompt_sha256": psha, "mode": "fulltext",
                                 "row_ids": ["a7", "a7b", "a7c"], "parsed": reply, "response_id": "g1"}) + "\n")
    out, stats = lwcapi.build(calls)
    assert [(o["row_id"], o["status"]) for o in out] == [("a7", "ok"), ("a7b", "quote-fail")]
    assert stats["unknown-row-id"] == 1 and stats["null"] == 1
    # merge: the ok value reaches the row, with provenance and a flag; T7's API share becomes measured
    base = make_base(tmp_path)
    (base / "extract/lwc-api.jsonl").write_text("".join(json.dumps(o) + "\n" for o in out))
    data = A.load(base)
    a7 = next(r for r in data.rows if r.row_id == "a7")
    assert a7.clean["lwc_api_compliant"] is True and "a5-lwc-api" in a7.raw["flags"]
    assert a7.raw["provenance"]["lwc_api_compliant"] == {"quote": "fully compliant with the NIST LWC hardware API",
                                                         "page": 4}
    lw = T.lwc_api(data).rows[0]
    assert (lw["api_true"], lw["api_false"]) == ("1", "0")
    # Vijay marks it `no`: the value is dropped
    (base / "extract/lwc-api-check.csv").write_text("row_id,paper_id,lwc_api_compliant,page,quote,confirm\na7,P3,True,4,q,no\n")
    a7 = next(r for r in A.load(base).rows if r.row_id == "a7")
    assert a7.clean.get("lwc_api_compliant") is None


def test_t4_stated_rule_counts_false_as_reported(built):
    """lwc_api_compliant false means the paper says the design doesn't use the API: it is reported;
    test_vectors_reported false means the paper doesn't say: not reported."""
    _, data, _ = built
    items = data.checklist["draft_items"]
    r = next(x for x in data.rows if x.row_id == "a7")
    r.clean["lwc_api_compliant"] = False
    r.clean["test_vectors_reported"] = False
    try:
        assert T.reports(r, items["14"]) is True
        assert T.reports(r, items["12a"]) is False
        assert T.reports(next(x for x in data.rows if x.row_id == "a1"), items["14"]) is None   # block cipher
    finally:
        r.clean.pop("lwc_api_compliant")
        r.clean.pop("test_vectors_reported")


def test_a5_merged_rows_still_validate_against_the_schema():
    """The real A5 values, merged into the real rows, validate against the frozen schema/row.json
    (no new error on any merged row; PRD-10 validates rows before release)."""
    import jsonschema
    if not (REPO / "extract/lwc-api.jsonl").exists():
        pytest.skip("no A5 file")
    sch = json.loads((REPO / "schema/row.json").read_text())
    v = jsonschema.Draft202012Validator(sch)
    before = {json.loads(x)["row_id"]: json.loads(x) for x in (REPO / "extract/rows-verified.jsonl").read_text().splitlines()}
    data = A.load(REPO)
    merged = [r.raw for r in data.rows if "a5-lwc-api" in (r.raw.get("flags") or [])]
    assert merged
    for r in merged:
        old = {e.message for e in v.iter_errors(before[r["row_id"]])}
        new = {e.message for e in v.iter_errors({k: x for k, x in r.items()})}
        assert new - old == set(), (r["row_id"], new - old)


def test_n18_n19_main_tables(built):
    """PRD-07 N18/N19/N23: T2-main, T3-main and T7-main are the -nosec tables without the n<3 cells, in
    the same order; a metric from one or two rows is blank there and kept in the full table."""
    _, _, t = built
    for n in ("T2", "T3", "T7"):
        full, main = t[f"{n}-nosec"], t[f"{n}-main"]
        keep = [r for r in full.rows if r["flags"] != "n<3"]
        assert [{k: r[k] for k in main.key} for r in main.rows] == [{k: r[k] for k in main.key} for r in keep], n
        for m, f in zip(main.rows, keep):
            for nk, vals in T.METRIC_N.items():
                for v in vals:
                    assert m[v] == ("" if f.get(nk) and int(f[nk]) < 3 else f[v]), (n, nk, v)
        # round 2, point 12: same CSV columns; the TeX drops only the sec column (always 0 in a -nosec table)
        assert main.cols == full.cols and all(r["sec"] == "0" for r in full.rows), n
        assert [c[0] for c in main.shown()] == [c[0] for c in full.shown() if c[0] not in ("sec", "flags")], n
    assert not [r for r in t["T2-main"].rows if (r["cipher"], r["node"]) == ("GIFT", "65")]


def test_n22_same_result_and_n20_mix():
    """N22: a value set reported by rows of two papers is one same result; the earliest row is kept.
    N20: a cell with three rows of two parameter sets and one stage counts as mixing parameters only."""
    from types import SimpleNamespace as NS

    def r(rid, pid, year, area, fmax, b=64, k=80, stage="synthesis"):
        return NS(row_id=rid, paper_id=pid, year=year, area=area, cipher="PRESENT", variant=None, platform="fpga",
                  where="Spartan-6", area_unit="LUT", ptype="block-cipher",
                  clean={"fmax_mhz": fmax, "block_bits": b, "key_bits": k, "result_stage": stage})
    rows = [r("x1", "P1", 2014, 136.0, 172), r("x2", "P2", 2015, 136.0, 172.0), r("x3", "P2", 2015, 136.0, 172),
            r("x4", "P3", 2016, 200.0, 172, k=128)]
    groups, kept = T.same_results(rows)
    assert [[g.row_id for g in grp] for grp in groups] == [["x1", "x2", "x3"]]
    assert [x.row_id for x in kept] == ["x1", "x4"]
    assert T.same_results(rows[1:3])[0] == []            # one paper only: not a same result
    m = T.mix_counts(rows, lambda x: (x.cipher, x.where, x.area_unit))
    assert m == {"cells": 1, "mix_params": 1, "mix_stage": 0}


def test_n24_screening_macros_and_queries(built):
    """N24: the screening check's numbers come from screen/agreement.json; the query table lists every
    frozen query."""
    base, data, t = built
    from paperc import macros as M
    d = M.derived(data, t)
    assert (d["screen.excludes_sampled"], d["screen.excludes_flipped"], d["screen.miss_pct"],
            d["screen.miss_lo"], d["screen.miss_hi"], d["screen.maybes"]) == ("20", "1", "5.0", "0.9", "23.6", "7")
    assert int(d["queries"]) == len(t["T0-queries"].rows) > 0
    assert t["T0-queries"].rows[0]["id"] == "bc-present"


def test_s17_sheets_hold_no_values(built, tmp_path):
    """PRD-09 S17: the blind sheets name where to look, never a value or the dataset's answer."""
    from paperc import humancheck as H
    _, data, _ = built
    plan = H.sheets(data, tmp_path)
    best = list(csv.DictReader(open(tmp_path / "best-values.csv")))
    code = list(csv.DictReader(open(tmp_path / "checklist-coding.csv")))
    key = json.loads((tmp_path / "key.json").read_text())
    assert plan["best_lines"] == len(best) == len(key["best"]) > 0
    assert all(r["my_value"] == "" for r in best) and all(r["my_answer"] == "" for r in code)
    vals = {str(v["value"]) for v in key["best"].values() if v["value"] is not None}
    for r in best:
        assert not ({r[c] for c in ("question", "note")} & vals)
    assert set(best[0]) == set(H.BEST_COLS) and "value" not in H.BEST_COLS


def test_s17_score_and_merge(tmp_path):
    """PRD-09 S17: a differing best value is a correction, an equal one a confirmation, NOT-A-ROW a
    rejection; the analysis merges them with audit provenance and the old value kept."""
    from paperc import humancheck as H, analyze as A
    assert H.parse_best("2195 GE") == ("value", {"area_ge": 2195.0})
    assert H.parse_best("2.195 kGE") == ("value", {"area_ge": 2195.0})
    assert H.parse_best("not-a-row")[0] == "not-a-row" and H.parse_best("big")[0] == "unreadable"
    d = tmp_path / "audit" / "round2"
    d.mkdir(parents=True)
    key = {"best": {"B001": {"row_id": "r1", "field": "area_ge", "value": 1000, "cell": []},
                    "B002": {"row_id": "r2", "field": "luts", "value": 50, "cell": []},
                    "B003": {"row_id": "r3", "field": "area_ge", "value": 900, "cell": []}},
           "coding": {"C001": {"paper_id": "P", "item": "5", "dataset": True},
                      "C002": {"paper_id": "P", "item": "7", "dataset": False}}}
    (d / "key.json").write_text(json.dumps(key))
    write_csv(d / "best-values.csv", ["line", "page", "my_value", "note"],
              [("B001", "4", "1200 GE", ""), ("B002", "3", "50 LUT", ""), ("B003", "", "NOT-A-ROW", "")])
    write_csv(d / "checklist-coding.csv", ["line", "my_answer"], [("C001", "yes"), ("C002", "yes")])
    res = H.score(tmp_path)
    assert res["best"] == {"match": 1, "differ": 1, "other-unit": 0, "not-a-row": 1, "unreadable": 0}
    assert (res["coding_pairs"], res["coding_agree"]) == (2, 1)
    raw = [{"row_id": "r1", "area_ge": 1000, "flags": [], "provenance": {"area_ge": {"page": 2, "quote": "1000"}}},
           {"row_id": "r2", "luts": 50, "flags": ["quote-fail:luts"]}, {"row_id": "r3", "area_ge": 900, "flags": []}]
    assert A.merge_round2(raw, tmp_path) == 3
    assert raw[0]["area_ge"] == 1200 and raw[0]["ai_value"] == {"area_ge": 1000}
    assert raw[0]["provenance"]["area_ge"] == {"from": "audit", "sheet_line": "B001", "page": 4, "line": None}
    assert "audit2-corrected:area_ge" in raw[0]["flags"] and "audit-checked:luts" in raw[1]["flags"]
    assert "audit-rejected" in raw[2]["flags"]
    # PRD-04 A7: once a row holds another value (re-extracted), its line is stale and not applied
    raw2 = [{"row_id": "r1", "area_ge": 777, "flags": []}, {"row_id": "r2", "luts": 50, "flags": []}]
    A.STALE_ROUND2.clear()
    assert A.merge_round2(raw2, tmp_path) == 1
    assert raw2[0]["area_ge"] == 777 and raw2[0]["flags"] == [] and A.STALE_ROUND2 == ["B001", "B003"]


def test_s17_scores_become_macros(built, tmp_path):
    base, data, t = built
    from paperc import macros as M
    d = base / "audit" / "round2"
    d.mkdir(parents=True, exist_ok=True)
    (d / "scores.csv").write_text("sheet,item,measure,k,n,pct,lo,hi,kappa\ncoding,all,agree,3,4,75.0,30.1,95.4,0.50\n")
    try:
        m = M.derived(data, t)
    finally:
        (d / "scores.csv").unlink()
    assert (m["audit2.coding.all.agree.k"], m["audit2.coding.all.agree.kappa"]) == ("3", "0.50")


def test_a6_wrong_source_rows_are_left_out(tmp_path):
    from paperc import analyze as A
    write_csv(tmp_path / "extract" / "wrong-source.csv", ["paper_id", "reason", "decided"], [("P9", "thesis", "V")])
    raw = [{"row_id": "P9-r01", "paper_id": "P9", "flags": []}, {"row_id": "P1-r01", "paper_id": "P1", "flags": []}]
    assert A.merge_wrong_source(raw, tmp_path) == 1
    assert raw[0]["flags"] == ["wrong-source"] and raw[1]["flags"] == []
    assert "wrong-source" in A.EXCLUDE_FLAGS


def test_round3_range_sheet_score_and_merge(tmp_path, monkeypatch):
    """Round 3: the sheet names each held-out value by table position only; a confirmed value gets
    audit-checked (usable under edit N4), a differing one is corrected, both with the round3 tag."""
    from paperc import humancheck as H, analyze as A
    monkeypatch.setattr(H, "RANGE_PAPER", "pX")
    monkeypatch.setattr(H, "RANGE_EXTRA", ["pX-r03"])
    def row(i, ge, flags):
        return {"row_id": f"pX-r{i:02d}", "paper_id": "pX", "cipher": "LED", "cell_library": "Lib 90",
                "area_ge": ge, "flags": flags, "table_or_figure": "Table 1",
                "provenance": {"cipher": {"quote": "LED-128", "page": 16}, "area_ge": {"quote": str(ge), "page": 16}}}
    rows = [row(1, 281240, ["ge-out-of-range"]), row(2, 286779, ["ge-out-of-range"]), row(3, 98100, [])]
    (tmp_path / "extract").mkdir()
    (tmp_path / "extract" / "rows-verified.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    write_csv(tmp_path / "screen" / "included-final.csv", ["cand_id", "title"], [("pX", "Paper X")])
    plan = H.range_sheet(tmp_path, tmp_path / "audit" / "round3")
    sheet = list(csv.DictReader(open(tmp_path / "audit" / "round3" / "range-values.csv")))
    assert plan["lines"] == 3 and [r["position"][:3] for r in sheet] == ["1st", "2nd", "3rd"]
    assert all(str(v) not in "".join(r.values()) for r in sheet for v in (281240, 286779, 98100))
    for r, v in zip(sheet, ("281240 GE", "286779 GE", "286500 GE")):
        r["my_value"] = v
    with open(tmp_path / "audit" / "round3" / "range-values.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, H.RANGE_COLS, lineterminator="\n")
        w.writeheader()
        w.writerows(sheet)
    res = H.score(tmp_path, rnd="round3")
    assert res["best"]["match"] == 2 and res["best"]["differ"] == 1
    raw = [dict(r, flags=list(r["flags"])) for r in rows]
    assert A.merge_round2(raw, tmp_path) == 3
    assert "audit-checked:area_ge" in raw[0]["flags"] and "audit3-checked:area_ge" in raw[0]["flags"]
    assert not A.unusable_fields(raw[0]) and raw[2]["area_ge"] == 286500
    assert "audit3-corrected:area_ge" in raw[2]["flags"]


def test_a7_remap_lines(tmp_path):
    """Round-2 lines Vijay re-read in a replaced copy apply to the current row his note names."""
    from paperc import humancheck as H, analyze as A
    (tmp_path / "extract").mkdir()
    (tmp_path / "extract" / "rows-verified.jsonl").write_text(
        json.dumps({"row_id": "pX-r01", "slices": 36, "flags": []}) + "\n" + json.dumps({"row_id": "pX-r02", "slices": 14, "flags": []}) + "\n")
    write_csv(tmp_path / "audit" / "round2" / "a7-remap.csv", ["sheet_line", "row_id", "field", "human_value", "basis"],
              [("B051", "pX-r01", "slices", "36", "n"), ("B055", "pX-r02", "slices", "13", "n")])
    ch = H.a7_changes(tmp_path)
    assert [c["action"] for c in ch] == ["confirmed", "corrected"]
    write_csv(tmp_path / "audit" / "round2" / "changes-a7.csv", list(ch[0]), [list(c.values()) for c in ch])
    raw = [{"row_id": "pX-r01", "slices": 36, "flags": []}, {"row_id": "pX-r02", "slices": 14, "flags": []}]
    assert A.merge_round2(raw, tmp_path) == 2
    assert "audit2-checked:slices" in raw[0]["flags"] and raw[1]["slices"] == 13


def test_n29_amendments_table(built):
    """N29 (round 2, D12): every `## A<n> (<date>): ...` heading becomes a row, without PRD references."""
    _, _, t = built
    a = t["amendments"]
    heads = [l for l in (REPO / "protocol/amendments.md").read_text().splitlines() if l.startswith("## A")]
    assert [r["id"] for r in a.rows] == [h.split()[1] for h in heads]
    assert all("PRD" not in r["what"] and "`" not in r["what"] and r["date"] for r in a.rows)



def test_n33_mix_tables(built):
    """N33 (round 2, D6): every rebuilt table has a secondary row and at least two rows on one platform;
    'mixes' says yes exactly when it holds more than one node bucket or family."""
    _, _, t = built
    for r in t["T8-mix"].rows:
        assert int(r["secondary"]) >= 1 and int(r["rows"]) >= 2 and r["platform"] in ("asic", "fpga")
        assert (r["mixes"] == "yes") == (int(r["groups"]) > 1)


def test_round4_score_and_merge(tmp_path):
    """Round 4 (PRD-09 S23): a NOT-A-ROW re-read rejects the row even after round 2 corrected the field
    (the line carries the post-round-2 value); keyword answers become counts with Wilson intervals."""
    from paperc import humancheck as H, analyze as A
    d = tmp_path / "audit" / "round4"
    d.mkdir(parents=True)
    (d / "key.json").write_text(json.dumps({"reread": {"R4-001": {"row_id": "pX-r01", "field": "luts", "value": 32}}}))
    (d / "plan.json").write_text(json.dumps({"keyword_pool": 500}))
    write_csv(tmp_path / "audit" / "round2" / "changes.csv",
              ["sheet_line", "row_id", "field", "ai_value", "new_value", "action", "page", "note"],
              [("B1", "pX-r01", "luts", "32", "328", "corrected", "17", "")])
    write_csv(d / "row-reread.csv", H.RANGE_COLS, [["R4-001", "pX", "T", "17", "Table 1", "SIMON", "", "row", "luts",
                                                     "q", "NOT-A-ROW", "round function"]])
    write_csv(d / "keyword-sheet.csv", H.KW_COLS, [[f"K{i:03d}", f"W{i}", "", "2015", "t", "a", "q", a, ""]
                                                   for i, a in enumerate(["exclude"] * 3 + ["maybe"], 1)])
    res = H.score_round4(tmp_path)
    assert res["changes"] == [("pX-r01", "rejected")]
    assert res["keyword"] == {"include": 0, "maybe": 1, "exclude": 3, "pool": 500}
    raw = [{"row_id": "pX-r01", "luts": 32, "flags": []}]
    assert A.merge_round2(raw, tmp_path) == 2
    assert raw[0]["luts"] == 328 and "audit-rejected" in raw[0]["flags"] and "audit4-rejected" in raw[0]["flags"]
