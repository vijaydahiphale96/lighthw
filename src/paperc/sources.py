"""PRD-04 FR-1, FR-2b, FR-2d, FR-3: free full-text copies, the needs-copy list, coverage, page text.

    python -m paperc.sources meta                     net: OpenAlex work records (locations, authors) per paper
    python -m paperc.sources fetch-oa [--ids FILE]    net: the FR-1 sources in order, every attempt logged
    python -m paperc.sources fetch-url --paper ID --url URL --why TEXT
                                                      net: one URL the chat's title web search accepted (edit F2)
    python -m paperc.sources build                    tool: sources/sources.csv from the attempts, manual.csv and disk
    python -m paperc.sources needs-copy               tool: sources/needs-copy.csv (FR-2b)
    python -m paperc.sources coverage [--final]       tool: sources/coverage.md (FR-2d)
    python -m paperc.sources text                     tool: pdftotext -layout per page (FR-3)
    python -m paperc.sources hosts                    tool: every host a kept PDF came from (AC-3)

FR-1 order (each step logs at least one line in `sources/oa-attempts.jsonl` per paper):
  1 openalex       OpenAlex `best_oa_location` and every `locations` entry that is open and has a PDF URL
  2 unpaywall      Unpaywall by DOI, every OA location (UNPAYWALL_EMAIL, sent only to api.unpaywall.org)
  3 arxiv-eprint   arXiv and IACR ePrint by ID, then by title (title >= 0.9 similar and authors match)
  4 open-publisher open publisher landing pages (only where OpenAlex or Unpaywall marks them open, edit F3)
  5 repository     repository landing pages from OpenAlex; Crossref PDF links under a Creative Commons licence
  6 core           CORE by DOI and title, only with CORE_API_KEY; otherwise logged as skipped
  7 web-search     the chat's own title search (edit F2): `fetch-url`, only for papers with no copy
  8 thesis         an open OpenAlex dissertation by one of the authors that names the paper's title

Edit F1: the search stops at the first copy of the published version; a preprint or thesis copy keeps
it looking for the published one. Every later step still logs `skipped: found-earlier`.

A downloaded file counts only if it is a PDF and its first three pages carry the paper's title (a
thesis: anywhere in its text). Hosts that hold copies uploaded by someone other than the author, and
shadow libraries, are refused whatever the metadata says (`DENY_HOSTS`). PDFs, page texts and raw
responses are git-ignored (AGENTS section 4). UNPAYWALL_EMAIL, CORE_API_KEY and OPENALEX_API_KEY are
scrubbed from every logged URL, message and raw file; none is ever printed.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urljoin, urlparse

import httpx

from paperc import net
from paperc.refs import norm, sim

ROOT = Path(__file__).resolve().parents[2]
INCLUDED = ROOT / "screen" / "included.csv"
FINAL = ROOT / "screen" / "included-final.csv"
ABSTRACTS = ROOT / "search" / "abstracts"
EPRINT_RECORDS = ROOT / "search" / "raw" / "eprint-oai" / "records.json"
SRC = ROOT / "sources"
PDF = SRC / "pdf"
TEXT = SRC / "text"
RAW = SRC / "raw"
META = RAW / "openalex-works.jsonl"
ATTEMPTS = SRC / "oa-attempts.jsonl"
SOURCES_CSV = SRC / "sources.csv"
MANUAL = SRC / "manual.csv"
WEBSEARCH = SRC / "web-search.jsonl"
NEEDS = SRC / "needs-copy.csv"
COVERAGE = SRC / "coverage.md"
TEXTINFO = SRC / "text-info.csv"

STEPS = {1: "openalex", 2: "unpaywall", 3: "arxiv-eprint", 4: "open-publisher", 5: "repository",
         6: "core", 7: "web-search", 8: "thesis"}
RANK = {"published": 3, "preprint": 2, "thesis": 1}
TITLE_SIM = 0.9
UA = "paperc-fetch/1.0 (research tooling; free copies only)"
MAX_BYTES = 80_000_000
WORKERS = 6

# Never a copy uploaded by someone other than the author, never a shadow library (AGENTS section 4).
DENY_HOSTS = ("researchgate.net", "academia.edu", "scribd.com", "semanticscholar.org", "citeseerx",
              "psu.edu", "sci-hub", "libgen", "library.lol", "z-lib", "1lib", "annas-archive", "docplayer",
              "studocu", "dokumen.pub", "vdocuments", "pdfcoffee", "doku.pub", "documents.pub",
              "issuu.com", "slideshare", "coursehero", "scholar.archive.org", "web.archive.org")
PREPRINT_HOSTS = ("arxiv.org", "eprint.iacr.org", "techrxiv.org")


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def host(url: str | None) -> str:
    try:
        return (urlparse(url or "").hostname or "").lower()
    except ValueError:
        return ""


def denied(url: str | None) -> str | None:
    h = host(url)
    for d in DENY_HOSTS:
        if d in h:
            return d
    return None


# ----------------------------------------------------------------------------- secrets

def _secrets() -> list[str]:
    return [v for v in (os.environ.get(k, "").strip() for k in ("UNPAYWALL_EMAIL", "CORE_API_KEY",
                                                                  "OPENALEX_API_KEY")) if v]


def scrub(text):
    if not isinstance(text, str):
        return text
    for s in _secrets():
        text = text.replace(s, "[REDACTED]").replace(quote(s), "[REDACTED]").replace(quote(s, safe=""), "[REDACTED]")
    return text


# ----------------------------------------------------------------------------- papers

def load_papers(path: Path = INCLUDED) -> list[dict]:
    with path.open() as f:
        return list(csv.DictReader(f))


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]


def abstract_of(pid: str) -> str:
    p = ABSTRACTS / f"{pid}.txt"
    return p.read_text().strip() if p.exists() else ""


# ----------------------------------------------------------------------------- HTTP

class Fetched:
    def __init__(self, status: int, url: str, ctype: str, body: bytes, headers=None):
        self.status, self.url, self.ctype, self.body = status, url, ctype, body
        self.headers = headers or {}

    def bot_check(self) -> bool:
        """A bot-detection challenge (e.g. Cloudflare on eprint.iacr.org). Never bypassed."""
        if self.status not in (202, 403, 418, 429, 503):
            return False
        head = self.body[:20000].lower()
        return self.headers.get("cf-mitigated", "").lower() == "challenge" or any(
            s in head for s in (b"challenges.cloudflare.com", b"captcha", b"anubis", b"not a robot",
                                b"are you a robot", b"verify you are human", b"making sure you"))

    def text(self) -> str:
        return self.body.decode("utf-8", "replace")


_host_lock = threading.Lock()
_host_last: dict[str, float] = {}
HOST_GAP = {"export.arxiv.org": 3.1, "arxiv.org": 1.0, "eprint.iacr.org": 1.0, "api.core.ac.uk": 6.5}


def _pace(url: str) -> None:
    h = host(url)
    gap = HOST_GAP.get(h, 0.3)
    with _host_lock:
        wait = _host_last.get(h, 0) + gap - time.monotonic()
        _host_last[h] = time.monotonic() + max(wait, 0)
    if wait > 0:
        time.sleep(wait)


def http_get(url: str, *, params=None, headers=None, tries: int = 4, max_bytes: int = MAX_BYTES) -> Fetched:
    """GET with back-off. Raises RuntimeError (scrubbed) on failure; 4xx other than 429 are returned."""
    params = net.with_key(url, params)
    h = {"User-Agent": UA, **(headers or {})}
    delay, last = 2.0, None
    for _ in range(tries):
        _pace(url)
        try:
            with httpx.Client(timeout=httpx.Timeout(60, connect=20), follow_redirects=True) as c:
                with c.stream("GET", url, params=params, headers=h) as r:
                    if r.status_code in (429, 500, 502, 503, 504):
                        last = f"HTTP {r.status_code}"
                        ra = r.headers.get("Retry-After")
                        time.sleep(min(float(ra) if (ra or "").isdigit() else delay, 60))
                        delay *= 2
                        continue
                    buf = bytearray()
                    for chunk in r.iter_bytes():
                        buf += chunk
                        if len(buf) > max_bytes:
                            raise RuntimeError(f"larger than {max_bytes} bytes")
                    return Fetched(r.status_code, scrub(str(r.url)), r.headers.get("content-type", ""), bytes(buf),
                                   {k.lower(): v for k, v in r.headers.items()})
        except (httpx.HTTPError, httpx.InvalidURL) as e:
            last = f"{type(e).__name__}: {e}"
            time.sleep(delay)
            delay *= 2
    raise RuntimeError(scrub(f"giving up on {url}: {last}"))


def get_json(url: str, **kw) -> dict | None:
    r = http_get(url, max_bytes=20_000_000, **kw)
    if r.status != 200:
        return None
    try:
        return json.loads(r.body)
    except ValueError:
        return None


# ----------------------------------------------------------------------------- metadata

OA_SELECT = "id,doi,title,display_name,publication_year,type,ids,authorships,primary_location,locations," \
            "best_oa_location,open_access"


def surnames(names: list[str]) -> set[str]:
    out = set()
    for n in names:
        n = norm(n)
        if n:
            out.add(n.split()[-1])
    return out


def authors_match(a: set[str], b: set[str]) -> bool:
    if not a or not b:
        return False
    need = max(1, (min(len(a), len(b)) + 1) // 2)
    return len(a & b) >= need


def fetch_meta(papers: list[dict], out: Path = META) -> int:
    """OpenAlex work records for every paper (by OpenAlex ID, else by DOI), cached in sources/raw/."""
    have = {e["paper_id"] for e in read_jsonl(out)}
    todo = [p for p in papers if p["cand_id"] not in have]
    by_oa = [p for p in todo if p["openalex"]]
    by_doi = [p for p in todo if not p["openalex"] and p["doi"]]
    out.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with out.open("a") as f:
        for key, group, fmt in (("openalex", by_oa, lambda p: p["openalex"]),
                                ("doi", by_doi, lambda p: "https://doi.org/" + p["doi"])):
            for i in range(0, len(group), 50):
                chunk = group[i:i + 50]
                vals = "|".join(fmt(p) for p in chunk)
                d = get_json("https://api.openalex.org/works",
                             params={"filter": f"{key}:{vals}", "per-page": 50, "select": OA_SELECT})
                res = (d or {}).get("results", [])
                for p in chunk:
                    w = None
                    for r in res:
                        if key == "openalex" and r["id"].rsplit("/", 1)[-1] == p["openalex"]:
                            w = r
                        if key == "doi" and (r.get("doi") or "").lower().endswith(p["doi"].lower()):
                            w = r
                    f.write(json.dumps({"paper_id": p["cand_id"], "date": now(), "work": w}, sort_keys=True) + "\n")
                    n += 1
    return n


def load_meta(path: Path = META) -> dict[str, dict]:
    return {e["paper_id"]: e.get("work") or {} for e in read_jsonl(path)}


# ----------------------------------------------------------------------------- PDF checks

def pdf_text(path: Path, first: int | None = None, last: int | None = None, layout: bool = False) -> str:
    cmd = ["pdftotext", "-q"]
    if layout:
        cmd.append("-layout")
    if first:
        cmd += ["-f", str(first)]
    if last:
        cmd += ["-l", str(last)]
    cmd += [str(path), "-"]
    try:
        return subprocess.run(cmd, capture_output=True, timeout=180).stdout.decode("utf-8", "replace")
    except (subprocess.TimeoutExpired, OSError):
        return ""


def squash(s: str) -> str:
    return norm(s).replace(" ", "")


def title_on(text: str, title: str) -> bool:
    """The paper's title is in the text: as a run of characters (spaces and hyphenation ignored), or
    at least 90% of its words of 3+ letters appear."""
    t, x = squash(title), squash(text)
    if not t:
        return False
    if t[:120] in x:
        return True
    words = [w for w in norm(title).split() if len(w) >= 3]
    have = set(norm(text).split())
    return bool(words) and sum(w in have for w in words) / len(words) >= 0.9


REFS_HEAD = re.compile(r"^\s*(?:\d+\s*)?(references|bibliography|literature cited|works cited)\s*$", re.I | re.M)


def thesis_reports(text: str, title: str) -> bool:
    """A thesis stands in for the paper only if it names the paper's title outside its reference list
    (a list of the author's publications, or a chapter that says it is based on the paper). A title
    found only after the last References or Bibliography heading is a citation, not the same results."""
    heads = [m.start() for m in REFS_HEAD.finditer(text)]
    body = text[:heads[-1]] if heads else text
    return title_on(body, title) if heads else False


def citation_pdf_url(page: str, base: str) -> str | None:
    for m in re.finditer(r"<meta\s+[^>]*>", page, re.I):
        tag = m.group(0)
        if re.search(r"name\s*=\s*[\"']citation_pdf_url[\"']", tag, re.I):
            c = re.search(r"content\s*=\s*[\"']([^\"']+)[\"']", tag, re.I)
            if c:
                return urljoin(base, html.unescape(c.group(1).strip()))
    return None


def meta_authors(page: str) -> list[str]:
    out = []
    for m in re.finditer(r"<meta\s+[^>]*>", page, re.I):
        tag = m.group(0)
        if re.search(r"name\s*=\s*[\"']citation_author[\"']", tag, re.I):
            c = re.search(r"content\s*=\s*[\"']([^\"']+)[\"']", tag, re.I)
            if c:
                out.append(html.unescape(c.group(1)))
    return out


# ----------------------------------------------------------------------------- one paper

def version_of(loc: dict) -> str:
    v = (loc.get("version") or "").lower()
    if v.startswith("published"):
        return "published"
    if v.startswith(("accepted", "submitted")):
        return "preprint"
    src = (loc.get("source") or {})
    h = host(loc.get("pdf_url") or loc.get("landing_page_url"))
    if any(x in h for x in PREPRINT_HOSTS) or src.get("type") == "repository":
        return "preprint"
    return "published"


class PaperRun:
    """Runs the FR-1 steps for one paper; appends its attempts; keeps the best PDF in sources/pdf/."""

    def __init__(self, p: dict, work: dict, ctx: "Context"):
        self.p, self.w, self.ctx = p, work or {}, ctx
        self.pid, self.title = p["cand_id"], p["title"]
        self.best: dict | None = None
        self.tried: set[str] = set()
        self.lines: list[dict] = []
        auth = [a.get("author", {}).get("display_name", "") for a in self.w.get("authorships") or []]
        self.authors = surnames(auth)
        self.author_ids = [a.get("author", {}).get("id", "").rsplit("/", 1)[-1]
                           for a in self.w.get("authorships") or [] if a.get("author", {}).get("id")]

    def log(self, step: int, status: str, **kw) -> None:
        e = {"paper_id": self.pid, "step": step, "source": STEPS[step], "status": status, "date": now(), **kw}
        self.lines.append({k: scrub(v) for k, v in e.items()})

    def done(self) -> bool:
        return bool(self.best and self.best["version"] == "published")

    # A candidate is (url, version, kind: pdf|landing, evidence).
    def try_url(self, step: int, url: str, version: str, kind: str, evidence: str, thesis: bool = False) -> None:
        if not url:
            return
        if url in self.tried:
            self.log(step, "skipped", reason="already-tried", url=url)
            return
        self.tried.add(url)
        d = denied(url)
        if d:
            self.log(step, "refused", reason=f"host not allowed ({d})", url=url, evidence=evidence)
            return
        try:
            r = http_get(url)
        except RuntimeError as e:
            self.log(step, "failed", reason=str(e)[:300], url=url, evidence=evidence)
            return
        d = denied(r.url)
        if d:
            self.log(step, "refused", reason=f"redirected to a host not allowed ({d})", url=url, final_url=r.url)
            return
        if r.bot_check():
            self.log(step, "blocked", reason="bot check (Cloudflare challenge); not bypassed, listed for Vijay",
                     url=url, version=version, evidence=evidence)
            return
        if r.status != 200:
            self.log(step, "failed", reason=f"HTTP {r.status}", url=url, final_url=r.url, evidence=evidence)
            return
        body = r.body
        if not body[:1024].lstrip().startswith(b"%PDF") and b"%PDF" not in body[:1024]:
            if kind == "landing":
                pdf = citation_pdf_url(r.text(), r.url)
                if pdf and pdf not in self.tried:
                    self.log(step, "followed", reason="landing page citation_pdf_url", url=url, next_url=pdf)
                    return self.try_url(step, pdf, version, "pdf", evidence + "; landing page", thesis)
            self.log(step, "failed", reason=f"not a PDF ({r.ctype[:60] or 'no content-type'})", url=url,
                     final_url=r.url, evidence=evidence)
            return
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False, dir=self.ctx.tmp) as t:
            t.write(body)
            tmp = Path(t.name)
        try:
            text = pdf_text(tmp) if thesis else pdf_text(tmp, 1, 3)
            if not text.strip():
                ok, why = False, "no text layer on the first pages"
                if not thesis:   # a scanned copy: keep it, marked; the title can't be checked mechanically
                    ok, why = True, "no-text-layer"
            else:
                ok = thesis_reports(text, self.title) if thesis else title_on(text, self.title)
                why = "title found" if ok else ("paper title not named before the thesis's reference list"
                                               if thesis else "title not on the first 3 pages")
            if not ok:
                self.log(step, "failed", reason=why, url=url, final_url=r.url, sha256=sha256(body), evidence=evidence)
                return
            better = not self.best or RANK[version] > RANK[self.best["version"]]
            self.log(step, "found", url=url, final_url=r.url, host=host(r.url), sha256=sha256(body), bytes=len(body),
                     version=version, evidence=evidence, check=why, kept=better)
            if better:
                PDF.mkdir(parents=True, exist_ok=True)
                shutil.move(str(tmp), PDF / f"{self.pid}.pdf")
                self.best = {"version": version, "url": url, "sha256": sha256(body), "step": step}
        finally:
            tmp.unlink(missing_ok=True)

    def step(self, n: int, cands) -> None:
        if self.done() or (n == 8 and self.best):
            self.log(n, "skipped", reason=f"found-earlier ({self.best['version']}, step {self.best['step']})")
            return
        try:
            cands = list(cands())
        except RuntimeError as e:
            self.log(n, "failed", reason=f"lookup failed: {str(e)[:300]}")
            return
        if isinstance(cands, list) and cands and isinstance(cands[0], str):   # a reason, no candidates
            self.log(n, "no-copy", reason=cands[0])
            return
        if not cands:
            self.log(n, "no-copy", reason="no candidate location")
            return
        for url, version, kind, ev in cands:
            if self.done():
                break
            self.try_url(n, url, version, kind, ev, thesis=(n == 8))

    # ------------------------------------------------------------------ steps
    def s1(self):
        locs = []
        if self.w.get("best_oa_location"):
            locs.append(self.w["best_oa_location"])
        locs += self.w.get("locations") or []
        if not self.w:
            yield "no OpenAlex record"
            return
        for loc in locs:
            if loc.get("is_oa") and loc.get("pdf_url"):
                yield loc["pdf_url"], version_of(loc), "pdf", f"OpenAlex location is_oa, {loc.get('version')}"

    def s2(self):
        doi = self.p.get("doi")
        if not doi:
            yield "no DOI"
            return
        email = os.environ.get("UNPAYWALL_EMAIL", "").strip()
        if not email:
            yield "UNPAYWALL_EMAIL not set"
            return
        d = get_json(f"https://api.unpaywall.org/v2/{quote(doi)}", params={"email": email})
        if d is None:
            yield "Unpaywall has no record"
            return
        self.ctx.raw("unpaywall", self.pid, d)
        self.unpaywall = d
        locs = d.get("oa_locations") or []
        if not locs:
            yield f"Unpaywall: not OA ({d.get('oa_status')})"
            return
        for loc in locs:
            v = "published" if (loc.get("version") or "").startswith("published") else "preprint"
            ev = f"Unpaywall {loc.get('host_type')} {loc.get('version')} {loc.get('license')}"
            if loc.get("url_for_pdf"):
                yield loc["url_for_pdf"], v, "pdf", ev
            elif loc.get("url_for_landing_page"):
                yield loc["url_for_landing_page"], v, "landing", ev

    def s3(self):
        got = False
        if self.p.get("arxiv"):
            got = True
            yield f"https://arxiv.org/pdf/{self.p['arxiv']}", "preprint", "pdf", "arXiv ID"
        if self.p.get("eprint"):
            got = True
            yield f"https://eprint.iacr.org/{self.p['eprint']}.pdf", "preprint", "pdf", "ePrint ID"
        if self.done():
            return
        # by title: arXiv API, then the cached ePrint harvest (PRD-02 edit E1)
        t = re.sub(r"[^\w\s-]", " ", self.title)
        d = http_get("https://export.arxiv.org/api/query",
                     params={"search_query": f'ti:"{" ".join(t.split()[:20])}"', "max_results": 5})
        for e in re.findall(r"<entry>(.*?)</entry>", d.text(), re.S):
            et = re.search(r"<title>(.*?)</title>", e, re.S)
            aid = re.search(r"<id>https?://arxiv.org/abs/([^<]+?)(v\d+)?</id>", e)
            names = re.findall(r"<name>(.*?)</name>", e)
            if et and aid and sim(html.unescape(et.group(1)), self.title) >= TITLE_SIM:
                if authors_match(self.authors, surnames(names)):
                    got = True
                    yield f"https://arxiv.org/pdf/{aid.group(1)}", "preprint", "pdf", "arXiv title and authors match"
                else:
                    self.log(3, "refused", reason="arXiv title matches, authors don't", url=f"arxiv:{aid.group(1)}")
        for r in self.ctx.eprint_hits(self.title):
            if r["id"] == self.p.get("eprint"):
                continue
            page = http_get(f"https://eprint.iacr.org/{r['id']}")
            names = meta_authors(page.text()) if page.status == 200 else []
            if authors_match(self.authors, surnames(names)):
                got = True
                yield f"https://eprint.iacr.org/{r['id']}.pdf", "preprint", "pdf", "ePrint title and authors match"
            else:
                self.log(3, "refused", reason="ePrint title matches, authors don't (or unknown)",
                         url=f"eprint:{r['id']}")
        if not got:
            yield "no arXiv or ePrint ID, no title match"

    def s4(self):
        if not self.w:
            yield "no OpenAlex record"
            return
        any_ = False
        for loc in self.w.get("locations") or []:
            src = loc.get("source") or {}
            if src.get("type") in ("journal", "conference", "book series", "ebook platform") and loc.get("is_oa") \
                    and loc.get("landing_page_url"):
                any_ = True
                yield loc["landing_page_url"], version_of(loc), "landing", \
                    f"OpenAlex publisher location is_oa ({loc.get('license')})"
        oa = self.w.get("open_access") or {}
        if oa.get("is_oa") and self.p.get("doi") and oa.get("oa_status") in ("gold", "diamond", "hybrid", "bronze"):
            any_ = True
            yield f"https://doi.org/{self.p['doi']}", "published", "landing", f"OpenAlex open_access {oa.get('oa_status')}"
        if not any_:
            yield f"no publisher location marked open (OpenAlex oa_status {oa.get('oa_status')})"

    def s5(self):
        any_ = False
        for loc in self.w.get("locations") or []:
            src = loc.get("source") or {}
            if src.get("type") == "repository" and loc.get("landing_page_url") and not loc.get("pdf_url"):
                any_ = True
                yield loc["landing_page_url"], version_of(loc), "landing", \
                    f"OpenAlex repository {src.get('display_name')}"
        if self.p.get("doi"):
            d = get_json(f"https://api.crossref.org/works/{quote(self.p['doi'])}")
            msg = (d or {}).get("message") or {}
            cc = any("creativecommons.org" in (lic.get("URL") or "") for lic in msg.get("license") or [])
            for ln in msg.get("link") or []:
                if cc and "pdf" in (ln.get("content-type") or ""):
                    any_ = True
                    yield ln["URL"], "published", "pdf", "Crossref link under a Creative Commons licence"
        if not any_:
            yield "no repository landing page or CC-licensed Crossref link"

    def s6(self):
        key = os.environ.get("CORE_API_KEY", "").strip()
        if not key:
            yield "skipped: CORE_API_KEY not set"
            return
        qs = []
        if self.p.get("doi"):
            qs.append(f'doi:"{self.p["doi"]}"')
        qs.append(f'title:"{re.sub(chr(34), " ", self.title)}"')
        seen = False
        for q in qs:
            d = get_json("https://api.core.ac.uk/v3/search/works", params={"q": q, "limit": 5},
                         headers={"Authorization": f"Bearer {key}"})
            for r in (d or {}).get("results", []):
                if sim(r.get("title") or "", self.title) < TITLE_SIM:
                    continue
                names = [a.get("name", "") for a in r.get("authors") or []]
                if not authors_match(self.authors, surnames(names)):
                    continue
                if r.get("downloadUrl"):
                    seen = True
                    yield r["downloadUrl"], "preprint", "pdf", "CORE title and authors match"
        if not seen:
            yield "CORE: no matching record with a download"

    def s8(self):
        if not self.author_ids:
            yield "no OpenAlex author IDs"
            return
        y = int(self.p["year"] or 0)
        d = get_json("https://api.openalex.org/works", params={
            "filter": f"authorships.author.id:{'|'.join(self.author_ids[:20])},type:dissertation,is_oa:true,"
                      f"publication_year:{y - 3}-{y + 4}",
            "per-page": 25, "select": "id,title,best_oa_location,locations"})
        got = False
        for r in (d or {}).get("results", []):
            for loc in [r.get("best_oa_location") or {}] + (r.get("locations") or []):
                u = loc.get("pdf_url") or loc.get("landing_page_url")
                if loc.get("is_oa") and u:
                    got = True
                    yield u, "thesis", "pdf" if loc.get("pdf_url") else "landing", \
                        f"OpenAlex dissertation {r['id'].rsplit('/', 1)[-1]}: {r.get('title')}"[:300]
                    break
        if not got:
            yield "no open dissertation by these authors"

    def run(self) -> dict:
        for n, fn in ((1, self.s1), (2, self.s2), (3, self.s3), (4, self.s4), (5, self.s5), (6, self.s6)):
            self.step(n, fn)
        if self.best:
            self.log(7, "skipped", reason=f"found-earlier ({self.best['version']}, step {self.best['step']})")
        else:
            self.log(7, "pending", reason="no copy after the automatic steps: the chat's title web search (edit F2)")
        self.step(8, self.s8)
        return {"paper_id": self.pid, "best": self.best}


class Context:
    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.lock = threading.Lock()
        self._eprint = None

    def raw(self, kind: str, pid: str, obj) -> None:
        p = RAW / kind / f"{pid}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(scrub(json.dumps(obj, sort_keys=True)))

    def eprint_hits(self, title: str) -> list[dict]:
        with self.lock:
            if self._eprint is None:
                recs = json.loads(EPRINT_RECORDS.read_text()) if EPRINT_RECORDS.exists() else []
                self._eprint = [(set(w for w in norm(r.get("title") or "").split() if len(w) >= 3), r)
                                for r in recs]
        words = set(w for w in norm(title).split() if len(w) >= 3)
        out = []
        for ws, r in self._eprint:   # cheap word overlap first, then the 0.9 title similarity
            if ws and words and len(ws & words) / len(ws | words) >= 0.6 and sim(r["title"], title) >= TITLE_SIM:
                out.append(r)
        return out[:3]


def scratch() -> Path:
    """A temporary folder; the image's root is read-only, so TMPDIR (/scratch/tmp) is made first."""
    base = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
    base.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix="fetch-", dir=base))


def fetch_oa(papers: list[dict], meta: dict[str, dict], attempts: Path = ATTEMPTS, workers: int = WORKERS) -> dict:
    done = {e["paper_id"] for e in read_jsonl(attempts) if e.get("step") == 8}
    todo = [p for p in papers if p["cand_id"] not in done]
    lock = threading.Lock()
    tmp = scratch()
    ctx = Context(tmp)
    stats = Counter()

    def one(p):
        pr = PaperRun(p, meta.get(p["cand_id"]) or {}, ctx)
        try:
            res = pr.run()
        except Exception as e:   # one paper's error never stops the run; it is logged and retried next run
            pr.lines = [x for x in pr.lines if x["step"] != 8]
            pr.log(1, "error", reason=f"{type(e).__name__}: {str(e)[:300]}")
            res = {"best": None, "error": True}
        with lock:
            attempts.parent.mkdir(parents=True, exist_ok=True)
            with attempts.open("a") as f:
                for x in pr.lines:
                    f.write(json.dumps(x, sort_keys=True) + "\n")
            stats["error" if res.get("error") else (res["best"]["version"] if res["best"] else "none")] += 1
            n = sum(stats.values())
            if n % 25 == 0:
                print(f"{n}/{len(todo)} {dict(stats)}", flush=True)

    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(one, todo))
    shutil.rmtree(tmp, ignore_errors=True)
    return {"papers": len(todo), "skipped_already_done": len(papers) - len(todo), **stats}


def same_url(a: str, b: str) -> bool:
    """Two spellings of one URL: scheme, a leading `www.` and a trailing slash don't matter."""
    def k(u: str) -> str:
        u = re.sub(r"^https?://", "", (u or "").strip(), flags=re.I)
        return re.sub(r"^www\.", "", u, flags=re.I).rstrip("/")
    return k(a) == k(b)


def accepted_reason(rec: dict) -> str:
    """The reason the title search gave for its accepted URL (Dec 15: `www.` once hid a publisher OA reason)."""
    url = rec.get("accepted_url") or ""
    acc = [c for c in rec.get("considered") or [] if c.get("verdict") == "accept"]
    hit = next((c for c in acc if same_url(c.get("url", ""), url)), None)
    if hit is None and len(acc) == 1:
        hit = acc[0]
    return (hit or {}).get("reason") or ""


def search_trail_lines(attempts: Path = ATTEMPTS, websearch: Path = WEBSEARCH) -> list[dict]:
    """Step 7's outcome in the attempt trail (AC-3): one `no-copy` line for each paper the title web search
    looked at without an accepted URL, unless the trail has it already. Idempotent."""
    have = {e["paper_id"] for e in read_jsonl(attempts) if e.get("step") == 7 and e.get("check") == "title web search"}
    last: dict[str, dict] = {}
    for rec in read_jsonl(websearch):
        last[rec["paper_id"]] = rec
    out = []
    for pid, rec in sorted(last.items()):
        if pid in have or rec.get("accepted_url"):
            continue
        refused = sum(1 for c in rec.get("considered") or [] if c.get("verdict") == "refuse")
        out.append({"paper_id": pid, "step": 7, "source": STEPS[7], "status": "no-copy", "check": "title web search",
                    "date": rec.get("logged_utc") or now(), "queries": len(rec.get("queries") or []),
                    "reason": f"title web search ({rec.get('date')}): no allowed copy; {refused} result(s) refused, "
                              f"reasons in sources/web-search.jsonl"})
    return out


def fetch_url(pid: str, url: str, why: str, papers: list[dict], meta: dict[str, dict],
              attempts: Path = ATTEMPTS) -> dict:
    """Edit F2: download one URL the chat's title web search accepted, with the same checks."""
    p = next((x for x in papers if x["cand_id"] == pid), None)
    if not p:
        raise SystemExit(f"{pid} is not an included paper")
    tmp = scratch()
    pr = PaperRun(p, meta.get(pid) or {}, Context(tmp))
    cur = PDF / f"{pid}.pdf"
    if cur.exists():
        prev = [e for e in read_jsonl(attempts) if e["paper_id"] == pid and e.get("kept")]
        if prev:
            pr.best = {"version": prev[-1]["version"], "url": prev[-1]["url"], "sha256": prev[-1]["sha256"],
                       "step": prev[-1]["step"]}
    # An author, lab or repository copy found by the title search can't be confirmed as the publisher's
    # version (Dec 15: one was a technical report), so it counts as a preprint unless the search
    # recorded it as the publisher's own open-access copy.
    v = "published" if "publisher open access" in (why or "").lower() else "preprint"
    pr.try_url(7, url, v, "pdf" if url.lower().endswith(".pdf") else "landing", f"title web search: {why}")
    with attempts.open("a") as f:
        for x in pr.lines:
            f.write(json.dumps(x, sort_keys=True) + "\n")
    shutil.rmtree(tmp, ignore_errors=True)
    return pr.lines[-1]


# ----------------------------------------------------------------------------- sources.csv

SRC_COLS = ["paper_id", "access", "url", "sha256", "version", "found_by", "step", "host", "date"]


def read_manual(path: Path = MANUAL) -> dict[str, str]:
    if not path.exists():
        return {}
    with path.open() as f:
        return {r["paper_id"].strip(): r["url"].strip() for r in csv.DictReader(f) if r.get("paper_id")}


def build_sources(papers: list[dict], attempts: Path = ATTEMPTS, manual: Path = MANUAL,
                  secondary: set[str] | None = None) -> list[dict]:
    kept: dict[str, dict] = {}
    for e in read_jsonl(attempts):
        if e.get("status") == "found" and e.get("kept"):
            kept[e["paper_id"]] = e
    man = read_manual(manual)
    out = []
    for p in papers:
        pid = p["cand_id"]
        f = PDF / f"{pid}.pdf"
        row = {"paper_id": pid, "access": "", "url": "", "sha256": "", "version": "", "found_by": "",
               "step": "", "host": "", "date": ""}
        if f.exists():
            digest = sha256(f.read_bytes())
            e = kept.get(pid)
            if e and e["sha256"] == digest:
                row.update(access="open", url=e["url"], sha256=digest, version=e["version"],
                           found_by=e["source"], step=e["step"], host=host(e.get("final_url") or e["url"]),
                           date=e["date"][:10])
            elif pid in man:   # edit F11: a PDF Vijay saved himself
                row.update(access="open", url=man[pid], sha256=digest, version="published", found_by="vijay",
                           step="manual", host=host(man[pid]), date=datetime.fromtimestamp(
                               f.stat().st_mtime, timezone.utc).strftime("%Y-%m-%d"))
            else:
                raise SystemExit(f"{f}: on disk but neither a kept attempt nor a manual.csv line matches it")
        elif secondary and pid in secondary:
            row["access"] = "secondary-only"
        elif abstract_of(pid):
            row["access"] = "abstract-only"
        else:
            row["access"] = "none"
        out.append(row)
    return out


def write_csv(path: Path, rows: list[dict], cols: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, lineterminator="\n", extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def read_csv(path: Path) -> list[dict]:
    with path.open() as f:
        return list(csv.DictReader(f))


# ----------------------------------------------------------------------------- needs-copy (FR-2b)

TABLE_WORDS = re.compile(r"\b(table|compar\w*|state[- ]of[- ]the[- ]art|outperform\w*|existing (designs|works|"
                         r"implementations))\b", re.I)


def cipher_counts(papers: list[dict]) -> Counter:
    c = Counter()
    for p in papers:
        for s in (p.get("sources") or "").split(";"):
            if ":" in s:
                c[s.split(":", 1)[1].strip()] += 1
    return c


def blocked_urls(attempts: Path = ATTEMPTS) -> dict[str, str]:
    """Free copies the harness found but could not fetch (bot check): Vijay may save them himself."""
    out: dict[str, str] = {}
    for e in read_jsonl(attempts):
        if e.get("status") == "blocked" and e["paper_id"] not in out:
            out[e["paper_id"]] = e["url"]
    return out


def needs_copy(papers: list[dict], srcs: list[dict], blocked: dict[str, str] | None = None) -> list[dict]:
    have = {s["paper_id"] for s in srcs if s["access"] == "open"}
    blocked = blocked or {}
    counts = cipher_counts(papers)
    rows = []
    for p in papers:
        if p["cand_id"] in have:
            continue
        ab = abstract_of(p["cand_id"])
        qs = [s.split(":", 1)[1].strip() for s in (p.get("sources") or "").split(";") if ":" in s]
        rare = min((counts[q] for q in qs if q.startswith("bc-")), default=None)
        tier, why = 4, []
        if p["cand_id"] in blocked:
            tier, why = 0, ["free copy found but behind a bot check: open free_url in your browser"]
        if ab and TABLE_WORDS.search(ab):
            tier, why = 1, ["abstract mentions a results table or comparison"]
        if p["primitive_type"] in ("ascon", "both"):
            tier = min(tier, 2)
            why.append("Ascon")
        if rare is not None and rare <= 10:
            tier = min(tier, 3)
            why.append(f"rarely implemented cipher ({rare} included papers)")
        if not ab:
            why.append("no abstract")
        rows.append({"paper_id": p["cand_id"], "tier": tier, "rare": rare if rare is not None else 999,
                     "year": p["year"], "title": p["title"], "venue": p["venue"], "doi": p["doi"],
                     "link": f"https://doi.org/{p['doi']}" if p["doi"] else
                     (f"https://openalex.org/{p['openalex']}" if p["openalex"] else ""),
                     "primitive_type": p["primitive_type"], "why": "; ".join(why) or "-",
                     "free_url": blocked.get(p["cand_id"], "")})
    rows.sort(key=lambda r: (r["tier"], r["rare"], -int(r["year"] or 0), r["paper_id"]))
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    return rows


NEEDS_COLS = ["rank", "paper_id", "tier", "why", "year", "title", "venue", "doi", "link", "free_url", "primitive_type"]


# ----------------------------------------------------------------------------- coverage (FR-2d)

def publisher_of(work: dict) -> str:
    src = ((work or {}).get("primary_location") or {}).get("source") or {}
    return src.get("host_organization_name") or src.get("display_name") or "unknown"


def year_bucket(y: str) -> str:
    y = int(y or 0)
    if y < 2012:
        return "before 2012 (design papers)"
    lo = 2012 + 3 * ((y - 2012) // 3)
    return f"{lo}–{min(lo + 2, 2026)}"


ACCESS_COLS = ["open: published", "open: preprint", "open: thesis", "secondary-only", "abstract-only", "none"]


def access_key(s: dict) -> str:
    return f"open: {s['version']}" if s["access"] == "open" else s["access"]


def coverage(papers: list[dict], srcs: list[dict], meta: dict[str, dict], label: str) -> str:
    by = {s["paper_id"]: s for s in srcs}

    def table(title: str, keyfn, top: int | None = None) -> list[str]:
        groups: dict[str, Counter] = defaultdict(Counter)
        for p in papers:
            groups[keyfn(p)][access_key(by[p["cand_id"]])] += 1
        keys = sorted(groups, key=lambda k: (-sum(groups[k].values()), k)) if top else sorted(groups)
        if top and len(keys) > top:
            other = Counter()
            for k in keys[top:]:
                other.update(groups.pop(k))
            keys = keys[:top]
            groups["(other publishers)"] = other
            keys.append("(other publishers)")
        lines = [f"### {title}", "", "| | " + " | ".join(ACCESS_COLS) + " | total | full text |",
                 "|---|" + "---:|" * (len(ACCESS_COLS) + 2)]
        tot = Counter()
        for k in keys:
            g = groups[k]
            tot.update(g)
            n = sum(g.values())
            ft = sum(g[c] for c in ACCESS_COLS[:3])
            lines.append(f"| {k} | " + " | ".join(str(g[c]) for c in ACCESS_COLS) + f" | {n} | {100 * ft / n:.0f}% |")
        n = sum(tot.values())
        ft = sum(tot[c] for c in ACCESS_COLS[:3])
        lines.append("| **all** | " + " | ".join(f"**{tot[c]}**" for c in ACCESS_COLS) +
                     f" | **{n}** | **{100 * ft / max(n, 1):.0f}%** |")
        return lines + [""]

    out = [f"# Full-text coverage (PRD-04 FR-2d)", "",
           f"Generated by `make coverage` from `sources/sources.csv` and {label} ({len(papers)} papers). "
           "Full text is `open` (published version, preprint or thesis); `secondary-only` papers have only "
           "values repeated in other papers' comparison tables; `abstract-only` papers give rows only for "
           "numbers stated in the abstract; `none` have neither. No paid access (README section 7).", ""]
    out += table("By year", lambda p: year_bucket(p["year"]))
    out += table("By publisher (primary location in OpenAlex; top 12)", lambda p: publisher_of(meta.get(p["cand_id"])), top=12)
    out += table("By primitive type (PRD-03 edit P10; filled from rows in the final list)", lambda p: p["primitive_type"])
    return "\n".join(out)


# ----------------------------------------------------------------------------- page text (FR-3)

def page_count(pdf: Path) -> int:
    try:
        r = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, timeout=60)
    except (subprocess.TimeoutExpired, OSError):
        return 0
    m = re.search(rb"^Pages:\s+(\d+)", r.stdout, re.M)
    return int(m.group(1)) if m else 0


def extract_text(srcs: list[dict], out: Path = TEXT) -> list[dict]:
    info = []
    for s in srcs:
        if s["access"] != "open":
            continue
        pdf = PDF / f"{s['paper_id']}.pdf"
        n = page_count(pdf)
        d = out / s["paper_id"]
        d.mkdir(parents=True, exist_ok=True)
        chars = 0
        for i in range(1, n + 1):
            t = pdf_text(pdf, i, i, layout=True)
            (d / f"{i}.txt").write_text(t)
            # without -layout too: keeps two-column sentences together for the quote check (FR-7)
            (d / f"{i}.plain.txt").write_text(pdf_text(pdf, i, i))
            chars += len(t.strip())
        info.append({"paper_id": s["paper_id"], "sha256": s["sha256"], "pages": n, "chars": chars,
                     "text_layer": "yes" if n and chars >= 200 * n else ("partial" if chars else "no")})
    return info


# ----------------------------------------------------------------------------- CLI

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="paperc.sources")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("meta")
    f = sub.add_parser("fetch-oa")
    f.add_argument("--ids", type=Path)
    f.add_argument("--list", type=Path, default=INCLUDED)
    u = sub.add_parser("fetch-url")
    u.add_argument("--paper", required=True)
    u.add_argument("--url", required=True)
    u.add_argument("--why", required=True)
    u.add_argument("--list", type=Path, default=INCLUDED)
    b = sub.add_parser("build")
    b.add_argument("--list", type=Path, default=INCLUDED)
    sub.add_parser("needs-copy")
    c = sub.add_parser("coverage")
    c.add_argument("--final", action="store_true")
    sub.add_parser("text")
    sub.add_parser("hosts")
    sub.add_parser("recheck-theses")
    wi = sub.add_parser("web-ingest")
    wi.add_argument("files", nargs="+", type=Path)
    a = ap.parse_args(argv)

    if a.cmd == "meta":
        print(f"{fetch_meta(load_papers())} OpenAlex records fetched -> {META}")
        return 0
    if a.cmd == "fetch-oa":
        papers = [p for p in load_papers(a.list) if p.get("final", "include") == "include"]
        if a.ids:
            want = set(a.ids.read_text().split())
            papers = [p for p in papers if p["cand_id"] in want]
        print("UNPAYWALL_EMAIL is " + ("set" if os.environ.get("UNPAYWALL_EMAIL", "").strip() else "MISSING"))
        print("CORE_API_KEY is " + ("set" if os.environ.get("CORE_API_KEY", "").strip() else "not set (step 6 skipped)"))
        fetch_meta(papers)
        print(json.dumps(fetch_oa(papers, load_meta()), indent=1))
        return 0
    if a.cmd == "fetch-url":
        papers = load_papers(a.list)
        fetch_meta([p for p in papers if p["cand_id"] == a.paper])
        e = fetch_url(a.paper, a.url, a.why, papers, load_meta())
        print(json.dumps({k: e.get(k) for k in ("paper_id", "status", "reason", "host", "version", "kept")}))
        return 0 if e.get("status") == "found" else 1
    if a.cmd == "build":
        rows = build_sources(load_papers(a.list))
        write_csv(SOURCES_CSV, rows, SRC_COLS)
        print(json.dumps(Counter(access_key(r) for r in rows)))
        return 0
    if a.cmd == "needs-copy":
        rows = needs_copy(load_papers(), read_csv(SOURCES_CSV), blocked_urls())
        write_csv(NEEDS, rows, NEEDS_COLS)
        print(f"{len(rows)} papers without full text -> {NEEDS}; tiers {dict(Counter(r['tier'] for r in rows))}")
        return 0
    if a.cmd == "coverage":
        papers = load_papers(FINAL if a.final else INCLUDED)
        srcs = read_csv(SOURCES_CSV)
        ids = {p["cand_id"] for p in papers}
        srcs = [s for s in srcs if s["paper_id"] in ids]
        if len(srcs) != len(papers):
            raise SystemExit(f"sources.csv has {len(srcs)} of the {len(papers)} papers")
        COVERAGE.write_text(coverage(papers, srcs, load_meta(),
                                     "`screen/included-final.csv`" if a.final else "`screen/included.csv` (stage 1)") + "\n")
        print(f"wrote {COVERAGE}")
        return 0
    if a.cmd == "text":
        info = extract_text(read_csv(SOURCES_CSV))
        write_csv(TEXTINFO, info, ["paper_id", "sha256", "pages", "chars", "text_layer"])
        print(f"{len(info)} PDFs -> {TEXT}; text layer {dict(Counter(i['text_layer'] for i in info))}")
        return 0
    if a.cmd == "web-ingest":
        # Edit F2: the chat's title-search records go to sources/web-search.jsonl as they are; each
        # accepted URL is downloaded with the same checks as every other step (refused hosts, PDF, title).
        papers = load_papers()
        ids = {p["cand_id"] for p in papers}
        logged = {(e["paper_id"], e.get("date")) for e in read_jsonl(WEBSEARCH)}
        meta = load_meta()
        n = Counter()
        for f in a.files:
            for rec in read_jsonl(f):
                pid = rec.get("paper_id")
                if pid not in ids or (pid, rec.get("date")) in logged:
                    n["skipped"] += 1
                    continue
                with WEBSEARCH.open("a") as w:
                    w.write(json.dumps({**rec, "logged_utc": now()}, sort_keys=True) + "\n")
                url = rec.get("accepted_url")
                if not url:
                    n["no url"] += 1
                    continue
                why = accepted_reason(rec)
                e = fetch_url(pid, url, why or "accepted by the title search", papers, meta)
                n[e.get("status")] += 1
                print(f"{pid}: {e.get('status')} {e.get('reason') or e.get('host') or ''}", flush=True)
        trail = search_trail_lines()
        with ATTEMPTS.open("a") as f:
            for x in trail:
                f.write(json.dumps(x, sort_keys=True) + "\n")
        n["no-copy lines logged"] = len(trail)
        print(json.dumps(dict(n)))
        return 0
    if a.cmd == "recheck-theses":
        # The rule for theses was tightened during the first run (Dec 14): recheck the kept ones offline.
        n = Counter()
        papers = {p["cand_id"]: p for p in load_papers()}
        kept = {}
        for e in read_jsonl(ATTEMPTS):
            if e.get("status") == "found" and e.get("kept"):
                kept[e["paper_id"]] = e
        with ATTEMPTS.open("a") as f:
            for pid, e in sorted(kept.items()):
                if e.get("version") != "thesis":
                    continue
                pdf = PDF / f"{pid}.pdf"
                ok = pdf.exists() and thesis_reports(pdf_text(pdf), papers[pid]["title"])
                n["kept" if ok else "dropped"] += 1
                if not ok:
                    pdf.unlink(missing_ok=True)
                    f.write(json.dumps({"paper_id": pid, "step": 8, "source": "thesis", "status": "failed",
                                        "date": now(), "url": e["url"], "sha256": e.get("sha256"),
                                        "reason": "recheck: paper title not named before the thesis's reference list; "
                                                  "the copy kept earlier is dropped"}, sort_keys=True) + "\n")
        print(json.dumps(dict(n)))
        return 0
    if a.cmd == "hosts":
        srcs = read_csv(SOURCES_CSV)
        c = Counter((s["host"], s["found_by"]) for s in srcs if s["access"] == "open")
        for (h, by), n in sorted(c.items(), key=lambda x: (-x[1], x[0])):
            print(f"{n:5d}  {h}  ({by})")
        bad = [s for s in srcs if s["access"] == "open" and denied(s["url"])]
        print(f"{sum(c.values())} PDFs from {len(c)} host/source pairs; {len(bad)} from a refused host")
        return 1 if bad else 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
