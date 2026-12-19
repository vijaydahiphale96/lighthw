"""PRD-03 FR-7 (edit P6): one round of backward and forward snowballing through OpenAlex.

    python -m paperc.snowball seeds  --out screen/snowball-seeds.txt     tool: AI include + maybe
    python -m paperc.snowball fetch  --seeds FILE --raw search/raw       net, no key
    python -m paperc.snowball select --raw search/raw --out search       tool

Seeds are the AI's `include` and `maybe` candidates (before Vijay's check, so one check sheet covers
everything). Backward: each seed's OpenAlex `referenced_works`. Forward: works that cite the seed
(OpenAlex `cites:` filter); design papers are not forward seeds. `select` removes snowball records
that duplicate an existing record (database or design paper) or each other, then applies the logged
automatic filter: publication year 2012–2026, and a loose match in title or abstract of (a
cryptography term, "block cipher", Ascon or an in-scope cipher name) AND a hardware term. Records
that pass go to `raw/snowball/records.jsonl`, which `paperc.candidates build` reads; the counts go to
`search/snowball.json` for PRISMA ("excluded by automation tools").
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from pathlib import Path

import yaml

from paperc import candidates as C
from paperc import search as S

ROOT = Path(__file__).resolve().parents[2]
CIPHERS = ROOT / "protocol" / "ciphers.yaml"
YEARS = (2012, 2026)
BATCH_IDS = 50


def loose_groups(ciphers: Path = CIPHERS, queries: Path = S.QUERIES) -> tuple[list[str], list[str]]:
    doc = yaml.safe_load(ciphers.read_text())
    qdoc = yaml.safe_load(queries.read_text())
    names = [t for c in doc["block_ciphers"] for t in c["query"]] + ["Ascon", "block cipher"]
    crypto = list(qdoc["term_groups"]["crypto"]) + names
    hw = list(dict.fromkeys(qdoc["term_groups"]["hardware"] + qdoc["term_groups"]["ascon_hardware"]))
    return crypto, hw


def passes(rec: dict, groups: tuple[list[str], list[str]]) -> str | None:
    """None if the record passes the automatic filter, else the reason it doesn't."""
    y = rec.get("year")
    if not y or not (YEARS[0] <= y <= YEARS[1]):
        return "out-of-years"
    text = rec["title"] + " " + (rec.get("abstract") or "")
    for g in groups:
        if not any(re.search(S.term_regex(t), text, re.I) for t in g):
            return "no-keyword-match"
    return None


# ----------------------------------------------------------------------------- seeds (tool)

def seeds(decisions: Path, out: Path) -> int:
    ids = sorted(r["cand_id"] for r in csv.DictReader(decisions.open()) if r["decision"] in ("include", "maybe"))
    out.write_text("\n".join(ids) + "\n")
    print(f"{len(ids)} snowball seeds (AI include + maybe) -> {out}")
    return 0


# ----------------------------------------------------------------------------- fetch (net)

def fetch(seed_file: Path, raw: Path, cands_csv: Path) -> int:
    from paperc import net
    cands = {r["cand_id"]: r for r in csv.DictReader(cands_csv.open())}
    recs = [json.loads(x) for x in (raw / "records.jsonl").read_text().splitlines()]
    refs_of: dict[str, set] = {}
    oa_of: dict[str, set] = {}
    for r in recs:
        if r.get("openalex"):
            oa_of.setdefault(r["cand_id"], set()).add(r["openalex"])
            refs_of.setdefault(r["cand_id"], set()).update(r.get("referenced_works") or [])
    out = raw / "snowball"
    out.mkdir(parents=True, exist_ok=True)
    ids = [x.strip() for x in seed_file.read_text().split() if x.strip()]
    log = {"seeds": len(ids), "seeds_without_openalex": [], "backward_refs": 0, "forward_queries": 0,
           "forward_skipped_design_papers": []}
    lines: list[str] = []
    via_back: dict[str, list[str]] = {}
    for cid in ids:
        if cid not in oa_of:
            log["seeds_without_openalex"].append(cid)
            continue
        for w in refs_of.get(cid, ()):
            via_back.setdefault(w, []).append(cid)
    back = sorted(via_back)
    log["backward_refs"] = len(back)
    for n in range(0, len(back), BATCH_IDS):
        chunk = back[n:n + BATCH_IDS]
        f = out / f"backward-p{n // BATCH_IDS + 1:04d}.json"
        if not f.exists():
            r = net.get(C.OA, params={"filter": "openalex:" + "|".join(chunk), "per-page": BATCH_IDS,
                                      "select": S.OPENALEX_SELECT})
            f.write_text(r.text)
        for w in json.loads(f.read_text()).get("results") or []:
            wid = w["id"].rsplit("/", 1)[-1]
            for seed in via_back.get(wid, []):
                lines.append(json.dumps({"via": f"snowball:{seed}:backward", "work": w}))
    for cid in ids:
        if cid not in oa_of:
            continue
        if cands[cid]["design_paper"]:
            log["forward_skipped_design_papers"].append(cid)
            continue
        for wid in sorted(oa_of[cid]):
            log["forward_queries"] += 1
            cursor, page = "*", 0
            while cursor:
                page += 1
                f = out / f"forward-{cid}-{wid}-p{page:03d}.json"
                if f.exists():
                    d = json.loads(f.read_text())
                else:
                    r = net.get(C.OA, params={"filter": f"cites:{wid}", "per-page": 200, "cursor": cursor,
                                              "select": S.OPENALEX_SELECT})
                    f.write_text(r.text)
                    d = r.json()
                res = d.get("results") or []
                for w in res:
                    lines.append(json.dumps({"via": f"snowball:{cid}:forward", "work": w}))
                cursor = (d.get("meta") or {}).get("next_cursor") if res else None
    (out / "fetched.jsonl").write_text("\n".join(lines) + ("\n" if lines else ""))
    (out / "fetch-log.json").write_text(json.dumps(log, indent=1) + "\n")
    print(f"snowball: {len(ids)} seeds, {log['backward_refs']} references, {log['forward_queries']} forward "
          f"queries, {len(lines)} links; {len(log['seeds_without_openalex'])} seeds without an OpenAlex ID")
    return 0


# ----------------------------------------------------------------------------- select (tool)

def keyword_excluded(raw: Path) -> list[dict]:
    """PRD-09 S23 (review round 2, D5b): the snowball records that select() removes for `no-keyword-match`,
    rebuilt read-only with the same grouping and filter (nothing is written)."""
    out_snow = raw / "snowball"
    base = C.load_records(raw)
    links = [json.loads(x) for x in (out_snow / "fetched.jsonl").read_text().splitlines() if x.strip()]
    snow: dict[str, dict] = {}
    for ln in links:
        r = C.rec_from_openalex(ln["work"], "snowball", ln["via"])
        snow.setdefault(r["openalex"], r)
    srecs = list(snow.values())
    allr = base + srecs
    nb = len(base)
    gr = loose_groups()
    out = []
    for g in C.groups(allr):
        s_idx = [i for i in g if i >= nb]
        if not s_idx or any(i < nb for i in g):
            continue
        main = C.main_record([allr[i] for i in s_idx])
        if passes(main, gr) == "no-keyword-match":
            out.append(main)
    return out


def select(raw: Path, out: Path) -> dict:
    out_snow = raw / "snowball"
    old = out_snow / "records.jsonl"
    if old.exists():
        old.unlink()                   # rebuild from fetched.jsonl, never from an earlier selection
    base = C.load_records(raw)         # database and design-paper records (no snowball now)
    links = [json.loads(x) for x in (out_snow / "fetched.jsonl").read_text().splitlines() if x.strip()]
    snow: dict[str, dict] = {}
    for ln in links:
        r = C.rec_from_openalex(ln["work"], "snowball", ln["via"])
        k = r["openalex"]
        if k in snow:
            snow[k]["via"] = sorted(set(snow[k]["via"]) | set(r["via"]))
            snow[k]["_links"].append(ln)
        else:
            r["_links"] = [ln]
            snow[k] = r
    srecs = list(snow.values())
    allr = base + srecs
    groups = C.groups(allr)
    nb = len(base)
    res = {"links": len(links), "identified": len(srecs), "duplicates_of_existing": 0, "duplicates_within": 0,
           "automation_excluded": {"out-of-years": 0, "no-keyword-match": 0}, "passed": 0,
           "filter": {"years": list(YEARS), "groups": [list(g) for g in loose_groups()]}}
    keep = []
    gr = loose_groups()
    for g in groups:
        s_idx = [i for i in g if i >= nb]
        if not s_idx:
            continue
        if any(i < nb for i in g):
            res["duplicates_of_existing"] += len(s_idx)
            continue
        res["duplicates_within"] += len(s_idx) - 1
        members = [allr[i] for i in s_idx]
        main = C.main_record(members)
        why = passes(main, gr)
        if why:
            res["automation_excluded"][why] += 1
            continue
        res["passed"] += 1
        for m in members:
            keep.extend(m["_links"])
    old.write_text("".join(json.dumps(ln) + "\n" for ln in keep))
    (out / "snowball.json").write_text(json.dumps(res, indent=1) + "\n")
    print(f"snowball: {res['identified']} works, {res['duplicates_of_existing']} already candidates, "
          f"{res['duplicates_within']} duplicates of each other, automation excluded "
          f"{res['automation_excluded']}, {res['passed']} to screen")
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="paperc.snowball")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("seeds")
    s.add_argument("--decisions", type=Path, default=ROOT / "screen" / "decisions.csv")
    s.add_argument("--out", type=Path, required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--seeds", type=Path, required=True)
    f.add_argument("--raw", type=Path, required=True)
    f.add_argument("--cands", type=Path, default=ROOT / "search" / "candidates.csv")
    se = sub.add_parser("select")
    se.add_argument("--raw", type=Path, required=True)
    se.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    if a.cmd == "seeds":
        return seeds(a.decisions, a.out)
    if a.cmd == "fetch":
        return fetch(a.seeds, a.raw, a.cands)
    select(a.raw, a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
