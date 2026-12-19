"""PRD-13: references, evidence and the references ledger.

    python -m paperc.refs search [--replay DATE] [--since-days N]     FR-1, FR-2, AC-3 (network)
    python -m paperc.refs add <id> [--theme T] [--version PATH] [--preprint-ok]   FR-4 – FR-6 (network)
    python -m paperc.refs source <key> [--url URL]                   FR-7 open-access copy (network)
    python -m paperc.refs own-papers --publications FILE            FR-10, edit E11 (network)
    python -m paperc.refs bib                                        edit E3: library.bib, refs.bib
    python -m paperc.refs check [--offline]                          FR-9 `make refcheck`
    python -m paperc.refs ledger | ledger-check                      FR-12
    python -m paperc.refs mustcite-check                             AC-2

Everything runs with --root <paper repo> (default: cwd). Identifiers accepted by `add`:
  10.xxxx/...   DOI (Crossref, else DataCite)          2604.27001   arXiv
  W123...       OpenAlex work (its DOI if it has one)  2024/1049    IACR ePrint
  dblp:<key>    DBLP record                           gh:owner/repo GitHub repository (@misc)
  pin:<source>  a pinned harness source (designs/<id>/design.yaml, or docker/pins.env; PRD-08 edit B3)
  url:<url>     a web page or PDF (@misc)
No bibliographic field is ever typed: every one comes from the stored response in refs/meta/<key>.json.

Paper C changes (PRD-08, Dec 17): HTTP goes through httpx with paperc.net's OpenAlex key handling
(edit B3; the image has no `requests`); the reviewed-manuscripts check is gone (decision D1, edit B2);
`pin:` reads Paper C's pins (edit B3); and the fetched publisher text (each record's abstract and raw API
responses) is kept out of the tracked refs/meta/<key>.json in the git-ignored refs/abstracts/<key>.json,
merged back when it is there (edit B9, AGENTS section 4).
"""

from __future__ import annotations

import argparse
import collections
import csv
import datetime as dt
import difflib
import hashlib
import html
import io
import json
import re
import subprocess
import sys
import time
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path

import yaml

UA = "paperc-refs/1.0 (research tooling)"
DUP_TITLE = 0.95       # edit E9
QUOTE_MIN = 0.90       # FR-9
USE_ORDER = ["absence", "differentiation", "comparison", "method-source", "background"]
USES = set(USE_ORDER)
ACCESS = {"full-text", "abstract-only"}
CITE = re.compile(r"\\(?:no)?cite[tp]?\*?(?:\[[^\]]*\])?\{([^}]*)\}")
SID = re.compile(r"%\s*sid:(S-[A-Za-z0-9]+-\d+)\s*$")
STOP = {"a", "an", "the", "on", "of", "in", "for", "and", "to", "is", "are", "do", "does"}


def today() -> str:
    return dt.date.today().isoformat()


# ----------------------------------------------------------------------------- text helpers

def norm(s: str) -> str:
    """Normalized text for comparisons: NFKC (ligatures), LaTeX braces and commands out, lowercase,
    hyphenation joined, every non-alphanumeric run to one space."""
    s = unicodedata.normalize("NFKC", s or "")
    s = re.sub(r"\\[a-zA-Z]+\s*", " ", s)
    s = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", s)
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[^0-9a-zA-Z]+", " ", s).lower()
    return " ".join(s.split())


def sim(a: str, b: str) -> float:
    a, b = norm(a), norm(b)
    if not a or not b:
        return 0.0
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()


def ascii_word(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    return re.sub(r"[^a-z0-9]", "", "".join(c for c in s if not unicodedata.combining(c)).lower())


def quote_match(quote: str, text: str) -> float:
    """Best similarity of the quote against any window of the source text (FR-9)."""
    q, t = norm(quote), norm(text)
    if not q:
        return 0.0
    if q in t:
        return 1.0
    n = len(q)
    if len(t) <= n:
        return difflib.SequenceMatcher(None, q, t, autojunk=False).ratio()
    step = max(1, n // 4)
    best, best_i = 0.0, 0
    for i in range(0, len(t) - n + step, step):
        w = t[i:i + n]
        sm = difflib.SequenceMatcher(None, q, w, autojunk=False)
        if sm.real_quick_ratio() < best or sm.quick_ratio() < best:
            continue
        r = sm.ratio()
        if r > best:
            best, best_i = r, i
    # refine around the best window, with lengths ±10%
    lo, hi = max(0, best_i - step), min(len(t), best_i + step)
    for i in range(lo, hi + 1, max(1, step // 8)):
        for m in (int(n * 0.9), n, int(n * 1.1)):
            r = difflib.SequenceMatcher(None, q, t[i:i + m], autojunk=False).ratio()
            best = max(best, r)
    return best


def html_text(page: str) -> str:
    page = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", page, flags=re.S | re.I)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", page)).split())


def pdf_texts(path: Path):
    """Yield (extractor, text): pypdf first, then pdftotext -layout and plain (FR-9, section 7).
    A saved web page (.html, edit E7) yields its tag-stripped text."""
    if path.suffix == ".html":
        yield "html", html_text(path.read_text(errors="replace"))
        return
    if path.suffix == ".txt":
        raw = path.read_text(errors="replace")
        yield "text", raw
        yield "markdown", re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", raw)   # [text](url) -> text
        return
    try:
        from pypdf import PdfReader
        r = PdfReader(str(path))
        yield "pypdf", "\n".join((p.extract_text() or "") for p in r.pages)
    except Exception as e:  # noqa: BLE001
        yield "pypdf", f"<pypdf failed: {e}>"
    for flags, name in ((["-layout"], "pdftotext-layout"), ([], "pdftotext")):
        p = subprocess.run(["pdftotext", *flags, str(path), "-"], capture_output=True, text=True)
        yield name, p.stdout


def sha256_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


# ----------------------------------------------------------------------------- HTTP

class Offline(Exception):
    pass


HTTP_TRIES = 6


class _Resp:
    """The parts of a response the callers use (PRD-08 edit B3: httpx, OpenAlex key scrubbed)."""

    def __init__(self, r):
        from paperc import net
        self.status_code, self.headers, self.content = r.status_code, r.headers, r.content
        self.url = net.redact(str(r.url))
        self.text = net.redact(r.text) if not r.content[:5] == b"%PDF-" else ""

    def json(self):
        return json.loads(self.text)


def http(url: str, *, params=None, headers=None, accept_404=False, raw=False, tries=None):
    import httpx
    from paperc import net
    tries = tries or HTTP_TRIES
    h = {"User-Agent": UA}
    h.update(headers or {})
    params = net.with_key(url, params)
    delay = 2.0
    with httpx.Client(timeout=60, follow_redirects=True) as c:
        for attempt in range(tries):
            try:
                r = c.get(url, params=params, headers=h)
            except (httpx.ConnectError, httpx.ConnectTimeout) as e:
                if attempt == tries - 1:
                    raise Offline(net.redact(str(e))) from None
                time.sleep(delay)
                delay *= 2
                continue
            except (httpx.ReadTimeout, httpx.RemoteProtocolError, httpx.ReadError) as e:
                if attempt == tries - 1:
                    raise RuntimeError(net.redact(f"{type(e).__name__}: {e}")) from None
                time.sleep(delay)
                continue
            if r.status_code in (202, 429, 500, 502, 503, 504):   # dblp answers 202 + HTML when throttling
                wait = float(r.headers.get("Retry-After") or delay)
                time.sleep(min(wait, 60))
                delay *= 2
                continue
            if r.status_code == 404 and accept_404:
                return None
            if r.status_code >= 400:
                raise RuntimeError(net.redact(f"HTTP {r.status_code} for {url}: {r.text[:300]}"))
            rr = _Resp(r)
            return rr if raw else (rr.json() if "json" in r.headers.get("Content-Type", "") else rr.text)
    raise RuntimeError(net.redact(f"giving up on {url} after {tries} tries"))


# ----------------------------------------------------------------------------- repo layout

class Repo:
    def __init__(self, root: Path):
        self.root = root
        self.refs = root / "refs"
        self.meta = self.refs / "meta"
        self.abstracts = self.refs / "abstracts"   # edit B9: git-ignored publisher text
        self.sources = self.refs / "sources"
        self.library = self.refs / "library.bib"
        self.bib = self.refs / "refs.bib"
        self.evidence = self.refs / "evidence.yaml"
        self.log = self.refs / "search-log.jsonl"
        self.cands = self.refs / "candidates.csv"
        self.queries = self.refs / "queries.yaml"
        self.mustcite = self.refs / "must-cite.yaml"
        self.own = self.refs / "own-papers.txt"
        self.ledger_csv = root / "review" / "refs-ledger.csv"
        self.ledger_md = root / "review" / "refs-ledger.md"

    def load_meta(self, key: str) -> dict:
        """refs/meta/<key>.json with its git-ignored abstract and raw responses merged back (edit B9)."""
        m = json.loads((self.meta / f"{key}.json").read_text())
        a = self.abstracts / f"{key}.json"
        if a.is_file():
            pub = json.loads(a.read_text())
            m["raw"] = pub.get("raw", {})
            m.setdefault("fields", {})["abstract"] = pub.get("abstract", "")
        return m

    def save_meta(self, m: dict):
        """Writes the tracked metadata without publisher text; the abstract and raw responses go to
        refs/abstracts/<key>.json (git-ignored), with their SHA-256 kept in the metadata (edit B9)."""
        m = json.loads(json.dumps(m))
        pub = {"abstract": m.get("fields", {}).pop("abstract", "") or "", "raw": m.pop("raw", {}) or {}}
        if pub["abstract"] or pub["raw"]:
            self.abstracts.mkdir(parents=True, exist_ok=True)
            txt = json.dumps(pub, indent=1, ensure_ascii=False, sort_keys=True) + "\n"
            (self.abstracts / f"{m['key']}.json").write_text(txt)
            m["publisher_text_sha256"] = hashlib.sha256(txt.encode()).hexdigest()
        self.meta.mkdir(parents=True, exist_ok=True)
        (self.meta / f"{m['key']}.json").write_text(json.dumps(m, indent=1, ensure_ascii=False, sort_keys=True) + "\n")

    def metas(self) -> dict[str, dict]:
        out = {}
        if self.meta.is_dir():
            for p in sorted(self.meta.glob("*.json")):
                out[p.stem] = self.load_meta(p.stem)
        return out

    def load_evidence(self) -> list[dict]:
        if not self.evidence.is_file():
            return []
        return yaml.safe_load(self.evidence.read_text()) or []

    def tex_sources(self) -> list[Path]:
        # Paper C (PRD-08 FR-1): main-tches.tex and main-cic.tex (Paper A: main.tex)
        return sorted(self.root.glob("main*.tex")) + sorted((self.root / "sections").glob("*.tex"))


# ----------------------------------------------------------------------------- record building

def person(family, given=""):
    return {"family": (family or "").strip(), "given": (given or "").strip()}


def split_name(full: str):
    full = " ".join((full or "").split())
    if "," in full:
        fam, giv = full.split(",", 1)
        return person(fam, giv)
    parts = full.split(" ")
    return person(parts[-1], " ".join(parts[:-1])) if parts else person("")


def from_crossref(msg: dict) -> dict:
    typ = msg.get("type", "")
    issued = (msg.get("issued") or msg.get("published") or {}).get("date-parts") or [[None]]
    year = issued[0][0]
    authors = [person(a.get("family") or a.get("name", ""), a.get("given", "")) for a in msg.get("author", [])]
    if not authors and msg.get("editor"):
        authors = [person(a.get("family") or a.get("name", ""), a.get("given", "")) for a in msg["editor"]]
    title = " ".join((msg.get("title") or [""])[0].split())
    sub = (msg.get("subtitle") or [None])[0]
    if sub and norm(sub) not in norm(title):
        title = f"{title.rstrip(' :')}: {' '.join(sub.split())}"
    cont = (msg.get("container-title") or [""])
    cont = cont[0] if cont else ""
    f = {"title": title, "authors": authors, "year": year, "doi": msg.get("DOI", "").lower(),
         "publisher": msg.get("publisher", ""), "volume": msg.get("volume", ""),
         "number": msg.get("issue", ""), "pages": msg.get("page", "")}
    bibtype = {"journal-article": "article", "proceedings-article": "inproceedings",
               "book-chapter": "incollection", "report": "techreport", "standard": "techreport",
               "posted-content": "misc", "book": "book", "monograph": "book"}.get(typ, "misc")
    f["bibtype"] = bibtype
    if bibtype == "article":
        f["journal"] = cont
    elif bibtype in ("inproceedings", "incollection"):
        f["booktitle"], series = proceedings_title(msg.get("container-title") or [])   # edit B15
        if series:
            f["series"] = series
    elif bibtype == "techreport":
        f["institution"] = msg.get("publisher", "")
        num = msg.get("number") or ""
        if not num:
            m = re.search(r"NIST\.(FIPS|SP)\.([\w.-]+)", msg.get("DOI", ""), re.I)
            num = f"{m.group(1).upper()} {m.group(2)}" if m else ""
        f["number"] = num
    if not authors and bibtype == "techreport":
        f["authors"] = [person(msg.get("publisher", ""))]
        f["corporate"] = True
    return f


def from_datacite(d: dict) -> dict:
    a = d["data"]["attributes"]
    authors = []
    for c in a.get("creators", []):
        if c.get("nameType") == "Organizational" or not c.get("familyName"):
            authors.append(person(c.get("name", "")))
        else:
            authors.append(person(c.get("familyName"), c.get("givenName", "")))
    return {"bibtype": "misc", "title": " ".join(a["titles"][0]["title"].split()), "authors": authors,
            "year": a.get("publicationYear"), "doi": a.get("doi", "").lower(), "publisher": a.get("publisher", "")
            if isinstance(a.get("publisher"), str) else (a.get("publisher") or {}).get("name", ""),
            "howpublished": (a.get("types") or {}).get("resourceTypeGeneral", "")}


def arxiv_entry(aid: str):
    txt = http("https://export.arxiv.org/api/query", params={"id_list": aid, "max_results": 1})
    ns = {"a": "http://www.w3.org/2005/Atom", "x": "http://arxiv.org/schemas/atom"}
    root = ET.fromstring(txt)
    e = root.find("a:entry", ns)
    if e is None or e.find("a:title", ns) is None or not (e.findtext("a:id", "", ns) or "").strip():
        return txt, None
    return txt, e


def from_arxiv(e, aid: str) -> dict:
    ns = {"a": "http://www.w3.org/2005/Atom", "x": "http://arxiv.org/schemas/atom"}
    authors = [split_name(a.findtext("a:name", "", ns)) for a in e.findall("a:author", ns)]
    pub = e.findtext("a:published", "", ns)
    prim = e.find("x:primary_category", ns)
    base = re.sub(r"v\d+$", "", aid)
    return {"bibtype": "misc", "title": " ".join(e.findtext("a:title", "", ns).split()), "authors": authors,
            "year": int(pub[:4]) if pub else None, "arxiv": base,
            "primaryclass": prim.get("term") if prim is not None else "",
            "arxiv_doi": (e.findtext("x:doi", "", ns) or "").lower(),
            "abstract": " ".join(e.findtext("a:summary", "", ns).split())}


def eprint_body_abstract(page: str) -> str:
    """PRD-08 edit B13: the abstract printed on an ePrint page (`<h5>Abstract</h5><p ...>`), when the
    page carries no description meta tag."""
    m = re.search(r"Abstract</h5>\s*<p[^>]*>(.*?)</p>", page or "", re.S)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", m.group(1))).split()) if m else ""


SERIES = {"lecture notes in computer science", "communications in computer and information science",
          "lecture notes in electrical engineering", "advances in intelligent systems and computing",
          "smart innovation, systems and technologies", "lecture notes in networks and systems"}


def proceedings_title(cont: list[str]) -> tuple[str, str]:
    """PRD-08 edit B15: (booktitle, series) from Crossref's container-title list: a book series such as
    LNCS is the series, and the proceedings title is the booktitle."""
    cont = [c for c in (cont or []) if c]
    if len(cont) > 1 and cont[0].strip().lower() in SERIES:
        return cont[-1], cont[0]
    return (cont[0] if cont else ""), ""


def from_eprint(page: str, eid: str) -> dict:
    def metas(name):
        return [html.unescape(m) for m in re.findall(
            r'<meta\s+name="%s"\s+content="([^"]*)"' % re.escape(name), page)]
    title = (metas("citation_title") or [""])[0]
    authors = [split_name(a) for a in metas("citation_author")]
    date = (metas("citation_publication_date") or metas("citation_date") or [""])[0]
    abstract = (metas("description") or metas("citation_abstract") or [""])[0] or eprint_body_abstract(page)
    return {"bibtype": "misc", "title": " ".join(title.split()), "authors": authors,
            "year": int(date[:4]) if date[:4].isdigit() else int(eid[:4]), "eprint_iacr": eid,
            "howpublished": "Cryptology ePrint Archive", "abstract": " ".join(abstract.split()),
            "pdf_url": (metas("citation_pdf_url") or [""])[0]}


def from_openalex(w: dict) -> dict:
    authors = [split_name(a["author"]["display_name"]) for a in w.get("authorships", [])]
    return {"bibtype": "misc", "title": " ".join((w.get("title") or "").split()), "authors": authors,
            "year": w.get("publication_year"), "openalex": w["id"].rsplit("/", 1)[-1],
            "howpublished": ((w.get("primary_location") or {}).get("source") or {}).get("display_name", "")}


def openalex_abstract(w: dict | None) -> str:
    inv = (w or {}).get("abstract_inverted_index") or {}
    pos = {}
    for word, idx in inv.items():
        for i in idx:
            pos[i] = word
    return " ".join(pos[i] for i in sorted(pos))


def openalex_for(doi: str | None = None, arxiv: str | None = None) -> dict | None:
    try:
        if doi:
            return http(f"https://api.openalex.org/works/doi:{doi}", accept_404=True)
        if arxiv:
            r = http("https://api.openalex.org/works", params={"filter": f"doi:10.48550/arxiv.{arxiv}"})
            res = (r or {}).get("results") or []
            return res[0] if res else None
    except Exception:  # noqa: BLE001
        return None
    return None


def s2_for(ext: str) -> dict | None:
    try:
        return http(f"https://api.semanticscholar.org/graph/v1/paper/{ext}",
                    params={"fields": "title,year,venue,externalIds,abstract,publicationVenue"}, accept_404=True)
    except Exception:  # noqa: BLE001
        return None


def html_title(page: str) -> str:
    m = re.search(r"<title[^>]*>(.*?)</title>", page, re.S | re.I)
    return " ".join(html.unescape(m.group(1)).split()) if m else ""


def make_key(f: dict, taken: dict[str, str], ident: str) -> str:
    a = f["authors"][0]["family"] if f.get("authors") else (f.get("keyname") or "anon")
    words = [ascii_word(w) for w in re.split(r"\s+", f.get("title", ""))]
    words = [w for w in words if w]
    first = next((w for w in words if w not in STOP), words[0] if words else "x")
    corporate = not f.get("authors") or not f["authors"][0].get("given")
    who = (a.split()[0] if a.split() else a) if corporate else a   # "de Bonrostro" -> debonrostro
    base = f"{ascii_word(who) or 'anon'}{f.get('year') or 'nd'}{first}"
    key, n = base, 0
    while key in taken and taken[key] != ident:
        n += 1
        key = base + "abcdefghijklmnopqrstuvwxyz"[n]
    return key


def identify(raw: str) -> tuple[str, str]:
    s = raw.strip()
    s = re.sub(r"^(https?://)?(dx\.)?doi\.org/", "", s)
    if s.startswith("10."):
        return "doi", s.lower()
    if re.fullmatch(r"(arxiv:)?\d{4}\.\d{4,5}(v\d+)?", s, re.I):
        return "arxiv", re.sub(r"^arxiv:", "", s, flags=re.I)
    if re.fullmatch(r"W\d+", s):
        return "openalex", s
    if re.fullmatch(r"\d{4}/\d{3,5}", s):
        return "eprint", s
    for p in ("dblp", "gh", "pin", "url"):
        if s.startswith(p + ":"):
            return p, s[len(p) + 1:]
    raise SystemExit(f"unrecognized identifier {raw!r}")


def from_listing(page: str, page_url: str, target: str) -> dict:
    """A publication list entry (<li> with a bold title, an author line and a date) that links `target`."""
    name = target.rsplit("/", 1)[-1]
    for li in re.findall(r"<li>(.*?)</li>", page, re.S | re.I):
        if name not in li:
            continue
        b = re.search(r"<b>(.*?)</b>", li, re.S)
        parts = [" ".join(html.unescape(re.sub(r"<[^>]+>", "", x)).split()) for x in re.split(r"<br\s*/?>", li)]
        parts = [x for x in parts if x]
        authors = re.split(r",\s*(?:and\s+)?|\s+and\s+", parts[1].rstrip(".")) if len(parts) > 1 else []
        y = re.search(r"\b(19|20)\d{2}-\d{2}-\d{2}\b", li)
        title = " ".join(html.unescape(re.sub(r"<[^>]+>", "", b.group(1))).split()).rstrip(".") if b else ""
        return {"title": title, "authors": [split_name(a) for a in authors if a.strip()],
                "year": int(y.group(0)[:4]) if y else None, "listed_on": page_url, "listing_html": li}
    raise SystemExit(f"{target} is not linked from a <li> on {page_url}")


# PRD-08 edit B3: pinned sources outside designs/ (docker/pins.env name of the commit, GitHub repo)
ENV_PINS = {"nangate45": ("The-OpenROAD-Project/OpenROAD-flow-scripts", "NANGATE_COMMIT"),
            "ghdl-yosys-plugin": ("ghdl/ghdl-yosys-plugin", "GHDL_PLUGIN_COMMIT")}


def harness_pin(harness: Path, ident: str) -> dict:
    """{repo, commit, ref} for `pin:<id>`: a third-party design's design.yaml, or a docker/pins.env pin."""
    d = harness / "designs" / ident / "design.yaml"
    if d.is_file():
        y = yaml.safe_load(d.read_text())
        url = (y.get("repo") or {}).get("url", "")
        m = re.match(r"https://github\.com/([^/]+/[^/#?]+)", url)
        if not m or not y["repo"].get("commit"):
            raise SystemExit(f"pin:{ident}: {d} has no GitHub repo url and commit")
        return {"repo": m.group(1).removesuffix(".git"), "commit": y["repo"]["commit"], "ref": f"design {ident}"}
    if ident in ENV_PINS:
        repo, var = ENV_PINS[ident]
        env = dict(l.split("=", 1) for l in (harness / "docker" / "pins.env").read_text().splitlines()
                   if "=" in l and not l.startswith("#"))
        return {"repo": repo, "commit": env[var].strip(), "ref": f"docker/pins.env {var}"}
    raise SystemExit(f"pin:{ident}: no designs/{ident}/design.yaml and not one of {sorted(ENV_PINS)}")


def fetch_record(kind: str, ident: str, *, harness: Path, preprint_ok=False, listed_on=None) -> tuple[dict, dict]:
    """Returns (fields, raw) where raw holds every response the fields were built from."""
    raw: dict = {}
    if kind == "doi":
        cr = http(f"https://api.crossref.org/works/{ident}", accept_404=True)
        if cr:
            raw["crossref"] = cr
            f = from_crossref(cr["message"])
        else:
            dc = http(f"https://api.datacite.org/dois/{ident}", accept_404=True)
            if not dc:
                raise SystemExit(f"DOI {ident} not found at Crossref or DataCite")
            raw["datacite"] = dc
            f = from_datacite(dc)
        ow = openalex_for(doi=ident)
        if ow:
            raw["openalex"] = ow
            f["openalex"] = ow["id"].rsplit("/", 1)[-1]
            if not f.get("abstract"):
                f["abstract"] = openalex_abstract(ow)
        if not f.get("abstract"):
            s2 = s2_for(f"DOI:{ident}")
            if s2:
                raw["s2"] = s2
                f["abstract"] = s2.get("abstract") or ""
        if not f.get("abstract") and raw.get("crossref", {}).get("message", {}).get("abstract"):
            f["abstract"] = re.sub(r"<[^>]+>", " ", raw["crossref"]["message"]["abstract"])
        f["abstract"] = " ".join((f.get("abstract") or "").split())
        return f, raw
    if kind == "arxiv":
        txt, e = arxiv_entry(ident)
        raw["arxiv_atom"] = txt
        if e is None:
            raise SystemExit(f"arXiv {ident} not found")
        f = from_arxiv(e, ident)
        # arXiv's own feed gives names as one string; its DataCite DOI record splits family and given.
        dc = http(f"https://api.datacite.org/dois/10.48550/arxiv.{f['arxiv']}", accept_404=True)
        if dc:
            raw["datacite"] = dc
            cr = dc["data"]["attributes"].get("creators") or []
            if len(cr) == len(f["authors"]) and all(c.get("familyName") for c in cr):
                f["authors"] = [person(c["familyName"], c.get("givenName", "")) for c in cr]
        s2 = s2_for(f"arXiv:{f['arxiv']}")
        if s2:
            raw["s2"] = s2
            doi = ((s2.get("externalIds") or {}).get("DOI") or "").lower()
            if doi and not doi.startswith("10.48550/") and not preprint_ok:
                raise SystemExit(f"FR-5: arXiv {ident} has a published version {doi} "
                                 f"({s2.get('venue')}); add that DOI, or pass --preprint-ok if only the "
                                 f"preprint has what the paper quotes")
        if f.get("arxiv_doi") and not preprint_ok:
            raise SystemExit(f"FR-5: arXiv {ident} lists journal DOI {f['arxiv_doi']}; add that DOI")
        ow = openalex_for(arxiv=f["arxiv"])
        if ow:
            raw["openalex"] = ow
        return f, raw
    if kind == "eprint":
        page = http(f"https://eprint.iacr.org/{ident}", headers={"Accept": "text/html"})
        raw["eprint_html"] = page
        return from_eprint(page, ident), raw
    if kind == "openalex":
        w = http(f"https://api.openalex.org/works/{ident}")
        if w.get("doi"):
            return fetch_record("doi", w["doi"].replace("https://doi.org/", ""), harness=harness)
        raw["openalex"] = w
        f = from_openalex(w)
        f["abstract"] = openalex_abstract(w)
        return f, raw
    if kind == "dblp":
        x = http(f"https://dblp.org/rec/{ident}.xml")
        raw["dblp_xml"] = x
        rec = list(ET.fromstring(x))[0]
        ee = [e.text for e in rec.findall("ee") if e.text and "doi.org/" in e.text]
        if ee:
            return fetch_record("doi", ee[0].split("doi.org/", 1)[1], harness=harness)
        f = {"bibtype": "inproceedings" if rec.tag == "inproceedings" else "article" if rec.tag == "article" else "misc",
             "title": " ".join("".join(rec.find("title").itertext()).rstrip(".").split()),
             "authors": [split_name(re.sub(r"\s+\d{4}$", "", a.text)) for a in rec.findall("author")],
             "year": int(rec.findtext("year")), "dblp": ident,
             "booktitle": rec.findtext("booktitle") or "", "journal": rec.findtext("journal") or "",
             "pages": rec.findtext("pages") or ""}
        return f, raw
    if kind == "gh":
        g = http(f"https://api.github.com/repos/{ident}", headers={"Accept": "application/vnd.github+json"})
        raw["github"] = g
        return {"bibtype": "misc", "title": g["full_name"] + (f": {g['description']}" if g.get("description") else ""),
                "authors": [], "keyname": g["owner"]["login"], "year": None, "url": g["html_url"],
                "howpublished": "GitHub repository", "abstract": g.get("description") or ""}, raw
    if kind == "pin":
        src = harness_pin(harness, ident)
        g = http(f"https://api.github.com/repos/{src['repo']}", headers={"Accept": "application/vnd.github+json"})
        c = http(f"https://api.github.com/repos/{src['repo']}/commits/{src['commit']}",
                 headers={"Accept": "application/vnd.github+json"})
        raw["github"], raw["commit"], raw["pin"] = g, c, src
        date = c["commit"]["committer"]["date"][:10]
        return {"bibtype": "misc", "title": g["full_name"] + (f": {g['description']}" if g.get("description") else ""),
                "authors": [], "keyname": g["owner"]["login"], "year": int(date[:4]), "url": g["html_url"],
                "howpublished": "GitHub repository", "abstract": g.get("description") or "",
                "note": f"{src['ref']} at commit {src['commit'][:12]}, {date}"}, raw
    if kind == "url":
        r = http(ident, raw=True)
        ctype = r.headers.get("Content-Type", "")
        raw["url"] = {"url": ident, "final_url": r.url, "status": r.status_code, "content_type": ctype,
                      "sha256": hashlib.sha256(r.content).hexdigest(), "bytes": len(r.content)}
        if "pdf" in ctype or r.content[:4] == b"%PDF":
            from pypdf import PdfReader
            info = PdfReader(io.BytesIO(r.content)).metadata or {}
            title = " ".join(str(info.get("/Title") or "").split())
            raw["url"]["pdf_info"] = {k: str(v) for k, v in info.items()}
        else:
            # the page's own <h1> names a site better than a generic <title> ("Introduction")
            h1 = re.search(r"<h1[^>]*>(.*?)</h1>", r.text, re.S | re.I)
            h1 = " ".join(html.unescape(re.sub(r"<[^>]+>", "", h1.group(1))).split()) if h1 else ""
            raw["url"]["html_title"], raw["url"]["html_h1"] = html_title(r.text), h1
            title = h1 or raw["url"]["html_title"]
        host = re.sub(r"^www\.", "", re.sub(r"^https?://", "", ident).split("/")[0])
        f = {"bibtype": "misc", "title": title, "authors": [], "keyname": host.split(".")[-2] if "." in host else host,
             "year": None, "url": ident, "howpublished": host}
        if listed_on:
            page = http(listed_on, headers={"Accept": "text/html"})
            lst = from_listing(page, listed_on, ident)
            raw["listing"] = {"url": listed_on, "sha256": hashlib.sha256(page.encode()).hexdigest(),
                              "li": lst.pop("listing_html")}
            f.update({k: v for k, v in lst.items() if v})
        return f, raw
    raise SystemExit(kind)


# ----------------------------------------------------------------------------- BibTeX

BIB_ORDER = ["author", "title", "journal", "booktitle", "series", "institution", "publisher", "howpublished", "volume",
             "number", "pages", "year", "doi", "eprint", "archiveprefix", "primaryclass", "url", "note"]


def tex_escape(s: str) -> str:
    s = str(s)
    for a, b in (("\\", r"\textbackslash{}"), ("&", r"\&"), ("%", r"\%"), ("$", r"\$"), ("#", r"\#"),
                 ("_", r"\_")):
        s = s.replace(a, b)
    return s


# PRD-13 edit E16 (Dec 6, from PRD-19): fetched metadata keeps Unicode punctuation that the paper's T1
# Times font lacks, so pdfTeX/XeTeX dropped it silently ("Missing character"). BibTeX fields write the
# TeX ligatures instead; the metadata in refs/meta/ is unchanged, and norm() compares both alike.
BIB_PUNCT = (("\u2013", "--"), ("\u2014", "---"), ("\u2018", "`"), ("\u2019", "'"), ("\u201c", "``"), ("\u201d", "''"))
# PRD-08 (Dec 17): characters in Paper C's fetched titles that pdfLaTeX's utf8/T1 setup can't typeset
# (a hard error, found by compiling included.bib): written as TeX; the metadata is unchanged.
BIB_PUNCT += (("\u2010", "-"), ("\u2011", "-"), ("\u03bc", r"$\mu$"), ("\u00b5", r"$\mu$"), ("\u22c5", r"$\cdot$"),
              ("\u00b7", r"$\cdot$"), ("\u00d7", r"$\times$"), ("\u2212", r"$-$"), ("\u00a0", "~"), ("\u202f", r"\,"))


# PRD-08 (Dec 17): publisher titles can carry markup: JATS tags from Crossref ("<scp>GPT</scp>") and TeX
# math ("$\\textnormal{\\textsc{TWINE}}$"). Escaped as text they print literally, so the BibTeX title is
# the title's words without the markup, and refcheck compares the metadata title the same way (the words
# must still match exactly). The metadata in refs/meta/ is unchanged.
JATS_TAG = re.compile(r"</?(?:scp|sc|i|b|em|strong|sub|sup|u|italic|bold|mml:[a-z]+)\b[^>]*>", re.I)
TEX_WRAP = re.compile(r"\\(?:textnormal|textsc|textrm|textit|textbf|textsf|texttt|emph|mathrm|mathit|mathsf|mathbf|text)\s*\{([^{}]*)\}")


def unescape_all(s: str) -> str:
    """HTML entities out, also when the publisher encoded them twice ("&amp;amp;")."""
    for _ in range(3):
        u = html.unescape(s)
        if u == s:
            break
        s = u
    return s


def title_text(s: str) -> str:
    # PRD-09 C4 review: Crossref titles can put a space between a closing small-caps tag and the hyphen that
    # follows it ("<scp>GPT</scp> ‐4's" for GPT-4's); the space is markup residue, not part of the title
    s = re.sub(r"(</(?:scp|sc)>)\s+(?=[\u2010\u2011-])", r"\1", unescape_all(s or ""), flags=re.I)
    s = JATS_TAG.sub("", s)
    prev = None
    while prev != s:
        prev, s = s, TEX_WRAP.sub(r"\1", s)
    s = re.sub(r"\$([^$\\\s^_{}]+)\$", r"\1", s)      # $X$ around one plain word, once no command is left
    return " ".join(s.split())


def bib_escape(s: str) -> str:
    s = tex_escape(unescape_all(str(s)))   # PRD-08: "&amp;" (even "&amp;amp;") in fetched titles and venues
    for a, b in BIB_PUNCT:
        s = s.replace(a, b)
    return s


def bib_author(a: dict) -> str:
    if not a.get("given"):
        return "{" + bib_escape(a["family"]) + "}"
    return f"{bib_escape(a['family'])}, {bib_escape(a['given'])}"


def clean_note(n: str) -> str:
    """PRD-08 edit B15: no internal notes in a printed reference: "version X (tool, harness image)"
    becomes "version X", and "<pin file> <NAME> at commit C, date" becomes "commit C, date"."""
    n = re.sub(r"\s*\([^()]*, harness image\)$", "", n)
    n = re.sub(r"^\S+(?: \S+)? at commit ", "commit ", n)
    return n


def bib_fields(m: dict) -> dict[str, str]:
    f = m["fields"]
    out = {}
    if f.get("authors"):
        out["author"] = " and ".join(bib_author(a) for a in f["authors"])
    out["title"] = "{" + bib_escape(title_text(f["title"])) + "}"
    for k in ("journal", "booktitle", "series", "institution", "publisher", "howpublished", "volume", "number",
              "pages"):
        if f.get(k):
            if k == "publisher" and f.get("bibtype") not in ("book", "incollection", "inproceedings", "misc"):
                continue
            out[k] = bib_escape(str(f[k]).replace("\u2013", "-").replace("--", "-").replace("-", "--") if k == "pages" else f[k])
    if f.get("year"):
        out["year"] = str(f["year"])
    if f.get("doi"):
        out["doi"] = f["doi"]
    if f.get("arxiv"):
        out["eprint"], out["archiveprefix"] = f["arxiv"], "arXiv"
        if f.get("primaryclass"):
            out["primaryclass"] = f["primaryclass"]
        out.setdefault("howpublished", f"arXiv:{f['arxiv']}")
    if f.get("eprint_iacr"):
        out["howpublished"] = f"Cryptology ePrint Archive, Paper {f['eprint_iacr']}"
        out["url"] = f"https://eprint.iacr.org/{f['eprint_iacr']}"
    if f.get("url"):
        out["url"] = f["url"]
    notes = [clean_note(n) for n in (f.get("note"), m.get("version_note")) if n]
    if f.get("bibtype") == "misc" and not f.get("year") and m.get("fetched"):
        notes.append(f"Accessed {m['fetched']}")
    if notes:
        out["note"] = bib_escape("; ".join(notes))
    return out


def bib_entry(key: str, m: dict) -> str:
    flds = bib_fields(m)
    lines = [f"@{m['fields']['bibtype']}{{{key},"]
    for k in BIB_ORDER:
        if k in flds:
            lines.append(f"  {k} = {{{flds[k]}}},")
    lines.append("}")
    return "\n".join(lines) + "\n"


def parse_bib(text: str) -> dict[str, dict]:
    """Minimal BibTeX reader for our generated files and test fixtures: {key: {type, fields, text}}."""
    out = {}
    for m in re.finditer(r"@(\w+)\s*\{\s*([^,\s]+)\s*,", text):
        start = m.end()
        depth, i = 1, start
        while i < len(text) and depth:
            depth += {"{": 1, "}": -1}.get(text[i], 0)
            i += 1
        body = text[start:i - 1]
        fields = {}
        j = 0
        while True:
            fm = re.compile(r"\s*(\w+)\s*=\s*").match(body, j)
            if not fm:
                break
            j = fm.end()
            if j < len(body) and body[j] == "{":
                d, k = 1, j + 1
                while k < len(body) and d:
                    d += {"{": 1, "}": -1}.get(body[k], 0)
                    k += 1
                val = body[j + 1:k - 1]
                j = k
            elif j < len(body) and body[j] == '"':
                k = body.index('"', j + 1)
                val, j = body[j + 1:k], k + 1
            else:
                k = re.compile(r"[,}\n]").search(body, j)
                k = k.start() if k else len(body)
                val, j = body[j:k].strip(), k
            fields[fm.group(1).lower()] = val
            cm = re.compile(r"\s*,").match(body, j)
            if cm:
                j = cm.end()
        out[m.group(2)] = {"type": m.group(1).lower(), "fields": fields, "text": text[m.start():i]}
    return out


def bib_title_plain(v: str) -> str:
    return re.sub(r"[{}]", "", v.replace(r"\&", "&").replace(r"\_", "_").replace(r"\%", "%").replace(r"\$", "$").replace(r"\#", "#"))


def bib_first_author_family(v: str) -> str:
    if not v:
        return ""
    depth, cut = 0, len(v)
    for i, c in enumerate(v):   # the first top-level " and " (corporate names hide theirs in braces)
        depth += {"{": 1, "}": -1}.get(c, 0)
        if depth == 0 and v[i:i + 5].lower() == " and ":
            cut = i
            break
    first = v[:cut].strip()
    if first.startswith("{") and first.endswith("}"):
        return first[1:-1]
    return first.split(",")[0].strip() if "," in first else first.split()[-1]


# ----------------------------------------------------------------------------- commands: add, bib

def write_library(repo: Repo):
    metas = repo.metas()
    text = "% PRD-13 edit E3: generated by `python -m paperc.refs bib` from refs/meta/*.json. Never edit by hand.\n\n"
    text += "\n".join(bib_entry(k, m) for k, m in sorted(metas.items()))
    repo.library.write_text(text)


def cited_keys(repo: Repo) -> dict[str, list[tuple[str, int]]]:
    out: dict[str, list[tuple[str, int]]] = {}
    for src in repo.tex_sources():
        if not src.is_file():
            continue
        for i, ln in enumerate(src.read_text().split("\n"), 1):
            code = re.sub(r"(?<!\\)%.*", "", ln)
            for m in CITE.finditer(code):
                for k in m.group(1).split(","):
                    if k.strip():
                        out.setdefault(k.strip(), []).append((str(src.relative_to(repo.root)), i))
    return out


def cmd_abstracts(repo: Repo, a) -> int:
    """PRD-08 edits B13 and B15 (PRD-09 S13, S16), net, OpenAlex key only: for each library entry
    without an abstract, take it from the stored ePrint page, else from OpenAlex by DOI; and give a
    series chapter its proceedings title from the stored Crossref record. Logged in
    refs/abstracts-log.jsonl; a work that still has no abstract is listed, never given one."""
    log, still = [], []
    for key, m in sorted(repo.metas().items()):
        f, raw = m["fields"], m.get("raw") or {}
        changed = []
        cr = (raw.get("crossref") or {}).get("message") or {}
        if f.get("bibtype") in ("inproceedings", "incollection") and cr.get("container-title"):
            bt, series = proceedings_title(cr["container-title"])
            if series and (f.get("booktitle"), f.get("series")) != (bt, series):
                f["booktitle"], f["series"] = bt, series
                changed.append("booktitle")
        if not (f.get("abstract") or "").strip():
            ab, how = "", ""
            if raw.get("eprint_html"):
                ab, how = eprint_body_abstract(raw["eprint_html"]), "eprint page (stored)"
            if not ab and f.get("doi") and not a.offline:
                w = http(f"https://api.openalex.org/works/doi:{f['doi']}", accept_404=True)
                ab, how = openalex_abstract(w), "OpenAlex"
                if w:
                    raw["openalex"] = w
            if ab:
                f["abstract"] = " ".join(ab.split())
                changed.append(f"abstract from {how}")
            else:
                still.append(key)
        if changed:
            m["raw"] = raw
            repo.save_meta(m)
            log.append({"key": key, "date": today(), "changed": changed})
    with (repo.refs / "abstracts-log.jsonl").open("a") as fh:
        for e in log:
            fh.write(json.dumps(e, sort_keys=True) + "\n")
    write_library(repo)
    for e in log:
        print(f"{e['key']}: {', '.join(e['changed'])}")
    print(f"abstracts: {len(log)} entries updated; still without an abstract: {len(still)}"
          + (f" ({', '.join(still)})" if still else ""))
    return 0


def cmd_bib(repo: Repo, a) -> int:
    write_library(repo)
    lib = parse_bib(repo.library.read_text())
    cited = cited_keys(repo)
    keys = sorted(k for k in cited if k in lib)
    if keys:
        repo.bib.write_text("% PRD-13 edit E3: generated by `make refs-bib`: the library entries the paper cites.\n\n"
                            + "\n".join(lib[k]["text"] + "\n" for k in keys))
    elif repo.bib.exists():
        repo.bib.unlink()
    missing = sorted(k for k in cited if k not in lib)
    print(f"library.bib: {len(lib)} entries; refs.bib: {len(keys)} cited"
          + (f"; cited but not in the library: {', '.join(missing)}" if missing else ""))
    return 0


def cmd_add(repo: Repo, a) -> int:
    kind, ident = identify(a.id)
    harness = Path(a.harness)
    f, raw = fetch_record(kind, ident, harness=harness, preprint_ok=a.preprint_ok, listed_on=a.listed_on)
    if not f.get("title"):
        raise SystemExit(f"{a.id}: fetched record has no title; not adding")
    ident_norm = f"{kind}:{ident}"
    metas = repo.metas()
    for k, m in metas.items():
        if m["id"] == ident_norm or (f.get("doi") and m["fields"].get("doi") == f.get("doi")) or \
                (f.get("arxiv") and m["fields"].get("arxiv") == f.get("arxiv")):
            print(f"{a.id}: already in the library as {k}")
            return 0
    taken = {k: m["id"] for k, m in metas.items()}
    key = make_key(f, taken, ident_norm)
    m = {"key": key, "id": ident_norm, "added_by": "paperc.refs add", "argv": a.id, "fetched": today(),
         "theme": a.theme, "fields": f, "raw": raw}
    if a.version:
        tc = json.loads(Path("/opt/paperc/toolchain.json").read_text())
        node = tc
        for part in a.version.strip("/").split("/"):
            node = node[part]
        m["version_note"] = f"version {node} ({a.version.split('/')[-1].split(':')[0]}, harness image)"
    repo.save_meta(m)
    write_library(repo)
    au = f["authors"][0]["family"] if f.get("authors") else f.get("keyname", "")
    print(f"added {key}: {au} ({f.get('year')}) {f['title']!r}")
    return 0


def oa_pdf_urls(m: dict) -> list[str]:
    f, raw = m["fields"], m.get("raw", {})
    urls = []
    ow = raw.get("openalex") or {}
    for loc in [ow.get("best_oa_location")] + list(ow.get("locations") or []):
        if loc and loc.get("pdf_url") and loc.get("is_oa", True):
            urls.append(loc["pdf_url"])
    if f.get("arxiv"):
        urls.append(f"https://arxiv.org/pdf/{f['arxiv']}")
    if f.get("eprint_iacr"):
        urls.append(f"https://eprint.iacr.org/{f['eprint_iacr']}.pdf")
    nist = re.fullmatch(r"10\.6028/nist\.(fips|sp)\.(.+)", f.get("doi", ""))
    if nist:
        series = {"fips": "FIPS", "sp": "SpecialPublications"}[nist.group(1)]
        urls.append(f"https://nvlpubs.nist.gov/nistpubs/{series}/NIST.{nist.group(1).upper()}.{nist.group(2)}.pdf")
    for l in ((raw.get("crossref") or {}).get("message") or {}).get("link", []):
        if l.get("content-type") == "application/pdf":
            urls.append(l["URL"])
    seen, out = set(), []
    for u in urls:
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out


def cmd_source(repo: Repo, a) -> int:
    m = repo.load_meta(a.key)
    urls = [a.url] if a.url else oa_pdf_urls(m)
    errors = []
    for u in urls:
        try:
            r = http(u, raw=True, headers={"Accept": "application/pdf"}, tries=3)
        except Exception as e:  # noqa: BLE001
            errors.append(f"{u}: {e}")
            continue
        ctype = r.headers.get("Content-Type", "")
        page = m["fields"]["bibtype"] == "misc" and a.url and ("html" in ctype or "text/plain" in ctype)
        is_html = page and "html" in ctype
        if r.content[:5] != b"%PDF-" and not page:
            errors.append(f"{u}: not a PDF ({r.headers.get('Content-Type')})")
            continue
        repo.sources.mkdir(parents=True, exist_ok=True)
        out = repo.sources / f"{a.key}.{'html' if is_html else 'txt' if page else 'pdf'}"
        out.write_bytes(r.content)
        m["source"] = {"path": str(out.relative_to(repo.root)), "url": u, "final_url": r.url,
                       "sha256": sha256_file(out), "bytes": len(r.content), "fetched": today()}
        repo.save_meta(m)
        print(f"{a.key}: {len(r.content)} bytes from {u}")
        return 0
    print(f"{a.key}: no open-access PDF ({'; '.join(errors) or 'no candidate URL'}); use access: abstract-only")
    return 1


def cmd_own(repo: Repo, a) -> int:
    text = Path(a.publications).read_text()
    sect = text.split("## Peer-reviewed papers", 1)[1].split("\n## ", 1)[0]
    dois = []
    for ln in sect.split("\n"):
        m = re.match(r"\|\s*(P\d+)\s*\|", ln)
        if m:
            d = re.search(r"\[(10\.[^\]]+)\]", ln)
            dois.append((m.group(1), d.group(1).lower()))
    taken = {k: mm["id"] for k, mm in repo.metas().items()}
    lines = ["# PRD-13 FR-10, edit E11: BibTeX keys of the author's eight peer-reviewed papers (P1–P8 in",
             "# ../01-publications.md), generated from Crossref metadata. PRD-12 check 5 reads the keys."]
    for pid, doi in dois:
        cr = http(f"https://api.crossref.org/works/{doi}")
        f = from_crossref(cr["message"])
        key = next((k for k, v in taken.items() if v == f"doi:{doi}"), None) or make_key(f, taken, f"doi:{doi}")
        taken[key] = f"doi:{doi}"
        lines.append(f"{key}  # {pid} doi:{doi}")
    repo.own.write_text("\n".join(lines) + "\n")
    print(f"wrote {repo.own.relative_to(repo.root)} ({len(dois)} keys)")
    return 0 if len(dois) == 8 else 1


# ----------------------------------------------------------------------------- search (FR-1, FR-2, AC-3)

def hits_openalex(q: str, since: str | None):
    params = {"search": q, "per-page": 10}
    if since:
        params["filter"] = f"from_publication_date:{since}"
    r = http("https://api.openalex.org/works", params=params)
    out = []
    for w in r.get("results", []):
        arx = ""
        for loc in w.get("locations") or []:
            u = (loc.get("landing_page_url") or "")
            mm = re.search(r"arxiv\.org/abs/(\d{4}\.\d{4,5})", u)
            if mm:
                arx = mm.group(1)
        out.append({"openalex_id": w["id"].rsplit("/", 1)[-1], "doi": (w.get("doi") or "").replace("https://doi.org/", "").lower(),
                    "arxiv": arx, "title": w.get("title") or "", "year": w.get("publication_year"),
                    "venue": ((w.get("primary_location") or {}).get("source") or {}).get("display_name", ""),
                    "cited_by": w.get("cited_by_count", 0), "abstract": openalex_abstract(w)})
    return r.get("meta", {}).get("count", len(out)), out


def hits_s2(q: str, since: str | None):
    params = {"query": q, "limit": 10, "fields": "title,year,venue,externalIds,citationCount,abstract"}
    if since:
        params["publicationDateOrYear"] = f"{since}:"
    time.sleep(1.1)
    r = http("https://api.semanticscholar.org/graph/v1/paper/search", params=params)
    out = []
    for p in r.get("data", []) or []:
        ext = p.get("externalIds") or {}
        out.append({"openalex_id": "", "doi": (ext.get("DOI") or "").lower(), "arxiv": ext.get("ArXiv") or "",
                    "title": p.get("title") or "", "year": p.get("year"), "venue": p.get("venue") or "",
                    "cited_by": p.get("citationCount") or 0, "abstract": p.get("abstract") or "",
                    "s2": p.get("paperId")})
    return r.get("total", len(out)), out


def hits_dblp(q: str, since: str | None):
    r = http("https://dblp.org/search/publ/api", params={"q": q, "h": 10, "format": "json"})
    if isinstance(r, str):
        r = json.loads(r)
    res = r.get("result", {}).get("hits", {})
    out = []
    for h in res.get("hit", []) or []:
        i = h["info"]
        if since and int(i.get("year", 0)) < int(since[:4]):
            continue
        ee = i.get("ee", "")
        ee = ee[0] if isinstance(ee, list) else ee
        arx = re.search(r"arxiv\.org/abs/(\d{4}\.\d{4,5})", ee or "")
        out.append({"openalex_id": "", "doi": (i.get("doi") or "").lower(), "arxiv": arx.group(1) if arx else "",
                    "title": html.unescape(i.get("title", "")).rstrip("."), "year": int(i.get("year", 0) or 0),
                    "venue": i.get("venue", "") if isinstance(i.get("venue", ""), str) else ", ".join(i["venue"]),
                    "cited_by": "", "abstract": "", "dblp": i.get("key", "")})
    return int(res.get("@total", len(out))), out


def crossref_hit(it: dict) -> dict:
    issued = (it.get("issued") or {}).get("date-parts") or [[None]]
    cont = it.get("container-title") or [""]
    ab = it.get("abstract") or ""
    return {"openalex_id": "", "doi": (it.get("DOI") or "").lower(), "arxiv": "",
            "title": " ".join((it.get("title") or [""])[0].split()), "year": issued[0][0] if issued[0] else None,
            "venue": cont[0] if cont else "", "cited_by": it.get("is-referenced-by-count", 0),
            "abstract": " ".join(re.sub(r"<[^>]+>", " ", ab).split())}


def hits_crossref(q: str, since: str | None):
    """Edit E15: Crossref bibliographic search (no key, no mailto) replaces Semantic Scholar and DBLP."""
    params = {"query.bibliographic": q, "rows": 10,
              "select": "DOI,title,issued,container-title,is-referenced-by-count,abstract"}
    if since:
        params["filter"] = f"from-pub-date:{since}"
    time.sleep(1)
    r = http("https://api.crossref.org/works", params=params)
    msg = r.get("message", {})
    return msg.get("total-results", 0), [crossref_hit(it) for it in msg.get("items", [])]


def hits_arxiv(q: str, since: str | None):
    words = [w for w in re.findall(r"[A-Za-z0-9-]+", q) if w.lower() not in STOP]
    ns = {"a": "http://www.w3.org/2005/Atom", "o": "http://a9.com/-/spec/opensearch/1.1/",
          "x": "http://arxiv.org/schemas/atom"}
    for joiner in (" AND ", " OR "):   # every word first; if nothing matches, any word, by relevance
        sq = joiner.join(f"all:{w}" for w in words)
        if since:
            sq = f"({sq}) AND submittedDate:[{since.replace('-', '')}0000 TO 209912312359]"
        time.sleep(3)
        txt = http("https://export.arxiv.org/api/query", params={"search_query": sq, "max_results": 10,
                                                                "sortBy": "relevance"})
        root = ET.fromstring(txt)
        if int(root.findtext("o:totalResults", "0", ns)):
            break
    out = []
    for e in root.findall("a:entry", ns):
        aid = re.sub(r"v\d+$", "", e.findtext("a:id", "", ns).rsplit("/abs/", 1)[-1])
        out.append({"openalex_id": "", "doi": (e.findtext("x:doi", "", ns) or "").lower(), "arxiv": aid,
                    "title": " ".join(e.findtext("a:title", "", ns).split()),
                    "year": int(e.findtext("a:published", "0", ns)[:4]), "venue": "arXiv", "cited_by": "",
                    "abstract": " ".join(e.findtext("a:summary", "", ns).split())})
    return int(root.findtext("o:totalResults", "0", ns)), out


APIS = {"openalex": hits_openalex, "crossref": hits_crossref, "arxiv": hits_arxiv}   # edit E15
REPLAY_APIS = APIS | {"s2": hits_s2, "dblp": hits_dblp}   # replay of logs from before E15 (Nov 28)
CAND_COLS = ["openalex_id", "doi", "arxiv", "title", "year", "venue", "cited_by", "theme", "decision", "reason"]


def hit_id(h: dict) -> str:
    if h.get("doi"):
        return "doi:" + h["doi"]
    if h.get("arxiv"):
        return "arxiv:" + h["arxiv"]
    return "title:" + norm(h.get("title", ""))


def load_cands(repo: Repo) -> list[dict]:
    if not repo.cands.is_file():
        return []
    with repo.cands.open(newline="") as fh:
        return list(csv.DictReader(fh))


def save_cands(repo: Repo, rows: list[dict]):
    with repo.cands.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=CAND_COLS, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def find_cand(rows: list[dict], h: dict) -> dict | None:
    for r in rows:
        if (h.get("doi") and r["doi"] == h["doi"]) or (h.get("arxiv") and r["arxiv"] == h["arxiv"]) or \
                norm(r["title"]) == norm(h.get("title", "")):
            return r
    return None


def all_queries(repo: Repo) -> list[tuple[str, str]]:
    q = yaml.safe_load(repo.queries.read_text())
    out = [(theme, s) for theme, qs in q["themes"].items() for s in qs]
    out += [("must-cite", mc["query"]) for mc in q.get("must_cite", [])]
    return out


def cmd_search(repo: Repo, a) -> int:
    if a.replay:
        return replay(repo, a.replay, a.only_unchecked_from)
    global HTTP_TRIES
    HTTP_TRIES = 4   # search moves on sooner; failed pairs are logged and rerun with --retry-errors
    since = (dt.date.today() - dt.timedelta(days=a.since_days)).isoformat() if a.since_days else None
    rows = load_cands(repo)
    todo = None
    if a.retry_errors:   # rerun only (query, api) pairs whose every logged attempt today failed
        ents = [json.loads(l) for l in repo.log.read_text().splitlines() if l.strip()]
        ok = {(e["query"], e["api"]) for e in ents if e["date"] == today() and "error" not in e}
        todo = {(e["query"], e["api"]) for e in ents if e["date"] == today() and "error" in e} - ok
    abstracts = repo.refs / "candidates-abstracts.jsonl"
    seen_abs = set()
    if abstracts.is_file():
        seen_abs = {json.loads(l)["id"] for l in abstracts.read_text().splitlines() if l.strip()}
    new = 0
    with repo.log.open("a") as log, abstracts.open("a") as absf:
        for theme, q in all_queries(repo):
            if a.theme and theme != a.theme:
                continue
            for api, fn in APIS.items():
                if todo is not None and (q, api) not in todo:
                    continue
                try:
                    total, hits = fn(q, since)
                except Exception as e:  # noqa: BLE001  (logged; `--retry-errors` reruns it)
                    log.write(json.dumps({"query": q, "api": api, "date": today(), "hits": None, "theme": theme,
                                          "since": since, "error": str(e)[:200]}) + "\n")
                    print(f"  {api:8s} ERROR {q!r}: {e}")
                    continue
                log.write(json.dumps({"query": q, "api": api, "date": today(), "hits": total, "theme": theme,
                                      "since": since, "returned": [hit_id(h) for h in hits]}) + "\n")
                for h in hits:
                    r = find_cand(rows, h)
                    if r is None:
                        r = {c: "" for c in CAND_COLS}
                        r.update({k: h.get(k, "") for k in ("openalex_id", "doi", "arxiv", "title", "year", "venue",
                                                             "cited_by")})
                        r["theme"] = theme
                        rows.append(r)
                        new += 1
                    else:
                        for k in ("openalex_id", "doi", "arxiv", "venue", "cited_by"):
                            if not r.get(k) and h.get(k):
                                r[k] = h[k]
                        if theme not in r["theme"].split(";"):
                            r["theme"] += ";" + theme
                    hid = hit_id(h)
                    if h.get("abstract") and hid not in seen_abs:
                        absf.write(json.dumps({"id": hid, "title": h["title"], "abstract": h["abstract"]}) + "\n")
                        seen_abs.add(hid)
                print(f"  {api:8s} {total!s:>8} hits, kept {len(hits):2d}  [{theme}] {q}", flush=True)
                log.flush()
                absf.flush()
    save_cands(repo, rows)
    print(f"candidates.csv: {len(rows)} rows ({new} new, {sum(1 for r in rows if not r['decision'])} unscreened)")
    return 0


def replay(repo: Repo, date: str, only_from: str | None = None) -> int:
    """AC-3: rerun the queries logged on `date` and check every included work they returned comes back."""
    rows = load_cands(repo)
    included = {hit_id(r): r for r in rows if r["decision"] == "include"}
    logged = [json.loads(l) for l in repo.log.read_text().splitlines() if l.strip()]
    logged = [e for e in logged if e["date"] == date and e.get("returned") is not None and not e.get("since")]
    if only_from:   # rerun only the pairs an earlier replay could not recheck
        prev = Path(only_from).read_text()
        pairs = set(re.findall(r"^NOT RECHECKED (\S+) '(.*)': ", prev, re.M)) | \
            set(re.findall(r'^NOT RECHECKED (\S+) "(.*)": ', prev, re.M))
        logged = [e for e in logged if (e["api"], e["query"]) in pairs]
    global HTTP_TRIES
    HTTP_TRIES = 4
    missing, checked, unchecked = [], 0, []
    for e in logged:
        exp = [i for i in e["returned"] if i in included]
        if not exp:
            continue
        try:
            _, hits = REPLAY_APIS[e["api"]](e["query"], None)
        except Exception as ex:  # noqa: BLE001  (not rechecked: reported, never counted as reproduced)
            unchecked.append((e["api"], e["query"], len(exp), str(ex)[:80]))
            continue
        got = {hit_id(h) for h in hits}
        got_t = {norm(h["title"]) for h in hits}
        for i in exp:
            checked += 1
            if i not in got and norm(included[i]["title"]) not in got_t:
                missing.append((e["api"], e["query"], included[i]["title"][:70]))
    for api, q, t in missing:
        print(f"MISSING {api} {q!r}: {t}")
    for api, q, n, err in unchecked:
        print(f"NOT RECHECKED {api} {q!r}: {n} included hits ({err})")
    print(f"replay {date}: {checked} included hits re-checked over {len(logged)} logged queries, {len(missing)} missing, "
          f"{sum(n for *_, n, _ in unchecked)} not rechecked (API errors)")
    return 1 if missing or unchecked else 0


# ----------------------------------------------------------------------------- sentences, evidence

def sentences(repo: Repo):
    """{sid: {"file", "line", "keys", "text"}} and problems [(loc, detail)] (PRD-17 FR-6)."""
    out, probs = {}, []
    for src in repo.tex_sources():
        if not src.is_file():
            continue
        rel = str(src.relative_to(repo.root))
        for i, ln in enumerate(src.read_text().split("\n"), 1):
            code = re.sub(r"(?<!\\)%.*", "", ln)
            keys = [k.strip() for m in CITE.finditer(code) for k in m.group(1).split(",") if k.strip()]
            sm = SID.search(ln)
            if keys and not sm:
                probs.append((f"{rel}:{i}", "\\cite line without a `% sid:S-<section>-<nn>` comment (PRD-17 FR-6)"))
                continue
            if sm:
                sid = sm.group(1)
                if sid in out:
                    probs.append((f"{rel}:{i}", f"duplicate sentence ID {sid} (also {out[sid]['file']}:{out[sid]['line']})"))
                    continue
                out[sid] = {"file": rel, "line": i, "keys": keys, "text": render(code)}
    return out, probs


def render(code: str) -> str:
    s = CITE.sub(lambda m: "[" + ", ".join(k.strip() for k in m.group(1).split(",")) + "]", code)
    s = re.sub(r"\\(?:emph|textit|textbf|texttt|textsc)\{([^}]*)\}", r"\1", s)
    s = s.replace("~", " ")
    return " ".join(s.split())


def source_text_cache():
    cache = {}

    def get(path: Path):
        if path not in cache:
            cache[path] = list(pdf_texts(path))
        return cache[path]
    return get


def check_quote(repo: Repo, e: dict, metas: dict, pdfs) -> tuple[str | None, str]:
    """(problem or None, which extractor matched)."""
    q = e.get("quote") or ""
    if e.get("access") == "abstract-only":
        m = metas.get(e["key"])
        ab = (m or {}).get("fields", {}).get("abstract", "")
        if not ab:
            return "abstract-only, but refs/meta has no abstract", ""
        if e.get("source") != f"refs/meta/{e['key']}.json":
            return f"abstract-only source must be refs/meta/{e['key']}.json (edit E6)", ""
        s = quote_match(q, ab)
        return (None, f"abstract {s:.2f}") if s >= QUOTE_MIN else (f"quote not in the stored abstract (best {s:.2f})", "")
    src = repo.root / (e.get("source") or "")
    if not e.get("source") or not src.is_file():
        return f"source {e.get('source')!r} missing", ""
    h = sha256_file(src)
    if h != e.get("source_sha256"):
        return f"source hash {h[:12]} differs from source_sha256 {str(e.get('source_sha256'))[:12]}", ""
    best = (0.0, "")
    for name, txt in pdfs(src):
        s = quote_match(q, txt)
        if s > best[0]:
            best = (s, name)
        if s >= QUOTE_MIN:
            return None, f"{name} {s:.2f}"
    return f"quote not found in the source text (best {best[0]:.2f}, {best[1]})", ""


# ----------------------------------------------------------------------------- refcheck (FR-9, FR-10)

class Report:
    def __init__(self):
        self.lines: list[tuple[str, str, str, str]] = []
        self.failed = False

    def add(self, name: str, problems: list[tuple[str, str]], ok: str = "ok", warn: str | None = None):
        if problems:
            self.failed = True
            for loc, d in problems:
                self.lines.append((name, "FAIL", loc, d))
        else:
            self.lines.append((name, "WARN" if warn else "PASS", "-", warn or ok))

    def text(self) -> str:
        return "".join(f"{n}, {s}, {l}, {d}\n" for n, s, l, d in self.lines)


def online_checks(lib: dict, metas: dict, offline: bool):
    resolve, retract = [], []
    if offline:
        for k in lib:
            resolve.append((k, "not checked: offline (edit E1)"))
        return resolve, [("library", "not checked: offline (edit E1)")]
    try:
        for k, ent in sorted(lib.items()):
            fl = ent["fields"]
            doi = fl.get("doi", "").strip().lower()
            if doi:
                r = http(f"https://doi.org/api/handles/{doi}", accept_404=True)
                if not r or r.get("responseCode") != 1:
                    resolve.append((k, f"DOI {doi} does not resolve at doi.org"))
                    continue
                w = http(f"https://api.crossref.org/works/{doi}", accept_404=True)
                notes = []
                if w:
                    for u in w["message"].get("updated-by", []) or []:
                        notes.append(u.get("type", ""))
                    rel = w["message"].get("relation", {}) or {}
                    for t in ("is-retracted-by", "has-retraction", "has-expression-of-concern"):
                        if rel.get(t):
                            notes.append(t)
                    if w["message"].get("type") in ("retraction",) or str(w["message"].get("subtype", "")) == "retraction":
                        notes.append("is a retraction notice")
                u = http("https://api.crossref.org/works", params={"filter": f"updates:{doi}", "rows": 20})
                for it in (u or {}).get("message", {}).get("items", []):
                    for up in it.get("update-to", []) or []:
                        if up.get("DOI", "").lower() == doi:
                            notes.append(f"{up.get('type')} by {it.get('DOI')}")
                bad = [n for n in notes if re.search(r"retract|concern|withdraw|remov", n, re.I)]
                if bad:
                    retract.append((k, f"{doi}: {'; '.join(sorted(set(bad)))}"))
            arx = fl.get("eprint", "") if fl.get("archiveprefix", "").lower() == "arxiv" else ""
            if arx:
                _, e = arxiv_entry(arx)
                if e is None:
                    resolve.append((k, f"arXiv {arx} does not exist"))
            ep = re.search(r"eprint\.iacr\.org/(\d{4}/\d+)", fl.get("url", ""))
            if ep:
                r = http(f"https://eprint.iacr.org/{ep.group(1)}", accept_404=True, raw=True)
                if r is None:
                    resolve.append((k, f"ePrint {ep.group(1)} does not exist"))
            if fl.get("url") and not doi and not arx and not ep:
                r = http(fl["url"], accept_404=True, raw=True)
                if r is None:
                    resolve.append((k, f"URL {fl['url']} returns 404"))
    except Offline:
        resolve.append(("network", "not checked: offline (edit E1)"))
    return resolve, retract


def cmd_check(repo: Repo, a) -> int:
    rep = Report()
    metas = repo.metas()
    lib = parse_bib(repo.library.read_text()) if repo.library.is_file() else {}
    bib = parse_bib(repo.bib.read_text()) if repo.bib.is_file() else {}
    cited = cited_keys(repo)

    # cited vs refs.bib (edit E3)
    p = [(locs[0][0] + f":{locs[0][1]}", f"\\cite{{{k}}} has no entry in refs.bib") for k, locs in sorted(cited.items())
         if k not in bib]
    p += [(f"refs/refs.bib:{k}", "entry never cited") for k in sorted(bib) if k not in cited]
    p += [(f"refs/refs.bib:{k}", "differs from library.bib (run make refs-bib)") for k in sorted(bib)
          if k in lib and bib[k]["text"].strip() != lib[k]["text"].strip()]
    p += [(f"refs/refs.bib:{k}", "not in library.bib (entries come only from paperc.refs add)") for k in sorted(bib)
          if k not in lib]
    rep.add("cite-keys", p)

    # library vs metadata
    p = []
    allent = dict(lib)
    for k, e in bib.items():
        allent.setdefault(k, e)
    for k, e in sorted(allent.items()):
        m = metas.get(k)
        if not m:
            p.append((k, "no refs/meta/<key>.json (not built by paperc.refs add)"))
            continue
        mf = m["fields"]
        fl = e["fields"]
        if norm(bib_title_plain(fl.get("title", ""))) != norm(title_text(mf.get("title", ""))):
            p.append((k, f"title {bib_title_plain(fl.get('title', ''))[:60]!r} differs from metadata {mf.get('title', '')[:60]!r}"))
        ma = (mf.get("authors") or [{}])[0].get("family", "") if mf.get("authors") else ""
        ba = bib_first_author_family(fl.get("author", ""))
        if norm(ma) != norm(bib_title_plain(ba)):
            p.append((k, f"first author {ba!r} differs from metadata {ma!r}"))
        if str(mf.get("year") or "") != fl.get("year", ""):
            if not (not mf.get("year") and fl.get("year", "") == ""):
                p.append((k, f"year {fl.get('year')!r} differs from metadata {mf.get('year')!r}"))
        if (fl.get("doi") or "").lower() != (mf.get("doi") or "").lower():
            p.append((k, f"doi {fl.get('doi')!r} differs from metadata {mf.get('doi')!r}"))
    rep.add("metadata", p)

    # duplicates
    p = []
    ks = sorted(allent)
    for i, k1 in enumerate(ks):
        f1 = allent[k1]["fields"]
        for k2 in ks[i + 1:]:
            f2 = allent[k2]["fields"]
            if f1.get("doi") and f1.get("doi", "").lower() == f2.get("doi", "").lower():
                p.append((f"{k1},{k2}", f"same DOI {f1['doi']}"))
            elif f1.get("eprint") and f1.get("eprint") == f2.get("eprint"):
                p.append((f"{k1},{k2}", f"same arXiv ID {f1['eprint']}"))
            elif sim(bib_title_plain(f1.get("title", "")), bib_title_plain(f2.get("title", ""))) >= DUP_TITLE:
                p.append((f"{k1},{k2}", "near-identical titles"))
    rep.add("duplicates", p)

    # online: resolve and retraction
    resolve, retract = online_checks(allent, metas, a.offline)
    rep.add("ids-resolve", resolve)
    rep.add("retractions", retract)

    # reviewed manuscripts: removed (decision D1, Vijay, Dec 13; PRD-08 edit B2)

    # sentences and evidence
    sents, sp = sentences(repo)
    ev = repo.load_evidence()
    p = list(sp)
    have = {(e.get("key"), e.get("sentence_id")) for e in ev if e.get("sentence_id")}
    for sid, s in sorted(sents.items()):
        for k in s["keys"]:
            if (k, sid) not in have:
                p.append((f"{s['file']}:{s['line']}", f"citation of {k} in {sid} has no evidence entry"))
    for i, e in enumerate(ev):
        sid = e.get("sentence_id")
        where = f"evidence.yaml[{i}] {e.get('key')}/{sid or e.get('note_id')}"
        for fld in ("key", "use", "says", "quote", "locator", "source", "access"):
            if not e.get(fld):
                p.append((where, f"missing field {fld}"))
        if not sid and not e.get("note_id"):
            p.append((where, "needs sentence_id or note_id (edit E4)"))
        if e.get("use") and e["use"] not in USES:
            p.append((where, f"use {e['use']!r} not one of {sorted(USES)}"))
        if e.get("access") and e["access"] not in ACCESS:
            p.append((where, f"access {e['access']!r} not one of {sorted(ACCESS)}"))
        if e.get("use") == "absence" and not e.get("checked_sections"):
            p.append((where, "use: absence needs checked_sections (FR-7)"))
        if e.get("key") not in metas:
            p.append((where, f"key {e.get('key')} is not in the library"))
        if sid:
            if sid not in sents:
                p.append((where, f"sentence {sid} no longer exists"))
            elif e.get("key") not in sents[sid]["keys"]:
                p.append((where, f"sentence {sid} does not cite {e.get('key')}"))
    rep.add("evidence-entries", p)

    p, matched = [], []
    pdfs = source_text_cache()
    for i, e in enumerate(ev):
        if not e.get("quote") or e.get("key") not in metas:
            continue
        prob, how = check_quote(repo, e, metas, pdfs)
        where = f"evidence.yaml[{i}] {e.get('key')}/{e.get('sentence_id') or e.get('note_id')}"
        if prob:
            p.append((where, prob))
        else:
            matched.append(how)
    extractors = {}
    for h in matched:
        extractors[h.split()[0]] = extractors.get(h.split()[0], 0) + 1
    rep.add("evidence-quotes", p, ok=f"{len(matched)} quotes matched ({', '.join(f'{k} {v}' for k, v in sorted(extractors.items())) or 'none'})")

    # self-citations (FR-10)
    own = set()
    if repo.own.is_file():
        own = {l.split("#")[0].strip() for l in repo.own.read_text().split("\n")} - {""}
    p = []
    n_own = sorted(k for k in cited if k in own)
    # PRD-08 edit B14 (PRD-09 S14): a must-cite cipher design paper (FR-5) may be cited as background
    design = set()
    if repo.mustcite.is_file():
        design = {w["key"] for w in (yaml.safe_load(repo.mustcite.read_text()) or [])
                  if w.get("key") and str(w.get("work", "")).startswith("Design paper:")}
    n_design = []
    for k in n_own:
        uses = [e.get("use") for e in ev if e.get("key") == k and e.get("sentence_id")]
        if not uses:
            p.append((k, "own paper cited without an evidence entry"))
        elif all(u == "background" for u in uses):
            if k in design:
                n_design.append(k)
            else:
                p.append((k, "own paper cited only as background filler (FR-10)"))
    rep.add("self-citations", p, ok=f"{len(n_own)} own papers cited"
            + (f" ({len(n_design)} as must-cite design papers, edit B14)" if n_design else ""),
            warn=f"{len(n_own)} own papers cited (more than three: flag in the G6 request)" if len(n_own) > 3 else None)

    # must-cite not yet cited (info, edit E3)
    if repo.mustcite.is_file():
        mc = yaml.safe_load(repo.mustcite.read_text()) or []
        unc = [w["key"] for w in mc if w.get("key") and w["key"] not in cited]
        rep.lines.append(("must-cite-uncited", "INFO", "-", f"{len(unc)} must-cite works not yet cited (listed for G6)"))

    out = repo.root / "build" / "refcheck-report.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(rep.text())
    sys.stdout.write(rep.text())
    print(f"refcheck: {'FAIL' if rep.failed else 'PASS'} ({len(allent)} entries, {len(sents)} citing sentences, "
          f"{len(ev)} evidence entries)")
    return 1 if rep.failed else 0


# ----------------------------------------------------------------------------- ledger (FR-12)

LEDGER_COLS = ["row_hash", "key", "sentence_id", "use", "citation", "sentence", "says", "quote", "locator",
               "source", "access", "decision"]


def citation_text(m: dict | None) -> str:
    if not m:
        return "?"
    f = m["fields"]
    au = f.get("authors") or []
    names = ", ".join(a["family"] for a in au[:3]) + (" et al." if len(au) > 3 else "") if au else f.get("keyname", "")
    venue = f.get("journal") or f.get("booktitle") or f.get("howpublished") or f.get("institution") or ""
    ids = f.get("doi") and f"doi:{f['doi']}" or f.get("arxiv") and f"arXiv:{f['arxiv']}" or f.get("url", "")
    # C4 review: the title without publisher markup (as in the .bib), and no doubled period after "et al."
    return f"{names.rstrip('.')}. {title_text(f['title'])}. {venue} {f.get('year') or ''}. {ids}".replace("  ", " ").strip()


def ledger_rows(repo: Repo) -> list[dict]:
    metas = repo.metas()
    sents, _ = sentences(repo)
    rows = []
    for e in repo.load_evidence():
        sid = e.get("sentence_id")
        if not sid:
            continue
        sent = sents.get(sid, {}).get("text", "<sentence missing>")
        h = hashlib.sha256(json.dumps({"entry": e, "sentence": sent}, sort_keys=True, ensure_ascii=False)
                           .encode()).hexdigest()[:16]
        rows.append({"row_hash": h, "key": e["key"], "sentence_id": sid, "use": e.get("use", ""),
                     "citation": citation_text(metas.get(e["key"])), "sentence": sent, "says": e.get("says", ""),
                     "quote": f"{e.get('quote', '')} ({e.get('locator', '')})", "locator": e.get("locator", ""),
                     "source": e.get("source", ""), "access": e.get("access", ""), "decision": ""})
    order = {u: i for i, u in enumerate(USE_ORDER)}
    rows.sort(key=lambda r: (order.get(r["use"], 9), r["key"], r["sentence_id"]))
    return rows


def read_ledger(repo: Repo) -> list[dict]:
    if not repo.ledger_csv.is_file():
        return []
    with repo.ledger_csv.open(newline="") as fh:
        return list(csv.DictReader(fh))


def cmd_ledger(repo: Repo, a) -> int:
    old = {r["row_hash"]: r.get("decision", "") for r in read_ledger(repo)}
    rows = ledger_rows(repo)
    for r in rows:
        r["decision"] = old.get(r["row_hash"], "")
    repo.ledger_csv.parent.mkdir(parents=True, exist_ok=True)
    with repo.ledger_csv.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=LEDGER_COLS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    md = ["# References ledger (PRD-13 FR-12, gate G6)", "",
          "Generated by `make refs-ledger`. The author fills `decision` in `refs-ledger.csv` (`confirm`, `change: <what>`, "
          "`drop`); a row whose hash changes is reopened. `absence` rows: read the source yourself.", "",
          "| # | hash | key | sid | use | citing sentence | says | quote (locator) | source | access | decision |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    for i, r in enumerate(rows, 1):
        cells = [str(i), r["row_hash"], r["key"], r["sentence_id"], r["use"], r["sentence"], r["says"], r["quote"],
                 r["source"], r["access"], r["decision"]]
        md.append("| " + " | ".join(c.replace("|", "\\|").replace("\n", " ") for c in cells) + " |")
    ev = [e for e in repo.load_evidence() if not e.get("sentence_id")]
    if ev:
        md += ["", f"## Not yet tied to a sentence ({len(ev)} entries, edit E4; not ledger rows)", "",
               "| note | key | use | says |", "|---|---|---|---|"]
        for e in ev:
            md.append(f"| {e.get('note_id')} | {e['key']} | {e.get('use')} | {e.get('says', '').replace('|', '/')} |")
    repo.ledger_md.write_text("\n".join(md) + "\n")
    kept = sum(1 for r in rows if r["decision"])
    print(f"refs-ledger: {len(rows)} rows, {kept} with a decision kept, {len(rows) - kept} open")
    return 0


def cmd_ledger_check(repo: Repo, a) -> int:
    # A sentence may cite one key with several evidence entries (say comparison + absence): each is its own
    # row, told apart by `use` (keying on key and sentence alone let a later row hide an earlier one).
    rows = ledger_rows(repo)
    current = {(r["key"], r["sentence_id"], r["use"]): r for r in rows}
    filed = {(r["key"], r["sentence_id"], r["use"]): r for r in read_ledger(repo)}
    probs = []
    if len(current) != len(rows):
        for k, n in sorted(collections.Counter((r["key"], r["sentence_id"], r["use"]) for r in rows).items()):
            if n > 1:
                probs.append((f"{k[0]}/{k[1]}", f"{n} evidence entries share key, sentence and use {k[2]!r}; "
                                                "the ledger can't tell them apart (merge them or change a use)"))
    if not current:
        probs.append(("-", "no ledger rows (no cited sentence has evidence yet); G6 can't pass on nothing"))
    for k, r in sorted(current.items()):
        f = filed.get(k)
        if not f:
            probs.append((f"{k[0]}/{k[1]}/{k[2]}", "row not in review/refs-ledger.csv (run make refs-ledger)"))
        elif f["row_hash"] != r["row_hash"]:
            probs.append((f"{k[0]}/{k[1]}/{k[2]}", f"reopened: hash {f['row_hash']} is now {r['row_hash']} (entry or sentence edited)"))
        elif f.get("decision", "").strip() != "confirm":
            probs.append((f"{k[0]}/{k[1]}/{k[2]}", f"decision {f.get('decision', '')!r}, not confirm"))
    for k in sorted(set(filed) - set(current)):
        probs.append((f"{k[0]}/{k[1]}/{k[2]}", "ledger row has no evidence entry any more (run make refs-ledger)"))
    for loc, d in probs:
        print(f"refs-check, FAIL, {loc}, {d}")
    print(f"refs-check: {'FAIL' if probs else 'PASS'} ({len(current)} rows)")
    return 1 if probs else 0


def cmd_mustcite(repo: Repo, a) -> int:
    """AC-2: every FR-3a work has a library entry built by `add`, or a line in unresolved.md."""
    mc = yaml.safe_load(repo.mustcite.read_text()) or []
    metas = repo.metas()
    unres = (repo.refs / "unresolved.md").read_text() if (repo.refs / "unresolved.md").is_file() else ""
    probs = 0
    for w in mc:
        k = w.get("key")
        if k:
            m = metas.get(k)
            ok = m and m.get("added_by") == "paperc.refs add" and (m.get("raw") or m.get("publisher_text_sha256"))
            print(f"{'OK  ' if ok else 'FAIL'} {w['work'][:60]:60s} -> {k}")
            probs += 0 if ok else 1
        else:
            ok = w["work"] in unres
            print(f"{'UNRS' if ok else 'FAIL'} {w['work'][:60]:60s} -> unresolved.md")
            probs += 0 if ok else 1
    print(f"must-cite: {len(mc)} works, {sum(1 for w in mc if w.get('key'))} resolved, "
          f"{sum(1 for w in mc if not w.get('key'))} unresolved, {probs} problems")
    return 1 if probs else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="paperc.refs")
    ap.add_argument("--root", default=".")
    ap.add_argument("--harness", default="/harness")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("search")
    s.add_argument("--replay")
    s.add_argument("--since-days", type=int)
    s.add_argument("--theme")
    s.add_argument("--retry-errors", action="store_true")
    s.add_argument("--only-unchecked-from", help="with --replay: only the pairs an earlier replay listed as NOT RECHECKED")
    s = sub.add_parser("add")
    s.add_argument("id")
    s.add_argument("--theme", default="")
    s.add_argument("--version")
    s.add_argument("--preprint-ok", action="store_true")
    s.add_argument("--listed-on", help="url: only; take title, authors and date from the list entry linking it")
    s = sub.add_parser("source")
    s.add_argument("key")
    s.add_argument("--url")
    s = sub.add_parser("own-papers")
    s.add_argument("--publications", required=True)
    sub.add_parser("bib")
    s = sub.add_parser("check")
    s.add_argument("--offline", action="store_true")
    sub.add_parser("ledger")
    sub.add_parser("ledger-check")
    sub.add_parser("mustcite-check")
    s = sub.add_parser("abstracts")
    s.add_argument("--offline", action="store_true")
    a = ap.parse_args(argv)
    repo = Repo(Path(a.root).resolve())
    return {"search": cmd_search, "add": cmd_add, "source": cmd_source, "own-papers": cmd_own, "bib": cmd_bib,
            "check": cmd_check, "ledger": cmd_ledger, "ledger-check": cmd_ledger_check,
            "mustcite-check": cmd_mustcite, "abstracts": cmd_abstracts}[a.cmd](repo, a)


if __name__ == "__main__":
    sys.exit(main())
