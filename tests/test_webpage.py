"""PRD-10 FR-6b, AC-6 (edit L4): docs/compare.js under Node.js gives the same rows and the same CSV,
Markdown, LaTeX and BibTeX as `python -m paperc.compare`, byte for byte.

The fixture test exercises every filter on PRD-07's fixture base; the AC-6 test uses the real data
with the three fixed filter sets of edit L4.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from paperc import analyze as A
from paperc import compare as C
from paperc import release as R
from paperc import webpage as W

from test_analysis_c import make_base

REPO = Path(__file__).resolve().parents[1]
RUNNER = REPO / "tests/web/run_compare.cjs"

# Edit L4: the three fixed filter sets of AC-6.
AC6_SETS = [
    {"cipher": "PRESENT", "platform": "fpga"},
    {"primitive": "ascon", "platform": "asic"},
    {"cipher": "SIMON", "where": "Artix-7", "year_from": "2017"},
]


def node(docs: Path, f: dict) -> dict:
    p = subprocess.run(["node", str(RUNNER), str(docs), json.dumps(f)], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr[-2000:]
    return json.loads(p.stdout)


def python(data, f: dict) -> dict:
    rs = C.rows(data, {k: f.get(k) for k in C.FILTERS})
    return {"rows": [r["row_id"] for r in rs], "files": {k: v.decode() for k, v in C.render(data, rs).items()}}


def _docs(base: Path, out: Path) -> Path:
    for rel, b in W.build(base).items():
        p = out / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b)
    return out / "docs"


@pytest.fixture(scope="module")
def fixture_site(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("prd10web")
    base = make_base(tmp)
    (base / "schema").mkdir()
    shutil.copy(REPO / "schema/row.json", base / "schema/row.json")
    shutil.copy(REPO / "config/release.yaml", base / "config/release.yaml")
    R.write_files(base / "data", R.export_dataset(base))
    (base / "results").mkdir()
    (base / "results/checklist-onepage.pdf").write_bytes(b"%PDF-fixture")
    (base / "results/checklist.md").write_text("# fixture\n")
    return A.load(base), _docs(base, tmp / "site")


FIXTURE_SETS = [{}, {"cipher": "PRESENT"}, {"cipher": "present-80"}, {"platform": "asic"}, {"primitive": "ascon"},
                {"variant": "Ascon-128"}, {"where": "65 nm"}, {"arch": "round-based"}, {"protection": "masked"},
                {"year_from": "2015"}, {"year_to": "2014"}, {"cipher": "QARMA"}, {"platform": "fpga", "arch": "unrolled"}]


@pytest.mark.parametrize("f", FIXTURE_SETS, ids=[json.dumps(f) for f in FIXTURE_SETS])
def test_js_matches_compare_on_the_fixture(fixture_site, f):
    data, docs = fixture_site
    assert node(docs, f) == python(data, f)


def test_fixture_sets_are_not_all_empty(fixture_site):
    data, _ = fixture_site
    assert sum(bool(python(data, f)["rows"]) for f in FIXTURE_SETS) >= 10


@pytest.fixture(scope="module")
def real_site(tmp_path_factory):
    return A.load(REPO), _docs(REPO, tmp_path_factory.mktemp("prd10real"))


@pytest.mark.parametrize("f", AC6_SETS, ids=[json.dumps(f) for f in AC6_SETS])
def test_ac6_real_data_same_rows_and_latex(real_site, f):
    data, docs = real_site
    js, py = node(docs, f), python(data, f)
    assert js["rows"] and js["rows"] == py["rows"]
    assert js["files"] == py["files"]          # CSV, Markdown, LaTeX and BibTeX, byte for byte


def test_committed_docs_are_current():
    """docs/ and checklist/ in git are what `make web` writes now (the page shows the released data)."""
    for rel, b in W.build(REPO).items():
        assert (REPO / rel).read_bytes() == b, f"{rel} is stale: run make web"


def test_page_loads_only_its_own_files():
    """No network beyond its own files: no absolute URL is loaded by the page's HTML, scripts or styles."""
    import re
    loads = re.compile(r"""<(?:script|img|iframe)[^>]*\ssrc\s*=\s*["']([^"']+)|<link[^>]*\shref\s*=\s*["']([^"']+)"""
                       r"""|url\(\s*["']?([^"')]+)|fetch\(\s*["'`]([^"'`]+)|import\s*\(\s*["'`]([^"'`]+)""")
    for name in ("index.html", "app.js", "compare.js", "style.css"):
        text = (REPO / "docs" / name).read_text()
        for m in loads.finditer(text):
            target = next(g for g in m.groups() if g)
            assert not re.match(r"^(https?:)?//|^data:", target), f"{name} loads {target}"
    html = (REPO / "docs/index.html").read_text()
    assert "Content-Security-Policy" in html and "default-src 'self'" in html
