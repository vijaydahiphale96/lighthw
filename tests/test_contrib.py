"""PRD-10 FR-5, AC-3 (edit L5): the contribution check accepts a correct fixture pull request and
rejects one with a missing quote and one with a bad unit; the CI workflow runs exactly that check.

The fixture paper and its values are made up (tests/fixtures/contrib/, DOI prefix 10.5555, which is
reserved for examples)."""
from __future__ import annotations

import copy
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from paperc import contrib

REPO = Path(__file__).resolve().parents[1]
FIX = REPO / "tests/fixtures/contrib"
SCHEMA = REPO / "schema/row.json"
SLUG = "example-2025-present-asic"


def run(folder: Path) -> list[str]:
    return contrib.check(folder, SCHEMA)


def test_ac3_correct_fixture_passes():
    assert run(FIX / "good") == []


def test_ac3_missing_quote_fails():
    fails = run(FIX / "missing-quote")
    assert any("area_ge = 1650 has no quote" in f for f in fails), fails


def test_ac3_bad_unit_fails():
    """1.65 written for 1.65 kGE: the number is in the quote, but 1.65 GE is outside the GE range."""
    fails = run(FIX / "bad-unit")
    assert fails and all("ge-out-of-range" in f for f in fails), fails


def _variant(tmp: Path, edit_row=None, edit_paper=None) -> Path:
    root = tmp / "pr"
    shutil.copytree(FIX / "good", root)
    d = root / SLUG
    row = json.loads((d / "rows.jsonl").read_text())
    paper = json.loads((d / "paper.json").read_text())
    if edit_row:
        edit_row(row)
    if edit_paper:
        edit_paper(paper)
    (d / "rows.jsonl").write_text(json.dumps(row) + "\n")
    (d / "paper.json").write_text(json.dumps(paper) + "\n")
    return root


@pytest.mark.parametrize("edit_row,edit_paper,expect", [
    (None, lambda p: p.pop("doi"), "needs a DOI"),
    (None, lambda p: p.update(doi="not-a-doi"), "needs a DOI"),
    (lambda r: r.update(source="extracted"), None, "`source` must be `contributed`"),
    (lambda r: r.update(paper_id="other"), None, "`paper_id` must be the folder name"),
    (lambda r: r["provenance"]["fmax_mhz"].pop("page"), None, "fmax_mhz = 250 has no page"),
    (lambda r: r["provenance"]["fmax_mhz"].update(quote="maximum frequency of 205 MHz"), None, "not in its quote"),
    (lambda r: r.update(node_nm=None), None, "no-node"),
    (lambda r: r.update(luts=10), None, "schema: luts"),
])
def test_each_rule(tmp_path, edit_row, edit_paper, expect):
    fails = run(_variant(tmp_path, edit_row, edit_paper))
    assert any(expect in f for f in fails), fails


def test_unit_in_quote_scales():
    """A value given in the schema's unit passes when the quote shows the paper's unit (PRD-04 F7)."""
    def edit(r):
        r["area_ge"] = 1650
        r["provenance"]["area_ge"]["quote"] = "Area: 1.65 kGE"
    import tempfile
    with tempfile.TemporaryDirectory() as t:
        assert run(_variant(Path(t), edit)) == []


def test_repo_contrib_folder_passes():
    assert run(REPO / "contrib") == []


def test_workflow_runs_exactly_the_check_with_no_third_party_actions():
    wf = yaml.safe_load((REPO / ".github/workflows/validate-contributions.yml").read_text())
    assert wf["permissions"] == {"contents": "read"}
    steps = wf["jobs"]["validate"]["steps"]
    assert not any("uses" in s for s in steps)
    assert steps[-1]["run"].strip() == "PYTHONPATH=src ../venv/bin/python -m paperc.contrib check"
    assert "--require-hashes --no-deps -r repo/.github/ci-requirements.txt" in steps[1]["run"]


def test_ci_requirements_are_the_image_lock_blocks():
    """Same versions and hashes as docker/requirements.lock; jsonschema's and PyYAML's whole tree."""
    def blocks(text):
        out = {}
        for b in re.split(r"\n(?=[a-z0-9][a-z0-9._-]*==)", text):
            m = re.match(r"([a-z0-9][a-z0-9._-]*)==(\S+)", b.strip())
            if m:
                out[m.group(1)] = (m.group(2), sorted(re.findall(r"sha256:[0-9a-f]{64}", b)))
        return out
    ci = blocks((REPO / ".github/ci-requirements.txt").read_text())
    lock = blocks((REPO / "docker/requirements.lock").read_text())
    assert set(ci) == {"attrs", "jsonschema", "jsonschema-specifications", "pyyaml", "referencing", "rpds-py",
                       "typing-extensions"}
    for k, v in ci.items():
        assert lock[k] == v, k


def test_checker_imports_nothing_beyond_its_requirements():
    code = ("import sys; from pathlib import Path; from paperc import contrib; "
            f"contrib.check(Path({str(FIX / 'good')!r}), Path({str(SCHEMA)!r})); "
            "heavy = {'pandas', 'numpy', 'pyarrow', 'scipy', 'matplotlib', 'httpx', 'datasets'}; "
            "print(sorted(m for m in sys.modules if m.split('.')[0] in heavy))")
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=REPO)
    assert p.returncode == 0, p.stderr
    assert p.stdout.strip() == "[]"


def test_cli_exit_codes(capsys):
    assert contrib.main(["check", "--dir", str(FIX / "good")]) == 0
    assert contrib.main(["check", "--dir", str(FIX / "missing-quote")]) == 1
    assert "FAIL" in capsys.readouterr().out
