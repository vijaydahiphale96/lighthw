"""PRD-10: release module (FR-3 dataset files, FR-7 purity, edit L2 history, FR-8 archive, AC-1, AC-4).

Replaces Paper A's PRD-20 release tests (REUSED.md): Paper C's release checks other files.
The dataset tests use PRD-07's fixture base (tests/test_analysis_c.py), never the real data.
"""
from __future__ import annotations

import csv
import io
import json
import shutil
import subprocess
import tarfile
import zipfile
from pathlib import Path

import pytest

from paperc import analyze as A
from paperc import release as R

from test_analysis_c import make_base

REPO = Path(__file__).resolve().parents[1]


def _tree(tmp: Path) -> Path:
    t = tmp / "tree"
    for rel, body in {"README.md": "x", "src/paperc/x.py": "x", "results/figures/F1.pdf": "%PDF",
                      "results/checklist-onepage.pdf": "%PDF", "search/prisma-flow.pdf": "%PDF",
                      "designs/dipper-gift64/src/FETCHED.json": "{}", "checklist/LIGHTREP.pdf": "%PDF",
                      "extract/rows.jsonl": "{}"}.items():
        p = t / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
    return t


def test_clean_tree_passes(tmp_path):
    assert R.path_failures(_tree(tmp_path)) == []


@pytest.mark.parametrize("rel", ["sources/pdf/c1.pdf", "paper.pdf", "designs/own-x/doc.pdf", ".env", "sub/.env",
                                 ".identity.yaml", "extract/requests/c1.json", "search/raw/q1.json",
                                 "search/abstracts/c1.txt", "screen/requests/r.json", "screen/check-sheet.csv",
                                 "sources/text/c1/p1.txt", "pages/c1.txt", "agent-log/2026-12-18.md",
                                 "audit/key.json", "audit/round2/key.json", "refs/abstracts/k.json",
                                 "designs/dipper-gift64/src/gift.v", "release/anon/README.md"])
def test_planted_file_fails(tmp_path, rel):
    """AC-1: a planted PDF, .env or extract/requests/ file (and every other FR-2 exclusion) fails."""
    t = _tree(tmp_path)
    p = t / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("planted")
    fails = R.path_failures(t)
    assert len(fails) == 1 and fails[0].startswith(rel + ":"), fails


@pytest.mark.parametrize("member", ["lwc-1.0/extract/requests/c1.json", "lwc-1.0/.env", "lwc-1.0/sources/pdf/a.pdf",
                                    "extract/requests/c1.json"])
def test_planted_file_inside_an_archive_fails(tmp_path, member):
    """AC-1: the same files inside a test archive (tar.gz and zip)."""
    t = _tree(tmp_path)
    tgz = t / "release.tar.gz"
    with tarfile.open(tgz, "w:gz") as tf:
        for name, body in (("lwc-1.0/README.md", b"ok"), (member, b"planted")):
            info = tarfile.TarInfo(name)
            info.size = len(body)
            tf.addfile(info, io.BytesIO(body))
    zp = t / "release.zip"
    with zipfile.ZipFile(zp, "w") as z:
        z.writestr("lwc-1.0/README.md", "ok")
        z.writestr(member, "planted")
    fails = R.path_failures(t)
    assert len(fails) == 2 and all(member in f for f in fails), fails


def test_clean_archive_passes(tmp_path):
    t = _tree(tmp_path)
    with tarfile.open(t / "release.tar.gz", "w:gz") as tf:
        info = tarfile.TarInfo("lwc-1.0/results/figures/F1.pdf")
        info.size = 4
        tf.addfile(info, io.BytesIO(b"%PDF"))
    assert R.path_failures(t) == []


# --- dataset export (FR-3) and the provenance part of purity (FR-7) ------------------------

@pytest.fixture(scope="module")
def exported(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("prd10")
    base = make_base(tmp)
    (base / "schema").mkdir()
    shutil.copy(REPO / "schema/row.json", base / "schema/row.json")
    import yaml
    rel = yaml.safe_load((REPO / "config/release.yaml").read_text())
    rel["authors"] = []                       # the pending-author text is checked below
    (base / "config/release.yaml").write_text(yaml.safe_dump(rel))
    files = R.export_dataset(base)
    R.write_files(base / "data", files)
    return base, files


def test_export_is_deterministic(exported):
    base, files = exported
    assert R.export_dataset(base) == files


def test_export_tables_agree(exported):
    """CSV, JSONL and Parquet hold the same rows; the normalized columns are PRD-07's own values."""
    import pyarrow.parquet as pq
    base, files = exported
    data = A.load(base)
    csv_rows = list(csv.DictReader(io.StringIO(files["implementations.csv"].decode())))
    jl = [json.loads(x) for x in files["implementations.jsonl"].decode().splitlines()]
    pt = pq.read_table(base / "data/implementations.parquet").to_pylist()
    assert [r["row_id"] for r in csv_rows] == [r["row_id"] for r in jl] == [r["row_id"] for r in pt] \
        == sorted(r.row_id for r in data.rows)
    by = {r.row_id: r for r in data.rows}
    for c, p in zip(csv_rows, pt):
        r = by[c["row_id"]]
        assert c["used"] == ("true" if r.excluded is None else "false")
        assert c["norm_group"] == (r.where or "") and p["norm_group"] == r.where
        assert (p["norm_tpa_fmax"] is None) == (r.tpa is None)
        if r.tpa is not None:
            assert abs(p["norm_tpa_fmax"] - r.tpa) < 1e-12 and float(c["norm_tpa_fmax"]) == r.tpa
        for f, prov in (r.raw.get("provenance") or {}).items():
            assert c[f"{f}__quote"] == (prov.get("quote") or "")
    assert all(r["source"] == "extracted" for r in jl)


def test_export_jsonl_is_the_merged_rows_unchanged(exported):
    """The JSONL rows are analyze.load's merged rows, with only `source: extracted` added."""
    base, files = exported
    data = A.load(base)
    by = {r.row_id: r.raw for r in data.rows}
    for line in files["implementations.jsonl"].decode().splitlines():
        r = json.loads(line)
        assert r.pop("source") == "extracted"
        assert r == json.loads(json.dumps(by[r["row_id"]]))


def test_purity_on_the_exported_tree_and_a_value_without_provenance(exported, tmp_path):
    base, _ = exported
    t = tmp_path / "t"
    shutil.copytree(base, t)
    before = R.purity(t)
    rows = [json.loads(x) for x in (t / "data/implementations.jsonl").read_text().splitlines()]
    target = next(r for r in rows if r.get("provenance") and r.get(next(iter(r["provenance"]))) is not None)
    fld = next(iter(target["provenance"]))
    del target["provenance"][fld]
    (t / "data/implementations.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    after = R.purity(t)
    assert set(before) < set(after)
    assert [f for f in after if f not in before] == [
        f"data/implementations.jsonl: {target['row_id']}.{fld}: value without provenance (FR-7)"]


def test_protection_none_needs_no_provenance():
    """The schema's own rule (PRD-02 FR-7): `protection: none` is not a claimed value."""
    schema = json.loads((REPO / "schema/row.json").read_text())
    rows = [{"row_id": "a", "protection": "none", "provenance": {}},
            {"row_id": "b", "protection": "masked", "provenance": {}},
            {"row_id": "c", "luts": 5, "provenance": {"luts": {"quote": "5", "page": 1}}}]
    assert R.missing_provenance(rows, schema) == [("b", "protection")]


def test_purity_fresh_outputs_differ(exported, tmp_path):
    base, _ = exported
    t, fresh = tmp_path / "t", tmp_path / "fresh"
    shutil.copytree(base, t)
    (t / "results/tables").mkdir(parents=True)
    (t / "results/tables/T1.csv").write_text("a\n")
    (fresh / "results/tables").mkdir(parents=True)
    (fresh / "results/tables/T1.csv").write_text("b\n")
    shutil.copytree(t / "data", fresh / "data")
    fails = [f for f in R.purity(t, fresh) if "(fresh output)" in f]
    assert fails == ["results/tables/T1.csv: differs (fresh output)"]
    (fresh / "results/tables/T1.csv").write_text("a\n")
    (fresh / "data/papers.csv").write_text("changed\n")
    assert [f for f in R.purity(t, fresh) if "(fresh output)" in f] == ["data/papers.csv: differs (fresh output)"]


def test_data_card_reads_its_numbers(exported):
    base, files = exported
    card = files["README.md"].decode()
    data = A.load(base)
    assert f"{len(data.papers)} included papers" in card
    assert f"{len(data.rows)} in `implementations.*`" in card
    assert "[authors pending]" in card and "DOI pending" in card


# --- edit L2: history --------------------------------------------------------------------

def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                    "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)


def test_history_finds_a_file_removed_later(tmp_path):
    repo = tmp_path / "r"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "a.txt").write_text("a")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "one")
    assert R.history_failures(repo) == []
    (repo / "extract/requests").mkdir(parents=True)
    (repo / "extract/requests/c1.json").write_text("page text")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "two")
    _git(repo, "rm", "-rq", "extract")
    _git(repo, "commit", "-qm", "three")
    fails = R.history_failures(repo)
    assert len(fails) == 1 and "extract/requests/c1.json" in fails[0]


def test_archive_is_deterministic_and_hashed(tmp_path):
    repo = tmp_path / "r"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "a.txt").write_text("a")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "one")
    t1 = R.archive(repo, tmp_path / "o1", "1.0.0")
    t2 = R.archive(repo, tmp_path / "o2", "1.0.0")
    assert t1.read_bytes() == t2.read_bytes()
    assert (tmp_path / "o1" / (t1.name + ".sha256")).read_text().split()[0] == R.sha256(t1)
    with tarfile.open(t1) as tf:
        assert tf.getnames() == ["lighthw-1.0.0", "lighthw-1.0.0/a.txt"]


# --- FR-8d, AC-8: the review mirror (fictional identity, as tests/test_anoncheck.py) -------------

def _mirror_repo(tmp: Path) -> Path:
    import yaml
    repo = tmp / "src-repo"
    files = {
        "README.md": "Screened by Testauthor (in chat, Dec 13). Testauthor's own key.\n",
        "screen/stage1.csv": "cand_id,stage1_decision_by\nc1,testauthor\n",
        "src/paperc/x.py": 'BY = "testauthor"\nKEY = "excludes_testauthor_would_include"\n',
        "designs/own-p3-w8/design.yaml": "id: own-p3-w8\nown: true\npaper: P3\n"
                                         "licence: own work of the paper's authors (release decided in PRD-10)\n",
        "src/paperc/analyze.py": 'def f(d):\n    return d.get("own")  # neutral labels\n',
        "refs/included.bib": "@article{t2019, author = {Testauthor, Jane Q.}, title = {T}}\n",
        "CITATION.cff": "authors:\n  - family-names: Testauthor\n",
        "config/release.yaml": yaml.safe_dump({"repo_name": "x", "repo_url": "https://github.com/jtestauthor42/x",
                                               "pages_url": None, "authors": [{"family-names": "Testauthor"}],
                                               "paper": {"title": "T", "eprint": "2027/0001",
                                                         "bibtex_key": "testauthor2027sok"}}),
        "config/mirror.yaml": (REPO / "config/mirror.yaml").read_text(),
    }
    for rel, body in files.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
    _git(repo.parent, "init", "-q", str(repo))
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "by Testauthor")
    return repo


NO_MIRROR_RULES = pytest.mark.skipif(not (REPO / "config/mirror.yaml").exists(),
                                     reason="review copy: config/mirror.yaml is left out of the mirror (FR-8d)")


@NO_MIRROR_RULES
def test_mirror_is_anonymous_one_commit_and_planted_names_fail(tmp_path):
    import yaml
    from paperc import anoncheck
    from test_anoncheck import IDENT
    ident = tmp_path / "identity.yaml"
    ident.write_text(yaml.safe_dump(IDENT))
    repo = _mirror_repo(tmp_path)
    out = tmp_path / "anon"
    n = R.mirror(repo, out, ident, repo / "config/mirror.yaml", "2026-12-19T00:00:00+0000")
    assert n["dropped"] == 2 and n["renamed"] == 1        # CITATION.cff, config/mirror.yaml; own-p3-w8
    log = subprocess.run(["git", "-C", str(out), "log", "--format=%an|%ae|%cn|%ce"], capture_output=True,
                         text=True, check=True).stdout.splitlines()
    assert log == ["Anonymous|anonymous@example.invalid|Anonymous|anonymous@example.invalid"]
    assert not (out / "CITATION.cff").exists() and not (out / "config/mirror.yaml").exists()
    d = (out / "designs/des-p3-w8/design.yaml").read_text()
    assert d == "id: des-p3-w8\nrelabel: true\nlicence: Apache-2.0 (this repository's licence)\n"
    assert (out / "README.md").read_text() == "Screened by the author (in chat, Dec 13). the author's own key.\n"
    assert 'd.get("relabel")' in (out / "src/paperc/analyze.py").read_text()
    assert '"excludes_author_would_include"' in (out / "src/paperc/x.py").read_text()
    assert "Testauthor, Jane Q." in (out / "refs/included.bib").read_text()     # third-person citation stays
    cfg = yaml.safe_load((out / "config/release.yaml").read_text())
    assert cfg["authors"] == [] and cfg["repo_url"] is None
    assert cfg["paper"]["bibtex_key"] is None and cfg["paper"]["eprint"] is None and cfg["paper"]["title"] == "T"
    rules = yaml.safe_load((REPO / "config/mirror.yaml").read_text())
    assert R.mirror_residue(out, rules) == []
    check = ["--review-copy", "--identity", ident, "--source", out, "--names-allowed", "refs/*.bib", "--git", out]
    assert anoncheck.main([str(a) for a in check]) == 0
    # AC-8: a planted name in a file fails ...
    (out / "NOTES.md").write_text("Thanks, Testauthor.\n")
    assert anoncheck.main([str(a) for a in check]) == 1
    (out / "NOTES.md").unlink()
    # ... and so does a commit by a named author.
    subprocess.run(["git", "-C", str(out), "-c", "user.name=Jane Q. Testauthor", "-c", "user.email=jane@example.org",
                    "-c", "commit.gpgsign=false", "commit", "-q", "--allow-empty", "-m", "x"], check=True)
    assert anoncheck.main([str(a) for a in check]) == 1


@NO_MIRROR_RULES
def test_mirror_refuses_a_non_empty_folder(tmp_path):
    import yaml
    from test_anoncheck import IDENT
    ident = tmp_path / "identity.yaml"
    ident.write_text(yaml.safe_dump(IDENT))
    repo = _mirror_repo(tmp_path)
    (tmp_path / "anon").mkdir()
    (tmp_path / "anon/keep.txt").write_text("x")
    with pytest.raises(SystemExit):
        R.mirror(repo, tmp_path / "anon", ident, repo / "config/mirror.yaml", "2026-12-19T00:00:00+0000")
    assert (tmp_path / "anon/keep.txt").read_text() == "x"


# --- FR-6, AC-7: CITATION.cff (fictional author block; the real one comes from Vijay, edit L9) -------

def _cite_base(tmp: Path, authors) -> Path:
    import yaml
    b = tmp / "b"
    (b / "config").mkdir(parents=True)
    rel = yaml.safe_load((REPO / "config/release.yaml").read_text())
    rel.update(authors=authors, repo_url="https://github.com/example/lighthw")
    rel["paper"]["eprint"] = "2027/0001"
    (b / "config/release.yaml").write_text(yaml.safe_dump(rel))
    shutil.copy(REPO / "config/dataset.yaml", b / "config/dataset.yaml")
    return b


def test_citation_cff_validates_and_prefers_the_paper(tmp_path):
    import yaml
    b = _cite_base(tmp_path, [{"family-names": "Testauthor", "given-names": "Jane Q.", "affiliation": "Example",
                               "orcid": "0000-0002-1825-0097"}])
    files = R.citation_files(b)
    R.write_files(b, files)
    p = subprocess.run(["cffconvert", "--validate", "-i", str(b / "CITATION.cff")], capture_output=True, text=True)
    assert p.returncode == 0, p.stdout + p.stderr
    cff = yaml.safe_load(files["CITATION.cff"])
    pc = cff["preferred-citation"]
    assert pc["type"] == "article" and pc["title"] == yaml.safe_load((REPO / "config/release.yaml").read_text())["paper"]["title"]
    assert pc["authors"][0]["orcid"] == "https://orcid.org/0000-0002-1825-0097"
    assert pc["url"] == "https://eprint.iacr.org/2027/0001"
    assert b"&id" not in files["CITATION.cff"]
    zen = json.loads(files[".zenodo.json"])
    assert zen["creators"] == [{"name": "Testauthor, Jane Q.", "affiliation": "Example", "orcid": "0000-0002-1825-0097"}]
    assert zen["upload_type"] == "dataset" and zen["license"] == "cc-by-4.0"


def test_citation_without_authors_says_pending(tmp_path):
    files = R.citation_files(_cite_base(tmp_path, []))
    assert R.PENDING_AUTHOR.encode() in files["CITATION.cff"] and R.PENDING_AUTHOR.encode() in files[".zenodo.json"]


@pytest.mark.skipif(not (REPO / "release/paper.bib").exists(), reason="the review mirror has no paper.bib")
def test_paper_entry_is_the_same_everywhere():
    """Edit L15: README, page and config use the fetched entry of release/paper.bib, key and ePrint ID included."""
    import yaml
    bib = (REPO / "release/paper.bib").read_text()
    entry = bib[bib.index("@"):].strip()
    rel = yaml.safe_load((REPO / "config/release.yaml").read_text())["paper"]
    assert entry.startswith("@misc{%s," % rel["bibtex_key"]) and f"Paper {rel['eprint']}" in entry
    assert f"year = {{{rel['year']}}}" in entry
    assert entry in (REPO / "README.md").read_text()
    assert json.loads((REPO / "docs/spec.json").read_text())["paper_cite"]["entry"].strip() == entry
