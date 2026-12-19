"""PRD-10 FR-5, edit L5: the check every contributed row must pass (run by CI on each pull request).

    python -m paperc.contrib check [--dir contrib]

A contribution is one folder per paper, `contrib/<slug>/`, holding
  paper.json   {"doi": "10.xxxx/...", "title": "...", "year": 2025, "venue": "..."}   (DOI required)
  rows.jsonl   one implementation per line, in the form schema/row.json validates.
Each row must
  - validate against schema/row.json and have `source: contributed`, `paper_id` equal to the slug and a
    `row_id` of the form <slug>-rNN, unique;
  - give every filled value a provenance entry with a non-empty verbatim `quote` and a `page` (an integer);
  - for numbers, show the value in its quote (PRD-04's value_in_quote: as written, or with the unit's
    scale factor when the unit is in the quote; no page text, since the source PDF isn't in the repo);
  - pass PRD-04's consistency checks (schema, throughput recompute, device family or node, unit ranges).
Plain Python, jsonschema and PyYAML only, so CI needs neither the Docker image nor the network.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DOI = re.compile(r"^10\.\d{4,9}/\S+$")
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{2,63}$")


def check_paper(folder: Path, schema: dict) -> list[str]:
    import jsonschema  # noqa: PLC0415
    from paperc import checks  # noqa: PLC0415
    slug = folder.name
    out = []
    say = lambda msg: out.append(f"{folder.name}: {msg}")  # noqa: E731
    if not SLUG.match(slug):
        say("folder name must be 3-64 lowercase letters, digits or hyphens")
    pj = folder / "paper.json"
    try:
        paper = json.loads(pj.read_text())
    except (OSError, ValueError) as e:
        return out + [f"{slug}: paper.json missing or not JSON ({e})"]
    if not DOI.match(str(paper.get("doi") or "")):
        say("paper.json needs a DOI (10.xxxx/...) for the source paper")
    for k in ("title", "year"):
        if not paper.get(k):
            say(f"paper.json needs `{k}`")
    rp = folder / "rows.jsonl"
    if not rp.exists():
        return out + [f"{slug}: rows.jsonl missing"]
    v = jsonschema.Draft202012Validator(schema)
    value_fields = schema["properties"]["provenance"]["propertyNames"]["enum"]
    seen = set()
    lines = [x for x in rp.read_text().splitlines() if x.strip()]
    if not lines:
        say("rows.jsonl has no rows")
    for n, line in enumerate(lines, 1):
        try:
            row = json.loads(line)
        except ValueError as e:
            say(f"rows.jsonl line {n}: not JSON ({e})")
            continue
        rid = row.get("row_id") or f"line {n}"
        where = f"{rid}"
        for e in sorted(v.iter_errors(row), key=lambda e: list(e.path)):
            say(f"{where}: schema: {'/'.join(map(str, e.path)) or '(row)'}: {e.message}")
        if row.get("source") != "contributed":
            say(f"{where}: `source` must be `contributed`")
        if row.get("paper_id") != slug:
            say(f"{where}: `paper_id` must be the folder name `{slug}`")
        if not re.fullmatch(re.escape(slug) + r"-r\d{2,}", str(row.get("row_id"))):
            say(f"{where}: `row_id` must be `{slug}-r01`, `{slug}-r02`, ...")
        if rid in seen:
            say(f"{where}: duplicate row_id")
        seen.add(rid)
        prov = row.get("provenance") or {}
        for f in value_fields:
            val = row.get(f)
            if val is None:
                continue
            p = prov.get(f) or {}
            quote, page = p.get("quote"), p.get("page")
            if not (isinstance(quote, str) and quote.strip()):
                say(f"{where}: {f} = {val!r} has no quote (provenance.{f}.quote)")
                continue
            if not isinstance(page, int) or isinstance(page, bool) or page < 1:
                say(f"{where}: {f} = {val!r} has no page (provenance.{f}.page)")
            ok, _how = checks.value_in_quote(f, val, quote)
            if not ok:
                say(f"{where}: {f} = {val!r} is not in its quote {quote!r} (check the number and its unit)")
        for flag in checks.consistency({**row, "status": "ok", "flags": []}):
            if flag != "schema-invalid":           # schema errors are listed above, one by one
                say(f"{where}: consistency: {flag} (PRD-04 FR-8; for a range flag, check the unit)")
    return out


def check(root: Path, schema_path: Path) -> list[str]:
    schema = json.loads(schema_path.read_text())
    folders = sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith((".", "_"))) \
        if root.is_dir() else []
    out = []
    for f in folders:
        out += check_paper(f, schema)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="paperc.contrib", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("check")
    s.add_argument("--dir", type=Path, default=REPO / "contrib")
    s.add_argument("--schema", type=Path, default=REPO / "schema/row.json")
    a = ap.parse_args(argv)
    fails = check(a.dir, a.schema)
    for f in fails:
        print("FAIL " + f)
    n = len([p for p in a.dir.iterdir() if p.is_dir() and not p.name.startswith((".", "_"))]) if a.dir.is_dir() else 0
    print(f"contrib check: {n} contribution(s), {'PASS' if not fails else f'FAIL ({len(fails)})'}")
    return 1 if fails else 0


if __name__ == "__main__":
    from paperc.contrib import main as _main
    sys.exit(_main())
