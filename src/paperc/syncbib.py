"""PRD-07 FR-7 (edit N11): `make sync-bib`.

Copies paper/refs/included.bib (PRD-08 FR-6, built from fetched metadata) and
paper/refs/included-keys.csv (cand_id -> BibTeX key) into harness/refs/, and writes
harness/refs/SYNC.json with the paper commit and each file's SHA-256. Nothing is edited; every
sync replaces both files whole. The paper repo is mounted read-only at /paper.

    python -m paperc.syncbib [--paper /paper] [--out refs]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

FILES = ("refs/included.bib", "refs/included-keys.csv")


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def sync(paper: Path, out: Path, commit: str) -> dict:
    missing = [f for f in FILES if not (paper / f).is_file()]
    if missing:
        raise SystemExit(f"sync-bib: {', '.join(missing)} not found under {paper} (PRD-08: make included-bib)")
    out.mkdir(parents=True, exist_ok=True)
    files = {}
    for f in FILES:
        dst = out / Path(f).name
        shutil.copyfile(paper / f, dst)
        files[dst.name] = sha(dst)
    meta = {"paper_commit": commit, "source": "paper/refs/", "files": files}
    (out / "SYNC.json").write_text(json.dumps(meta, indent=1, sort_keys=True) + "\n")
    return meta


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="paperc.syncbib", description=__doc__.split("\n")[0])
    ap.add_argument("--paper", type=Path, default=Path("/paper"))
    ap.add_argument("--out", type=Path, default=Path("refs"))
    a = ap.parse_args(argv)
    meta = sync(a.paper, a.out, os.environ.get("PAPER_COMMIT", "unknown"))
    for name, h in meta["files"].items():
        print(f"sync-bib: {a.out / name} sha256 {h[:16]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
