"""PRD-07 FR-7 (edit N11): make sync-bib copies included.bib and the key map with hashes."""

from __future__ import annotations

import json

import pytest

from paperc import syncbib


def test_sync_copies_and_records_hashes(tmp_path):
    paper = tmp_path / "paper"
    (paper / "refs").mkdir(parents=True)
    (paper / "refs" / "included.bib").write_text("@article{k1,\n  title = {T},\n}\n")
    (paper / "refs" / "included-keys.csv").write_text("cand_id,key,id\nc1,k1,doi:x\n")
    out = tmp_path / "refs"
    out.mkdir()
    (out / "included.bib").write_text("stale")
    meta = syncbib.sync(paper, out, "abc123")
    assert (out / "included.bib").read_text().startswith("@article{k1")
    assert meta["files"]["included.bib"] == syncbib.sha(out / "included.bib")
    assert json.loads((out / "SYNC.json").read_text())["paper_commit"] == "abc123"


def test_sync_refuses_missing_files(tmp_path):
    with pytest.raises(SystemExit):
        syncbib.sync(tmp_path / "paper", tmp_path / "refs", "abc")
