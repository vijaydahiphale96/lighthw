"""PRD-04 FR-1, FR-2b, FR-2d (edits F1, F3, F8, F11): pure parts of paperc.sources (no network)."""

from __future__ import annotations

import json
import re

import pytest

from paperc import sources as S


def test_denied_hosts():
    assert S.denied("https://www.researchgate.net/profile/x.pdf")
    assert S.denied("https://pdfs.semanticscholar.org/ab/cd.pdf")
    assert S.denied("https://sci-hub.se/10.1/x")
    assert not S.denied("https://eprint.iacr.org/2020/1.pdf")
    assert not S.denied("https://hal.science/hal-01/document")


def test_title_on_ignores_spacing_and_hyphenation():
    t = "Lightweight Hardware Implementation of Ascon-AEAD128 on FPGA"
    page = "Light-\nweight Hardware Imple-\nmentation of Ascon-AEAD128\non FPGA\nJ. Doe"
    assert S.title_on(page, t)
    assert not S.title_on("A completely different paper about PRESENT", t)


def test_citation_pdf_url_relative():
    html = '<head><meta name="citation_title" content="x"><meta content="/article/download/1/2" ' \
           'name="citation_pdf_url"></head>'
    assert S.citation_pdf_url(html, "https://tches.iacr.org/index.php/TCHES/article/view/1") == \
        "https://tches.iacr.org/article/download/1/2"


def test_authors_match_needs_half_of_the_shorter_list():
    a = S.surnames(["Alice Smith", "Bob Jones", "Carol Wu"])
    assert S.authors_match(a, S.surnames(["A. Smith", "B. Jones"]))
    assert not S.authors_match(a, S.surnames(["D. Brown", "E. Smith-Li"]))
    assert not S.authors_match(set(), a)


@pytest.mark.parametrize("loc,v", [
    ({"version": "publishedVersion"}, "published"),
    ({"version": "acceptedVersion"}, "preprint"),
    ({"version": None, "pdf_url": "https://arxiv.org/pdf/1"}, "preprint"),
    ({"version": None, "source": {"type": "repository"}}, "preprint"),
    ({"version": None, "source": {"type": "journal"}}, "published"),
])
def test_version_of(loc, v):
    assert S.version_of(loc) == v


def test_scrub_removes_secrets(monkeypatch):
    monkeypatch.setenv("UNPAYWALL_EMAIL", "someone@example.org")
    assert "someone" not in S.scrub("https://api.unpaywall.org/v2/x?email=someone%40example.org")
    assert "someone" not in S.scrub("email=someone@example.org")


def test_bot_check_detected():
    f = S.Fetched(403, "u", "text/html", b"<html>challenges.cloudflare.com</html>", {"cf-mitigated": "challenge"})
    assert f.bot_check()
    assert not S.Fetched(404, "u", "text/html", b"not found").bot_check()


def _papers():
    return [{"cand_id": c, "title": f"T {c}", "year": "2020", "venue": "V", "doi": f"10.1/{c}", "openalex": "",
             "primitive_type": pt, "sources": src}
            for c, pt, src in [("p1", "block-cipher", "openalex:bc-present"), ("p2", "ascon", "openalex:ascon"),
                               ("p3", "block-cipher", "openalex:bc-lici"), ("p4", "unknown", "openalex:generic"),
                               ("p5", "block-cipher", "openalex:bc-present")]]


def test_build_sources_access_and_manual(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "PDF", tmp_path / "pdf")
    monkeypatch.setattr(S, "ABSTRACTS", tmp_path / "abs")
    (tmp_path / "pdf").mkdir()
    (tmp_path / "abs").mkdir()
    (tmp_path / "pdf" / "p1.pdf").write_bytes(b"%PDF one")
    (tmp_path / "pdf" / "p2.pdf").write_bytes(b"%PDF two")
    (tmp_path / "abs" / "p3.txt").write_text("an abstract")
    att = tmp_path / "a.jsonl"
    att.write_text(json.dumps({"paper_id": "p1", "status": "found", "kept": True, "url": "https://x.org/1.pdf",
                               "sha256": S.sha256(b"%PDF one"), "version": "preprint", "source": "openalex",
                               "step": 1, "date": "2026-12-14T00:00:00Z"}) + "\n")
    man = tmp_path / "manual.csv"
    man.write_text("paper_id,url\np2,https://author.example.edu/p2.pdf\n")
    rows = {r["paper_id"]: r for r in S.build_sources(_papers(), att, man, secondary={"p4"})}
    assert rows["p1"]["access"] == "open" and rows["p1"]["version"] == "preprint"
    assert rows["p2"]["found_by"] == "vijay" and rows["p2"]["host"] == "author.example.edu"
    assert rows["p3"]["access"] == "abstract-only"
    assert rows["p4"]["access"] == "secondary-only"
    assert rows["p5"]["access"] == "none"
    (tmp_path / "pdf" / "p5.pdf").write_bytes(b"%PDF stray")       # a PDF with no record is an error
    with pytest.raises(SystemExit):
        S.build_sources(_papers(), att, man)


def test_needs_copy_order(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "ABSTRACTS", tmp_path)
    (tmp_path / "p5.txt").write_text("Table 3 compares our design with existing implementations.")
    srcs = [{"paper_id": "p1", "access": "open"}] + [{"paper_id": p, "access": "none"} for p in ("p2", "p3", "p4", "p5")]
    rows = S.needs_copy(_papers(), srcs, {"p4": "https://eprint.iacr.org/1/1.pdf"})
    assert [r["paper_id"] for r in rows] == ["p4", "p5", "p2", "p3"]
    assert rows[0]["free_url"].startswith("https://eprint")


def test_coverage_adds_up():
    papers = _papers()
    srcs = [{"paper_id": "p1", "access": "open", "version": "published"},
            {"paper_id": "p2", "access": "open", "version": "thesis"},
            {"paper_id": "p3", "access": "secondary-only", "version": ""},
            {"paper_id": "p4", "access": "abstract-only", "version": ""},
            {"paper_id": "p5", "access": "none", "version": ""}]
    md = S.coverage(papers, srcs, {}, "test")
    totals = [int(x) for x in re.findall(r"\| \*\*(\d+)\*\* \| \*\*\d+%\*\* \|$", md, re.M)]
    assert totals == [5, 5, 5]             # every table's total is the paper count


def test_thesis_must_name_the_paper_before_its_references():
    title = "A compact PRESENT core for RFID tags"
    good = "List of publications\n1. A compact PRESENT core for RFID tags, 2015.\nChapter 3\n...\nReferences\n[1] x"
    cites_only = "Chapter 1 Elliptic curves\n...\nBibliography\n[4] A compact PRESENT core for RFID tags. 2015."
    assert S.thesis_reports(good, title)
    assert not S.thesis_reports(cites_only, title)


def test_accepted_reason_ignores_www_and_scheme():
    rec = {"accepted_url": "https://iieta.org/download/file/fid/1",
           "considered": [{"url": "http://example.org/x", "verdict": "refuse", "reason": "no"},
                          {"url": "https://www.iieta.org/download/file/fid/1/", "verdict": "accept",
                           "reason": "publisher open access (CC BY)"}]}
    assert S.accepted_reason(rec) == "publisher open access (CC BY)"
    assert S.same_url("http://www.a.org/p/", "https://a.org/p") and not S.same_url("a.org/p", "a.org/q")


def test_search_trail_lines_log_no_copy_once(tmp_path):
    att, ws = tmp_path / "a.jsonl", tmp_path / "w.jsonl"
    att.write_text(json.dumps({"paper_id": "p1", "step": 7, "status": "pending"}) + "\n")
    ws.write_text("".join(json.dumps(r) + "\n" for r in [
        {"paper_id": "p1", "date": "2026-12-15", "queries": ["q"], "accepted_url": None,
         "considered": [{"url": "u", "verdict": "refuse", "reason": "researchgate"}]},
        {"paper_id": "p2", "date": "2026-12-15", "queries": ["q"], "accepted_url": "https://x.org/a.pdf",
         "considered": []}]))
    lines = S.search_trail_lines(att, ws)
    assert [(x["paper_id"], x["status"], x["step"]) for x in lines] == [("p1", "no-copy", 7)]
    assert "1 result(s) refused" in lines[0]["reason"]
    with att.open("a") as f:
        f.write(json.dumps(lines[0]) + "\n")
    assert S.search_trail_lines(att, ws) == []
