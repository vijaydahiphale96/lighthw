"""Shared test setup. PRD-03 edit P12: budget checks in tests use a zero spend baseline in a temp
file, never the committed budget/baseline.json."""

from __future__ import annotations

import json

import pytest

from paperc import budget


@pytest.fixture(autouse=True)
def zero_spend_baseline(tmp_path, monkeypatch):
    b = tmp_path / "zero-baseline.json"
    b.write_text(json.dumps({"usage": 0.0, "byok_usage": 0.0}))
    monkeypatch.setattr(budget, "BASELINE", b)
    yield b
