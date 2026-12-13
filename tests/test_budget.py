"""PRD-01 AC-6 (edit E4): the cap guard, against the mock server only. No real call, no spend."""

from __future__ import annotations

import json

import pytest

from mock_openrouter import MockOpenRouter
from paperc import budget
from paperc.openrouter import OpenRouter

FAKE_KEY = "sk-or-v1-TESTKEY-0123456789abcdef-not-a-real-key"


@pytest.fixture
def mock():
    with MockOpenRouter() as m:
        m.key_limit = 30.0
        m.key_usage = 12.0
        yield m


def client(m):
    return OpenRouter(api_key=FAKE_KEY, base_url=m.base_url)


def test_refuses_batch_that_passes_cap_before_any_call(mock, tmp_path):
    log = tmp_path / "budget.jsonl"
    with pytest.raises(budget.CapError, match="refused before any call"):
        budget.check_batch(18.01, label="screen-1", client=client(mock), log=log)
    assert mock.chat_calls == []            # no model call was made
    rec = json.loads(log.read_text())
    assert rec["allowed"] is False and rec["remaining_usd"] == 18.0


def test_allows_batch_that_fits(mock):
    d = budget.check_batch(18.0, label="screen-1", client=client(mock))
    assert d.allowed and d.remaining_usd == 18.0 and d.cap_usd == 30.0
    assert mock.key_calls == 1 and mock.chat_calls == []


def test_cap_applies_even_if_key_limit_is_higher(mock):
    mock.key_limit = 175.0                  # a key limit above $30 doesn't lift the cap
    with pytest.raises(budget.CapError):
        budget.check_batch(18.5, client=client(mock))


def test_no_key_limit_still_capped(mock):
    mock.key_limit = None
    assert budget.check_batch(17.9, client=client(mock)).remaining_usd == 18.0


def test_limit_remaining_is_respected(mock):
    mock.key_limit_remaining = 5.0
    with pytest.raises(budget.CapError):
        budget.check_batch(5.01, client=client(mock))


def test_negative_or_nan_worst_case_refused(mock):
    for bad in (-1.0, float("nan")):
        with pytest.raises(budget.CapError):
            budget.check_batch(bad, client=client(mock))


def test_unreadable_key_endpoint_refuses_and_hides_key(mock):
    bad = OpenRouter(api_key=FAKE_KEY, base_url=mock.base_url + "/nowhere")
    with pytest.raises(budget.CapError) as e:
        budget.check_batch(0.01, client=bad)
    assert FAKE_KEY not in str(e.value)


def test_cli_never_prints_key(mock, monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("OPENROUTER_API_KEY", FAKE_KEY)
    monkeypatch.setenv("OPENROUTER_BASE_URL", mock.base_url)
    log = tmp_path / "b.jsonl"
    assert budget.main(["check", "--worst-case", "1.0", "--log", str(log)]) == 0
    assert budget.main(["check", "--worst-case", "99.0", "--log", str(log)]) == 3
    out = capsys.readouterr()
    for text in (out.out, out.err, log.read_text()):
        assert FAKE_KEY not in text
    assert "REFUSED" in out.err and "ALLOWED" in out.out
