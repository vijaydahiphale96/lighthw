"""PRD-13 paperc.refs: offline unit tests (normalization, keys, BibTeX, quotes, sentences, ledger)."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from paperc import refs


def test_norm_ligatures_hyphenation_latex():
    assert refs.norm("Ef\ufb01cient Kyber-\nSlash {\\em A}") == "efficient kyberslash a"
    assert refs.sim("Dude, is my code constant time?", "Dude is my code constant-time") > 0.9


def test_quote_match_window_and_threshold():
    text = "intro " * 200 + "The division by KYBER_Q leaks timing information on secret data. " + "tail " * 200
    assert refs.quote_match("the division by KYBER_Q leaks timing information on secret data", text) == 1.0
    assert refs.quote_match("the divison by KYBER_Q leaks timing informaton on secret data", text) >= 0.9
    assert refs.quote_match("Ascon uses a 320-bit permutation with twelve rounds", text) < 0.9


def test_make_key_format_and_uniqueness():
    f = {"authors": [{"family": "Bernstein", "given": "D."}], "year": 2025, "title": "KyberSlash: exploiting"}
    assert refs.make_key(f, {}, "doi:x") == "bernstein2025kyberslash"
    assert refs.make_key(f, {"bernstein2025kyberslash": "doi:y"}, "doi:x") == "bernstein2025kyberslashb"
    g = {"authors": [{"family": "Müller-Lü", "given": ""}], "year": 2023, "title": "The A study of it"}
    assert refs.make_key(g, {}, "i") == "mullerlu2023study"
    assert refs.make_key({"authors": [], "keyname": "ascon", "year": None, "title": "ascon/ascon-c"}, {}, "i") == "asconndasconasconc"


def test_crossref_hit_mapping():
    it = {"DOI": "10.3390/ELECTRONICS15215068", "title": ["CT-KAT:  Beyond\nPass/Fail"],
          "issued": {"date-parts": [[2026, 10]]}, "container-title": ["Electronics"],
          "is-referenced-by-count": 3, "abstract": "<jats:p>Constant-time <jats:italic>screening</jats:italic>.</jats:p>"}
    h = refs.crossref_hit(it)
    assert h["doi"] == "10.3390/electronics15215068" and h["title"] == "CT-KAT: Beyond Pass/Fail"
    assert h["year"] == 2026 and h["venue"] == "Electronics" and h["cited_by"] == 3
    assert h["abstract"] == "Constant-time screening ."
    assert refs.hit_id(h) == "doi:10.3390/electronics15215068"
    assert set(refs.APIS) == {"openalex", "crossref", "arxiv"} and {"s2", "dblp"} <= set(refs.REPLAY_APIS)
    assert refs.crossref_hit({"title": [], "issued": {"date-parts": [[None]]}})["title"] == ""


def test_identify():
    assert refs.identify("https://doi.org/10.6028/NIST.FIPS.203") == ("doi", "10.6028/nist.fips.203")
    assert refs.identify("2604.27001") == ("arxiv", "2604.27001")
    assert refs.identify("2024/1049") == ("eprint", "2024/1049")
    assert refs.identify("pin:ascon-c-main") == ("pin", "ascon-c-main")
    with pytest.raises(SystemExit):
        refs.identify("Asleep at the keyboard")


def meta(title, family="Doe", year=2024, doi="10.1/x", **kw):
    f = {"bibtype": "article", "title": title, "authors": [{"family": family, "given": "J."}], "year": year,
         "doi": doi, "journal": "J. Tests"}
    f.update(kw)
    return {"key": "k", "id": f"doi:{doi}", "added_by": "paperc.refs add", "fetched": "2026-11-28", "fields": f, "raw": {"x": 1}}


def test_bib_roundtrip():
    m = meta("Timing & leaks in 100% of {cases}_x", family="O'Neil")
    text = refs.bib_entry("oneil2024timing", m)
    e = refs.parse_bib(text)["oneil2024timing"]
    assert refs.norm(refs.bib_title_plain(e["fields"]["title"])) == refs.norm(m["fields"]["title"])
    assert refs.bib_first_author_family(e["fields"]["author"]) == "O'Neil"
    assert e["fields"]["year"] == "2024" and e["fields"]["doi"] == "10.1/x"



def test_bib_unicode_punctuation_as_tex():
    """PRD-13 edit E16: en/em dashes and curly quotes become TeX ligatures (the T1 Times font has no such
    glyphs); the title still matches the fetched metadata under norm()."""
    m = meta("Kyber (version 3.02) \u2013 round 3: Copilot\u2019s \u201cbest\u201d code \u2014 a study", family="O\u2019Neil")
    text = refs.bib_entry("oneil2024kyber", m)
    assert not any(c in text for c in "\u2013\u2014\u2018\u2019\u201c\u201d"), text
    e = refs.parse_bib(text)["oneil2024kyber"]
    assert "version 3.02) -- round 3: Copilot's ``best'' code --- a study" in e["fields"]["title"]
    assert refs.norm(refs.bib_title_plain(e["fields"]["title"])) == refs.norm(m["fields"]["title"])
    assert refs.norm(refs.bib_first_author_family(e["fields"]["author"])) == refs.norm("O\u2019Neil")


def make_repo(tmp: Path) -> refs.Repo:
    root = tmp / "paper"
    (root / "refs" / "meta").mkdir(parents=True)
    (root / "sections").mkdir()
    (root / "main.tex").write_text("\\begin{document}\n\\input{sections/a}\n\\end{document}\n")
    for k, t in (("doe2024timing", "Timing leaks"), ("roe2023ascon", "Ascon software")):
        m = meta(t, family=k[:3].title(), doi=f"10.1/{k}")
        m["key"] = k
        (root / "refs" / "meta" / f"{k}.json").write_text(json.dumps(m))
    return refs.Repo(root)


def test_sentences_require_sid_and_render(tmp_path):
    repo = make_repo(tmp_path)
    (repo.root / "sections" / "a.tex").write_text(
        "Prior work~\\cite{doe2024timing} measured leaks. % sid:S-RW-01\n"
        "Another claim~\\cite{roe2023ascon}.\n"
        "% a comment \\cite{nobody}\n")
    s, probs = refs.sentences(repo)
    assert s["S-RW-01"]["keys"] == ["doe2024timing"]
    assert s["S-RW-01"]["text"] == "Prior work [doe2024timing] measured leaks."
    assert len(probs) == 1 and "sid" in probs[0][1]
    assert set(refs.cited_keys(repo)) == {"doe2024timing", "roe2023ascon"}


def test_ledger_reopens_only_edited_row(tmp_path):
    repo = make_repo(tmp_path)
    (repo.root / "sections" / "a.tex").write_text(
        "A~\\cite{doe2024timing} B. % sid:S-RW-01\nC~\\cite{roe2023ascon} D. % sid:S-RW-02\n")
    ev = [{"key": "doe2024timing", "sentence_id": "S-RW-01", "use": "background", "says": "x", "quote": "q1",
           "locator": "p. 1", "source": "refs/meta/doe2024timing.json", "access": "abstract-only"},
          {"key": "roe2023ascon", "sentence_id": "S-RW-02", "use": "absence", "says": "y", "quote": "q2",
           "locator": "p. 2", "source": "refs/meta/roe2023ascon.json", "access": "abstract-only",
           "checked_sections": ["all"]}]
    repo.evidence.write_text(yaml.safe_dump(ev))
    assert refs.cmd_ledger(repo, None) == 0
    rows = refs.read_ledger(repo)
    assert [r["use"] for r in rows] == ["absence", "background"]   # FR-12 order
    assert refs.cmd_ledger_check(repo, None) == 1                    # nothing confirmed yet
    text = repo.ledger_csv.read_text()
    for r in rows:
        text = text.replace(r["row_hash"] + ",", r["row_hash"] + ",", 1)
    import csv
    with repo.ledger_csv.open() as fh:
        rr = list(csv.DictReader(fh))
    for r in rr:
        r["decision"] = "confirm"
    with repo.ledger_csv.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=refs.LEDGER_COLS, lineterminator="\n")
        w.writeheader()
        w.writerows(rr)
    assert refs.cmd_ledger_check(repo, None) == 0
    ev[0]["quote"] = "q1 edited"
    repo.evidence.write_text(yaml.safe_dump(ev))
    assert refs.cmd_ledger_check(repo, None) == 1
    refs.cmd_ledger(repo, None)
    after = {r["key"]: r["decision"] for r in refs.read_ledger(repo)}
    assert after == {"doe2024timing": "", "roe2023ascon": "confirm"}


def test_ledger_check_refuses_empty(tmp_path):
    repo = make_repo(tmp_path)
    (repo.root / "sections" / "a.tex").write_text("No citations.\n")
    assert refs.cmd_ledger_check(repo, None) == 1


@pytest.mark.skipif(shutil.which("pdftotext") is None, reason="needs poppler")
def test_pdf_texts_extractors(tmp_path):
    pdf = tmp_path / "t.pdf"
    tex = tmp_path / "t.tex"
    tex.write_text("\\documentclass{article}\\begin{document}Secret-dependent division leaks timing.\\end{document}\n")
    # Paper C (PRD-01 edit E7): TeX Live in place of tectonic; a failed build fails the test.
    p = subprocess.run(["latexmk", "-pdf", "-interaction=nonstopmode", "-halt-on-error", tex.name],
                       cwd=tmp_path, capture_output=True, text=True)
    assert p.returncode == 0, p.stdout[-2000:]
    names = [n for n, t in refs.pdf_texts(pdf) if "division" in t]
    assert "pypdf" in names


def test_anoncheck_e10_e14(tmp_path):
    from paperc import anoncheck
    ident = anoncheck.Identity({c: [] for c in anoncheck.CATEGORIES} | {"names": ["Jane Q Tester", "Tester"], "handles": ["jqtester"]})
    (tmp_path / "refs").mkdir()
    (tmp_path / "sections").mkdir()
    (tmp_path / "refs" / "library.bib").write_text("@misc{tester2020x, author={Tester, Jane}, url={https://github.com/ascon/ascon-c}}\n"
                                                   "@misc{y, url={https://github.com/jqtester/secret}}\n")
    (tmp_path / "refs" / "own-papers.txt").write_text("tester2020x\n")
    (tmp_path / "sections" / "a.tex").write_text("Earlier work~\\cite{tester2020x} did this. Tester wrote it. "
                                                 "See github.com/ascon/ascon-c.\n")
    found = anoncheck.scan_source(ident, tmp_path, exclude=[], names_allowed=["refs/*"], mirror_url=None,
                                  github_allowed=["refs/*.bib"])
    kinds = sorted((f.where.split(":")[0], f.kind) for f in found)
    assert ("refs/library.bib", "identity/handles") in kinds          # own handle flagged even in the .bib
    assert ("sections/a.tex", "identity/names") in kinds              # bare name in prose still flagged
    assert ("sections/a.tex", "github-url") in kinds                  # GitHub URL in prose still flagged
    assert not any(w == "refs/library.bib" and k == "github-url" for w, k in kinds)
    assert sum(1 for w, k in kinds if w == "sections/a.tex" and k == "identity/names") == 1   # cite key exempt


def _confirm_all(repo):
    import csv
    with repo.ledger_csv.open() as fh:
        rr = list(csv.DictReader(fh))
    for r in rr:
        r["decision"] = "confirm"
    with repo.ledger_csv.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=refs.LEDGER_COLS, lineterminator="\n")
        w.writeheader()
        w.writerows(rr)


def test_ledger_check_tells_apart_two_entries_for_one_sentence(tmp_path):
    """Two evidence entries for the same key and sentence (e.g. comparison + absence) are two rows;
    editing either one reopens it (AC-4), and refs-check counts both."""
    repo = make_repo(tmp_path)
    (repo.root / "sections" / "a.tex").write_text("A~\\cite{doe2024timing} B. % sid:S-RW-01\n")
    base = {"key": "doe2024timing", "sentence_id": "S-RW-01", "says": "x", "locator": "p. 1",
            "source": "refs/meta/doe2024timing.json", "access": "abstract-only"}
    ev = [dict(base, use="comparison", quote="q1"),
          dict(base, use="absence", quote="q2", checked_sections=["all"])]
    repo.evidence.write_text(yaml.safe_dump(ev))
    refs.cmd_ledger(repo, None)
    assert len(refs.read_ledger(repo)) == 2
    _confirm_all(repo)
    assert refs.cmd_ledger_check(repo, None) == 0
    for i in (0, 1):
        edited = [dict(e) for e in ev]
        edited[i]["quote"] += " edited"
        repo.evidence.write_text(yaml.safe_dump(edited))
        assert refs.cmd_ledger_check(repo, None) == 1, f"edit to entry {i} not caught"


def test_ledger_check_fails_on_indistinguishable_entries(tmp_path):
    repo = make_repo(tmp_path)
    (repo.root / "sections" / "a.tex").write_text("A~\\cite{doe2024timing} B. % sid:S-RW-01\n")
    base = {"key": "doe2024timing", "sentence_id": "S-RW-01", "use": "background", "says": "x", "locator": "p. 1",
            "source": "refs/meta/doe2024timing.json", "access": "abstract-only"}
    repo.evidence.write_text(yaml.safe_dump([dict(base, quote="q1"), dict(base, quote="q2")]))
    refs.cmd_ledger(repo, None)
    _confirm_all(repo)
    assert refs.cmd_ledger_check(repo, None) == 1


# ---- PRD-08 (Dec 17): Paper C changes to the copied module

def test_b9_publisher_text_kept_out_of_tracked_meta(tmp_path):
    """Edit B9: the abstract and raw responses go to the git-ignored refs/abstracts/, merged back on load."""
    repo = refs.Repo(tmp_path)
    m = {"key": "doe2020x", "id": "doi:10.1/x", "fields": {"title": "X", "abstract": "Secret abstract text."},
         "raw": {"crossref": {"message": {"abstract": "Secret abstract text."}}}}
    repo.save_meta(m)
    tracked = (tmp_path / "refs" / "meta" / "doe2020x.json").read_text()
    assert "Secret abstract" not in tracked and "publisher_text_sha256" in tracked
    back = repo.load_meta("doe2020x")
    assert back["fields"]["abstract"] == "Secret abstract text." and back["raw"]["crossref"]
    (tmp_path / "refs" / "abstracts" / "doe2020x.json").unlink()      # a fresh clone
    assert "abstract" not in repo.load_meta("doe2020x")["fields"]


def test_b3_pins_from_paper_c_harness(tmp_path):
    """Edit B3: `pin:` reads designs/<id>/design.yaml or docker/pins.env, not Paper A's oracles/pins.yaml."""
    (tmp_path / "designs" / "d1").mkdir(parents=True)
    (tmp_path / "designs" / "d1" / "design.yaml").write_text(
        "repo:\n  url: https://github.com/owner/name\n  commit: abc123\n")
    (tmp_path / "docker").mkdir()
    (tmp_path / "docker" / "pins.env").write_text("# c\nNANGATE_COMMIT=deadbeef\n")
    assert refs.harness_pin(tmp_path, "d1") == {"repo": "owner/name", "commit": "abc123", "ref": "design d1"}
    assert refs.harness_pin(tmp_path, "nangate45")["commit"] == "deadbeef"
    with pytest.raises(SystemExit):
        refs.harness_pin(tmp_path, "nope")


def test_b2_no_reviewed_manuscripts_check():
    """Edit B2 (decision D1): no reviewed-titles threshold or option is left."""
    assert not hasattr(refs, "REVIEWED_TITLE")
    with pytest.raises(SystemExit):
        refs.main(["check", "--reviewed", "x"])


def test_bib_escape_chars_pdflatex_cannot_typeset():
    """PRD-08: U+2010 hyphen, mu and the dot operator become TeX; the metadata keeps the original."""
    assert refs.bib_escape("Low\u2010power 5\u202f\u03bcW AES\u22c5GCM") == "Low-power 5\\,$\\mu$W AES$\\cdot$GCM"


def test_title_markup_out_of_bibtex_title():
    """PRD-08: TeX and JATS markup in fetched titles is not printed literally; words stay exact."""
    assert refs.title_text("$\\textnormal{\\textsc{TWINE}}$: A Lightweight Block Cipher") == "TWINE: A Lightweight Block Cipher"
    assert refs.title_text("Evaluating <scp>GPT</scp>-4's efficacy") == "Evaluating GPT-4's efficacy"
    assert refs.title_text("Evaluating <scp>GPT</scp> \u20104's efficacy") == "Evaluating GPT\u20104's efficacy"   # C4 review
    assert refs.title_text("Costs of $50 and $x$ in 2$^{n}$") == "Costs of $50 and x in 2$^{n}$"
    m = {"fields": {"title": "$\\textnormal{\\textsc{TWINE}}$: A Lightweight Block Cipher", "authors": []}}
    assert refs.bib_fields(m)["title"] == "{TWINE: A Lightweight Block Cipher}"


def test_html_entities_unescaped():
    """PRD-08: "&amp;" in fetched titles and venues is written as \\& and compared as &."""
    assert refs.bib_escape("Design &amp; characterization") == "Design \\& characterization"
    assert refs.title_text("Design &amp; characterization") == "Design & characterization"
    assert refs.bib_escape("Automation &amp;amp; Test") == "Automation \\& Test"


# ---- PRD-08 edits B13-B15 (PRD-09 S13, S14, S16), offline

def test_b13_eprint_body_abstract():
    from paperc import refs
    page = ('<html><meta name="citation_title" content="T"><h5 class="mt-3">Abstract</h5>\n'
            '<p style="white-space: pre-wrap;">In this paper we propose\n two &amp; more <i>families</i>.</p></html>')
    assert refs.eprint_body_abstract(page) == "In this paper we propose two & more families ."
    assert refs.from_eprint(page, "2013/404")["abstract"].startswith("In this paper we propose")
    assert refs.eprint_body_abstract("<p>nothing</p>") == ""


def test_b15_proceedings_title_and_notes():
    from paperc import refs
    assert refs.proceedings_title(["Lecture Notes in Computer Science", "Cryptographic Hardware and Embedded "
                                   "Systems - CHES 2007"]) == ("Cryptographic Hardware and Embedded Systems - CHES 2007",
                                                               "Lecture Notes in Computer Science")
    assert refs.proceedings_title(["2019 IEEE Conf"]) == ("2019 IEEE Conf", "")
    assert refs.clean_note("version Yosys 0.71 (yosys, harness image)") == "version Yosys 0.71"
    assert refs.clean_note("docker/pins.env NANGATE_COMMIT at commit 4106cd30ffc3, 2026-12-13") == \
        "commit 4106cd30ffc3, 2026-12-13"
    assert refs.clean_note("designs/d1/design.yaml at commit abc, 2026-12-01") == "commit abc, 2026-12-01"
    m = {"fields": {"bibtype": "incollection", "title": "PRESENT", "booktitle": "CHES 2007",
                    "series": "Lecture Notes in Computer Science", "year": 2007}}
    assert refs.bib_fields(m)["series"] == "Lecture Notes in Computer Science"
