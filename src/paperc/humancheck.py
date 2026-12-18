"""PRD-09 edit S17 (Vijay, Dec 18): blind sheets for two human checks the review asked for.

    python -m paperc.humancheck sheets     (tool mode)   writes audit/round2/

1. best-values.csv: every row that gives the best (smallest) area of a main-text cell (T2-main,
   T3-main, T7-main, T2-protected, T3-protected): the paper, page and table the value came from, and
   the field to read. The checker writes the value as the paper reports it, or NOT-A-ROW.
2. checklist-coding.csv: a seeded random sample of full-text papers from the T4 population (PRD-07
   edit N5), one line per checklist item that applies; the checker answers yes or no from the paper.

Neither sheet holds or hints at an extracted value or the dataset's own answer (AGENTS section 4:
the assistant never fills, suggests or previews a value). The dataset's values go to key.json,
which nobody opens before the sheets are filled; scoring is a later step, after Vijay fills them.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
import sys
from collections import defaultdict
from pathlib import Path

from paperc.analysis_c_tables import _sel, paper_reports, reports, t4_population
from paperc.analyze import REPO, Data, Row, load

SEED = 20261218
SAMPLE = 20
AREA_FIELD = {"kGE": "area_ge", "LUT": "luts", "slice": "slices", "LE": "les", "ALM": "alms"}
BEST_COLS = ["line", "paper_id", "title", "page", "table", "table_in_paper", "cipher", "platform", "field",
             "question", "my_value", "note"]   # locators only: no extracted value is shown
CODE_COLS = ["line", "paper_id", "title", "item", "question", "my_answer", "page", "note"]


def cells(data: Data) -> list[tuple[str, tuple, list[Row]]]:
    """The cells of the main-text tables, with the same row selection and keys as PRD-07."""
    out = []
    groups = [
        ("T2-main", _sel(data, "asic", "block-cipher", False, secondary=False), lambda r: (r.cipher, r.where)),
        ("T3-main", _sel(data, "fpga", "block-cipher", False, secondary=False), lambda r: (r.cipher, r.where, r.area_unit)),
        ("T7-main", _sel(data, None, "ascon", False, secondary=False),
         lambda r: (r.variant, r.platform, r.where, r.area_unit)),
        ("T2-protected", _sel(data, "asic", "block-cipher", True), lambda r: (r.cipher, r.where, r.prot)),
        ("T3-protected", _sel(data, "fpga", "block-cipher", True), lambda r: (r.cipher, r.where, r.area_unit, r.prot)),
    ]
    for name, rows, keyf in groups:
        by: dict[tuple, list[Row]] = defaultdict(list)
        for r in rows:
            by[keyf(r)].append(r)
        for k in sorted(by, key=str):
            v = by[k]
            if name.endswith("-main") and len(v) < 3:
                continue          # the main cuts leave out cells with one or two rows (N18)
            out.append((name, k, v))
    return out


def best_rows(rows: list[Row]) -> list[Row]:
    vals = [r.area for r in rows if r.area is not None]
    if not vals:
        return []
    m = min(vals)
    return sorted((r for r in rows if r.area == m), key=lambda r: r.row_id)


def sheets(data: Data, out: Path) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    key: dict = {"best": {}, "coding": {}}
    lines, seen = [], set()
    for tname, cell, rows in cells(data):
        for r in best_rows(rows):
            if r.row_id in seen:
                continue
            seen.add(r.row_id)
            fld = AREA_FIELD.get(r.area_unit or "", "area")
            prov = (r.raw.get("provenance") or {}).get(fld) or {}
            lid = f"B{len(lines) + 1:03d}"
            lines.append({"line": lid, "paper_id": r.paper_id, "title": data.papers.get(r.paper_id, {}).get("title", ""),
                          "page": prov.get("page", r.raw.get("page") or ""), "table": tname,
                          "table_in_paper": r.raw.get("table_or_figure") or "", "cipher": r.label,
                          "platform": r.platform, "field": fld,
                          "question": f"Area of this implementation as the paper reports it ({fld}, with its unit), "
                                      "or NOT-A-ROW if the paper reports no such implementation",
                          "my_value": "", "note": ""})
            key["best"][lid] = {"row_id": r.row_id, "field": fld, "value": r.raw.get(fld), "cell": [tname, *map(str, cell)]}
    with (out / "best-values.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, BEST_COLS, lineterminator="\n")
        w.writeheader()
        w.writerows(lines)
    # checklist coding sample
    _, by = t4_population(data)
    items = data.checklist["draft_items"]
    rng = random.Random(SEED)
    sample = sorted(rng.sample(sorted(by), min(SAMPLE, len(by))))
    code = []
    for pid in sample:
        prs = by[pid]
        for iid, it in items.items():
            if all(reports(r, it) is None for r in prs):
                continue          # Ascon-only item on a block-cipher paper
            lid = f"C{len(code) + 1:03d}"
            code.append({"line": lid, "paper_id": pid, "title": data.papers.get(pid, {}).get("title", ""),
                         "item": iid, "question": f"Does the paper report: {it['short']}? (yes or no; for at "
                                                  "least one of its own implementations)",
                         "my_answer": "", "page": "", "note": ""})
            key["coding"][lid] = {"paper_id": pid, "item": iid, "dataset": paper_reports(prs, [it])}
    with (out / "checklist-coding.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, CODE_COLS, lineterminator="\n")
        w.writeheader()
        w.writerows(code)
    kb = json.dumps(key, sort_keys=True, indent=1).encode()
    (out / "key.json").write_bytes(kb)
    plan = {"seed": SEED, "sample_papers": len(sample), "population_papers": len(by), "best_lines": len(lines),
            "coding_lines": len(code), "key_sha256": hashlib.sha256(kb).hexdigest(),
            "rule": "Vijay fills best-values.csv (my_value) and checklist-coding.csv (my_answer); key.json is "
                    "not opened before both are filled (PRD-09 edit S17)."}
    (out / "plan.json").write_text(json.dumps(plan, indent=1, sort_keys=True) + "\n")
    return plan


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="paperc.humancheck")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sheets")
    s.add_argument("--base", type=Path, default=REPO)
    s.add_argument("--out", type=Path, default=None)
    a = ap.parse_args(argv)
    plan = sheets(load(a.base), a.out or a.base / "audit" / "round2")
    print(f"humancheck: {plan['best_lines']} best-value lines, {plan['coding_lines']} coding lines "
          f"({plan['sample_papers']} of {plan['population_papers']} papers) -> audit/round2/; key.json not to be opened")
    return 0


if __name__ == "__main__":
    sys.exit(main())
