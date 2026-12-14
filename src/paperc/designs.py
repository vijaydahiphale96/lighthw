"""PRD-02 FR-13 (edit E6): seed list of open hardware designs for PRD-06's re-synthesis.

    python -m paperc.designs seed --out FILE      (net mode, no key; GitHub's keyless search API)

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


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="paperc.designs")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("seed")
    s.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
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
