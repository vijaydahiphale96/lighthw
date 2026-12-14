"""PRD-03 FR-1 – FR-3, FR-9: design papers, deduplication, abstracts and primitive type.

    python -m paperc.candidates fetch-extra --raw search/raw              net mode, no key
    python -m paperc.candidates build --raw search/raw --out search       tool mode

`fetch-extra` (after `paperc.search fetch`) caches, under `raw/`:
- `design/<n>.json`: the OpenAlex record of each design paper in `protocol/design-papers.csv`
  (FR-1, PRD-02 FR-3c), and `design-lookup/`: the title lookups of edit P3 (PRESENT, CLEFIA, LiCi-2,
  from `search/design-lookups.yaml`). A lookup title is only a search string; a fetched record
  counts only if its title is at least 0.9 similar (`LOOKUP_SIM`).
- `crossref/<doi>.json`: Crossref records for DOIs with no OpenAlex, arXiv or ePrint abstract
  (FR-3, edit P4: OpenAlex, then arXiv or ePrint, then Crossref).

`build` reads only the cache (no network) and writes:
- `candidates.csv` (FR-2), `near-duplicates.csv` (edit P5), `abstracts/<cand_id>.txt` (FR-3,
  git-ignored), `design-papers-report.csv` (AC-3), `identified.json` (PRISMA identification counts),
  `raw/records.jsonl` (every parsed record, git-ignored) and `raw-manifest.csv` (SHA-256 per raw file).

Deduplication (FR-2, edit P5): records are joined by DOI, arXiv ID, ePrint ID or OpenAlex ID, then by
equal normalized title with years at most 1 apart (titles of 4+ words). The published version
(a DOI that isn't arXiv's) is kept as the candidate's main record; the other IDs stay on the row.
Pairs of candidates whose titles are at least 0.9 similar but not equal are listed, never merged.
`cand_id` is `c` + 8 hex digits of SHA-1 of the main identifier, so a rerun keeps the IDs.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import html
import json
import re
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path
from urllib.parse import quote

import yaml

from paperc import search as S
from paperc.refs import norm, openalex_abstract, sim

ROOT = Path(__file__).resolve().parents[2]
DESIGN_CSV = ROOT / "protocol" / "design-papers.csv"
LOOKUPS = ROOT / "search" / "design-lookups.yaml"
LOOKUP_SIM = 0.9
NEAR_SIM = 0.9
MIN_TITLE_WORDS = 4
OA = "https://api.openalex.org/works"
EPRINT_VENUE = "IACR Cryptology ePrint Archive"

CAND_COLS = ["cand_id", "doi", "arxiv", "eprint", "openalex", "title", "year", "venue", "type",
             "abstract_source", "sources", "design_paper", "other_versions", "primitive_type"]


# ----------------------------------------------------------------------------- identifiers

def norm_doi(d: str | None) -> str | None:
    if not d:
        return None
    d = re.sub(r"^https?://(dx\.)?doi\.org/", "", d.strip(), flags=re.I).lower()
    return d or None


def norm_arxiv(a: str | None) -> str | None:
    if not a:
        return None
    a = re.sub(r"^(https?://arxiv\.org/(abs|pdf)/|arxiv:)", "", a.strip(), flags=re.I)
    a = re.sub(r"v\d+$", "", a.removesuffix(".pdf"))
    return a or None


def norm_eprint(e: str | None) -> str | None:
    m = re.search(r"(\d{4})/(\d+)", e or "")
    return f"{m.group(1)}/{int(m.group(2)):03d}" if m else None


def split_doi(doi: str | None) -> tuple[str | None, str | None]:
    """(published DOI, arXiv ID): arXiv's own DOIs (10.48550/arxiv.X) are not a published version."""
    doi = norm_doi(doi)
    if doi and doi.startswith("10.48550/arxiv."):
        return None, norm_arxiv(doi.removeprefix("10.48550/arxiv."))
    return doi, None


# ----------------------------------------------------------------------------- parsing raw responses

def rec_from_openalex(w: dict, source: str, via: str) -> dict:
    doi, arxiv = split_doi(w.get("doi"))
    eprint = None
    for loc in (w.get("locations") or []):
        for u in (loc.get("landing_page_url"), loc.get("pdf_url")):
            if not u:
                continue
            if "eprint.iacr.org" in u:
                eprint = eprint or norm_eprint(u)
            m = re.search(r"arxiv\.org/(?:abs|pdf)/([^\s?#]+)", u)
            if m:
                arxiv = arxiv or norm_arxiv(m.group(1))
    venue = (((w.get("primary_location") or {}).get("source") or {}).get("display_name")) or ""
    ab = openalex_abstract(w)
    return {"source": source, "via": [via], "openalex": (w.get("id") or "").rsplit("/", 1)[-1] or None,
            "doi": doi, "arxiv": arxiv, "eprint": eprint,
            "title": " ".join((w.get("title") or w.get("display_name") or "").split()),
            "year": w.get("publication_year"), "venue": venue, "type": w.get("type") or "",
            "language": w.get("language"), "abstract": ab, "abstract_source": "openalex" if ab else "",
            "referenced_works": [r.rsplit("/", 1)[-1] for r in (w.get("referenced_works") or [])]}


_ATOM = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}


def recs_from_arxiv(xml: str, via: str) -> list[dict]:
    out = []
    for e in ET.fromstring(xml).findall("a:entry", _ATOM):
        aid = norm_arxiv(e.findtext("a:id", "", _ATOM))
        doi, _ = split_doi(e.findtext("arxiv:doi", None, _ATOM))
        ab = " ".join((e.findtext("a:summary", "", _ATOM)).split())
        pub = e.findtext("a:published", "", _ATOM)
        out.append({"source": "arxiv", "via": [via], "openalex": None, "doi": doi, "arxiv": aid, "eprint": None,
                    "title": " ".join(e.findtext("a:title", "", _ATOM).split()),
                    "year": int(pub[:4]) if pub[:4].isdigit() else None,
                    "venue": e.findtext("arxiv:journal_ref", "", _ATOM) or "arXiv", "type": "preprint",
                    "language": None, "abstract": ab, "abstract_source": "arxiv" if ab else "",
                    "referenced_works": []})
    return out


def rec_from_eprint(r: dict, via: str) -> dict:
    ab = " ".join(r["abstract"].split())
    return {"source": "eprint", "via": [via], "openalex": None, "doi": None, "arxiv": None,
            "eprint": norm_eprint(r["id"]), "title": " ".join(r["title"].split()), "year": r["year"],
            "venue": EPRINT_VENUE, "type": "preprint", "language": None, "abstract": ab,
            "abstract_source": "eprint" if ab else "", "referenced_works": []}


def crossref_abstract(raw: Path, doi: str) -> str:
    f = raw / "crossref" / (quote(doi, safe="") + ".json")
    if not f.exists():
        return ""
    msg = json.loads(f.read_text()).get("message") or {}
    ab = re.sub(r"<[^>]+>", " ", msg.get("abstract") or "")
    ab = re.sub(r"^\s*(Abstract|ABSTRACT)\b[.:]?", "", " ".join(html.unescape(ab).split()))
    return ab.strip()


def load_records(raw: Path) -> list[dict]:
    """Every record from the cached search responses, one per (source, source ID)."""
    bykey: dict[tuple, dict] = {}

    def add(r):
        sid = r["openalex"] if r["source"] in ("openalex", "design-paper", "snowball") else (r["arxiv"] or r["eprint"])
        k = (r["source"], sid or r["title"])
        if k in bykey:
            bykey[k]["via"] = sorted(set(bykey[k]["via"]) | set(r["via"]))
        else:
            bykey[k] = r

    for f in sorted((raw / "openalex").glob("*-p*.json")):
        qid = f.name.rsplit("-p", 1)[0]
        for w in json.loads(f.read_text()).get("results") or []:
            add(rec_from_openalex(w, "openalex", f"query:{qid}"))
    for f in sorted((raw / "arxiv").glob("*-p*.xml")):
        qid = f.name.rsplit("-p", 1)[0]
        for r in recs_from_arxiv(f.read_text(), f"query:{qid}"):
            add(r)
    oai = raw / "eprint-oai" / "records.json"
    if oai.exists():
        byid = {norm_eprint(r["id"]): r for r in json.loads(oai.read_text())}
        for f in sorted((raw / "eprint").glob("*.json")):
            for eid in json.loads(f.read_text()):
                add(rec_from_eprint(byid[norm_eprint(eid)], f"query:{f.stem}"))
    for f in sorted((raw / "design").glob("*.json")):
        d = json.loads(f.read_text())
        if d.get("work"):
            add(rec_from_openalex(d["work"], "design-paper", f"design:{d['cipher']}"))
    snow = raw / "snowball" / "records.jsonl"
    if snow.exists():
        for line in snow.read_text().splitlines():
            s = json.loads(line)
            add(rec_from_openalex(s["work"], "snowball", s["via"]))
    recs = list(bykey.values())
    for r in recs:      # FR-3, edit P4: Crossref only when no OpenAlex, arXiv or ePrint abstract
        if not r["abstract"] and r["doi"]:
            ab = crossref_abstract(raw, r["doi"])
            if ab:
                r["abstract"], r["abstract_source"] = ab, "crossref"
    return recs


# ----------------------------------------------------------------------------- deduplication

class DSU:
    def __init__(self, n):
        self.p = list(range(n))

    def find(self, i):
        while self.p[i] != i:
            self.p[i] = self.p[self.p[i]]
            i = self.p[i]
        return i

    def union(self, a, b):
        a, b = self.find(a), self.find(b)
        if a != b:
            self.p[max(a, b)] = min(a, b)


def is_published(r: dict) -> bool:
    return bool(r["doi"]) and r["venue"] not in ("", "arXiv", EPRINT_VENUE) and r["type"] != "preprint"


def groups(recs: list[dict]) -> list[list[int]]:
    """FR-2 / edit P5: join by any shared identifier, then by equal title with years <= 1 apart."""
    d = DSU(len(recs))
    seen: dict[str, int] = {}
    for i, r in enumerate(recs):
        for k in (f"doi:{r['doi']}" if r["doi"] else None, f"arxiv:{r['arxiv']}" if r["arxiv"] else None,
                  f"eprint:{r['eprint']}" if r["eprint"] else None,
                  f"oa:{r['openalex']}" if r["openalex"] else None):
            if k:
                if k in seen:
                    d.union(seen[k], i)
                else:
                    seen[k] = i
    bytitle: dict[str, list[int]] = defaultdict(list)
    for i, r in enumerate(recs):
        t = norm(r["title"])
        if len(t.split()) >= MIN_TITLE_WORDS:
            bytitle[t].append(i)
    for idx in bytitle.values():
        idx = sorted(idx, key=lambda i: recs[i]["year"] or 0)
        for a, b in zip(idx, idx[1:]):
            ya, yb = recs[a]["year"], recs[b]["year"]
            if ya and yb and abs(ya - yb) <= 1:
                d.union(a, b)
    out: dict[int, list[int]] = defaultdict(list)
    for i in range(len(recs)):
        out[d.find(i)].append(i)
    return list(out.values())


def main_record(members: list[dict]) -> dict:
    """The published version if there is one (latest year, then DOI), else an OpenAlex record, else any."""
    def rank(r):
        return (is_published(r), r["source"] in ("openalex", "design-paper", "snowball"),
                r["year"] or 0, r["doi"] or "", r["openalex"] or "")
    return max(members, key=rank)


def cand_id_for(main: dict, members: list[dict]) -> str:
    if main["doi"]:
        key = f"doi:{main['doi']}"
    else:
        key = (next((f"arxiv:{m['arxiv']}" for m in sorted(members, key=lambda m: m["arxiv"] or "") if m["arxiv"]), None)
               or next((f"eprint:{m['eprint']}" for m in sorted(members, key=lambda m: m["eprint"] or "") if m["eprint"]), None)
               or next((f"oa:{m['openalex']}" for m in sorted(members, key=lambda m: m["openalex"] or "") if m["openalex"]), None)
               or f"title:{norm(main['title'])}")
    return "c" + hashlib.sha1(key.encode()).hexdigest()[:8]


def pick_abstract(main: dict, members: list[dict]) -> tuple[str, str]:
    """Edit P4: OpenAlex first (the main record's, then any), then arXiv or ePrint, then Crossref."""
    order = {"openalex": 0, "arxiv": 1, "eprint": 1, "crossref": 2}
    cands = [m for m in members if m["abstract"]]
    if not cands:
        return "", ""
    best = min(cands, key=lambda m: (order[m["abstract_source"]], m is not main))
    return best["abstract"], best["abstract_source"]


# ----------------------------------------------------------------------------- primitive type (edit P10)

def primitive_type(text: str, qs: list[S.Query]) -> str:
    hit = {q.id for q in qs if S.local_match(q, text)}
    asc = "ascon" in hit
    bc = any(h.startswith("bc-") or h == "generic-lwbc" for h in hit)
    return "both" if asc and bc else "ascon" if asc else "block-cipher" if bc else "unknown"


# ----------------------------------------------------------------------------- build

def build(recs: list[dict], qs: list[S.Query], design_rows: dict[str, str] | None = None
          ) -> tuple[list[dict], dict[str, str]]:
    """Candidates (one per group) and the map record index -> cand_id."""
    cands, idmap = [], {}
    for g in groups(recs):
        members = [recs[i] for i in g]
        main = main_record(members)
        cid = cand_id_for(main, members)
        ab, ab_src = pick_abstract(main, members)
        firstnn = lambda k: main[k] or next((m[k] for m in members if m[k]), None)  # noqa: E731
        vias = sorted({f"{m['source']}:{v.split(':', 1)[1]}" if v.startswith(("query:", "design:")) else v
                       for m in members for v in m["via"]})
        others = sorted({m["doi"] for m in members if m["doi"] and m["doi"] != main["doi"]})
        designs = sorted({v.split(":", 1)[1] for m in members for v in m["via"] if v.startswith("design:")})
        c = {"cand_id": cid, "doi": main["doi"] or "", "arxiv": firstnn("arxiv") or "",
             "eprint": firstnn("eprint") or "", "openalex": firstnn("openalex") or "",
             "title": main["title"], "year": main["year"] or "", "venue": main["venue"], "type": main["type"],
             "abstract_source": ab_src, "sources": ";".join(vias), "design_paper": ";".join(designs),
             "other_versions": ";".join(others),
             "primitive_type": primitive_type(main["title"] + " " + ab, qs),
             "_abstract": ab, "_members": len(members)}
        cands.append(c)
        for i in g:
            idmap[i] = cid
    seen = defaultdict(list)
    for c in cands:
        seen[c["cand_id"]].append(c)
    clash = [k for k, v in seen.items() if len(v) > 1]
    if clash:
        raise RuntimeError(f"cand_id collision: {clash[:5]}")
    cands.sort(key=lambda c: c["cand_id"])
    return cands, idmap


def near_duplicates(cands: list[dict]) -> list[dict]:
    """Edit P5: candidate pairs with title similarity >= 0.9 but different normalized titles."""
    toks = {c["cand_id"]: set(norm(c["title"]).split()) for c in cands}
    inv = defaultdict(set)
    for cid, ts in toks.items():
        for t in ts:
            inv[t].add(cid)
    title = {c["cand_id"]: c for c in cands}
    out, done = [], set()
    for cid, ts in toks.items():
        shared = defaultdict(int)
        for t in ts:
            if len(inv[t]) < 200:          # very common words don't help find pairs
                for o in inv[t]:
                    if o > cid:
                        shared[o] += 1
        for o, n in shared.items():
            if n < 0.5 * max(len(ts), len(toks[o]), 1) or (cid, o) in done:
                continue
            done.add((cid, o))
            a, b = title[cid], title[o]
            if norm(a["title"]) == norm(b["title"]):
                rel = "same-title"           # equal titles not merged: years > 1 apart, or < 4 words
            else:
                s = sim(a["title"], b["title"])
                if s < NEAR_SIM:
                    continue
                rel = f"{s:.3f}"
            out.append({"cand_a": cid, "cand_b": o, "similarity": rel, "title_a": a["title"], "year_a": a["year"],
                        "title_b": b["title"], "year_b": b["year"]})
    return sorted(out, key=lambda r: (r["cand_a"], r["cand_b"]))


def design_report(raw: Path, cands: list[dict]) -> list[dict]:
    """AC-3: each design paper is a candidate with source design-paper, or reported."""
    out = []
    for f in sorted((raw / "design").glob("*.json")):
        d = json.loads(f.read_text())
        c = next((c for c in cands if d["cipher"] in c["design_paper"].split(";")), None)
        out.append({"cipher": d["cipher"], "status": d["status"], "cand_id": c["cand_id"] if c else "",
                    "doi": c["doi"] if c else "", "title": c["title"] if c else "",
                    "year": c["year"] if c else "", "note": d.get("note", "")})
    return out


def write_csv(path: Path, rows: list[dict], cols: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def manifest(raw: Path) -> list[dict]:
    rows = []
    for f in sorted(p for p in raw.rglob("*") if p.is_file()):
        rows.append({"path": str(f.relative_to(raw)), "bytes": f.stat().st_size,
                     "sha256": hashlib.sha256(f.read_bytes()).hexdigest()})
    return rows


def identified(recs: list[dict]) -> dict:
    out = defaultdict(int)
    for r in recs:
        out[r["source"]] += 1
    return dict(sorted(out.items()))


def cmd_build(raw: Path, out: Path, queries: Path) -> int:
    _, qs = S.load(queries)
    recs = load_records(raw)
    cands, idmap = build(recs, qs)
    write_csv(out / "candidates.csv", cands, CAND_COLS)
    ab = out / "abstracts"
    ab.mkdir(parents=True, exist_ok=True)
    for c in cands:
        if c["_abstract"]:
            (ab / f"{c['cand_id']}.txt").write_text(c["_abstract"] + "\n")
        elif (ab / f"{c['cand_id']}.txt").exists():
            (ab / f"{c['cand_id']}.txt").unlink()
    nd = near_duplicates(cands)
    write_csv(out / "near-duplicates.csv", nd, ["cand_a", "cand_b", "similarity", "title_a", "year_a", "title_b", "year_b"])
    dr = design_report(raw, cands)
    write_csv(out / "design-papers-report.csv", dr, ["cipher", "status", "cand_id", "doi", "title", "year", "note"])
    with (raw / "records.jsonl").open("w") as f:
        for i, r in enumerate(recs):
            f.write(json.dumps({**r, "cand_id": idmap[i]}, sort_keys=True) + "\n")
    (out / "identified.json").write_text(json.dumps({"records_by_source": identified(recs),
                                                     "candidates": len(cands)}, indent=1) + "\n")
    write_csv(out / "raw-manifest.csv", manifest(raw), ["path", "bytes", "sha256"])
    print(f"{len(recs)} records -> {len(cands)} candidates; {len(nd)} near-duplicate pairs; "
          f"{sum(1 for c in cands if not c['_abstract'])} without abstract")
    for d in dr:
        if d["status"] != "found":
            print(f"design paper {d['cipher']}: {d['status']} {d['note']}")
    return 0


# ----------------------------------------------------------------------------- net: design papers, Crossref

def _oa_get(params=None, path=""):
    from paperc import net
    return net.get(OA + path, params=params, accept_404=True)


def fetch_design(raw: Path, lookups: Path = LOOKUPS, design_csv: Path = DESIGN_CSV) -> None:
    out = raw / "design"
    out.mkdir(parents=True, exist_ok=True)
    lk = yaml.safe_load(lookups.read_text()) if lookups.exists() else {}
    lk = lk.get("lookups", {})
    rows = list(csv.DictReader(design_csv.open()))
    for n, row in enumerate(rows, 1):
        cipher = row["cipher"]
        rec = {"cipher": cipher, "listed": row, "status": "found", "note": "", "work": None}
        if cipher in lk:
            rec.update(lookup(raw, cipher, lk[cipher], row))
        else:
            rec["work"] = work_for(row)
            if rec["work"] is None:
                rec.update(status="not-found", note="no OpenAlex record for the listed IDs")
        (out / f"{n:02d}-{re.sub(r'[^A-Za-z0-9]+', '-', cipher)}.json").write_text(json.dumps(rec, indent=1))
        print(f"design {cipher:14s} {rec['status']:12s} {rec['note']}", flush=True)


def work_for(row: dict) -> dict | None:
    sel = {"select": S.OPENALEX_SELECT}
    if row.get("openalex"):
        r = _oa_get(sel, "/" + row["openalex"])
        if r:
            return r.json()
    if row.get("doi"):
        r = _oa_get(sel, "/doi:" + row["doi"])
        if r:
            return r.json()
    return None


def lookup(raw: Path, cipher: str, spec: dict, row: dict) -> dict:
    """Edit P3: look a design paper up again by title (a search string only)."""
    d = raw / "design-lookup"
    d.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9]+", "-", cipher)
    r = _oa_get({"filter": f"title.search:{spec['search']}", "per-page": 25, "select": S.OPENALEX_SELECT})
    (d / f"{safe}-openalex.json").write_text(r.text if r else "{}")
    works = (r.json().get("results") if r else None) or []
    from paperc import net
    cr = net.get("https://api.crossref.org/works", params={"query.bibliographic": spec["search"], "rows": 20,
                                                          "select": "DOI,title,issued,type,container-title"})
    (d / f"{safe}-crossref.json").write_text(cr.text)
    exclude = {norm_doi(x) for x in spec.get("exclude_dois", [])}
    target = spec.get("accept_title")
    seen = []
    best = None
    for w in works:
        t = w.get("title") or ""
        seen.append(f"{t} ({w.get('publication_year')}, {norm_doi(w.get('doi'))})")
        if target and norm_doi(w.get("doi")) not in exclude and sim(t, target) >= LOOKUP_SIM:
            best = best or w
    if best is None and target:
        for it in (cr.json().get("message") or {}).get("items", []):
            t = " ".join(it.get("title") or [])
            seen.append(f"{t} (Crossref, {norm_doi(it.get('DOI'))})")
            if norm_doi(it.get("DOI")) not in exclude and sim(t, target) >= LOOKUP_SIM:
                best = work_for({"doi": norm_doi(it["DOI"])})
                if best:
                    break
    if best is not None:
        return {"status": "re-looked-up", "work": best,
                "note": f"title lookup matched {norm_doi(best.get('doi'))} (>= {LOOKUP_SIM} similar)"}
    earlier = work_for(row)
    (d / f"{safe}-seen.json").write_text(json.dumps(seen, indent=1))
    if earlier is not None:
        return {"status": "kept-earlier", "work": earlier,
                "note": "lookup found no better match; earlier match kept, for Vijay to check"}
    return {"status": "not-found", "work": None, "note": "lookup found no match; reported (AC-3)"}


def fetch_crossref(raw: Path) -> None:
    """Crossref records for DOIs whose OpenAlex record has no abstract and no arXiv/ePrint copy."""
    from paperc import net
    out = raw / "crossref"
    out.mkdir(parents=True, exist_ok=True)
    recs = load_records(raw)
    have = {r["doi"] for r in recs if r["abstract"] and r["doi"]}
    alt = {r["arxiv"] for r in recs if r["arxiv"] and r["abstract"]} | {r["eprint"] for r in recs if r["eprint"] and r["abstract"]}
    need = sorted({r["doi"] for r in recs if r["doi"] and r["doi"] not in have
                   and not (r["arxiv"] in alt or r["eprint"] in alt)})
    n = 0
    for doi in need:
        f = out / (quote(doi, safe="") + ".json")
        if f.exists():
            continue
        r = net.get("https://api.crossref.org/works/" + quote(doi, safe=""), accept_404=True)
        f.write_text(r.text if r else "{}")
        n += 1
    print(f"Crossref: {len(need)} DOIs without another abstract, {n} fetched")


def compare(first: Path, second: Path, out: Path) -> int:
    """AC-1: a same-day rerun keeps every candidate (new records are allowed and listed)."""
    a = {r["cand_id"]: r for r in csv.DictReader(first.open())}
    b = {r["cand_id"]: r for r in csv.DictReader(second.open())}
    missing = sorted(set(a) - set(b))
    new = sorted(set(b) - set(a))
    res = {"first": str(first), "second": str(second), "first_n": len(a), "second_n": len(b),
           "missing_in_rerun": [{"cand_id": k, "title": a[k]["title"]} for k in missing],
           "new_in_rerun": [{"cand_id": k, "title": b[k]["title"], "year": b[k]["year"]} for k in new],
           "pass": not missing}
    out.write_text(json.dumps(res, indent=1) + "\n")
    print(f"AC-1 rerun: {len(a)} vs {len(b)} candidates, {len(missing)} missing, {len(new)} new -> "
          f"{'PASS' if not missing else 'FAIL'}")
    return 0 if not missing else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="paperc.candidates")
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch-extra")
    f.add_argument("--raw", type=Path, required=True)
    f.add_argument("--lookups", type=Path, default=LOOKUPS)
    b = sub.add_parser("build")
    b.add_argument("--raw", type=Path, required=True)
    b.add_argument("--out", type=Path, required=True)
    b.add_argument("--queries", type=Path, default=S.QUERIES)
    c = sub.add_parser("compare")
    c.add_argument("first", type=Path)
    c.add_argument("second", type=Path)
    c.add_argument("--out", type=Path, required=True)
    fc = sub.add_parser("fetch-crossref")
    fc.add_argument("--raw", type=Path, required=True)
    a = ap.parse_args(argv)
    if a.cmd == "fetch-crossref":
        fetch_crossref(a.raw)
        return 0
    if a.cmd == "compare":
        return compare(a.first, a.second, a.out)
    if a.cmd == "fetch-extra":
        fetch_design(a.raw, a.lookups)
        fetch_crossref(a.raw)
        return 0
    return cmd_build(a.raw, a.out, a.queries)


if __name__ == "__main__":
    sys.exit(main())
