"""Anonymity scan for the double-blind paper and the review mirror (PRD-12 FR-7 check 4, reused
unchanged by PRD-20 FR-15).

Search terms come from the git-ignored `.identity.yaml` (names, emails, handles, ORCID, employers,
universities, home city, extra), matched case-insensitively on word boundaries, plus fixed
patterns: home-directory paths, `acknowledg` outside comments, and GitHub URLs that are not the
anonymized mirror.

Edit E11 (PRD-12, Nov 28): `names` are allowed in `refs/*.bib` (or any --names-allowed glob) and in
the PDF's References section, because NDSS requires third-person citation of the author's own
work, which prints the name. Every other term is flagged everywhere. The paper repo's own git
metadata is not scanned (it is private and carries the name by FR-1); `--git` is for the mirror.

    python -m paperc.anoncheck --identity .identity.yaml [--source DIR] [--exclude GLOB]...
        [--names-allowed GLOB]... [--pdf FILE] [--figure FILE]... [--git REPO]
        [--mirror-url URL] [--json]

Prints one `FAIL <where>: <kind> <term> | <context>` line per finding, or `PASS`; exit 1 on any.

PRD-19 edit E11 (Dec 6): `--review-copy` is the PRD-20 FR-15 scope for the anonymized review copy of
the code: only identity terms (names, emails, handles, ORCID and the rest of `.identity.yaml`, which
includes the home-directory user name) fail. The paper patterns (GitHub URLs, `acknowledg`, home
paths) are printed as `NOTE` lines for the author's review and do not change the exit code: in the
code they are third-party URLs, upstream license text and the checker's own test fixtures.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import re
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

import yaml

CATEGORIES = ("names", "emails", "handles", "orcid", "employers", "universities", "home_city", "extra")
HOME_PATH = re.compile(r"/Users/[A-Za-z0-9._-]+|/home/[A-Za-z0-9._-]+|[A-Za-z]:\\\\?Users\\\\?[A-Za-z0-9._-]+")
ACK = re.compile(r"acknowledg", re.I)
GITHUB = re.compile(r"github\.com/[A-Za-z0-9._/-]*", re.I)
TEX_COMMENT = re.compile(r"(?<!\\)%.*")
COMMENT_ENV = re.compile(r"\\begin\{comment\}.*?\\end\{comment\}", re.S)
IFFALSE = re.compile(r"\\iffalse\b.*?\\fi\b", re.S)
SKIP_DIRS = {".git", "__pycache__"}


@dataclass
class Finding:
    where: str
    kind: str
    term: str
    context: str

    def line(self) -> str:
        return f"FAIL {self.where}: {self.kind} {self.term!r} | {self.context}"


class Identity:
    def __init__(self, data: dict):
        missing = [c for c in CATEGORIES if c not in (data or {})]
        if missing:
            raise ValueError(f"identity file lacks {', '.join(missing)}")
        self.terms: list[tuple[str, str, re.Pattern]] = []
        for cat in CATEGORIES:
            for t in data[cat] or []:
                t = str(t).strip()
                if t:
                    # A plural or possessive form counts too ("testauthors_entries", "Testauthor's"),
                    # including inside identifiers, where "_" is not a letter or digit.
                    pat = re.compile(r"(?<![A-Za-z0-9])" + re.escape(t) + r"(?:['\u2019]?s)?(?![A-Za-z0-9])", re.I)
                    self.terms.append((cat, t, pat))
        if not any(c == "names" for c, _, _ in self.terms):
            raise ValueError("identity file has no names")

    @classmethod
    def load(cls, path: Path) -> "Identity":
        return cls(yaml.safe_load(path.read_text()))

    def hits(self, text: str, allow_names: bool = False):
        for cat, term, pat in self.terms:
            if allow_names and cat == "names":
                continue
            for m in pat.finditer(text):
                yield cat, term, m.start(), m.end()


def _ctx(text: str, a: int, b: int) -> str:
    return re.sub(r"\s+", " ", text[max(0, a - 30):b + 30]).strip()


def _lineno(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


CITE_KEYS = re.compile(r"\\(?:no)?cite[tp]?\*?(?:\[[^\]]*\])?\{([^}]*)\}")


def strip_tex_comments(text: str) -> str:
    """Comment-out blocks keep their newlines so line numbers still match."""
    keep_lines = lambda m: "\n" * m.group(0).count("\n")
    text = COMMENT_ENV.sub(keep_lines, text)
    text = IFFALSE.sub(keep_lines, text)
    return "\n".join(TEX_COMMENT.sub("", ln) for ln in text.split("\n"))


def scan_text(ident: Identity, text: str, where: str, *, allow_names: bool = False, tex: bool = False,
              mirror_url: str | None = None, ranges_allow_names: list[tuple[int, int]] = (),
              allow_github: bool = False, ranges_allow_github: list[tuple[int, int]] = ()) -> list[Finding]:
    out: list[Finding] = []
    for cat, term, a, b in ident.hits(text):
        if cat == "names" and (allow_names or any(lo <= a < hi for lo, hi in ranges_allow_names)):
            continue
        out.append(Finding(f"{where}:{_lineno(text, a)}", f"identity/{cat}", term, _ctx(text, a, b)))
    for m in HOME_PATH.finditer(text):
        out.append(Finding(f"{where}:{_lineno(text, m.start())}", "home-path", m.group(0), _ctx(text, m.start(), m.end())))
    for m in GITHUB.finditer(text):
        url = m.group(0)
        if mirror_url and ("https://" + url).lower().startswith(mirror_url.lower().rstrip("/")):
            continue
        # PRD-13 edit E14: cited third-party repositories in the bibliography and the References
        # section; the GitHub handle itself is an identity term and is still flagged there.
        if allow_github or any(lo <= m.start() < hi for lo, hi in ranges_allow_github):
            continue
        out.append(Finding(f"{where}:{_lineno(text, m.start())}", "github-url", url, _ctx(text, m.start(), m.end())))
    body = strip_tex_comments(text) if tex else text
    for m in ACK.finditer(body):
        out.append(Finding(f"{where}:{_lineno(body, m.start())}", "acknowledgment", m.group(0), _ctx(body, m.start(), m.end())))
    return out


def _excluded(rel: str, globs: list[str]) -> bool:
    return any(fnmatch.fnmatch(rel, g) or fnmatch.fnmatch(rel, g.rstrip("/") + "/*") or rel.startswith(g.rstrip("/*") + "/")
               for g in globs)


def scan_source(ident: Identity, root: Path, *, exclude: list[str], names_allowed: list[str],
                mirror_url: str | None, github_allowed: list[str] = ()) -> list[Finding]:
    out: list[Finding] = []
    for p in sorted(root.rglob("*")):
        if not p.is_file() or any(part in SKIP_DIRS for part in p.relative_to(root).parts):
            continue
        rel = p.relative_to(root).as_posix()
        if _excluded(rel, exclude):
            continue
        if p.suffix.lower() == ".pdf":
            out += scan_pdf_file(ident, p, rel, raw=True)
            continue
        data = p.read_bytes()
        text = data.decode("utf-8", errors="replace") if b"\0" not in data else data.decode("latin-1")
        # PRD-13 edit E10: FR-6 cite keys carry the first author's surname and never reach the PDF.
        cites = [(m.start(1), m.end(1)) for m in CITE_KEYS.finditer(text)] if p.suffix == ".tex" else []
        out += scan_text(ident, text, rel, tex=p.suffix == ".tex", ranges_allow_names=cites,
                         allow_github=any(fnmatch.fnmatch(rel, g) for g in github_allowed),
                         allow_names=any(fnmatch.fnmatch(rel, g) for g in names_allowed), mirror_url=mirror_url)
    return out


def _pdf_strings(obj, depth=0):
    from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject
    if depth > 12:
        return
    if isinstance(obj, IndirectObject):
        return
    if isinstance(obj, DictionaryObject):
        for k, v in obj.items():
            yield str(k)
            yield from _pdf_strings(v, depth + 1)
    elif isinstance(obj, ArrayObject):
        for v in obj:
            yield from _pdf_strings(v, depth + 1)
    else:
        yield str(obj)


def pdf_metadata_blobs(path: Path, raw: bool) -> list[tuple[str, str]]:
    """(label, text) pieces: Info, XMP, every dictionary's strings, and (raw=True, for figure files)
    every decoded stream. Page content streams of the final paper are left to the text scan."""
    from pypdf import PdfReader
    from pypdf.generic import StreamObject
    r = PdfReader(str(path))
    blobs: list[tuple[str, str]] = []
    info = r.metadata or {}
    blobs.append(("Info", "\n".join(f"{k} {v}" for k, v in info.items())))
    root = r.trailer["/Root"].get_object()
    if "/Metadata" in root:
        blobs.append(("XMP", root["/Metadata"].get_object().get_data().decode("utf-8", "replace")))
    seen = set()
    for gen_map in r.xref.values():
        for idnum in gen_map:
            if idnum in seen:
                continue
            seen.add(idnum)
            try:
                o = r.get_object(idnum)
            except Exception:
                continue
            blobs.append((f"obj {idnum}", "\n".join(_pdf_strings(o))))
            if raw and isinstance(o, StreamObject):
                try:
                    blobs.append((f"stream {idnum}", o.get_data().decode("latin-1")))
                except Exception:
                    pass
            elif isinstance(o, StreamObject) and o.get("/Type") == "/Metadata":
                blobs.append((f"XMP {idnum}", o.get_data().decode("utf-8", "replace")))
    for idnum in getattr(r, "xref_objStm", {}) or {}:
        if idnum in seen:
            continue
        seen.add(idnum)
        try:
            blobs.append((f"obj {idnum}", "\n".join(_pdf_strings(r.get_object(idnum)))))
        except Exception:
            pass
    return blobs


def scan_pdf_file(ident: Identity, path: Path, label: str, *, raw: bool, mirror_url: str | None = None,
                  github_ok_parts: frozenset[str] = frozenset()) -> list[Finding]:
    out = []
    for part, text in pdf_metadata_blobs(path, raw):
        for f in scan_text(ident, text, f"{label}[{part}]", mirror_url=mirror_url,
                           allow_github=part in github_ok_parts):
            if f.kind != "acknowledgment":
                out.append(f)
    return out


def reference_link_objects(pdf: Path, text: str, refs: list[tuple[int, int]]) -> frozenset[str]:
    """PRD-13 edit E14 for the PDF's link objects (PRD-19): hyperref turns each reference URL into a
    /Link annotation, a PDF object of its own. Such an object is allowed a GitHub URL only when it sits on
    a page that holds the References range and its URL is printed in that range; a body link (\\href with
    other link text, or on a page without References) is still flagged."""
    if not refs:
        return frozenset()
    from pypdf import PdfReader
    from pypdf.generic import IndirectObject
    pages, start = [], 0
    for chunk in text.split("\f"):
        pages.append((start, start + len(chunk)))
        start += len(chunk) + 1
    # URLs wrap across lines in the bibliography (one link rectangle per line), so compare without whitespace.
    ref_text = re.sub(r"\s+", "", "".join(text[lo:hi] for lo, hi in refs)).lower()
    ref_pages = {i for i, (a, b) in enumerate(pages) for lo, hi in refs if a < hi and lo < b}
    ok = set()
    r = PdfReader(str(pdf))
    for i in ref_pages:
        if i >= len(r.pages):
            continue
        for a in r.pages[i].get("/Annots") or []:
            if not isinstance(a, IndirectObject):
                continue
            o = a.get_object()
            act = o.get("/A")
            act = act.get_object() if act is not None else None
            if o.get("/Subtype") != "/Link" or not act or act.get("/S") != "/URI":
                continue
            urls = [m.group(0).lower() for m in GITHUB.finditer(str(act.get("/URI", "")))]
            if urls and all(u in ref_text for u in urls):
                ok.add(f"obj {a.idnum}")
                if isinstance(o.get("/A"), IndirectObject):
                    ok.add(f"obj {o.raw_get('/A').idnum}")
    return frozenset(ok)


def references_ranges(text: str) -> list[tuple[int, int]]:
    """Name-allowed span: from the last REFERENCES heading to an APPENDIX heading or the end."""
    ms = list(re.finditer(r"^\s*R\s*EFERENCES\s*$", text, re.M | re.I))
    if not ms:
        return []
    a = ms[-1].start()
    m = re.search(r"^\s*(A\s*PPENDIX|APPENDICES)\b", text[a:], re.M | re.I)
    return [(a, a + m.start() if m else len(text))]


def scan_pdf(ident: Identity, pdf: Path, mirror_url: str | None) -> list[Finding]:
    # Reading order, not -layout: in two columns -layout prints right-column references beside left-column
    # body text, before the REFERENCES heading and on its line, so the References range was missed (PRD-19).
    text = subprocess.run(["pdftotext", str(pdf), "-"], capture_output=True, text=True, check=True).stdout
    refs = references_ranges(text)
    out = scan_text(ident, text, f"{pdf.name}[text]", mirror_url=mirror_url, ranges_allow_names=refs,
                    ranges_allow_github=refs)
    out += scan_pdf_file(ident, pdf, pdf.name, raw=False, mirror_url=mirror_url,
                         github_ok_parts=reference_link_objects(pdf, text, refs))
    return out


def scan_git(ident: Identity, repo: Path, mirror_url: str | None) -> list[Finding]:
    log = subprocess.run(["git", "-C", str(repo), "log", "--all", "--format=%H%x00%an <%ae>%x00%cn <%ce>%x00%B%x1e"],
                         capture_output=True, text=True, check=True).stdout
    tags = subprocess.run(["git", "-C", str(repo), "for-each-ref", "--format=%(refname) %(taggername) %(taggeremail) %(contents)"],
                          capture_output=True, text=True, check=True).stdout
    out = []
    for rec in log.split("\x1e"):
        if rec.strip():
            sha = rec.strip().split("\0", 1)[0][:12]
            out += [f for f in scan_text(ident, rec, f"git:{sha}", mirror_url=mirror_url) if f.kind != "acknowledgment"]
    out += [f for f in scan_text(ident, tags, "git:refs", mirror_url=mirror_url) if f.kind != "acknowledgment"]
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--identity", type=Path, required=True)
    ap.add_argument("--source", type=Path, action="append", default=[])
    ap.add_argument("--exclude", action="append", default=[])
    ap.add_argument("--names-allowed", action="append", default=[])
    ap.add_argument("--pdf", type=Path, action="append", default=[])
    ap.add_argument("--figure", type=Path, action="append", default=[])
    ap.add_argument("--git", type=Path, action="append", default=[])
    ap.add_argument("--mirror-url")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--review-copy", action="store_true",
                    help="PRD-19 E11: only identity terms fail; other findings print as NOTE")
    a = ap.parse_args(argv)
    if not a.identity.is_file():
        print(f"FAIL identity: {a.identity} missing (git-ignored; see PRD-12 FR-7 check 4)")
        return 1
    ident = Identity.load(a.identity)
    found: list[Finding] = []
    for s in a.source:
        found += scan_source(ident, s, exclude=a.exclude, names_allowed=a.names_allowed, mirror_url=a.mirror_url)
    for p in a.pdf:
        found += scan_pdf(ident, p, a.mirror_url)
    for f in a.figure:
        found += scan_pdf_file(ident, f, f.name, raw=True, mirror_url=a.mirror_url)
    for g in a.git:
        found += scan_git(ident, g, a.mirror_url)
    notes: list[Finding] = []
    if a.review_copy:
        notes = [f for f in found if not f.kind.startswith("identity/")]
        found = [f for f in found if f.kind.startswith("identity/")]
    if a.json:
        print(json.dumps([asdict(f) for f in found], indent=1))
    else:
        for f in found:
            print(f.line())
        for f in notes:
            print("NOTE" + f.line()[len("FAIL"):])
        if not found:
            print("PASS" + (f" (review copy: {len(notes)} non-identity notes above)" if a.review_copy else ""))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
