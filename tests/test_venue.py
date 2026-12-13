"""PRD-01 AC-5: the venue.yaml check passes sourced and unclear fields and fails everything else."""

from __future__ import annotations

import hashlib
import json

import yaml

from paperc import venue

PAGE = b"<html><body><p>The page limit is up to 20&nbsp;pages,\n excluding the bibliography.</p></body></html>"


def setup(tmp_path, fields):
    snap = tmp_path / "venue" / "snapshots" / "2026-12-13"
    snap.mkdir(parents=True)
    (snap / "p.html").write_bytes(PAGE)
    (snap / "manifest.json").write_text(json.dumps([{"file": "snapshots/2026-12-13/p.html",
                                                     "sha256": hashlib.sha256(PAGE).hexdigest()}]))
    y = tmp_path / "venue.yaml"
    y.write_text(yaml.safe_dump({"meta": {"x": 1}, "tches": fields}))
    return y, snap


GOOD = {"value": 20, "source": "snapshots/2026-12-13/p.html",
        "quote": "The page limit is up to 20 pages, excluding the bibliography."}


def test_sourced_and_unclear_pass(tmp_path, capsys):
    y, _ = setup(tmp_path, {"page_limit": GOOD, "x": {"value": "unclear", "question": "Which?"}})
    assert venue.check(y) == 0
    assert "1 unclear, 0 failing" in capsys.readouterr().out


def test_quote_not_in_page_fails(tmp_path):
    y, _ = setup(tmp_path, {"page_limit": {**GOOD, "quote": "The page limit is 25 pages."}})
    assert venue.check(y) == 1


def test_changed_snapshot_fails(tmp_path):
    y, snap = setup(tmp_path, {"page_limit": GOOD})
    (snap / "p.html").write_bytes(PAGE.replace(b"20", b"30"))
    assert venue.check(y) == 1


def test_unlisted_source_missing_quote_and_bare_unclear_fail(tmp_path):
    for field in ({**GOOD, "source": "snapshots/2026-12-13/other.html"},
                  {"value": 20, "source": GOOD["source"]},
                  {"value": "unclear"}):
        y, _ = setup(tmp_path / str(id(field)), {"f": field})
        assert venue.check(y) == 1


def test_empty_file_fails(tmp_path):
    y, _ = setup(tmp_path, {})
    assert venue.check(y) == 1
