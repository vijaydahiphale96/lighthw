"""PRD-04 amendment A9: the result lines from the call log, and their merge at load (no model call)."""
from __future__ import annotations

import json
from pathlib import Path

from paperc import analyze as A
from paperc import extract as X
from paperc import provask as P


def test_build_statuses(tmp_path, monkeypatch):
    psha = X.load_prompt(P.PROMPT)[2]
    calls = tmp_path / "calls.jsonl"
    entry = {"kind": P.KIND, "prompt_sha256": psha, "paper_id": "cX", "mode": "fulltext", "response_id": "r1",
             "asked": [["cX-r01", "architecture", "round-based"], ["cX-r01", "latency_basis", "block"],
                       ["cX-r02", "function", "enc"], ["cX-r03", "power_type", "total"]],
             "parsed": {"values": [
                 {"row_id": "cX-r01", "field": "architecture", "stated": True, "quote": "a round-based core", "page": 3},
                 {"row_id": "cX-r01", "field": "latency_basis", "stated": False, "quote": None, "page": None},
                 {"row_id": "cX-r02", "field": "function", "stated": True, "quote": "made up", "page": 4},
                 {"row_id": "cX-r09", "field": "function", "stated": True, "quote": "x", "page": 1}]}}
    calls.write_text(json.dumps(entry) + "\n")
    monkeypatch.setattr(P, "check_quote", lambda pid, mode, q, page: q == "a round-based core" and page == 3)
    rows, stats = P.build(calls)
    assert [(r["row_id"], r["field"], r["status"]) for r in rows] == [
        ("cX-r01", "architecture", "ok"), ("cX-r01", "latency_basis", "not-stated"),
        ("cX-r02", "function", "quote-fail"), ("cX-r03", "power_type", "no-answer")]
    assert stats["unknown-pair"] == 1 and stats["papers_answered"] == 1


def test_merge_prov(tmp_path):
    raw = [{"row_id": "a", "architecture": "round-based", "latency_basis": "block", "provenance": {}, "flags": []},
           {"row_id": "b", "function": "enc", "provenance": {}, "flags": ["schema-invalid"]},
           {"row_id": "c", "power_type": "dynamic", "provenance": {}, "flags": []}]
    (tmp_path / "extract").mkdir()
    lines = [{"row_id": "a", "field": "architecture", "value": "round-based", "status": "ok", "quote": "q", "page": 3,
              "from": "text"},
             {"row_id": "a", "field": "latency_basis", "value": "block", "status": "not-stated", "quote": None,
              "page": None, "from": "text"},
             {"row_id": "b", "field": "function", "value": "enc", "status": "ok", "quote": "q2", "page": None,
              "from": "abstract"},
             {"row_id": "c", "field": "power_type", "value": "total", "status": "ok", "quote": "q3", "page": 1,
              "from": "text"}]          # stale: the row now holds another value
    (tmp_path / "extract/prov-ask.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines))
    assert A.merge_prov(raw, tmp_path) == 3
    a, b, c = raw
    assert a["provenance"]["architecture"] == {"quote": "q", "page": 3} and "a9-prov:architecture" in a["flags"]
    assert a["latency_basis"] is None and a["ai_value"] == {"latency_basis": "block"}
    assert "a9-not-stated:latency_basis" in a["flags"]
    assert b["provenance"]["function"] == {"quote": "q2", "page": None, "from": "abstract"}
    assert c == {"row_id": "c", "power_type": "dynamic", "provenance": {}, "flags": []}


def test_no_file_no_change(tmp_path):
    raw = [{"row_id": "a", "architecture": "other"}]
    assert A.merge_prov(raw, tmp_path) == 0 and raw == [{"row_id": "a", "architecture": "other"}]
