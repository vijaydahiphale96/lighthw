"""PRD-12 FR-7 check 4: paperc.anoncheck on a fictional identity (edit E11c: no real identity
term is ever committed in a fixture)."""

import subprocess

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pytest
import yaml

from paperc import anoncheck

IDENT = {
    "names": ["Jane Q. Testauthor", "Testauthor"],
    "emails": ["jane@example.org"],
    "handles": ["jtestauthor42"],
    "orcid": ["0000-0002-1825-0097"],
    "employers": ["Acme Widgets"],
    "universities": ["Example State University"],
    "home_city": ["Springfield"],
    "extra": [],
}


@pytest.fixture
def ident(tmp_path):
    p = tmp_path / "identity.yaml"
    p.write_text(yaml.safe_dump(IDENT))
    return p


def run(*args):
    return anoncheck.main([str(a) for a in args])


def figure(path, **meta):
    fig, ax = plt.subplots(figsize=(2, 1))
    ax.plot([0, 1], [0, 1])
    fig.savefig(path, metadata=meta)
    plt.close(fig)


def test_clean_source_passes(tmp_path, ident, capsys):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.tex").write_text("Prior work by Smith [1] shows this.\n% Acknowledgments: hidden\n")
    assert run("--identity", ident, "--source", tmp_path / "src") == 0
    assert "PASS" in capsys.readouterr().out


@pytest.mark.parametrize("text,kind", [
    ("Written at Acme Widgets.", "identity/employers"),
    ("Contact jane@example.org.", "identity/emails"),
    ("See https://github.com/jtestauthor42/x.", "identity/handles"),
    ("See https://github.com/someone/x.", "github-url"),
    ("Built in /Users/jane/paper.", "home-path"),
    ("\\section*{Acknowledgments} Thanks.", "acknowledgment"),
    ("By testauthor et al.", "identity/names"),
])
def test_source_terms(tmp_path, ident, capsys, text, kind):
    (tmp_path / "s").mkdir()
    (tmp_path / "s" / "a.tex").write_text(text + "\n")
    assert run("--identity", ident, "--source", tmp_path / "s") == 1
    assert kind in capsys.readouterr().out


def test_word_boundaries(tmp_path, ident):
    (tmp_path / "s").mkdir()
    (tmp_path / "s" / "a.tex").write_text("Testauthorship and NotSpringfieldish are fine.\n")
    assert run("--identity", ident, "--source", tmp_path / "s") == 0


def test_names_allowed_in_bib_only(tmp_path, ident, capsys):
    s = tmp_path / "s"
    (s / "refs").mkdir(parents=True)
    (s / "refs" / "refs.bib").write_text("@article{t1, author={Testauthor, Jane Q.}, title={X}}\n")
    assert run("--identity", ident, "--source", s, "--names-allowed", "refs/*.bib") == 0
    (s / "refs" / "refs.bib").write_text("@article{t1, author={Testauthor}, note={jane@example.org}}\n")
    assert run("--identity", ident, "--source", s, "--names-allowed", "refs/*.bib") == 1
    assert "identity/emails" in capsys.readouterr().out


def test_mirror_url_allowed(tmp_path, ident):
    (tmp_path / "s").mkdir()
    (tmp_path / "s" / "a.tex").write_text("Artifact: https://github.com/anon-mirror/artifact.\n")
    assert run("--identity", ident, "--source", tmp_path / "s",
               "--mirror-url", "https://github.com/anon-mirror/artifact") == 0


def test_figure_author_and_path(tmp_path, ident, capsys):
    figure(tmp_path / "a.pdf", Author="Jane Q. Testauthor")
    figure(tmp_path / "b.pdf", Title="/Users/jane/fig.py")
    figure(tmp_path / "c.pdf")
    assert run("--identity", ident, "--figure", tmp_path / "c.pdf") == 0
    assert run("--identity", ident, "--figure", tmp_path / "a.pdf") == 1
    assert "identity/names" in capsys.readouterr().out
    assert run("--identity", ident, "--figure", tmp_path / "b.pdf") == 1
    assert "home-path" in capsys.readouterr().out


def test_git_metadata(tmp_path, ident, capsys):
    g = tmp_path / "repo"
    g.mkdir()
    env = {"GIT_CONFIG_GLOBAL": "/dev/null", "HOME": str(tmp_path), "PATH": "/usr/bin:/bin"}
    sh = lambda *c: subprocess.run(["git", "-C", str(g), *c], check=True, capture_output=True, env=env)
    sh("init", "-q")
    (g / "f").write_text("x")
    sh("add", "f")
    sh("-c", "user.name=Anonymous", "-c", "user.email=anon@example.com", "commit", "-qm", "clean")
    assert run("--identity", ident, "--git", g) == 0
    sh("-c", "user.name=Jane Q. Testauthor", "-c", "user.email=jane@example.org", "commit", "-q",
       "--allow-empty", "-m", "second")
    assert run("--identity", ident, "--git", g) == 1
    out = capsys.readouterr().out
    assert "identity/names" in out and "identity/emails" in out


def test_references_range():
    text = "Body by others.\n REFERENCES\n[1] J. Q. Testauthor, X.\n APPENDIX\nTestauthor again\n"
    (lo, hi), = anoncheck.references_ranges(text)
    assert text[lo:hi].count("Testauthor") == 1


def test_missing_identity(tmp_path, capsys):
    assert run("--identity", tmp_path / "nope.yaml") == 1
    assert "missing" in capsys.readouterr().out


def test_references_beside_body_in_two_columns(tmp_path, ident, capsys):
    """PRD-19 (draft 2): when the bibliography starts in the left column and its later entries sit in
    the right column beside body text, `pdftotext -layout` interleaves the columns, so the REFERENCES
    heading never stands alone and right-column entries precede it. The scan reads the PDF in reading
    order instead. A cited repository URL inside References passes; the same URL in the body fails."""
    import shutil
    if shutil.which("tectonic") is None:
        pytest.skip("needs tectonic")
    body = " ".join(["Plain body text about the study."] * 160)
    items = "\n".join(f"\\bibitem{{k{i}}} Some Author, ``Tool {i},'' 2026. https://github.com/example/tool{i}"
                      for i in range(24))
    def build(name, extra):
        tex = tmp_path / f"{name}.tex"
        tex.write_text("\\documentclass[conference]{IEEEtran}\n\\usepackage{url}\n\\begin{document}\n"
                       f"{body}\n{extra}\n\\begin{{thebibliography}}{{99}}\n{items}\n\\end{{thebibliography}}\n"
                       "\\end{document}\n")
        p = subprocess.run(["tectonic", str(tex)], cwd=tmp_path, capture_output=True)
        if p.returncode != 0:
            pytest.skip("tectonic offline cache lacks IEEEtran")
        return tmp_path / f"{name}.pdf"
    clean = build("clean", "")
    layout = subprocess.run(["pdftotext", "-layout", str(clean), "-"], capture_output=True, text=True).stdout
    assert not anoncheck.references_ranges(layout), "fixture must reproduce the two-column interleave"
    assert run("--identity", ident, "--pdf", clean) == 0, capsys.readouterr().out
    dirty = build("dirty", "See https://github.com/example/leak in the body.")
    assert run("--identity", ident, "--pdf", dirty) == 1
    assert "github" in capsys.readouterr().out


def test_reference_link_annotations_allowed_body_links_flagged(tmp_path, ident, capsys):
    """PRD-19 (draft 2): hyperref makes each reference URL a /Link annotation object, scanned apart from
    the page text. E14 allows such an object on a References page when its URL is printed there; a body
    \\href to the same repository with other link text, on a page without References, is still flagged."""
    import shutil
    if shutil.which("tectonic") is None:
        pytest.skip("needs tectonic")
    body = " ".join(["Plain body text about the study."] * 700)
    items = "\n".join(f"\\bibitem{{k{i}}} Some Author, ``Tool {i},'' 2026. \\url{{https://github.com/example/tool{i}}}"
                      for i in range(12))
    def build(name, extra):
        tex = tmp_path / f"{name}.tex"
        tex.write_text("\\documentclass[conference]{IEEEtran}\n\\usepackage{hyperref}\n\\begin{document}\n"
                       f"{extra}\n{body}\n\\begin{{thebibliography}}{{99}}\n{items}\n\\end{{thebibliography}}\n"
                       "\\end{document}\n")
        p = subprocess.run(["tectonic", str(tex)], cwd=tmp_path, capture_output=True)
        if p.returncode != 0:
            pytest.skip("tectonic offline cache lacks IEEEtran or hyperref")
        return tmp_path / f"{name}.pdf"
    clean = build("clean", "")
    assert run("--identity", ident, "--pdf", clean) == 0, capsys.readouterr().out
    dirty = build("dirty", "See \\href{https://github.com/example/tool3}{our tool}.")
    assert run("--identity", ident, "--pdf", dirty) == 1
    out = capsys.readouterr().out
    assert "github.com/example/tool3" in out and "obj " in out


def test_review_copy_fails_only_on_identity(tmp_path, ident, capsys):
    """PRD-19 edit E11: in the review copy of the code, third-party GitHub URLs, license
    `acknowledg` text and fixture home paths are NOTEs; any identity term still fails."""
    src = tmp_path / "mirror"
    src.mkdir()
    (src / "fetch.py").write_text('URL = "https://github.com/ascon/ascon-c"  # Acknowledgment: upstream\n'
                                  'FIXTURE = "/Users/someone/x"\n')
    assert run("--identity", ident, "--source", src) == 1          # the paper rules still fail by default
    capsys.readouterr()
    assert run("--identity", ident, "--source", src, "--review-copy") == 0
    out = capsys.readouterr().out
    assert "NOTE" in out and "github-url" in out and "home-path" in out
    assert out.rstrip().splitlines()[-1].startswith("PASS")
    (src / "README.md").write_text("Maintainer: jane@example.org (jtestauthor42).\n")
    assert run("--identity", ident, "--source", src, "--review-copy") == 1
    out = capsys.readouterr().out
    assert "FAIL" in out and "identity/emails" in out and "identity/handles" in out


def test_plural_and_possessive_name_forms_flagged():
    ident = anoncheck.Identity(IDENT)
    for text in ("def test_never_overwrites_testauthors_entries():", "Testauthor's notes", "Testauthor\u2019s notes"):
        assert [t for _, t, _, _ in ident.hits(text)] == ["Testauthor"], text
    assert list(ident.hits("Testauthorship and xTestauthor")) == []
