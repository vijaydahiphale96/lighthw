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


# ----------------------------------------------------------------------------- PRD-03 FR-4, edit P11

def test_two_budgets_refuse_when_anthropic_credit_would_pass(mock, tmp_path):
    led = tmp_path / "ledger.jsonl"
    budget.ledger_append({"list_cost_usd": 140.0, "upstream_inference_cost": 0}, led)
    with pytest.raises(budget.CapError, match="refused before any call"):
        budget.check_two(10.01, 0.5, client=client(mock), ledger=led, anthropic_cap=150.0)
    assert mock.chat_calls == []
    assert budget.check_two(10.0, 0.5, client=client(mock), ledger=led, anthropic_cap=150.0).allowed


def test_two_budgets_use_larger_of_ledger_and_key_byok(mock, tmp_path):
    led = tmp_path / "ledger.jsonl"
    budget.ledger_append({"list_cost_usd": 1.0, "upstream_inference_cost": 2.0}, led)
    assert budget.ledger_spent(led) == 2.0
    mock.byok_usage = 100.0
    d = budget.check_two(0.0, 0.0, client=client(mock), ledger=led, anthropic_cap=150.0)
    assert d.anthropic_remaining_usd == 50.0 and d.anthropic_spent_key_byok_usd == 100.0
    with pytest.raises(budget.CapError):
        budget.check_two(50.01, 0.0, client=client(mock), ledger=led, anthropic_cap=150.0)


def test_two_budgets_refuse_when_openrouter_cap_would_pass(mock, tmp_path):
    with pytest.raises(budget.CapError):                     # $18 left under the $30 cap (usage $12)
        budget.check_two(1.0, 18.01, client=client(mock), ledger=tmp_path / "none.jsonl")


def test_baseline_counts_only_spend_above_it(mock, tmp_path):
    b = tmp_path / "base2.json"
    mock.key_limit, mock.key_usage, mock.byok_usage = 250.0, 100.5, 67.0
    b.write_text(json.dumps({"usage": 100.0, "byok_usage": 60.0}))
    d = budget.check_two(0.0, 0.0, client=client(mock), ledger=tmp_path / "none.jsonl", baseline=b,
                         anthropic_cap=150.0)
    assert d.openrouter_remaining_usd == 29.5 and d.anthropic_remaining_usd == 143.0
    with pytest.raises(budget.CapError):
        budget.check_two(0.0, 29.51, client=client(mock), ledger=tmp_path / "none.jsonl", baseline=b)
    mock.key_limit = 110.0                      # the key's own limit still binds
    d = budget.check_two(0.0, 0.0, client=client(mock), ledger=tmp_path / "none.jsonl", baseline=b)
    assert d.openrouter_remaining_usd == 9.5


def test_missing_baseline_refuses(mock, tmp_path):
    with pytest.raises(budget.CapError, match="baseline"):
        budget.check_two(0.0, 0.0, client=client(mock), baseline=tmp_path / "nope.json")


def test_anthropic_cap_is_credit_left_after_pre_paper_c_usage():
    # G2 (Vijay, Dec 15): the baseline's byok_usage came out of the $150 credit.
    import json
    from pathlib import Path
    from paperc import budget
    base = json.loads((Path(budget.__file__).resolve().parents[2] / "budget" / "baseline.json").read_text())
    assert budget.PRE_PAPER_C_BYOK_USD == base["byok_usage"]
    assert abs(budget.ANTHROPIC_CAP_USD - (150.0 - base["byok_usage"])) < 1e-6
