"""PRD-03 FR-4, FR-6, FR-9 and edits P2, P7, P11, against the mock OpenRouter server only (no spend)."""

from __future__ import annotations

import csv
import json

import pytest

from mock_openrouter import MockOpenRouter
from paperc import budget
from paperc import screen as SC
from paperc.openrouter import OpenRouter

FAKE_KEY = "sk-or-v1-TESTKEY-screen-0123456789-not-real"
SLUG = SC.MODEL
CATALOG_EP = {SLUG: {"data": {"id": SLUG, "endpoints": [
    {"provider_name": "Anthropic", "tag": "anthropic", "pricing": {"prompt": "0.000003", "completion": "0.000015"}}]}}}
CATALOG_M = {"data": [{"id": SLUG, "pricing": {"prompt": "0.000003", "completion": "0.000015"}}]}


def answer(body):
    user = body["messages"][1]["content"]
    if "Ascon" in user:
        return '{"decision": "include", "reason_code": "in-scope", "reason_text": "Ascon on FPGA with area"}'
    if "garbled" in user:
        return "I think it is fine."
    return '```json\n{"decision": "exclude", "reason_code": "software-only", "reason_text": "microcontroller only"}\n```'


def cands(tmp_path):
    ab = tmp_path / "abstracts"
    ab.mkdir()
    rows = {
        "c1": {"title": "Ascon on FPGA", "abstract": "We implement Ascon on FPGA."},
        "c2": {"title": "PRESENT in software", "abstract": "A microcontroller study of PRESENT."},
        "c3": {"title": "No abstract paper", "abstract": ""},
        "c4": {"title": "Odd one", "abstract": "garbled"},
    }
    out = {}
    for cid, r in rows.items():
        out[cid] = {"cand_id": cid, "title": r["title"], "year": "2020", "venue": "V", "design_paper": "",
                    "sources": "openalex:ascon", "doi": f"10.1/{cid}", "arxiv": "", "eprint": "", "openalex": ""}
        if r["abstract"]:
            (ab / f"{cid}.txt").write_text(r["abstract"])
    return out, ab


@pytest.fixture
def mock():
    with MockOpenRouter(behaviors={SLUG: {"kind": "byok", "fee": 0.0001, "content_fn": answer}},
                        models=CATALOG_M, endpoints=CATALOG_EP) as m:
        m.key_limit, m.key_usage = 30.0, 1.0
        yield m


def runner(mock, tmp_path, **kw):
    client = OpenRouter(api_key=FAKE_KEY, base_url=mock.base_url)
    mc = tmp_path / "model-check.json"
    assert SC.model_check(client, out=mc) == 0
    return SC.Runner("test", client, calls=tmp_path / "calls.jsonl", requests=tmp_path / "req",
                     ledger=tmp_path / "ledger.jsonl", model_check_file=mc, generation_wait=0.01, **kw)


def test_parse_reply():
    ok, err = SC.parse_reply('{"decision": "maybe", "reason_code": "unclear", "reason_text": "x"}')
    assert ok["decision"] == "maybe" and err is None
    assert SC.parse_reply('{"decision": "include", "reason_code": "unclear", "reason_text": "x"}')[0] is None
    assert SC.parse_reply('{"decision": "exclude", "reason_code": "other: a poster", "reason_text": "x"}')[0]
    assert SC.parse_reply("no json here")[1] == "no JSON object"


def test_prompt_and_user_message_from_frozen_file():
    system, tmpl, sha = SC.load_prompt()
    assert "Reply with one JSON object only" in system and "{abstract}" in tmpl and len(sha) == 64
    c = {"title": "T", "year": "2007", "venue": "", "design_paper": "PRESENT", "sources": "design-paper:PRESENT"}
    assert "Source: {source}" in tmpl and "out-of-years" in system and "design paper" in system   # A1
    msg = SC.user_message(tmpl, c, "A {weird} abstract")
    assert "Source: design paper" in msg and "A {weird} abstract" in msg and "Venue: unknown" in msg


def test_run_pins_provider_logs_and_ledgers(mock, tmp_path):
    cs, ab = cands(tmp_path)
    r = runner(mock, tmp_path)
    s = r.run(sorted(cs), cs, ab)
    assert s["stopped"] is None and s["rule_no_abstract"] == 1 and s["model_calls_planned"] == 3
    assert len(mock.chat_calls) == 3
    for body in mock.chat_calls:
        assert body["provider"] == {"order": ["anthropic"], "allow_fallbacks": False}
        assert body["temperature"] == 0 and body["max_tokens"] == SC.MAX_TOKENS and body["model"] == SLUG
    decs = {d["cand_id"]: d for d in SC.decisions(tmp_path / "calls.jsonl")}
    assert decs["c1"]["decision"] == "include" and decs["c2"]["reason_code"] == "software-only"
    assert decs["c3"]["reason_code"] == "no-abstract" and decs["c3"]["decided_by"] == "rule"
    assert decs["c4"]["decision"] == "maybe" and decs["c4"]["flag"] == "parse-error"
    led = [json.loads(x) for x in (tmp_path / "ledger.jsonl").read_text().splitlines()]
    assert len(led) == 3 and all(e["is_byok"] is True and e["list_cost_usd"] > 0 for e in led)
    assert len(list((tmp_path / "req").glob("*.json"))) == 3
    for f in (tmp_path / "calls.jsonl", tmp_path / "ledger.jsonl"):
        assert FAKE_KEY not in f.read_text()
    # resuming does nothing new
    assert r.run(sorted(cs), cs, ab)["model_calls_planned"] == 1      # only the unparseable one again


def test_late_generation_record_waits_then_stops_if_never_found(mock, tmp_path, monkeypatch):
    monkeypatch.setattr(SC, "GEN_MAX_DELAY_S", 0.02)
    cs, ab = cands(tmp_path)
    mock.generation_misses = 10           # record lags (full run, Dec 14): wait for it, don't stop
    s = runner(mock, tmp_path, workers=1).run(["c1"], cs, ab)
    assert s["stopped"] is None
    assert SC.decisions(tmp_path / "calls.jsonl")[0]["decision"] == "include"
    mock.generation_misses = SC.GEN_TRIES  # never shows up within the wait: still fails closed
    (tmp_path / "x").mkdir()
    s = runner(mock, tmp_path / "x", workers=1).run(["c2"], cs, ab)
    assert s["stopped"] and "no /generation record" in s["stopped"]


def test_run_stops_on_first_call_not_on_own_key(tmp_path):
    with MockOpenRouter(behaviors={SLUG: {"kind": "ok", "content_fn": answer}},
                        models=CATALOG_M, endpoints=CATALOG_EP) as m:
        m.key_limit, m.key_usage = 30.0, 1.0
        cs, ab = cands(tmp_path)
        r = runner(m, tmp_path, workers=1)
        s = r.run(sorted(cs), cs, ab)
        assert s["stopped"] and "not billed to Vijay's own key" in s["stopped"]
        assert len(m.chat_calls) == 1


def test_run_refused_by_anthropic_budget_before_any_call(mock, tmp_path):
    cs, ab = cands(tmp_path)
    budget.ledger_append({"list_cost_usd": 149.9999}, tmp_path / "ledger.jsonl")
    r = runner(mock, tmp_path)
    with pytest.raises(budget.CapError):
        r.run(sorted(cs), cs, ab)
    assert mock.chat_calls == []


def test_sheet_hides_ai_decision_and_samples_excludes(tmp_path):
    cs = {f"c{i:03d}": {"cand_id": f"c{i:03d}", "title": f"T{i}", "year": "2020", "venue": "V", "doi": "",
                        "arxiv": "", "eprint": "", "openalex": f"W{i}"} for i in range(700)}
    decs = [{"cand_id": c, "decision": "include" if i < 100 else "maybe" if i < 150 else "exclude",
             "reason_code": "x"} for i, c in enumerate(sorted(cs))]
    rows, man = SC.sheet(cs, decs, abstracts=tmp_path)
    assert man["excludes_sampled"] == 55 and len(rows) == 100 + 50 + 55        # 10% of 550, >= 50
    assert set(rows[0]) == set(SC.SHEET_COLS) and all(r["my_decision"] == "" for r in rows)
    rows2, man2 = SC.sheet(cs, decs, abstracts=tmp_path)
    assert man2["sheet_order"] == man["sheet_order"]                           # fixed seed

    sheet = tmp_path / "sheet.csv"
    SC.write_csv(sheet, rows, SC.SHEET_COLS)
    with pytest.raises(ValueError, match="no valid my_decision"):
        SC.import_sheet(sheet, man)
    # a test stand-in for Vijay's answers (synthetic data, not the real sheet)
    for r in rows:
        r["my_decision"] = "include" if r["cand_id"] < "c120" else "exclude"
    rows[0]["my_decision"] = "maybe"
    SC.write_csv(sheet, rows, SC.SHEET_COLS)
    with pytest.raises(ValueError):
        SC.import_sheet(sheet, man)
    rows[0]["my_decision"] = "Include" if rows[0]["cand_id"] < "c120" else "exclude"
    SC.write_csv(sheet, rows, SC.SHEET_COLS)
    mine = SC.import_sheet(sheet, man)
    inc, stage, agree = SC.included(cs, decs, mine, man)
    assert agree["excludes_sampled"] == 55 and agree["miss_estimate"] == 0.0
    assert agree["maybes_resolved_include"] == 20 and agree["maybes_resolved_exclude"] == 30
    assert len(inc) == 120 and all(c["stage1_decision_by"] == "ai" for c in inc[:100])
    assert len(stage) == 700


def test_my_code_groups_vijay_reasons_by_leading_code():
    assert SC.my_code("software-only: ANU-II reports MCU Flash only") == "software-only"
    assert SC.my_code("Not-A-Paper") == "not-a-paper"
    assert SC.my_code("looks like a poster") == "vijay-check"
    assert SC.my_code("") == "vijay-check"
