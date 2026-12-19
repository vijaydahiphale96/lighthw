"""PRD-05 AC-1 – AC-3 on fixtures: deterministic blind sheet with no AI values, scoring against
hand-computed exact-match, kappa and Wilson values, and audit-apply with its change log."""

from __future__ import annotations

import copy
import csv
import io
import json
from pathlib import Path

import pytest

from paperc import audit, checks

FIX = Path(__file__).parent / "fixtures" / "rows" / "valid"
CFG = {"seed": 7, "random_part": {"min_rows": 3, "min_ascon_papers": 1},
       "targeted": {"strata": list(audit.STRATA), "one_null_each": 1}, "outliers": True,
       "no_rows": {"abstract_only": 1}, "tolerance": 0.01}


def base_row(pid: str, n: int, **kw) -> dict:
    r = json.loads((FIX / "asic-present.json").read_text())
    r.update({"row_id": f"{pid}-r{n:02d}", "paper_id": pid, "status": "ok", "flags": [],
              "provenance_type": "primary", "secondary_of": None, "quoted_in": None})
    r.update(kw)
    return r


@pytest.fixture
def world(tmp_path):
    """Six papers; one Ascon; one with a quote-fail, an out-of-range value and disagreements."""
    rows = []
    for p in ("PA", "PB", "PC", "PD"):
        rows += [base_row(p, i, cipher=f"CIPHER{p}", area_ge=1600 + i) for i in (1, 2)]
    asc = json.loads((FIX / "ascon-aead128.json").read_text())
    asc.update({"row_id": "PE-r01", "paper_id": "PE", "status": "ok", "flags": []})
    rows.append(asc)
    rows.append(base_row("PF", 1, status="quote-fail", power_uw=2e7,
                         flags=["quote-fail:fmax_mhz:value-not-in-quote", "out-of-range:power_uw", "model-disagreement"]))
    rows.append(base_row("PF", 2, status="flagged", flags=["model-disagreement"]))
    cross = {"PF-r01": [{"field": "fmax_mhz", "first": 500, "second": 450},
                        {"field": "latency_cycles", "first": 32, "second": 31}],
             "PF-r02": [{"field": "key_bits", "first": 80, "second": None},
                        {"field": "power_uw", "first": None, "second": 3.0}]}
    final = [{"cand_id": p, "title": f"Title {p}", "access": "open"} for p in ("PA", "PB", "PC", "PD", "PE", "PF")]
    final += [{"cand_id": "PG", "title": "No rows", "access": "open"},
              {"cand_id": "PH", "title": "Abs 1", "access": "abstract-only"},
              {"cand_id": "PI", "title": "Abs 2", "access": "abstract-only"}]
    text = tmp_path / "text"
    for p in ("PA", "PB", "PC", "PD", "PF"):
        d = text / p
        d.mkdir(parents=True)
        (d / "7.txt").write_text("Table 3: results\n\n  PRESENT-80   1600   500\n")
    return {"inputs": {"rows": rows, "cross": cross, "final": final}, "text": text, "abs": tmp_path / "abs"}


def build(world, cfg=CFG):
    return audit.build(world["inputs"], cfg, world["text"], world["abs"])


# ----------------------------------------------------------------------------- AC-1

def test_draw_is_deterministic(world):
    l1, k1, p1 = build(world)
    l2, k2, p2 = build(world)
    assert audit.sheet_csv(l1) == audit.sheet_csv(l2)
    assert json.dumps(k1, sort_keys=True) == json.dumps(k2, sort_keys=True)
    assert p1 == p2


def test_random_part_and_ascon_floor(world):
    _, _, plan = build(world)
    rows = world["inputs"]["rows"]
    n = sum(1 for r in rows if r["paper_id"] in plan["random_papers"])
    assert n >= 3 and len(plan["random_rows"]) == n
    assert "PE" in plan["random_papers"]          # the one Ascon paper is added


def test_targeted_strata_and_no_rows(world):
    cfg = {**CFG, "random_part": {"min_rows": 1, "min_ascon_papers": 0}, "seed": 1}
    _, key, plan = build(world, cfg)
    if "PF" in plan["random_papers"]:
        pytest.skip("seed put PF in the random part")
    got = {(t["row_id"], t["field"]): t["stratum"] for t in plan["targeted"]}
    assert got[("PF-r01", "fmax_mhz")] == "quote-fail"        # quote-fail wins over both-differ
    assert got[("PF-r01", "power_uw")] == "out-of-range"
    assert got[("PF-r01", "latency_cycles")] == "both-differ"
    assert {got.get(("PF-r02", "key_bits")), got.get(("PF-r02", "power_uw"))} == {"one-null"}
    assert plan["no_rows_open"] == ["PG"] and len(plan["no_rows_abstract"]) == 1
    assert plan["population"] == {"quote-fail": 1, "out-of-range": 1, "both-differ": 1, "one-null": 2}


def test_sheet_is_blind(world):
    lines, key, _ = build(world)
    text = audit.sheet_csv(lines)
    assert audit.blind_problems(text, key, world["inputs"]["rows"]) == []
    assert all(l[c] == "" for l in lines for c in audit.ANSWER_COLUMNS)
    row_lines = [l for l in lines if l["item"].startswith("R") and l["paper_id"] == "PA"]
    assert row_lines and all(l["text_line"] == "line 3" and l["page"] == 7 and l["table"] == "Table 3"
                             for l in row_lines)


def test_blind_check_catches_leaks(world):
    lines, key, _ = build(world)
    bad = copy.deepcopy(lines)
    bad[0]["my_value"] = "1600"
    assert any("my_value is not empty" in p for p in audit.blind_problems(audit.sheet_csv(bad), key, world["inputs"]["rows"]))
    bad = copy.deepcopy(lines)
    i = next(i for i, l in enumerate(bad) if l["item"].startswith("R"))
    bad[i]["question"] = "Is it CIPHERPA?"
    assert any("question" in p for p in audit.blind_problems(audit.sheet_csv(bad), key, world["inputs"]["rows"]))
    bad = copy.deepcopy(lines)
    bad[i]["table"] = "Table 3 CIPHERPA"
    assert audit.blind_problems(audit.sheet_csv(bad), key, world["inputs"]["rows"])


def test_table_label_strips_free_text():
    assert audit.table_label("Table II (PRESENT results)") == "Table II"
    assert audit.table_label("Fig. 4") == "Fig. 4"
    assert audit.table_label("text, section 5") == ""


# ----------------------------------------------------------------------------- AC-2


def k_row(field, ai, part="random", **kw):
    return {"kind": "row", "part": part, "row_id": "X-r01", "field": field, "ai": ai, "second": {},
            "platform": "asic", "primitive_type": "block-cipher", "page": 1, "text_line": "line 1", **kw}


def sheet_of(answers: dict) -> list[dict]:
    return [{"line": lid, "my_value": v, "minutes": "", "note": ""} for lid, v in answers.items()]


ARCH = [("round-based", "round-based"), ("round-based", "round-based"), ("serialized", "serialized"),
        ("serialized", "round-based"), ("unrolled", "unrolled"), ("round-based", "serialized")]


def test_scoring_matches_hand_computed():
    key, ans = {}, {}
    for i, (a, h) in enumerate(ARCH, 1):
        key[f"L{i:04d}"] = k_row("architecture", {"architecture": a})
        ans[f"L{i:04d}"] = h
    # Fmax: 100 MHz vs 0.1 GHz (match), 100 vs 100.9 (match, < 1%), 100 vs 101.5 (no), 200 vs NR (no)
    for j, (a, h) in enumerate([(100, "0.1 GHz"), (100, "100.9"), (100, "101.5 MHz"), (200, "NR")], 7):
        key[f"L{j:04d}"] = k_row("fmax_mhz", {"fmax_mhz": a})
        ans[f"L{j:04d}"] = h
    plan = {"population": {s: 0 for s in audit.STRATA}}
    rows = audit.score(sheet_of(ans), key, plan, 0.01)
    get = {(r["metric"], r["part"], r["subset"], r["field"], r["note"]): r for r in rows}
    em = get[("exact_match", "random", "all", "architecture", "")]
    assert (em["n"], em["k"], em["value"]) == (6, 4, "0.6667")
    # Wilson 95% for 4/6, by hand: centre (4/6 + z²/12)/(1 + z²/6), half-width z·sqrt(p(1-p)/6 + z²/144)/(1 + z²/6)
    assert (em["ci_lo"], em["ci_hi"]) == ("0.3000", "0.9032")
    # kappa by hand: po = 4/6, pe = (3·3 + 2·2 + 1·1)/36 = 14/36, kappa = (24-14)/(36-14) = 10/22
    kp = get[("kappa", "random", "all", "architecture", "")]
    assert kp["value"] == f"{10 / 22:.4f}"
    fm = get[("exact_match", "random", "all", "fmax_mhz", "")]
    assert (fm["n"], fm["k"]) == (4, 2)


def test_kappa_and_wilson_edge_cases():
    assert audit.kappa([("a", "a"), ("a", "a")]) is None
    assert audit.kappa([("a", "b"), ("b", "a")]) == pytest.approx(-1.0)
    lo, hi = audit.wilson(0, 10)
    assert lo == 0.0 and hi == pytest.approx(0.2775, abs=1e-4)


def test_sided_with_and_missed():
    key = {"L0001": k_row("fmax_mhz", {"fmax_mhz": 500}, "targeted", stratum="both-differ", second={"fmax_mhz": 450}),
           "L0002": k_row("key_bits", {"key_bits": 80}, "targeted", stratum="one-null", second={"key_bits": None}),
           "L0003": k_row("power_uw", {"power_uw": None}, "targeted", stratum="one-null", second={"power_uw": 3.0}),
           "L0004": {"kind": "count", "part": "random", "paper_id": "X", "ai": 2},
           "L0005": {"kind": "no-rows", "part": "no-rows", "access": "open", "paper_id": "Y", "ai": 0}}
    ans = {"L0001": "450 MHz", "L0002": "80", "L0003": "1 mW", "L0004": "3", "L0005": "0"}
    rows = audit.score(sheet_of(ans), key, {"population": {s: 0 for s in audit.STRATA}}, 0.01)
    get = {(r["metric"], r["part"], r["field"], r["note"]): r for r in rows}
    assert get[("sided_with", "disagreement", "*all", "first")]["k"] == 1     # key_bits
    assert get[("sided_with", "disagreement", "*all", "second")]["k"] == 1    # fmax
    assert get[("sided_with", "disagreement", "*all", "neither")]["k"] == 1   # power: 1000 µW
    m = get[("missed_implementation_rate", "random", "implementations", "1 papers; AI rows 2")]
    assert (m["n"], m["k"]) == (3, 1)


def test_score_refuses_incomplete_sheet():
    key = {"L0001": k_row("fmax_mhz", {"fmax_mhz": 500})}
    with pytest.raises(ValueError, match="1 blank"):
        audit.score(sheet_of({"L0001": ""}), key, {"population": {}}, 0.01)
    with pytest.raises(ValueError, match="unreadable"):
        audit.score(sheet_of({"L0001": "fast"}), key, {"population": {}}, 0.01)


def test_parsing_units():
    assert audit.parse_number("1.2 Gbps", "throughput_mbps") == 1200
    assert audit.parse_number("3.4 mW", "power_uw") == 3400
    assert audit.parse_number("1,570", "area_ge") == 1570
    assert audit.parse_number("1.57 kGE", "area_ge") == 1570
    assert audit.parse_number("NR", "fmax_mhz") is None
    assert audit.parse_area("613 LUT; 153 FF") == {"luts": 613, "ffs": 153}
    with pytest.raises(ValueError):
        audit.parse_number("3 parsecs", "power_uw")


def test_gate_c3(tmp_path):
    r = tmp_path / "README.md"
    r.write_text("| C3 | Vijay has filled the sheet | scoring | [ ] |\n")
    assert not audit.c3_ticked(r)
    with pytest.raises(SystemExit):
        audit.require_c3(r)
    r.write_text("| C3 | Vijay has filled the sheet | scoring | [x] Jan 1 |\n")
    assert not audit.c3_ticked(r)  # only the "Gate checklist" section counts
    r.write_text("## 10. Gate checklist\n\n| C3 | Vijay has filled the sheet | scoring | [x] Jan 1 |\n")
    assert audit.c3_ticked(r)


def test_gate_c3_two_tables(tmp_path):
    # The real README has a gates table (no Approved column) before the checklist.
    r = tmp_path / "README.md"
    gates = "## 4. Gates\n\n| Gate | Opens when | Unlocks |\n|---|---|---|\n| C3 | filled | scoring |\n\n"
    head = "## 10. Gate checklist\n\n| Gate | Opens when | Unlocks | Approved |\n|---|---|---|---|\n"
    r.write_text(gates + head + "| C3 | filled | scoring | [ ] |\n| C4 | x | y | [x] |\n")
    assert not audit.c3_ticked(r)
    r.write_text(gates + head + "| C3 | filled | scoring | [x] Dec 15 (ticked at Vijay's request) |\n")
    assert audit.c3_ticked(r)
    r.write_text(gates + head + "| C3 | filled | scoring | [ ] [x] later |\n")
    assert not audit.c3_ticked(r)


def test_blank_answers_restores_drawn_sheet(world):
    lines, key, plan = build(world)
    blank = audit.sheet_csv(lines)
    filled = audit.sheet_csv([{**l, "my_value": "NR", "minutes": "1", "note": "x, y"} for l in lines])
    assert filled != blank
    assert audit.blank_answers(filled) == blank
    assert audit.blind_problems(audit.blank_answers(filled), key, world["inputs"]["rows"]) == []


# ----------------------------------------------------------------------------- AC-3


def test_apply_sets_vijays_values_and_logs(world):
    for r in world["inputs"]["rows"]:   # the AI left these yes/no fields empty ("not reported")
        for f in ("speed_grade_reported", "constraints_reported"):
            r[f] = None
            (r.get("provenance") or {}).pop(f, None)
        if r["row_id"].endswith("-r01") and r["primitive_type"] != "ascon":   # stage given on r02 only
            r["result_stage"] = None
            (r.get("provenance") or {}).pop("result_stage", None)
    lines, key, plan = build(world)
    rows = world["inputs"]["rows"]
    ans = {}
    target_rid = plan["random_rows"][0]
    for l in lines:
        k = key[l["line"]]
        r = next((x for x in rows if x["row_id"] == k.get("row_id")), None)
        f = k.get("field")
        if k["kind"] in ("count", "no-rows"):
            ans[l["line"]] = "1"
        elif k["kind"] == "paper":
            ans[l["line"]] = {"speed_grade_reported": "no", "constraints_reported": "yes",
                              "test_vectors_reported": "no", "result_stage": "synthesis"}.get(f, "NR")
        elif f == "cipher":
            ans[l["line"]] = (f"{r['cipher']} | {r['variant']}" if r.get("variant") else r["cipher"])
        elif f == "area":
            ans[l["line"]] = "; ".join(f"{r[a]} {u}" for a, u in (("area_ge", "GE"), ("luts", "LUT"))
                                       if r.get(a) is not None) or "NR"
        elif f == "device":
            ans[l["line"]] = f"{r['node_nm']} nm" if r["platform"] == "asic" else (r.get("device_or_node") or "NR")
        elif f == "fmax_mhz" and r["row_id"] == target_rid:
            ans[l["line"]] = f"{r['fmax_mhz'] * 2} MHz"   # a correction
        elif f == "row":
            ans[l["line"]] = "yes"
        else:
            v = r.get(f)
            ans[l["line"]] = "NR" if v is None else str(v)
    rejected = plan["random_rows"][1]
    first_cipher = next(l["line"] for l in lines if key[l["line"]].get("row_id") == rejected
                        and key[l["line"]]["field"] == "cipher")
    ans[first_cipher] = "NOT-A-ROW"
    sheet = [{**l, "my_value": ans[l["line"]]} for l in lines]
    verified, changes = audit.apply(rows, sheet, key, plan, 0.01, world["text"], world["abs"])
    by = {r["row_id"]: r for r in verified}
    assert len(verified) == len(rows)
    t, ai_fmax = by[target_rid], next(r for r in rows if r["row_id"] == target_rid)["fmax_mhz"]
    assert t["fmax_mhz"] == 2 * ai_fmax and t["ai_value"]["fmax_mhz"] == ai_fmax and t["verified"] is True
    assert t["provenance"]["fmax_mhz"]["from"] == "audit" and t["provenance"]["fmax_mhz"]["sheet_line"]
    assert "audit-corrected" in t["flags"]
    assert "audit-rejected" in by[rejected]["flags"]
    assert any(c["action"] == "corrected" and c["row_id"] == target_rid and c["field"] == "fmax_mhz" for c in changes)
    assert all(by[rid]["verified"] for rid in plan["random_rows"])
    assert not any(r["verified"] for r in verified if r["row_id"] not in plan["random_rows"] + plan["outlier_rows"])
    assert audit.apply_problems(verified, sheet, key, changes, 0.01) == []
    assert not any("schema-invalid" in r["flags"] for r in verified)   # amendment A4 provenance validates
    # AC-3 check catches a row that does not carry Vijay's value, and a correction missing from the log
    broken = [dict(r) for r in verified]
    next(r for r in broken if r["row_id"] == target_rid)["fmax_mhz"] = ai_fmax
    assert audit.apply_problems(broken, sheet, key, changes, 0.01)
    assert audit.apply_problems(verified, sheet, key, [c for c in changes if c["action"] != "corrected"], 0.01)
    # rows.jsonl input is untouched
    assert next(r for r in rows if r["row_id"] == target_rid)["fmax_mhz"] == ai_fmax
    # a yes/no field the AI left empty, answered "no": filled in, not a correction (scored as a match)
    sg_rows = {c["row_id"] for c in changes if c["field"] == "speed_grade_reported"}
    empty = [r["row_id"] for r in rows if r["row_id"] in sg_rows and r.get("speed_grade_reported") is None]
    assert empty
    for rid in empty:
        assert by[rid]["speed_grade_reported"] is False
        assert "speed_grade_reported" not in (by[rid].get("ai_value") or {})
        assert by[rid]["provenance"]["speed_grade_reported"]["from"] == "audit"
        assert [c["action"] for c in changes if c["row_id"] == rid and c["field"] == "speed_grade_reported"] \
            == ["confirmed-filled"]
    # the paper's stage agrees ("synthesis" on r02): filled onto r01, not a correction
    r01 = [c for c in changes if c["field"] == "result_stage" and c["row_id"].endswith("-r01") and c["ai_value"] == "null"]
    assert r01 and all(c["action"] == "confirmed-filled" for c in r01)
    assert all(by[c["row_id"]]["result_stage"] == "synthesis" and "result_stage" not in (by[c["row_id"]].get("ai_value") or {})
               for c in r01)
    # the share of fully checked rows that are real: one unit per row, NOT-A-ROW is the miss
    sc = [x for x in audit.score(sheet, key, plan, 0.01)
          if x["metric"] == "exact_match" and x["part"] == "random" and x["subset"] == "all" and x["field"] == "row"]
    n = len(plan["random_rows"])
    assert len(sc) == 1 and int(sc[0]["n"]) == n and int(sc[0]["k"]) == n - 1
    # "yes" where the AI left it empty is a real correction
    assert any(c["action"] == "corrected" and c["field"] == "constraints_reported" and c["ai_value"] == "null"
               for c in changes)


def test_reference_line_scored_by_title_never_applied():
    k = k_row("reference", {"secondary_of": "Y", "title": "A Lightweight Block Cipher for Tiny Devices"},
              "targeted", stratum="quote-fail")
    u = audit.units_for("L0001", k, "A lightweight block cipher for tiny devices.", 0.01)
    assert u[0]["match"] is True
    assert audit.units_for("L0001", k, "Something else entirely", 0.01)[0]["match"] is False
    cors, _, _ = audit.corrections(sheet_of({"L0001": "Something else entirely"}), {"L0001": k}, 0.01)
    assert cors == [("L0001", "X-r01", "reference", ("REF", False, "Something else entirely"))]


def test_a7_lines_on_reextracted_papers_are_stale(tmp_path, monkeypatch):
    """PRD-04 A7: sheet lines on rows of a re-extracted paper are listed as stale and never applied."""
    from paperc import audit as AU
    f = tmp_path / "a7-ids.txt"
    f.write_text("cAAA\n")
    monkeypatch.setattr(AU, "REEXTRACTED", f)
    key = {"L1": {"kind": "row", "row_id": "cAAA-r01", "field": "cipher"},
           "L2": {"kind": "row", "row_id": "cBBB-r01", "field": "cipher"},
           "L3": {"kind": "paper", "row_ids": ["cAAA-r02", "cAAA-r03"], "field": "tool"}}
    assert AU.reextracted() == {"cAAA"}
    assert AU.stale_lines(key) == [("L1", "cAAA-r01", "cipher"), ("L3", "cAAA-r02", "tool"), ("L3", "cAAA-r03", "tool")]
