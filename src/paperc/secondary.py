"""PRD-04 FR-2, edit F5: papers found only through other papers' comparison tables.

    python -m paperc.secondary candidates     net (OPENALEX_API_KEY only): new cited papers, their metadata and
                                              abstracts; PRD-03's automatic filter; earlier decisions reused
    python -m paperc.secondary screen         net with the key (PAID, Vijay's OK): screen-v1 on the ones that
                                              pass the filter, same runner and guards as PRD-03
    python -m paperc.secondary sheet          tool: screen/secondary-check-sheet.csv (git-ignored) for Vijay
    python -m paperc.secondary import         tool: Vijay's sheet -> screen/secondary-decisions.csv

A cited paper that matched no included paper (`extract/resolve.jsonl`, OpenAlex hit) is new. If PRD-03
already screened it (it is in `search/candidates.csv`), its stage-1 decision stands. Otherwise it is
screened like a snowball record (PRD-03 FR-7): the logged automatic filter first, then the frozen
`screen-v1` prompt, then every include or maybe goes on Vijay's check sheet. One round only: secondary
rows inside these new papers are not chased (PRD-04 `extract.build`).
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

from paperc import extract as X
from paperc import screen as SC
from paperc import search as S
from paperc import snowball as SB
from paperc.candidates import primitive_type
from paperc.refs import openalex_abstract

ROOT = Path(__file__).resolve().parents[2]
CANDS = ROOT / "screen" / "secondary-candidates.csv"
IDS = ROOT / "screen" / "secondary-ids.txt"
SHEET = ROOT / "screen" / "secondary-check-sheet.csv"
MANIFEST = ROOT / "screen" / "secondary-check-manifest.json"
DECISIONS = X.SEC_DECISIONS
STAGE1 = ROOT / "screen" / "stage1.csv"
PRIOR = ROOT / "search" / "candidates.csv"
ABSTRACTS = ROOT / "search" / "abstracts"

CAND_COLS = ["cand_id", "doi", "arxiv", "eprint", "openalex", "title", "year", "venue", "sources", "design_paper",
             "auto_filter", "prior_cand_id", "prior_decision", "cited_by"]
DEC_COLS = ["paper_id", "cand_id", "doi", "arxiv", "eprint", "openalex", "title", "year", "venue", "primitive_type",
            "stage1_decision_by", "sources", "design_paper", "ai_decision", "my_decision", "my_reason", "final"]


def candidates() -> list[dict]:
    from paperc import net
    included = {p["cand_id"] for p in X.read_csv(X.INCLUDED)}
    prior = {p["cand_id"]: p for p in X.read_csv(PRIOR)}
    by_doi = {p["doi"].lower(): p["cand_id"] for p in prior.values() if p.get("doi")}
    stage1 = {r["cand_id"]: r for r in X.read_csv(STAGE1)}
    groups = SB.loose_groups()
    seen: dict[str, dict] = {}
    cited_by: dict[str, set] = {}
    for rec in X.read_jsonl(X.RESOLVE):
        if rec.get("matcher") != X.MATCHER or rec.get("paper_id") or not rec.get("openalex"):
            continue
        cid = X.new_cand_id(rec)
        cited_by.setdefault(cid, set())
        if cid in seen or cid in included:
            continue
        r = net.get(f"https://api.openalex.org/works/{rec['openalex']}",
                    params={"select": "id,doi,title,publication_year,primary_location,ids,abstract_inverted_index"})
        w = r.json() if r else {}
        doi = (w.get("doi") or "").replace("https://doi.org/", "")
        ids = w.get("ids") or {}
        ab = openalex_abstract(w)
        row = {"cand_id": cid, "doi": doi, "arxiv": "", "eprint": "", "openalex": rec["openalex"],
               "title": w.get("title") or rec.get("title") or "", "year": w.get("publication_year") or "",
               "venue": ((w.get("primary_location") or {}).get("source") or {}).get("display_name") or "",
               "sources": "snowball:secondary-citation", "design_paper": ""}
        pc = prior.get(cid) or (prior.get(by_doi.get(doi.lower())) if doi else None)
        if pc:   # already screened in PRD-03: that decision stands
            row.update(prior_cand_id=pc["cand_id"], prior_decision=(stage1.get(pc["cand_id"]) or {}).get("final", ""))
        else:
            row["auto_filter"] = SB.passes({"title": row["title"], "abstract": ab, "year": row["year"] or None},
                                           groups) or "pass"
            if ab:
                ABSTRACTS.mkdir(parents=True, exist_ok=True)
                (ABSTRACTS / f"{cid}.txt").write_text(ab)
        seen[cid] = row
    res = {e["ref_key"]: e for e in X.read_jsonl(X.RESOLVE) if e.get("matcher") == X.MATCHER}
    _, _, psha = X.load_prompt(X.PROMPT)
    for pid, call in X.latest(X.CALLS, "extract", psha).items():
        for r in X.paper_rows(pid, call):
            k = X.ref_key(r.get("_cites"))
            rec = res.get(k) if k else None
            if rec and rec.get("openalex") and not rec.get("paper_id"):
                cid = X.new_cand_id(rec)
                if cid in seen:
                    cited_by.setdefault(cid, set()).add(pid)
    out = []
    for cid, row in sorted(seen.items()):
        row["cited_by"] = ";".join(sorted(cited_by.get(cid, ())))
        out.append(row)
    X.write_csv(CANDS, out, CAND_COLS)
    return out


def to_screen(rows: list[dict]) -> list[str]:
    return [r["cand_id"] for r in rows if r.get("auto_filter") == "pass"]


def sheet(rows: list[dict]) -> tuple[list[dict], dict]:
    decs = {d["cand_id"]: d for d in SC.decisions()}
    ids = [r["cand_id"] for r in rows if r.get("auto_filter") == "pass"]
    missing = [i for i in ids if i not in decs]
    if missing:
        raise SystemExit(f"{len(missing)} new papers not screened yet (e.g. {missing[:3]})")
    on = sorted(i for i in ids if decs[i]["decision"] in ("include", "maybe"))
    by = {r["cand_id"]: r for r in rows}
    out = [{"row": n, "cand_id": c, "title": by[c]["title"], "year": by[c]["year"], "venue": by[c]["venue"],
            "link": SC.link(by[c]), "abstract": SC.abstract_of(c, ABSTRACTS), "my_decision": "", "my_reason": ""}
           for n, c in enumerate(on, 1)]
    man = {"date": X.now(), "rows": len(out), "sheet_order": on,
           "instructions": "my_decision: include or exclude for every row (if unsure, include)."}
    return out, man


def import_sheet(rows: list[dict]) -> list[dict]:
    decs = {d["cand_id"]: d for d in SC.decisions()}
    mine = {}
    if MANIFEST.exists():
        man = json.loads(MANIFEST.read_text())
        mine = {m["cand_id"]: m for m in SC.import_sheet(SHEET, man)} if man["rows"] else {}
    _, qs = S.load()
    out = []
    for r in rows:
        cid = r["cand_id"]
        if r.get("prior_cand_id"):
            final = r.get("prior_decision") or "exclude"
            ai, m = "", ""
        elif r.get("auto_filter") != "pass":
            final, ai, m = "exclude", "", ""
        else:
            ai = decs[cid]["decision"]
            m = (mine.get(cid) or {}).get("my_decision", "")
            final = m or ("exclude" if ai == "exclude" else "")
            if not final:
                raise SystemExit(f"{cid}: on the sheet but not decided")
        ab = SC.abstract_of(cid, ABSTRACTS)
        out.append({**r, "paper_id": cid, "ai_decision": ai, "my_decision": m,
                    "my_reason": (mine.get(cid) or {}).get("my_reason", ""), "final": final,
                    "stage1_decision_by": "vijay" if m else ("ai" if ai else ("prior" if r.get("prior_cand_id") else "auto-filter")),
                    "primitive_type": primitive_type(r["title"] + " " + ab, qs)})
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="paperc.secondary")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for c in ("candidates", "screen", "sheet", "import"):
        sub.add_parser(c)
    a = ap.parse_args(argv)
    if a.cmd == "candidates":
        rows = candidates()
        print(json.dumps({"new": len(rows), "prior": sum(1 for r in rows if r.get("prior_cand_id")),
                          "auto_excluded": sum(1 for r in rows if r.get("auto_filter") not in ("pass", None, "")),
                          "to_screen": len(to_screen(rows))}, indent=1))
        return 0
    rows = X.read_csv(CANDS)
    if a.cmd == "screen":
        import os
        from paperc.openrouter import OpenRouter
        ids = to_screen(rows)
        cands = {r["cand_id"]: r for r in rows}
        s = SC.Runner("secondary", OpenRouter(api_key=os.environ.get("OPENROUTER_API_KEY"))).run(ids, cands, ABSTRACTS)
        print(json.dumps(s, indent=1))
        return 0 if not s["stopped"] else 3
    if a.cmd == "sheet":
        if SHEET.exists() and any((r.get("my_decision") or "").strip() for r in SC.read_sheet(SHEET)):
            raise SystemExit(f"{SHEET} has Vijay's decisions; not overwritten")
        out, man = sheet(rows)
        X.write_csv(SHEET, out, SC.SHEET_COLS)
        MANIFEST.write_text(json.dumps(man, indent=1) + "\n")
        print(f"{len(out)} rows -> {SHEET} (git-ignored; Vijay fills my_decision)")
        return 0
    out = import_sheet(rows)
    X.write_csv(DECISIONS, out, DEC_COLS)
    print(f"{sum(r['final'] == 'include' for r in out)} of {len(out)} new papers included -> {DECISIONS}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
