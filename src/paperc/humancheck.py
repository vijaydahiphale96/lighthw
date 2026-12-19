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
import io
import json
import random
import sys
from collections import defaultdict
from pathlib import Path

from paperc.analysis_c_tables import _sel, paper_reports, reports, t4_population
from paperc.analyze import REPO, Data, Row, load

SEED = 20261218
SAMPLE = 20
AREA_FIELD = {"kGE": "area_ge", "LUT": "luts", "ALUT": "luts", "slice": "slices", "LE": "les", "ALM": "alms"}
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


# --- scoring (after Vijay has filled both sheets) ------------------------------------------------------

def parse_best(text: str) -> tuple[str, dict | None]:
    """('not-a-row', None) | ('value', {field: number}) | ('unreadable', None). Units as PRD-05's sheet."""
    from paperc.audit import AREA_UNITS, NUM  # noqa: PLC0415
    t = (text or "").strip()
    if t.upper().replace(" ", "-") == "NOT-A-ROW":
        return "not-a-row", None
    m = NUM.match(t)
    unit = (m.group(2) if m else "").strip().lower()
    if not m or unit not in AREA_UNITS:
        return "unreadable", None
    f, scale = AREA_UNITS[unit]
    return "value", {f: float(m.group(1).replace(",", "")) * scale}


def score(base: Path, tol: float = 0.01, rnd: str = "round2") -> dict:
    """Scores both sheets against key.json and writes audit/round2/scores.csv and changes.csv. A best
    value that differs is a correction (Vijay's reading wins, as in PRD-05); NOT-A-ROW rejects the row;
    an equal value confirms it (flag audit-checked)."""
    from paperc.audit import kappa, num_eq, wilson  # noqa: PLC0415
    d = base / "audit" / rnd
    key = json.loads((d / "key.json").read_text())
    sheet = "best-values.csv" if rnd == "round2" else "range-values.csv"
    best = list(csv.DictReader(open(d / sheet, encoding="utf-8-sig", newline="")))
    cp = d / "checklist-coding.csv"
    code = list(csv.DictReader(open(cp, encoding="utf-8-sig", newline=""))) if cp.exists() else []
    changes, out = [], {"match": 0, "differ": 0, "other-unit": 0, "not-a-row": 0, "unreadable": 0}
    for r in best:
        k = key["best"][r["line"]]
        kind, val = parse_best(r["my_value"])
        ch = {"sheet_line": r["line"], "row_id": k["row_id"], "field": k["field"], "ai_value": json.dumps(k["value"]),
              "new_value": "", "action": "", "page": r.get("page", ""), "note": (r.get("note") or "").strip()}
        if kind == "not-a-row":
            out["not-a-row"] += 1
            ch.update(action="rejected", new_value=json.dumps(False))
        elif kind == "unreadable":
            out["unreadable"] += 1
            ch.update(action="not-applied: unreadable", new_value=json.dumps(r["my_value"]))
        elif k["field"] not in val:
            out["other-unit"] += 1
            f, v = next(iter(val.items()))
            ch.update(action=f"not-applied: answer in {f}", new_value=json.dumps(v))
        else:
            v = val[k["field"]]
            v = int(v) if float(v).is_integer() else v
            if num_eq(k["value"], v, tol):
                out["match"] += 1
                ch.update(action="confirmed", new_value=json.dumps(v))
            else:
                out["differ"] += 1
                ch.update(action="corrected", new_value=json.dumps(v))
        changes.append(ch)
    pairs, per = [], defaultdict(lambda: [0, 0])
    yes = defaultdict(lambda: [0, 0])   # N32 (round 2, D5): per item, human yes and dataset yes
    unread = 0
    for r in code:
        k = key["coding"][r["line"]]
        a = (r["my_answer"] or "").strip().lower()
        if a not in ("yes", "no") or k["dataset"] is None:
            unread += 1
            continue
        h, ai = a == "yes", bool(k["dataset"])
        pairs.append((ai, h))
        per[k["item"]][0] += ai == h
        per[k["item"]][1] += 1
        yes[k["item"]][0] += h
        yes[k["item"]][1] += ai
    rows = []
    n_best = len(best) - out["unreadable"]
    rows.append(("best", "all", "agree", out["match"], n_best))
    rows.append(("best", "all", "differ", out["differ"], n_best))
    rows.append(("best", "all", "not-a-row", out["not-a-row"], n_best))
    rows.append(("best", "all", "other-unit", out["other-unit"], n_best))
    ka = sum(1 for ai, h in pairs if ai == h)
    rows.append(("coding", "all", "agree", ka, len(pairs)))
    rows.append(("coding", "all", "dataset-yes-human-no", sum(1 for ai, h in pairs if ai and not h), len(pairs)))
    rows.append(("coding", "all", "dataset-no-human-yes", sum(1 for ai, h in pairs if h and not ai), len(pairs)))
    for item in sorted(per, key=lambda x: (len(x), x)):
        rows.append(("coding", item, "agree", per[item][0], per[item][1]))
    for item in sorted(per, key=lambda x: (len(x), x)):   # N32: appended after the first-fill rows
        rows.append(("coding", item, "human-yes", yes[item][0], per[item][1]))
        rows.append(("coding", item, "dataset-yes", yes[item][1], per[item][1]))
    kap = kappa(pairs)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["sheet", "item", "measure", "k", "n", "pct", "lo", "hi", "kappa"])
    for sh, it, me, k_, n_ in rows:
        lo, hi = wilson(k_, n_) if n_ else (None, None)
        w.writerow([sh, it, me, k_, n_, f"{100 * k_ / n_:.1f}" if n_ else "", f"{100 * lo:.1f}" if n_ else "",
                    f"{100 * hi:.1f}" if n_ else "", f"{kap:.2f}" if (sh, it, me) == ("coding", "all", "agree") and kap is not None else ""])
    (d / "scores.csv").write_text(buf.getvalue())
    cb = io.StringIO()
    cw = csv.DictWriter(cb, ["sheet_line", "row_id", "field", "ai_value", "new_value", "action", "page", "note"],
                        lineterminator="\n")
    cw.writeheader()
    cw.writerows(changes)
    (d / "changes.csv").write_text(cb.getvalue())
    return {"best": out, "coding_pairs": len(pairs), "coding_agree": ka, "coding_unscored": unread,
            "kappa": kap}


# --- round 2 lines Vijay re-read in the replaced copies (PRD-04 A7, Dec 18) --------------------------------

def a7_changes(base: Path, tol: float = 0.01) -> list[dict]:
    """audit/round2/a7-remap.csv maps each round-2 line Vijay re-read in a replaced copy (A7) to the current
    row his note describes. The value is his; equal to the row's value -> confirmed, else corrected.
    Written to audit/round2/changes-a7.csv in the changes.csv format, so the merge treats it alike."""
    from paperc.audit import num_eq  # noqa: PLC0415
    rows = {r["row_id"]: r for r in map(json.loads, (base / "extract" / "rows-verified.jsonl").read_text().splitlines())
            if r}
    out = []
    for m in csv.DictReader(open(base / "audit" / "round2" / "a7-remap.csv", newline="")):
        r = rows.get(m["row_id"])
        if r is None:
            raise SystemExit(f"a7-remap.csv: {m['row_id']} is not a current row")
        old, new = r.get(m["field"]), float(m["human_value"])
        new = int(new) if new.is_integer() else new
        out.append({"sheet_line": m["sheet_line"], "row_id": m["row_id"], "field": m["field"],
                    "ai_value": json.dumps(old), "new_value": json.dumps(new),
                    "action": "confirmed" if num_eq(old, new, tol) else "corrected", "page": "", "note": m["basis"]})
    return out


# --- round 3: the PRINCE paper's unrolled PRESENT/LED values (PRD-09, Dec 18) --------------------------

RANGE_PAPER = "c77547d06"          # the PRINCE design paper, re-extracted under PRD-04 A7
RANGE_EXTRA = ["c77547d06-r33"]    # not flagged, but far from its two neighbours in the same table
RANGE_COLS = ["line", "paper_id", "title", "page", "table_in_paper", "cipher", "cell_library", "position",
              "field", "question", "my_value", "note"]   # locators only: no extracted area is shown
ORD = {1: "1st", 2: "2nd", 3: "3rd"}


def range_sheet(base: Path, out: Path) -> dict:
    """Blind sheet for the PRINCE paper's area values the range rule holds out (over 100,000 GE) plus
    RANGE_EXTRA. A confirmed value gets audit-checked and becomes usable, as PRD-05's did (edit N4)."""
    rows = [json.loads(x) for x in (base / "extract" / "rows-verified.jsonl").read_text().splitlines() if x.strip()]
    mine = [r for r in rows if r["paper_id"] == RANGE_PAPER]
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for r in sorted(mine, key=lambda r: r["row_id"]):
        cq = ((r.get("provenance") or {}).get("cipher") or {}).get("quote") or r.get("cipher") or ""
        groups[(cq, r.get("cell_library") or "")].append(r)
    pick = []
    for (cq, lib), rs in groups.items():
        for i, r in enumerate(rs, 1):
            if "ge-out-of-range" in (r.get("flags") or []) or r["row_id"] in RANGE_EXTRA:
                pick.append((r, cq, lib, f"{ORD.get(i, str(i) + 'th')} of the {len(rs)} entries for this cipher and "
                                         "library, in table order"))
    title = next((p["title"] for p in csv.DictReader(open(base / "screen" / "included-final.csv", newline=""))
                  if p["cand_id"] == RANGE_PAPER), "")
    out.mkdir(parents=True, exist_ok=True)
    lines, key = [], {"best": {}}
    for n, (r, cq, lib, pos) in enumerate(sorted(pick, key=lambda t: t[0]["row_id"]), 1):
        prov = (r.get("provenance") or {}).get("area_ge") or {}
        lid = f"R{n:03d}"
        lines.append({"line": lid, "paper_id": RANGE_PAPER, "title": title, "page": prov.get("page", ""),
                      "table_in_paper": r.get("table_or_figure") or "", "cipher": cq, "cell_library": lib,
                      "position": pos, "field": "area_ge",
                      "question": "Area of this implementation as the paper reports it (GE), or NOT-A-ROW",
                      "my_value": "", "note": ""})
        key["best"][lid] = {"row_id": r["row_id"], "field": "area_ge", "value": r.get("area_ge"), "cell": []}
    with (out / "range-values.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, RANGE_COLS, lineterminator="\n")
        w.writeheader()
        w.writerows(lines)
    kb = json.dumps(key, sort_keys=True, indent=1).encode()
    (out / "key.json").write_bytes(kb)
    plan = {"lines": len(lines), "paper": RANGE_PAPER, "extra": RANGE_EXTRA, "key_sha256": hashlib.sha256(kb).hexdigest(),
            "rule": "Vijay fills range-values.csv (my_value); key.json is not opened before he has filled it."}
    (out / "plan.json").write_text(json.dumps(plan, indent=1, sort_keys=True) + "\n")
    return plan


# --- round 4 (PRD-09 S23, review round 2 D3 and D5b) -------------------------------------------------

REREAD_ROW = "c7833409f-r01"
KEYWORD_SAMPLE = 100
KEYWORD_SEED = 20261218
KW_COLS = ["line", "openalex", "doi", "year", "title", "abstract", "question", "my_answer", "note"]


def round4_sheets(base: Path, out: Path) -> dict:
    """Two blind sheets for Vijay. row-reread.csv: one line, the Wetzels row whose round-2 LUT correction
    left the round function's throughput on it (D3). keyword-sheet.csv: a random sample of the snowball
    records the keyword filter removed, to be screened on title and abstract (D5b). The sheet holds
    publisher abstracts, so it is git-ignored, like screen/check-sheet.csv."""
    from paperc import snowball  # noqa: PLC0415
    out.mkdir(parents=True, exist_ok=True)
    rows = {json.loads(x)["row_id"]: json.loads(x) for x in (base / "extract" / "rows-verified.jsonl").read_text().splitlines() if x.strip()}
    r = rows[REREAD_ROW]
    title = next((p["title"] for p in csv.DictReader(open(base / "screen" / "included-final.csv", newline=""))
                  if p["cand_id"] == r["paper_id"]), "")
    lq = ((r.get("provenance") or {}).get("luts") or {})
    line = {"line": "R4-001", "paper_id": r["paper_id"], "title": title, "page": lq.get("page", ""),
            "table_in_paper": r.get("table_or_figure") or "", "cipher": r.get("cipher") or "", "cell_library": "",
            "position": "the table row whose cells read: " + (lq.get("quote") or ""), "field": "luts",
            "question": "LUTs of the full implementation this table row reports, or NOT-A-ROW if the row is not a "
                        "full implementation", "my_value": "", "note": ""}
    with (out / "row-reread.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, RANGE_COLS, lineterminator="\n")
        w.writeheader()
        w.writerow(line)
    pool = sorted(snowball.keyword_excluded(base / "search" / "raw"), key=lambda x: x["openalex"])
    rng = random.Random(KEYWORD_SEED)
    pick = sorted(rng.sample(pool, min(KEYWORD_SAMPLE, len(pool))), key=lambda x: x["openalex"])
    q = ("Would this record pass title-and-abstract screening under the protocol's inclusion rules? "
         "include / exclude / maybe")
    with (out / "keyword-sheet.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, KW_COLS, lineterminator="\n")
        w.writeheader()
        for i, x in enumerate(pick, 1):
            w.writerow({"line": f"K{i:03d}", "openalex": x["openalex"], "doi": x.get("doi") or "",
                        "year": x.get("year") or "", "title": x["title"], "abstract": (x.get("abstract") or "")[:1500],
                        "question": q, "my_answer": "", "note": ""})
    key = {"reread": {"R4-001": {"row_id": REREAD_ROW, "field": "luts", "value": r.get("luts")}}}
    kb = json.dumps(key, sort_keys=True, indent=1).encode()
    (out / "key.json").write_bytes(kb)
    plan = {"reread_lines": 1, "keyword_pool": len(pool), "keyword_sample": len(pick), "seed": KEYWORD_SEED,
            "key_sha256": hashlib.sha256(kb).hexdigest(),
            "sample_openalex": [x["openalex"] for x in pick],
            "rule": "Vijay fills row-reread.csv (my_value) and keyword-sheet.csv (my_answer); the assistant never "
                    "fills or suggests an answer and does not open key.json before both are filled."}
    (out / "plan.json").write_text(json.dumps(plan, indent=1, sort_keys=True) + "\n")
    return plan


def score_round4(base: Path) -> dict:
    """Score the round-4 sheets once Vijay has filled both (PRD-09 S23). row-reread.csv becomes a change
    line in audit/round4/changes.csv, merged at load like rounds 2 and 3 (tag audit4); keyword-sheet.csv
    becomes counts in audit/round4/scores.csv (include, maybe, exclude, with Wilson intervals)."""
    from paperc.audit import num_eq, wilson  # noqa: PLC0415
    d = base / "audit" / "round4"
    key = json.loads((d / "key.json").read_text())
    rr = list(csv.DictReader(open(d / "row-reread.csv", encoding="utf-8-sig", newline="")))
    kw = list(csv.DictReader(open(d / "keyword-sheet.csv", encoding="utf-8-sig", newline="")))
    blank = [r["line"] for r in rr if not (r.get("my_value") or "").strip()] + \
            [r["line"] for r in kw if (r.get("my_answer") or "").strip().lower() not in ("include", "exclude", "maybe")]
    if blank:
        raise ValueError(f"round 4 not complete or unreadable: {blank[:5]}")
    # the value the row holds when this line is merged: after round 2's correction of the same field, if any
    r2 = {(c["row_id"], c["field"]): c for c in csv.DictReader(open(base / "audit" / "round2" / "changes.csv", newline=""))
          if c["action"] == "corrected"}
    changes = []
    for r in rr:
        k = key["reread"][r["line"]]
        cur = k["value"]
        c2 = r2.get((k["row_id"], k["field"]))
        if c2:
            cur = json.loads(c2["new_value"])
        ans = r["my_value"].strip()
        ch = {"sheet_line": r["line"], "row_id": k["row_id"], "field": k["field"], "ai_value": json.dumps(cur),
              "page": r.get("page") or "", "note": r.get("note") or ""}
        if ans.upper() == "NOT-A-ROW":
            ch.update(action="rejected", new_value=json.dumps(False))
        else:
            v = float(ans.replace(",", ""))
            v = int(v) if v.is_integer() else v
            ch.update(action="confirmed" if num_eq(cur, v, 0.0) else "corrected", new_value=json.dumps(v))
        changes.append(ch)
    with (d / "changes.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, ["sheet_line", "row_id", "field", "ai_value", "new_value", "action", "page", "note"],
                           lineterminator="\n")
        w.writeheader()
        w.writerows(changes)
    n = len(kw)
    rows = [("keyword", "all", a, sum(1 for r in kw if r["my_answer"].strip().lower() == a), n)
            for a in ("include", "maybe", "exclude")]
    plan = json.loads((d / "plan.json").read_text())
    rows.append(("keyword", "all", "pool", plan["keyword_pool"], plan["keyword_pool"]))
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["sheet", "item", "measure", "k", "n", "pct", "lo", "hi"])
    for sh, it, me, k_, n_ in rows:
        lo, hi = wilson(k_, n_) if n_ else (None, None)
        w.writerow([sh, it, me, k_, n_, f"{100 * k_ / n_:.1f}" if n_ else "", f"{100 * lo:.1f}" if n_ else "",
                    f"{100 * hi:.1f}" if n_ else ""])
    (d / "scores.csv").write_text(buf.getvalue())
    return {"changes": [(c["row_id"], c["action"]) for c in changes], "keyword": {me: k_ for _, _, me, k_, _ in rows}}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="paperc.humancheck")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sheets")
    s.add_argument("--base", type=Path, default=REPO)
    s.add_argument("--out", type=Path, default=None)
    s = sub.add_parser("score")
    s.add_argument("--base", type=Path, default=REPO)
    s.add_argument("--round", default="round2", choices=("round2", "round3", "round4"))
    s = sub.add_parser("range-sheet")
    s.add_argument("--base", type=Path, default=REPO)
    s = sub.add_parser("round4-sheets")
    s.add_argument("--base", type=Path, default=REPO)
    a = ap.parse_args(argv)
    if a.cmd == "round4-sheets":
        plan = round4_sheets(a.base, a.base / "audit" / "round4")
        print(f"humancheck: 1 re-read line and {plan['keyword_sample']} of {plan['keyword_pool']} keyword-removed records "
              f"-> audit/round4/; key.json not to be opened")
        return 0
    if a.cmd == "range-sheet":
        plan = range_sheet(a.base, a.base / "audit" / "round3")
        print(f"humancheck: {plan['lines']} range-check lines -> audit/round3/range-values.csv; key.json not to be opened")
        return 0
    if a.cmd == "score" and a.round == "round4":
        print(json.dumps(score_round4(a.base), indent=1))
        return 0
    if a.cmd == "score":
        print(json.dumps(score(a.base, rnd=a.round), indent=1, default=str))
        if a.round == "round2" and (a.base / "audit" / "round2" / "a7-remap.csv").exists():
            ch = a7_changes(a.base)
            with (a.base / "audit" / "round2" / "changes-a7.csv").open("w", newline="") as fh:
                w = csv.DictWriter(fh, ["sheet_line", "row_id", "field", "ai_value", "new_value", "action", "page", "note"],
                                   lineterminator="\n")
                w.writeheader()
                w.writerows(ch)
            print(f"a7 re-read lines: {len(ch)} -> audit/round2/changes-a7.csv "
                  f"({sum(c['action'] == 'confirmed' for c in ch)} confirmed)")
        return 0
    plan = sheets(load(a.base), a.out or a.base / "audit" / "round2")
    print(f"humancheck: {plan['best_lines']} best-value lines, {plan['coding_lines']} coding lines "
          f"({plan['sample_papers']} of {plan['population_papers']} papers) -> audit/round2/; key.json not to be opened")
    return 0


if __name__ == "__main__":
    sys.exit(main())
