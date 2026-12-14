"""PRD-02 FR-2 (edit E2): a fetched source for each in-scope cipher.

    python -m paperc.ciphers fetch --out FILE [--eprint records.json]     (net mode, no key)

For each cipher in protocol/ciphers.yaml, the design paper's title (a search string only) is looked
up in Crossref, and in the IACR ePrint records harvested by `make search-count`. The bibliographic
record and the inclusion check come only from what is fetched:

- `lightweight_in`: where the fetched title or abstract says "lightweight" (or "light-weight"),
  if anywhere: the design-paper half of the rule;
- `iso`: whether the fetched ISO/IEC 29192-2 catalogue page names the cipher: the other half.

A cipher with neither is reported as "rule not confirmed from fetched metadata"; nothing is filled
in from memory. `design_paper` is the fetched record of each cipher's design paper (Crossref, else
OpenAlex, else ePrint). `design-papers` writes them as protocol/design-papers.csv: PRD-03 adds these
papers as candidates whatever their year (decision D3, Vijay, Dec 13).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

from paperc import net, refs

ROOT = Path(__file__).resolve().parents[2]
CIPHERS = ROOT / "protocol" / "ciphers.yaml"
MATCH = 0.90
LIGHT = re.compile(r"\blight[\s\-]?weight\b", re.I)


def _strip(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s or "")).strip()


def crossref_lookup(title: str) -> dict | None:
    r = net.get("https://api.crossref.org/works",
                params={"query.bibliographic": title, "rows": 5,
                        "select": "DOI,title,container-title,issued,abstract,type"}).json()
    best = None
    for it in r["message"]["items"]:
        t = _strip(" ".join(it.get("title") or []))
        s = refs.sim(title, t)
        if best is None or s > best["sim"]:
            parts = (it.get("issued") or {}).get("date-parts") or [[None]]
            best = {"doi": it["DOI"].lower(), "title": t, "sim": round(s, 3),
                    "venue": _strip(" ".join(it.get("container-title") or [])), "year": parts[0][0],
                    "type": it.get("type"), "abstract": _strip(it.get("abstract", ""))}
    return best if best and best["sim"] >= MATCH else ({"rejected_best": best} if best else None)


SUFFIX = re.compile(r"\s*(\((extended|full)( version| abstract)?\)|:\s*full version)\s*$", re.I)


def tsim(a: str, b: str) -> float:
    """Title similarity, ignoring a trailing "(Extended Version)" / "(Full Version)"."""
    return refs.sim(SUFFIX.sub("", a), SUFFIX.sub("", b))


def eprint_lookup(title: str, records: list[dict]) -> dict | None:
    best = max(records, key=lambda r: tsim(title, r["title"]), default=None)
    if best is None:
        return None
    s = tsim(title, best["title"])
    return {"eprint": best["id"], "title": _strip(best["title"]), "sim": round(s, 3),
            "abstract": _strip(best["abstract"])} if s >= MATCH else None


def openalex_lookup(title: str) -> dict | None:
    """Fallback when Crossref has no match: OpenAlex title search (punctuation removed)."""
    q = re.sub(r"[^\w\s-]", " ", title)
    r = net.get("https://api.openalex.org/works", params={"filter": f"title.search:{q}", "per-page": 5}, tries=8).json()
    best = None
    for w in r.get("results", []):
        s = tsim(title, w.get("display_name") or "")
        if best is None or s > best["sim"]:
            best = {"openalex": w["id"].rsplit("/", 1)[-1], "doi": (w.get("doi") or "").replace("https://doi.org/", "").lower() or None,
                    "title": _strip(w.get("display_name") or ""), "sim": round(s, 3), "year": w.get("publication_year"),
                    "venue": ((w.get("primary_location") or {}).get("source") or {}).get("display_name"),
                    "abstract": _strip(refs.openalex_abstract(w))}
    return best if best and best["sim"] >= MATCH else ({"rejected_best": best} if best else None)


def design_record(e: dict) -> dict | None:
    """The design paper as fetched: Crossref, else OpenAlex, else ePrint."""
    for via in ("crossref", "openalex", "eprint"):
        rec = e.get(via) or {}
        if rec.get("doi") or rec.get("eprint") or rec.get("openalex"):
            return {"via": via, "doi": rec.get("doi"), "eprint": rec.get("eprint") or (e.get("eprint") or {}).get("eprint"),
                    "openalex": rec.get("openalex"), "title": rec.get("title"), "year": rec.get("year"), "venue": rec.get("venue")}
    return None


def iso_page(url: str) -> dict:
    try:
        r = net.get(url, tries=3)
        text = refs.html_text(r.text)
        return {"url": url, "status": r.status_code, "ok": True, "text_sha256": hashlib.sha256(text.encode()).hexdigest(),
                "names": {n: bool(re.search(rf"\b{n}\b", text)) for n in ("PRESENT", "CLEFIA", "LEA")},
                "title_seen": "29192-2" in text}
    except Exception as e:
        return {"url": url, "ok": False, "error": f"{type(e).__name__}: {str(e)[:200]}"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="paperc.ciphers")
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--out", type=Path, required=True)
    f.add_argument("--eprint", type=Path)
    d = sub.add_parser("design-papers", help="write the D3 design-paper list (CSV) from a fetch file")
    d.add_argument("sources", type=Path)
    d.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    if a.cmd == "design-papers":
        import csv
        src = json.loads(a.sources.read_text())
        with a.out.open("w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["cipher", "via", "doi", "eprint", "openalex", "year", "venue", "title"])
            for e in src["block_ciphers"]:
                r = e.get("design_paper") or {}
                w.writerow([e["name"], r.get("via", "not-found"), r.get("doi") or "", r.get("eprint") or "",
                            r.get("openalex") or "", r.get("year") or "", r.get("venue") or "", r.get("title") or ""])
        print(f"wrote {a.out}")
        return 0
    doc = yaml.safe_load(CIPHERS.read_text())
    records = json.loads(a.eprint.read_text()) if a.eprint and a.eprint.exists() else []
    iso = iso_page(doc["iso_29192_2_page"])
    out = []
    for c in doc["block_ciphers"]:
        e = {"name": c["name"], "named_in_prd": c["named_in_prd"], "search_title": c["design_paper"]}
        try:
            e["crossref"] = crossref_lookup(c["design_paper"])
        except Exception as ex:
            e["crossref"] = {"error": f"{type(ex).__name__}: {str(ex)[:200]}"}
        e["eprint"] = eprint_lookup(c["design_paper"], records) if records else None
        e["openalex"] = None
        if not (e["crossref"] or {}).get("doi"):
            try:
                e["openalex"] = openalex_lookup(c["design_paper"])
            except Exception as ex:
                e["openalex"] = {"error": f"{type(ex).__name__}: {str(ex)[:200]}"}
        where = []
        for src in ("crossref", "openalex", "eprint"):
            rec = e.get(src) or {}
            if rec.get("title") and LIGHT.search(rec["title"]):
                where.append(f"{src} title")
            if rec.get("abstract") and LIGHT.search(rec["abstract"]):
                where.append(f"{src} abstract")
        e["lightweight_in"] = where
        e["iso_29192_2_listed"] = bool(c["iso_29192_2"] and iso.get("ok") and iso["names"].get(c["name"]))
        e["iso_29192_2_claimed"] = c["iso_29192_2"]
        e["rule_confirmed"] = bool(where) or e["iso_29192_2_listed"]
        e["inclusion_basis"] = (f"fetched: 'lightweight' in {', '.join(where)}" if where else
                                "ISO/IEC 29192-2 (catalogue page fetched)" if e["iso_29192_2_listed"] else
                                "named in PRD-02 FR-2; the rule is not confirmed by fetched metadata "
                                "(ISO page and ePrint PDFs refused automated access); kept by Vijay, Dec 13")
        e["design_paper"] = design_record(e)
        out.append(e)
        print(f"{c['name']:14s} found={'crossref' if (e['crossref'] or {}).get('doi') else '-':8s} "
              f"eprint={(e['eprint'] or {}).get('eprint', '-'):10s} lightweight={where or '-'} iso={e['iso_29192_2_listed']}")
    asc = {}
    for t in doc["ascon"]["sources"]:
        try:
            asc[t] = crossref_lookup(t) if not t.startswith("NIST SP") else \
                (lambda r: r.json() if r else None)(net.get("https://api.crossref.org/works/10.6028/NIST.SP.800-232", accept_404=True))
            if t.startswith("NIST SP") and asc[t]:
                m = asc[t]["message"]
                asc[t] = {"doi": m["DOI"].lower(), "title": _strip(" ".join(m.get("title") or [])),
                          "year": ((m.get("issued") or {}).get("date-parts") or [[None]])[0][0]}
        except Exception as ex:
            asc[t] = {"error": f"{type(ex).__name__}: {str(ex)[:200]}"}
    when = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    a.out.write_text(json.dumps({"date": when, "iso_29192_2": iso, "block_ciphers": out, "ascon": asc},
                                indent=1, ensure_ascii=False) + "\n")
    unconfirmed = [e["name"] for e in out if not e["rule_confirmed"]]
    print(f"{len(out)} ciphers; rule not confirmed from fetched metadata: {unconfirmed or 'none'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
