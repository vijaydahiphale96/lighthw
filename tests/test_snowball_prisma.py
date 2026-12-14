"""PRD-03 FR-7 (edit P6 automatic filter) and FR-8 / AC-4 (edit P9 two-column PRISMA arithmetic)."""

from __future__ import annotations

import csv
import json

from paperc import prisma as P
from paperc import snowball as SB

G = SB.loose_groups()


def test_snowball_filter():
    ok = {"year": 2019, "title": "A compact GIFT block cipher on FPGA", "abstract": ""}
    assert SB.passes(ok, G) is None
    assert SB.passes({**ok, "year": 2009}, G) == "out-of-years"
    assert SB.passes({**ok, "title": "Deep learning for crop yield"}, G) == "no-keyword-match"
    assert SB.passes({"year": 2020, "title": "Ascon hardware API cores", "abstract": None}, G) is None


def _write(path, rows, cols):
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)


def test_prisma_columns_add_up(tmp_path):
    search, screen = tmp_path / "search", tmp_path / "screen"
    search.mkdir(), screen.mkdir()
    cands = [{"cand_id": "a", "sources": "openalex:q1;arxiv:q1"}, {"cand_id": "b", "sources": "eprint:q2"},
             {"cand_id": "c", "sources": "design-paper:PRESENT"}, {"cand_id": "d", "sources": "snowball:a:backward"},
             {"cand_id": "e", "sources": "openalex:q2;design-paper:GIFT"}]
    _write(search / "candidates.csv", cands, ["cand_id", "sources"])
    (search / "identified.json").write_text(json.dumps({"records_by_source": {
        "openalex": 3, "arxiv": 1, "eprint": 1, "design-paper": 2, "snowball": 1}}))
    (search / "snowball.json").write_text(json.dumps({"identified": 6, "automation_excluded":
                                                      {"out-of-years": 2, "no-keyword-match": 1}}))
    _write(screen / "decisions.csv", [
        {"cand_id": "a", "decision": "include", "reason_code": "in-scope"},
        {"cand_id": "b", "decision": "exclude", "reason_code": "software-only"},
        {"cand_id": "c", "decision": "maybe", "reason_code": "unclear"},
        {"cand_id": "d", "decision": "exclude", "reason_code": "no-implementation"},
        {"cand_id": "e", "decision": "include", "reason_code": "in-scope"}], ["cand_id", "decision", "reason_code"])
    p = P.build(search, screen)
    assert P.check(p) == []
    d, o = p["databases"], p["other_methods"]
    assert d["identified_total"] == 5 and d["screened"] == 3 and d["duplicates_removed"] == 2
    assert o["identified_total"] == 8 and o["screened"] == 2 and o["duplicates_removed"] == 3
    assert o["maybe_pending_total"] == 1 and p["included_total"] == 2
    _write(screen / "stage1.csv", [{"cand_id": k, "final": f, "final_reason": r} for k, f, r in
                                   [("a", "include", "in-scope"), ("b", "exclude", "software-only"),
                                    ("c", "exclude", "vijay-check"), ("d", "exclude", "no-implementation"),
                                    ("e", "include", "in-scope")]], ["cand_id", "final", "final_reason"])
    p = P.build(search, screen)
    assert P.check(p) == [] and p["other_methods"]["excluded"]["vijay-check"] == 1
    (screen / "stage1.csv").unlink()
    _write(screen / "decisions.csv", [{"cand_id": "a", "decision": "include", "reason_code": "in-scope"}],
           ["cand_id", "decision", "reason_code"])
    assert any("no decision" in e for e in P.check(P.build(search, screen)))
