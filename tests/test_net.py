"""PRD-03: the OpenAlex key goes only to api.openalex.org and never into texts, URLs or errors."""

from __future__ import annotations

from paperc import net

KEY = "oa-TESTKEY-0123456789abcdef"


def test_key_only_for_openalex(monkeypatch):
    monkeypatch.setenv("OPENALEX_API_KEY", KEY)
    assert net.with_key("https://api.openalex.org/works", {"a": 1}) == {"a": 1, "api_key": KEY}
    assert net.with_key("https://api.crossref.org/works", {"a": 1}) == {"a": 1}
    assert net.with_key("https://evil.example/api.openalex.org/works", None) is None
    assert KEY not in net.redact(f"error for https://api.openalex.org/works?api_key={KEY}")


def test_no_key_no_param(monkeypatch):
    monkeypatch.delenv("OPENALEX_API_KEY", raising=False)
    assert net.with_key("https://api.openalex.org/works", None) is None
    assert net.redact("text") == "text"
