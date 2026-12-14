"""PRD-02 FR-5 and AC-3 (edits E1, E7): the protocol's queries, rendered per source, and a
count-only runner. PRD-03 extends this module into the full logged search (`make search`).

    python -m paperc.search fetch   --raw DIR --log FILE                      PRD-03 FR-1 (net mode)

    python -m paperc.search render  [--queries protocol/queries.yaml]        print rendered queries
    python -m paperc.search count   --out FILE [--raw DIR] [--sources ...]    AC-3 hit counts (net mode)

A query is an AND of OR-groups of terms (`groups` in queries.yaml). Each source gets it as:
- OpenAlex: `title_and_abstract.search` boolean filter, plus a publication-year filter;
- arXiv: `(ti:t OR abs:t ...) AND (...)` with a `submittedDate` range;
- IACR ePrint: no boolean search, so every ePrint record is harvested once through OAI-PMH
  and the query is applied locally to title and abstract (`local_match`);
- Crossref is not a search source (edit E9, Dec 13): without boolean search its relevance ranking
  returned noise. `count_crossref` stays only to reproduce the Dec 13 measurement.
A count of 0 is reported as 0; nothing is tuned to make a query return hits (edit E7).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import yaml

from paperc import net

ROOT = Path(__file__).resolve().parents[2]
QUERIES = ROOT / "protocol" / "queries.yaml"
SOURCES = ("openalex", "arxiv", "eprint")   # Crossref: metadata only (edit E9)

CROSSREF_ROWS = 100
CROSSREF_STOP_PAGES = 5          # stop after this many consecutive pages with no local match
CROSSREF_MAX_PAGES = 200         # safety cap; hitting it is logged, never silent
ARXIV_PAUSE = 3.0                # arXiv API terms: one request every 3 seconds
EPRINT_OAI = "https://eprint.iacr.org/oai"


@dataclass(frozen=True)
class Query:
    id: str
    groups: tuple[tuple[str, ...], ...]   # AND of OR-groups
    years: tuple[int, int]


def load(path: Path = QUERIES) -> tuple[dict, list[Query]]:
    doc = yaml.safe_load(path.read_text())
    years = tuple(doc["years"])
    groups = doc["term_groups"]
    qs = []
    for q in doc["queries"]:
        gs = tuple(tuple(groups[g] if isinstance(g, str) else g) for g in q["groups"])
        qs.append(Query(q["id"], gs, years))
    return doc, qs


# ----------------------------------------------------------------------------- rendering

def _quote(t: str) -> str:
    return f'"{t}"' if re.search(r"[\s\-]", t) else t


def render_openalex(q: Query) -> str:
    return " AND ".join("(" + " OR ".join(_quote(t) for t in g) + ")" for g in q.groups)


def render_arxiv(q: Query) -> str:
    def term(t):
        t = _quote(t)
        return f"ti:{t} OR abs:{t}"
    body = " AND ".join("(" + " OR ".join(term(t) for t in g) + ")" for g in q.groups)
    y0, y1 = q.years
    return f"{body} AND submittedDate:[{y0}01010000 TO {y1}12312359]"


def render_crossref(q: Query) -> str:
    """Crossref ranks by relevance over all terms; the boolean query is applied locally."""
    seen, terms = set(), []
    for g in q.groups:
        for t in g:
            if t.lower() not in seen:
                seen.add(t.lower())
                terms.append(t)
    return " ".join(terms)


def rendered(q: Query) -> dict:
    return {"openalex": render_openalex(q), "arxiv": render_arxiv(q), "eprint": "local: " + render_openalex(q)}


# ----------------------------------------------------------------------------- local matching

def term_regex(t: str) -> str:
    """Case-insensitive whole-word match; a final 's' is optional; spaces and hyphens interchange."""
    words = [re.escape(w) for w in re.split(r"[\s\-]+", t.strip())]
    return r"(?<![\w-])" + r"[\s\-]+".join(words) + r"s?(?![\w-])"


def local_match(q: Query, text: str) -> bool:
    return all(any(re.search(term_regex(t), text, re.I) for t in g) for g in q.groups)


# ----------------------------------------------------------------------------- sources

def _cache(raw: Path | None, name: str, body: str) -> None:
    if raw:
        raw.mkdir(parents=True, exist_ok=True)
        (raw / name).write_text(body)


def count_openalex(q: Query, raw: Path | None) -> dict:
    y0, y1 = q.years
    params = {"filter": f"title_and_abstract.search:{render_openalex(q)},publication_year:{y0}-{y1}",
              "per-page": 1}
    r = net.get("https://api.openalex.org/works", params=params)
    _cache(raw, f"openalex-{q.id}.json", r.text)
    return {"hits": r.json()["meta"]["count"], "url": r.url}


def count_arxiv(q: Query, raw: Path | None) -> dict:
    time.sleep(ARXIV_PAUSE)
    r = net.get("https://export.arxiv.org/api/query",
                params={"search_query": render_arxiv(q), "max_results": 1})
    _cache(raw, f"arxiv-{q.id}.xml", r.text)
    m = re.search(r"<opensearch:totalResults[^>]*>(\d+)<", r.text)
    if not m:
        raise RuntimeError(f"arXiv gave no totalResults for {q.id}")
    return {"hits": int(m.group(1)), "url": r.url}


def _text(v) -> str:
    if isinstance(v, list):
        return " ".join(map(str, v))
    return str(v or "")


def count_crossref(q: Query, raw: Path | None) -> dict:
    y0, y1 = q.years
    cursor, page, empty_run, matched, scanned, stop = "*", 0, 0, 0, 0, "stop-rule"
    total = None
    while True:
        page += 1
        params = {"query.bibliographic": render_crossref(q), "rows": CROSSREF_ROWS, "cursor": cursor,
                  "filter": f"from-pub-date:{y0}-01-01,until-pub-date:{y1}-12-31",
                  "select": "DOI,title,abstract"}
        r = net.get("https://api.crossref.org/works", params=params)
        msg = r.json()["message"]
        total = msg.get("total-results", total)
        items = msg.get("items", [])
        _cache(raw, f"crossref-{q.id}-p{page:03d}.json", r.text)
        hits = sum(local_match(q, _text(it.get("title")) + " " + re.sub(r"<[^>]+>", " ", it.get("abstract", "")))
                   for it in items)
        matched += hits
        scanned += len(items)
        empty_run = 0 if hits else empty_run + 1
        if not items:
            stop = "exhausted"
            break
        if empty_run >= CROSSREF_STOP_PAGES:
            break
        if page >= CROSSREF_MAX_PAGES:
            stop = "safety-cap"
            break
        cursor = msg.get("next-cursor") or ""
        if not cursor:
            stop = "exhausted"
            break
    return {"hits": matched, "scanned": scanned, "pages": page, "stop": stop, "crossref_total": total}


_OAI = {"o": "http://www.openarchives.org/OAI/2.0/", "dc": "http://purl.org/dc/elements/1.1/"}


def harvest_eprint(raw: Path) -> list[dict]:
    """Every ePrint record (id, year, title, abstract) via OAI-PMH, cached page by page in `raw`."""
    raw.mkdir(parents=True, exist_ok=True)
    recs, token, page = [], None, 0
    while True:
        page += 1
        f = raw / f"oai-p{page:04d}.xml"
        if f.exists():
            body = f.read_text()
        else:
            params = {"verb": "ListRecords", **({"resumptionToken": token} if token else {"metadataPrefix": "oai_dc"})}
            body = net.get(EPRINT_OAI, params=params).text
            f.write_text(body)
            time.sleep(1.0)
        root = ET.fromstring(body)
        for rec in root.iter(f"{{{_OAI['o']}}}record"):
            ident = rec.findtext("o:header/o:identifier", "", _OAI)
            md = rec.find("o:metadata", _OAI)
            if md is None:
                continue
            m = re.search(r"(\d{4})/(\d+)$", ident)
            recs.append({
                "id": f"{m.group(1)}/{m.group(2)}" if m else ident,
                "year": int(m.group(1)) if m else None,
                "title": " ".join(e.text or "" for e in md.iter(f"{{{_OAI['dc']}}}title")),
                "abstract": " ".join(e.text or "" for e in md.iter(f"{{{_OAI['dc']}}}description")),
            })
        tok = root.find(".//o:resumptionToken", _OAI)
        token = (tok.text or "").strip() if tok is not None else ""
        if not token:
            break
    (raw / "records.json").write_text(json.dumps(recs))
    return recs


def count_eprint(q: Query, records: list[dict]) -> dict:
    y0, y1 = q.years
    inside = [r for r in records if r["year"] and y0 <= r["year"] <= y1]
    hits = sum(local_match(q, r["title"] + " " + r["abstract"]) for r in inside)
    return {"hits": hits, "scanned": len(inside)}


# ----------------------------------------------------------------------------- PRD-03 FR-1: full logged search
#
# `python -m paperc.search fetch --raw search/raw --log search/search-log.jsonl` (net mode, no key)
# keeps every hit (cursor paging), caches every raw response under `raw/`, and appends one
# `{query_id, source, date, hits, fetched, pages, query}` line per query and source to the log.
# Parsing and deduplication run afterwards in tool mode (`paperc.candidates`).

OPENALEX_SELECT = ("id,doi,title,display_name,publication_year,type,language,primary_location,locations,"
                   "ids,abstract_inverted_index,referenced_works,cited_by_count,is_paratext")
OPENALEX_PER_PAGE = 200
ARXIV_PAGE = 200


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fetch_openalex(q: Query, raw: Path) -> dict:
    """Every OpenAlex hit for the query, cursor-paged, one cached file per page."""
    y0, y1 = q.years
    out = raw / "openalex"
    out.mkdir(parents=True, exist_ok=True)
    cursor, page, fetched, count = "*", 0, 0, None
    while cursor:
        page += 1
        params = {"filter": f"title_and_abstract.search:{render_openalex(q)},publication_year:{y0}-{y1}",
                  "per-page": OPENALEX_PER_PAGE, "cursor": cursor, "select": OPENALEX_SELECT}
        r = net.get("https://api.openalex.org/works", params=params)
        (out / f"{q.id}-p{page:03d}.json").write_text(r.text)
        d = r.json()
        count = d["meta"]["count"]
        res = d.get("results") or []
        fetched += len(res)
        cursor = d["meta"].get("next_cursor") if res else None
    return {"hits": count, "fetched": fetched, "pages": page}


def fetch_arxiv(q: Query, raw: Path) -> dict:
    out = raw / "arxiv"
    out.mkdir(parents=True, exist_ok=True)
    start, page, total, fetched = 0, 0, None, 0
    while True:
        page += 1
        time.sleep(ARXIV_PAUSE)
        r = net.get("https://export.arxiv.org/api/query",
                    params={"search_query": render_arxiv(q), "start": start, "max_results": ARXIV_PAGE})
        (out / f"{q.id}-p{page:03d}.xml").write_text(r.text)
        m = re.search(r"<opensearch:totalResults[^>]*>(\d+)<", r.text)
        if not m:
            raise RuntimeError(f"arXiv gave no totalResults for {q.id}")
        total = int(m.group(1))
        n = r.text.count("<entry>")
        fetched += n
        start += n
        if n == 0 or start >= total:
            break
    return {"hits": total, "fetched": fetched, "pages": page}


def eprint_matches(q: Query, records: list[dict]) -> list[str]:
    y0, y1 = q.years
    return [r["id"] for r in records
            if r["year"] and y0 <= r["year"] <= y1 and local_match(q, r["title"] + " " + r["abstract"])]


def fetch_all(qs: list[Query], raw: Path, log: Path, sources=SOURCES) -> int:
    """Run every query against every source; returns the number of failed (query, source) pairs."""
    raw.mkdir(parents=True, exist_ok=True)
    log.parent.mkdir(parents=True, exist_ok=True)
    records = harvest_eprint(raw / "eprint-oai") if "eprint" in sources else []
    failed = 0
    for q in qs:
        for src in sources:
            entry = {"query_id": q.id, "source": src, "date": _now(), "query": rendered(q)[src]}
            try:
                if src == "openalex":
                    entry.update(fetch_openalex(q, raw))
                elif src == "arxiv":
                    entry.update(fetch_arxiv(q, raw))
                else:
                    ids = eprint_matches(q, records)
                    (raw / "eprint").mkdir(parents=True, exist_ok=True)
                    (raw / "eprint" / f"{q.id}.json").write_text(json.dumps(ids))
                    entry.update(hits=len(ids), fetched=len(ids), pages=0, scanned=len(records))
                if entry["fetched"] != entry["hits"]:
                    entry["warning"] = f"fetched {entry['fetched']} of {entry['hits']} hits"
            except Exception as e:      # logged, never skipped silently
                failed += 1
                entry.update(hits=None, error=f"{type(e).__name__}: {str(e)[:300]}")
            with log.open("a") as f:
                f.write(json.dumps(entry) + "\n")
            print(f"{q.id:24s} {src:9s} {entry.get('hits')!s:>6} {entry.get('fetched', '')!s:>6} "
                  f"{entry.get('warning', '')}{entry.get('error', '')}", flush=True)
    return failed


# ----------------------------------------------------------------------------- CLI

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="paperc.search")
    ap.add_argument("--queries", type=Path, default=QUERIES)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("render")
    c = sub.add_parser("count")
    c.add_argument("--out", type=Path, required=True)
    c.add_argument("--raw", type=Path)
    c.add_argument("--sources", nargs="+", default=list(SOURCES), choices=[*SOURCES, "crossref"])
    c.add_argument("--retry-failed", type=Path, help="earlier counts file: rerun only its failed entries; "
                   "the earlier errors are kept in each entry's `earlier_errors`")
    f = sub.add_parser("fetch", help="PRD-03 FR-1: full logged search (net mode)")
    f.add_argument("--raw", type=Path, required=True)
    f.add_argument("--log", type=Path, required=True)
    f.add_argument("--sources", nargs="+", default=list(SOURCES), choices=list(SOURCES))
    a = ap.parse_args(argv)
    doc, qs = load(a.queries)
    if a.cmd == "fetch":
        failed = fetch_all(qs, a.raw, a.log, a.sources)
        print(f"{len(qs) * len(a.sources)} searches, {failed} failed -> {a.log}")
        return 1 if failed else 0
    if a.cmd == "render":
        print(yaml.safe_dump({q.id: rendered(q) for q in qs}, sort_keys=False, allow_unicode=True, width=200))
        return 0

    when = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    earlier = {}
    if a.retry_failed:
        prev = json.loads(a.retry_failed.read_text())
        earlier = {(e["query_id"], e["source"]): e for e in prev["results"]}
    need_eprint = "eprint" in a.sources and (not earlier or any(
        e["source"] == "eprint" and e.get("hits") is None for e in earlier.values()))
    records = harvest_eprint(a.raw / "eprint-oai") if need_eprint else []
    results, failed = [], 0
    for q in qs:
        for src in a.sources:
            old = earlier.get((q.id, src))
            if old is not None and old.get("hits") is not None:
                results.append(old)
                continue
            entry = {"query_id": q.id, "source": src, "date": when,
                     "query": render_crossref(q) if src == "crossref" else rendered(q)[src]}
            if old is not None:
                entry["earlier_errors"] = [*old.get("earlier_errors", []), {"date": old["date"], "error": old.get("error")}]
            try:
                if src == "openalex":
                    entry.update(count_openalex(q, a.raw))
                elif src == "arxiv":
                    entry.update(count_arxiv(q, a.raw))
                elif src == "crossref":
                    entry.update(count_crossref(q, a.raw))
                else:
                    entry.update(count_eprint(q, records))
            except Exception as e:      # reported, never skipped silently
                failed += 1
                entry.update(hits=None, error=f"{type(e).__name__}: {str(e)[:300]}")
            results.append(entry)
            print(f"{q.id:24s} {src:9s} {entry.get('hits')!s:>8}  {entry.get('error', '')}", flush=True)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    n_eprint = len(records) or (prev.get("eprint_records") if a.retry_failed else 0)
    a.out.write_text(json.dumps({"date": when, "years": list(qs[0].years) if qs else None,
                                 "eprint_records": n_eprint, "results": results}, indent=1) + "\n")
    print(f"{len(results)} counts, {failed} failed -> {a.out}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
