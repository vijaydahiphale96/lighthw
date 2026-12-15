"""PRD-04 FR-9: every code link is checked once.

    python -m paperc.codelinks collect      tool: links from rows' code_url, the extraction replies and the page texts
    python -m paperc.codelinks check        net, no key: HTTP status; for GitHub and GitLab repos, HDL files and licence

The links come from three places: each row's `code_url`, the `code_links` list in each extraction
reply, and a mechanical scan of every page text for github.com and gitlab.com URLs. The check runs
keyless against the GitHub and GitLab APIs, waits out their rate limits, and caches every result in
`extract/code-links.jsonl` (so a link is checked once); `extract/code-links.csv` is the table.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlparse

import httpx

from paperc import extract as X

ROOT = Path(__file__).resolve().parents[2]
LINKS = X.EX / "code-links-found.csv"
CACHE = X.EX / "code-links.jsonl"
OUT = X.EX / "code-links.csv"
HDL = re.compile(r"\.(v|sv|vh|svh|vhd|vhdl)$", re.I)
URL = re.compile(r"https?://(?:www\.)?(github\.com|gitlab\.com)/[A-Za-z0-9_.\-]+/[A-Za-z0-9_.\-]+[^\s)\]}>,;\"']*", re.I)
UA = "paperc-codelinks/1.0 (research tooling)"


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def clean(url: str) -> str:
    u = url.strip().rstrip(".")
    u = re.sub(r"\.git$", "", u)
    return u


def repo_of(url: str) -> tuple[str, str] | None:
    p = urlparse(url)
    parts = [x for x in p.path.split("/") if x]
    h = (p.hostname or "").lower().replace("www.", "")
    if h in ("github.com", "gitlab.com") and len(parts) >= 2:
        return h, f"{parts[0]}/{re.sub(r'.git$', '', parts[1])}"
    return None


def collect(calls=X.CALLS, rows=X.ROWS, text_dir=X.TEXT) -> list[dict]:
    found: dict[str, set[str]] = {}

    def add(url, pid, how):
        if url:
            found.setdefault(clean(url), set()).add(f"{pid}:{how}")

    for r in X.read_jsonl(rows):
        add(r.get("code_url"), r.get("quoted_in") or r["paper_id"], "code_url")
    _, _, psha = X.load_prompt(X.PROMPT)
    for pid, e in X.latest(calls, "extract", psha).items():
        for u in (e.get("parsed") or {}).get("code_links") or []:
            if isinstance(u, str) and u.startswith("http"):
                add(u, pid, "reply")
    if text_dir.exists():
        for d in sorted(text_dir.iterdir()):
            for f in sorted(d.glob("*.txt")):
                if f.name.endswith(".plain.txt"):
                    continue
                for m in URL.finditer(f.read_text()):
                    add(m.group(0), d.name, "text")
    return [{"url": u, "found_in": ";".join(sorted(v))} for u, v in sorted(found.items())]


def _get(c: httpx.Client, url: str, **kw):
    for _ in range(6):
        r = c.get(url, **kw)
        if r.status_code in (403, 429) and r.headers.get("x-ratelimit-remaining") == "0":
            wait = max(5, int(r.headers.get("x-ratelimit-reset", time.time() + 60)) - int(time.time()) + 2)
            print(f"rate limit: waiting {wait}s", flush=True)
            time.sleep(min(wait, 3700))
            continue
        if r.status_code in (429, 502, 503):
            time.sleep(30)
            continue
        return r
    return r


def check_one(c: httpx.Client, url: str) -> dict:
    out = {"url": url, "date": now(), "http_status": None, "kind": "other", "exists": None,
           "hdl_files": None, "licence": None, "error": None}
    try:
        r = c.get(url)
        out["http_status"] = r.status_code
        out["exists"] = r.status_code == 200
    except httpx.HTTPError as e:
        out["error"] = f"{type(e).__name__}: {e}"[:200]
    rp = repo_of(url)
    if not rp:
        return out
    host, path = rp
    out["kind"] = host
    out["repo"] = path
    try:
        if host == "github.com":
            r = _get(c, f"https://api.github.com/repos/{path}")
            if r.status_code != 200:
                out["exists"], out["api_status"] = False, r.status_code
                return out
            j = r.json()
            out["exists"] = True
            out["licence"] = ((j.get("license") or {}).get("spdx_id")) or "none declared"
            t = _get(c, f"https://api.github.com/repos/{path}/git/trees/{quote(j.get('default_branch') or 'HEAD')}",
                     params={"recursive": "1"})
            if t.status_code == 200:
                files = [x["path"] for x in t.json().get("tree", []) if x.get("type") == "blob"]
                out["hdl_files"] = sum(bool(HDL.search(f)) for f in files)
                out["tree_truncated"] = t.json().get("truncated", False)
        else:
            pid = quote(path, safe="")
            r = _get(c, f"https://gitlab.com/api/v4/projects/{pid}", params={"license": "true"})
            if r.status_code != 200:
                out["exists"], out["api_status"] = False, r.status_code
                return out
            j = r.json()
            out["exists"] = True
            out["licence"] = ((j.get("license") or {}).get("key")) or "none declared"
            t = _get(c, f"https://gitlab.com/api/v4/projects/{pid}/repository/tree",
                     params={"recursive": "true", "per_page": 100})
            if t.status_code == 200:
                out["hdl_files"] = sum(bool(HDL.search(x.get("path", ""))) for x in t.json() if x.get("type") == "blob")
    except (httpx.HTTPError, ValueError) as e:
        out["error"] = f"{type(e).__name__}: {e}"[:200]
    return out


COLS = ["url", "found_in", "kind", "repo", "http_status", "exists", "hdl_files", "licence", "date", "error"]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="paperc.codelinks")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("collect")
    sub.add_parser("check")
    a = ap.parse_args(argv)
    if a.cmd == "collect":
        rows = collect()
        X.write_csv(LINKS, rows, ["url", "found_in"])
        print(f"{len(rows)} links -> {LINKS}")
        return 0
    links = X.read_csv(LINKS)
    done = {e["url"]: e for e in X.read_jsonl(CACHE)}
    with httpx.Client(timeout=30, follow_redirects=True, headers={"User-Agent": UA}) as c:
        for ln in links:
            if ln["url"] in done:
                continue
            e = check_one(c, ln["url"])
            with CACHE.open("a") as f:
                f.write(json.dumps(e, sort_keys=True) + "\n")
            done[ln["url"]] = e
    out = [{**done[ln["url"]], "found_in": ln["found_in"]} for ln in links]
    X.write_csv(OUT, out, COLS)
    print(f"{len(out)} links checked -> {OUT}; repos with HDL: "
          f"{sum(1 for o in out if (o.get('hdl_files') or 0) > 0)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
