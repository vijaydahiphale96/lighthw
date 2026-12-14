"""PRD-02 FR-13 (edit E6): seed list of open hardware designs for PRD-06's re-synthesis.

    python -m paperc.designs seed --out FILE      (net mode, no key; GitHub's keyless search API)
    python -m paperc.designs report SEED --out MD  (tool mode: protocol/resynth-candidates.md)

For Ascon and each block cipher in protocol/ciphers.yaml, GitHub's repository search is asked for
Verilog and VHDL repositories that mention the cipher, best match first. Every repository, URL and
licence in the output comes from the API, never from memory. PRD-06 makes the final pick and
checks each design (Yosys reads it, test vectors pass, a published result to compare with).

Licence classes (README section 7, AGENTS section 4):
- permissive / copyleft: an open licence GitHub recognizes (SPDX id);
- unclear: no licence, or one GitHub can't identify (`NOASSERTION`): ask Vijay; link, never release.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import yaml

from paperc import net

ROOT = Path(__file__).resolve().parents[2]
PER_QUERY = 5
PAUSE = 7.0   # keyless search API: 10 requests a minute

PERMISSIVE = {"MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "CC0-1.0", "ISC", "Unlicense", "0BSD",
              "CERN-OHL-P-2.0", "Zlib", "BSL-1.0"}
COPYLEFT = {"GPL-2.0", "GPL-3.0", "LGPL-2.1", "LGPL-3.0", "AGPL-3.0", "MPL-2.0", "CERN-OHL-S-2.0",
            "CERN-OHL-W-2.0", "EUPL-1.2"}


def licence_class(spdx: str | None) -> str:
    if spdx in PERMISSIVE:
        return "permissive"
    if spdx in COPYLEFT:
        return "copyleft"
    return "unclear"


def search(term: str, language: str, cipher_word: bool) -> dict:
    # GitHub matches word prefixes ("LEA" finds "learn"), so block ciphers also need "cipher".
    q = f'"{term}"{" cipher" if cipher_word else ""} in:name,description,readme language:{language}'
    r = net.get("https://api.github.com/search/repositories",
                params={"q": q, "per_page": PER_QUERY},
                headers={"Accept": "application/vnd.github+json"}).json()
    items = []
    for it in r.get("items", []):
        lic = (it.get("license") or {}).get("spdx_id")
        items.append({"repo": it["full_name"], "url": it["html_url"], "description": it.get("description"),
                      "language": it.get("language"), "licence": lic, "licence_class": licence_class(lic),
                      "stars": it.get("stargazers_count"), "pushed_at": it.get("pushed_at"),
                      "default_branch": it.get("default_branch")})
    return {"query": q, "total": r.get("total_count"), "items": items}


RULE = """# Re-synthesis candidates (PRD-02 FR-13)

Part of the protocol frozen with tag `protocol-v1`. PRD-06 makes the final pick; this file gives
the selection rule and a seed list. Every repository below comes from GitHub's search API on the
date shown in `resynth-seed.json`. None was typed from memory, and none has been checked beyond
its API metadata.

## Selection rule

A design is a candidate when all of these hold:
1. **Open licence.** GitHub has to recognize an open licence. A permissive licence can be
   redistributed. A copyleft licence can be redistributed under its own terms, and PRD-10 credits
   it. A repository with no licence, or one GitHub can't identify, is `unclear`: Vijay is asked
   (AGENTS section 4), and the design is linked, never released.
2. **Readable HDL.** Verilog, or VHDL that Yosys reads through the GHDL plugin (PRD-01 FR-2).
3. **In-scope primitive.** A primitive from `ciphers.yaml`, or any Ascon variant.
4. **A published result.** Preferably a published area or speed number to compare with: a paper in
   the included set, or one the repository cites. This is needed for RQ4's rank comparison.
5. **Coverage.** At least 2 Ascon designs, and about 10 designs in all.
6. **Vijay's own designs.** P3 (RECTANGLE datapaths), P5 (ANU datapaths) and P6 (PRIDE and PRESENT)
   are in, from `designs/own-p3/src/`, `own-p5/src/` and `own-p6/src/`. Vijay copies them in
   before PRD-06; as of Dec 13 they are not on the laptop.

PRD-06 also adds the code links found in PRD-04 (`extract/code-links.csv`).

## Seed list (GitHub search, best match first; top {per} per cipher and language)

The search terms are the cipher's name, plus "cipher" for block ciphers. Many hits are false
matches (another project whose description mentions the name); PRD-06 checks each one before use.

| Primitive | Repository | Language | Licence | Class | Stars | Last push |
|---|---|---|---|---|---|---|
"""


def report(seed: Path) -> str:
    d = json.loads(seed.read_text())
    lines = [RULE.replace("{per}", str(d["per_query"]))]
    seen = set()
    errors = []
    for s in d["searches"]:
        if s.get("error"):
            errors.append(f"- {s['term']} ({s['language']}): {s['error']}")
        for it in s.get("items", []):
            if it["repo"] in seen:
                continue
            seen.add(it["repo"])
            lines.append(f"| {s['term']} | [{it['repo']}]({it['url']}) | {it['language'] or '-'} | "
                         f"{it['licence'] or 'none'} | {it['licence_class']} | {it['stars']} | "
                         f"{(it['pushed_at'] or '')[:10]} |\n")
    by = {}
    for s in d["searches"]:
        for it in s.get("items", []):
            if s["primitive_type"] == "ascon" and it["licence_class"] != "unclear":
                by[it["repo"]] = it
    lines.append(f"\nSearched {d['date']}. Distinct repositories: {len(seen)}. "
                 f"Ascon repositories with an open licence: {len(by)}.\n")
    if errors:
        lines.append("\nSearches that failed (reported, not retried silently):\n\n" + "\n".join(errors) + "\n")
    return "".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="paperc.designs")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("seed")
    s.add_argument("--out", type=Path, required=True)
    r = sub.add_parser("report")
    r.add_argument("seed", type=Path)
    r.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    if a.cmd == "report":
        a.out.write_text(report(a.seed))
        print(f"wrote {a.out}")
        return 0
    doc = yaml.safe_load((ROOT / "protocol" / "ciphers.yaml").read_text())
    terms = [("ascon", "Ascon")] + [("block-cipher", c["query"][0]) for c in doc["block_ciphers"]]
    out = []
    for kind, term in terms:
        for lang in ("Verilog", "VHDL"):
            entry = {"primitive_type": kind, "term": term, "language": lang}
            try:
                entry.update(search(term, lang, kind == "block-cipher"))
            except Exception as e:
                entry["error"] = f"{type(e).__name__}: {str(e)[:200]}"
            out.append(entry)
            print(f"{term:12s} {lang:8s} total={entry.get('total')} "
                  f"{[i['repo'] for i in entry.get('items', [])]} {entry.get('error', '')}", flush=True)
            time.sleep(PAUSE)
    when = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    a.out.write_text(json.dumps({"date": when, "per_query": PER_QUERY, "searches": out}, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
