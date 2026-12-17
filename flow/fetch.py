"""Fetch third-party designs at their pinned commits (PRD-06 FR-7). Net mode only.

For every `designs/<id>/design.yaml` with a `repo:` block (url, commit, files), the repository
is cloned, checked out at the commit, and the listed files are copied into `designs/<id>/src/`
(the path inside the repository is flattened to its file name unless `keep_paths: true`).
`src/FETCHED.json` records the URL, commit and SHA-256 of every file. Own designs have no
`repo:` block and are never touched.

Usage:  python flow/fetch.py designs [--only <id>]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml


def fetch_one(ddir: Path, d: dict, cache: Path) -> str:
    repo = d["repo"]
    url, commit = repo["url"], repo["commit"]
    clone = cache / url.rstrip("/").split("github.com/")[-1].replace("/", "_")
    if not clone.exists():
        subprocess.run(["git", "clone", "-q", url, str(clone)], check=True,
                       env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    subprocess.run(["git", "-C", str(clone), "checkout", "-q", commit], check=True)
    got = subprocess.run(["git", "-C", str(clone), "rev-parse", "HEAD"], capture_output=True, text=True,
                         check=True).stdout.strip()
    if got != commit:
        raise SystemExit(f"{d['id']}: commit {commit} not found")
    src = ddir / "src"
    if src.exists():
        shutil.rmtree(src)
    src.mkdir()
    record = {"url": url, "commit": commit, "licence": repo.get("licence"), "files": {}}
    for f in repo["files"]:
        dst = src / (f if repo.get("keep_paths") else Path(f).name)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(clone / f, dst)
        record["files"][f] = hashlib.sha256(dst.read_bytes()).hexdigest()
    (src / "FETCHED.json").write_text(json.dumps(record, indent=1, sort_keys=True) + "\n")
    return f"{d['id']}: {len(repo['files'])} files at {commit[:10]}"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("designs")
    ap.add_argument("--only")
    a = ap.parse_args(argv)
    cache = Path(tempfile.mkdtemp(dir=os.environ.get("TMPDIR")))
    for y in sorted(Path(a.designs).glob("*/design.yaml")):
        d = yaml.safe_load(y.read_text())
        if "repo" not in d or (a.only and d["id"] != a.only):
            continue
        print(fetch_one(y.parent, d, cache))
    return 0


if __name__ == "__main__":
    os.makedirs(os.environ.get("TMPDIR", "/tmp"), exist_ok=True)
    sys.exit(main())
