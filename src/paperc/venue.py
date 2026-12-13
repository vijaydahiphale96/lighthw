"""PRD-01 FR-9, FR-10, AC-5: venue snapshots and the venue.yaml check.

    python -m paperc.venue fetch --out <paper>/venue          (net mode, no key)
    python -m paperc.venue check <paper>/venue.yaml            (tool mode)

`fetch` saves each page as HTML under <out>/snapshots/<YYYY-MM-DD>/ with a manifest
(URL, HTTP status, SHA-256, bytes, UTC time). A page that answers with a bot-check page
is saved as it came and marked `bot-check`; the check is never solved or bypassed
(edit E6: tches.iacr.org sits behind one, so the TCHES 2027 call and instructions come
from the CHES 2027 site).

`check` enforces AC-5: every field in venue.yaml either has `value`, `source` (a snapshot
listed in a manifest, whose bytes still match its SHA-256) and `quote` (text found verbatim,
after whitespace and entity normalization, in that snapshot), or has `value: unclear` and a
`question` for Vijay.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import yaml

UA = "paperc-venue/1.0 (research tooling; one fetch per page)"

# (slug, url, venue). CHES 2027 pages are the official TCHES 2027 call and instructions.
PAGES = [
    ("ches2027-callforpapers", "https://ches.iacr.org/2027/callforpapers.php", "tches"),
    ("ches2027-papersubmission", "https://ches.iacr.org/2027/papersubmission.php", "tches"),
    ("ches2027-aipolicy", "https://ches.iacr.org/2027/aipolicy.php", "tches"),
    ("ches2027-artifacts", "https://ches.iacr.org/2027/artifacts.php", "tches"),
    ("ches2027-registration", "https://ches.iacr.org/2027/registration.php", "tches"),
    ("tches-submission", "https://tches.iacr.org/index.php/TCHES/submission", "tches"),
    ("tches-faq", "https://tches.iacr.org/index.php/TCHES/faq", "tches"),
    ("cic-home", "https://cic.iacr.org/", "cic"),
    ("cic-callforpapers", "https://cic.iacr.org/callforpapers", "cic"),
    ("cic-faq", "https://cic.iacr.org/page/faq", "cic"),
    ("publish-iacrj", "https://publish.iacr.org/iacrj", "class"),
    ("publish-iacrcc", "https://publish.iacr.org/iacrcc", "class"),
]

BOT_MARKERS = ("anubis", "making sure you're not a bot", "checking your browser", "cf-challenge")


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def page_text(raw: str) -> str:
    """Visible text: no scripts, styles or tags; entities decoded; whitespace collapsed."""
    t = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", raw)
    t = re.sub(r"(?s)<!--.*?-->", " ", t)
    t = re.sub(r"<[^>]+>", " ", t)
    return norm(html.unescape(t))


def norm(s: str) -> str:
    s = s.replace(" ", " ").replace("’", "'").replace("‘", "'")
    s = s.replace("“", '"').replace("”", '"').replace("–", "-").replace("—", "-")
    return re.sub(r"\s+", " ", s).strip()


def fetch(out: Path) -> int:
    import httpx

    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    snap = out / "snapshots" / day
    snap.mkdir(parents=True, exist_ok=True)
    rows = []
    with httpx.Client(timeout=60, follow_redirects=True, headers={"User-Agent": UA}) as c:
        for slug, url, venue in PAGES:
            row = {"slug": slug, "url": url, "venue": venue,
                   "fetched_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
            try:
                r = c.get(url)
                body = r.content
                row.update(status=r.status_code, final_url=str(r.url), bytes=len(body), sha256=sha256(body))
                text = body.decode("utf-8", "replace").lower()
                row["note"] = "bot-check" if any(m in text for m in BOT_MARKERS) else (
                    "ok" if r.status_code == 200 else f"http-{r.status_code}")
                (snap / f"{slug}.html").write_bytes(body)
                row["file"] = f"snapshots/{day}/{slug}.html"
            except httpx.HTTPError as e:
                row.update(status=None, note=f"error: {type(e).__name__}")
            rows.append(row)
            print(f"{row['note']:10} {row.get('status')} {url}")
            time.sleep(1.0)
    (snap / "manifest.json").write_text(json.dumps(rows, indent=2, sort_keys=True) + "\n")
    return 0


def manifests(venue_dir: Path) -> dict[str, dict]:
    out = {}
    for m in sorted(venue_dir.glob("snapshots/*/manifest.json")):
        for row in json.loads(m.read_text()):
            if row.get("file"):
                out[row["file"]] = row
    return out


def check(path: Path) -> int:
    venue_dir = path.parent / "venue"
    known = manifests(venue_dir)
    doc = yaml.safe_load(path.read_text())
    fails, unclear, n = [], [], 0
    texts: dict[str, str] = {}

    def walk(node, where):
        nonlocal n
        if isinstance(node, dict) and "value" in node:
            n += 1
            if node["value"] == "unclear":
                if not str(node.get("question", "")).strip():
                    fails.append(f"{where}: unclear without a question")
                else:
                    unclear.append(f"{where}: {node['question']}")
                return
            src, quote = node.get("source"), node.get("quote")
            if not src or not quote:
                fails.append(f"{where}: needs source and quote (or value: unclear)")
                return
            srcs = src if isinstance(src, list) else [src]
            quotes = quote if isinstance(quote, list) else [quote]
            for s in srcs:
                if s not in known:
                    fails.append(f"{where}: source {s} is not in any snapshot manifest")
                    return
                if s not in texts:
                    b = (venue_dir / s).read_bytes()
                    if sha256(b) != known[s]["sha256"]:
                        fails.append(f"{where}: {s} no longer matches its SHA-256")
                        return
                    texts[s] = page_text(b.decode("utf-8", "replace"))
            for q in quotes:
                if not any(norm(q) in texts[s] for s in srcs):
                    fails.append(f"{where}: quote not found in {', '.join(srcs)}: {q[:80]!r}")
            return
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, f"{where}.{k}" if where else k)
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, f"{where}[{i}]")

    walk({k: v for k, v in doc.items() if k not in ("meta",)}, "")
    for f in fails:
        print("FAIL", f)
    for u in unclear:
        print("UNCLEAR", u)
    print(f"{n} fields: {n - len(fails) - len(unclear)} sourced, {len(unclear)} unclear, {len(fails)} failing")
    return 1 if fails or n == 0 else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="paperc.venue")
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--out", type=Path, required=True)
    c = sub.add_parser("check")
    c.add_argument("yaml", type=Path)
    a = ap.parse_args(argv)
    return fetch(a.out) if a.cmd == "fetch" else check(a.yaml)


if __name__ == "__main__":
    sys.exit(main())
