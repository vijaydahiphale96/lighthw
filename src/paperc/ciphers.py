"""PRD-02 FR-2 (edit E2): a fetched source for each in-scope cipher.

    python -m paperc.ciphers fetch --out FILE [--eprint records.json]     (net mode, no key)

For each cipher in protocol/ciphers.yaml, the design paper's title (a search string only) is looked
up in Crossref, and in the IACR ePrint records harvested by `make search-count`. The bibliographic
record and the inclusion check come only from what is fetched:

- `lightweight_in`: where the fetched title or abstract says "lightweight" (or "light-weight"),
  if anywhere: the design-paper half of the rule;
- `iso`: whether the fetched ISO/IEC 29192-2 catalogue page names the cipher: the other half.

A cipher with neither is reported as "rule not confirmed from fetched metadata", for Vijay to
confirm from the paper or drop; nothing is filled in from memory.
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


def eprint_lookup(title: str, records: list[dict]) -> dict | None:
    best = max(records, key=lambda r: refs.sim(title, r["title"]), default=None)
    if best is None:
        return None
    s = refs.sim(title, best["title"])
    return {"eprint": best["id"], "title": _strip(best["title"]), "sim": round(s, 3),
            "abstract": _strip(best["abstract"])} if s >= MATCH else None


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
    a = ap.parse_args(argv)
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
        where = []
        for src in ("crossref", "eprint"):
            rec = e.get(src) or {}
            if rec.get("title") and LIGHT.search(rec["title"]):
                where.append(f"{src} title")
            if rec.get("abstract") and LIGHT.search(rec["abstract"]):
                where.append(f"{src} abstract")
        e["lightweight_in"] = where
        e["iso_29192_2_listed"] = bool(c["iso_29192_2"] and iso.get("ok") and iso["names"].get(c["name"]))
        e["iso_29192_2_claimed"] = c["iso_29192_2"]
        e["rule_confirmed"] = bool(where) or e["iso_29192_2_listed"]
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
