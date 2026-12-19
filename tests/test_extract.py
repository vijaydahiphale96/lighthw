"""PRD-04 AC-1, AC-2, AC-4, AC-6, AC-7 on fixtures, and the paid runners against the mock server only."""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pytest

from mock_openrouter import MockOpenRouter
from paperc import budget, checks, schema
from paperc import extract as X
from paperc.openrouter import OpenRouter

FIX = Path(__file__).parent / "fixtures" / "rows"
FAKE_KEY = "sk-or-v1-TESTKEY-extract-0123456789-not-real"

PAGE7 = """Table 3: Results on 65 nm (SYN65LP standard cells), Synopsys Design Compiler, after synthesis.
   Design           Area [GE]    Fmax     Latency          Throughput            Power
   PRESENT-80       1600         500 MHz  32 cycles        200 kbps @ 100 kHz    4.0 µW total power at 100 kHz
   Latency is 32 cycles per block.
   We use a clock constraint of 2 ns. The round-based architecture runs one round per clock cycle.
"""
PAGE2 = "PRESENT has a 64-bit block and an 80-bit key; round keys are generated on the fly.\n"
PAGE6 = "Our design does encryption only with a 64-bit datapath in a round-based architecture; " \
        "one round per clock cycle; round keys are generated on the fly. 32 cycles per block.\n"


def base_row() -> dict:
    return json.loads((FIX / "valid" / "asic-present.json").read_text())


@pytest.fixture
def text(tmp_path):
    d = tmp_path / "text" / "T0001"
    d.mkdir(parents=True)
    (d / "2.txt").write_text(PAGE2)
    (d / "6.txt").write_text(PAGE6)
    (d / "7.txt").write_text(PAGE7)
    checks.page_text.cache_clear()
    return tmp_path / "text"


# ----------------------------------------------------------------------------- AC-1

def test_ac1_fixture_row_passes(text):
    r = checks.apply(base_row(), text_dir=text)
    assert r["status"] == "ok", r["flags"]


def test_ac1_value_not_on_stated_page(text):
    r = base_row()
    r["provenance"]["area_ge"] = {"quote": "1600", "page": 2}          # the quote is on page 7, not 2
    out = checks.apply(r, text_dir=text)
    assert out["status"] == "quote-fail" and "quote-fail:area_ge:wrong-page" in out["flags"]


def test_ac1_quote_not_in_text(text):
    r = base_row()
    r["provenance"]["fmax_mhz"] = {"quote": "550 MHz", "page": 7}       # no such text anywhere
    out = checks.apply(r, text_dir=text)
    assert "quote-fail:fmax_mhz:quote-not-in-text" in out["flags"]


def test_ac1_value_differs_from_quote(text):
    r = base_row()
    r["area_ge"] = 1700                                                 # quote says 1600
    out = checks.apply(r, text_dir=text)
    assert out["flags"] == ["quote-fail:area_ge:value-not-in-quote"]


def test_quote_check_scale_needs_the_unit(text):
    r = base_row()
    r["area_ge"] = 1600000                                              # x1000 with no kGE anywhere
    assert "quote-fail:area_ge:value-not-in-quote" in checks.apply(r, text_dir=text)["flags"]
    assert checks.value_in_quote("area_ge", 1600, "1.6 kGE") == (True, "x1000, unit in quote")


def test_quote_check_normalizes_whitespace_and_hyphenation(text):
    (text / "T0001" / "7.txt").write_text(PAGE7.replace("Synopsys Design Compiler", "Synopsys De-\nsign   Compiler"))
    checks.page_text.cache_clear()
    assert checks.apply(base_row(), text_dir=text)["status"] == "ok"


def test_abstract_quote_checked_against_abstract(tmp_path):
    ab = tmp_path / "abs"
    ab.mkdir()
    (ab / "T0001.txt").write_text("Our PRESENT core occupies only 1,600 GE in 65 nm.")
    r = base_row()
    r["provenance"] = {"area_ge": {"quote": "occupies only 1,600 GE", "page": None, "from": "abstract"}}
    for k in list(schema.EXTRACTED):
        if k != "area_ge" and k not in ("cipher",):
            r[k] = None
    r["cipher"] = None
    res = {q["field"]: q for q in checks.check_quotes(r, tmp_path / "none", ab)}
    assert res["area_ge"]["ok"]


# ----------------------------------------------------------------------------- AC-2

def test_ac2_throughput_mismatch_flagged(text):
    r = base_row()
    r["latency_cycles"] = 16           # 64 x 0.1 / 16 = 0.4 Mbps, reported 0.2
    r["provenance"]["latency_cycles"] = {"quote": "32 cycles", "page": 7}
    flags = checks.consistency(r, schema.validator())
    assert "throughput-mismatch" in flags


def test_ac2_ge_of_12_flagged(text):
    r = base_row()
    r["area_ge"] = 12
    assert "ge-out-of-range" in checks.consistency(r, schema.validator())


def test_ac2_missing_device_family_and_node():
    fpga = json.loads((FIX / "valid" / "fpga-simon.json").read_text())
    fpga["device_or_node"], fpga["device_family"] = None, None
    fpga["provenance"].pop("device_or_node", None)
    fpga["provenance"].pop("device_family", None)
    assert "no-device-family" in checks.consistency(fpga, schema.validator())
    asic = base_row()
    asic["node_nm"] = None
    asic["provenance"].pop("node_nm")
    assert "no-node" in checks.consistency(asic, schema.validator())


# ----------------------------------------------------------------------------- AC-6 (first half)

def test_ac6_five_percent_disagreement_flagged():
    row = {f: None for f in X.NUMERIC}
    row.update(area_ge=1600, fmax_mhz=500)
    assert X.disagreements(row, {"area_ge": 1680, "fmax_mhz": 500}) == \
        [{"field": "area_ge", "first": 1600, "second": 1680}]
    assert X.disagreements(row, {"area_ge": 1605, "fmax_mhz": 500}) == []      # within 1%
    assert X.disagreements(row, {"area_ge": 1600}) == [{"field": "fmax_mhz", "first": 500, "second": None}]


# ----------------------------------------------------------------------------- a small world for AC-4, AC-6, AC-7

def model_row(cipher, area, page, quote, ptype="primary", cites=None):
    r = {"primitive_type": "block-cipher", "platform": "asic", "cipher": cipher, "area_ge": area,
         "device_or_node": "65nm", "node_nm": 65, "table_or_figure": "Table 2", "page": page,
         "provenance": {"cipher": {"quote": cipher, "page": page}, "area_ge": {"quote": quote, "page": page},
                        "device_or_node": {"quote": "65 nm", "page": page}, "node_nm": {"quote": "65 nm", "page": page}},
         "provenance_type": ptype}
    if cites:
        r["cites"] = cites
    return r


@pytest.fixture
def world(tmp_path, monkeypatch):
    """Paper X (cX) repeats paper Y's (cY) result in its comparison table; Y has its own row too."""
    text = tmp_path / "text"
    for pid, pages_ in {
        "cX": {3: "Table 2: Comparison on 65 nm.\n  Design       Area (GE)\n  This work   PRESENT  1500\n"
                  "  [7] PRESENT  1650\n",
               9: "[7] A. Smith, B. Jones. A compact PRESENT core for RFID tags. In Proc. Test 2015.\n"},
        "cY": {2: "Table 2: our PRESENT core on 65 nm needs 1650 GE.\n"},
    }.items():
        (text / pid).mkdir(parents=True)
        for n, t in pages_.items():
            (text / pid / f"{n}.txt").write_text(t)
    checks.page_text.cache_clear()
    monkeypatch.setattr(X, "PROMPT", Path(X.__file__).resolve().parents[2] / "prompts" / "extract.md")
    _, _, psha = X.load_prompt(X.PROMPT)
    calls = tmp_path / "calls.jsonl"
    cites = {"marker": "[7]", "reference": {"quote": "A. Smith, B. Jones. A compact PRESENT core for RFID tags. "
                                                     "In Proc. Test 2015.", "page": 9}}
    entries = [
        {"kind": "extract", "paper_id": "cX", "prompt_sha256": psha, "mode": "fulltext", "pages_sent": [3, 9],
         "parsed": {"fulltext_decision": {"decision": "include", "reason_code": "in-scope", "reason_text": "x"},
                    "rows": [model_row("PRESENT", 1500, 3, "This work   PRESENT  1500"),
                             model_row("PRESENT", 1650, 3, "[7] PRESENT  1650", "secondary", cites)],
                    "code_links": []}},
        {"kind": "extract", "paper_id": "cY", "prompt_sha256": psha, "mode": "fulltext", "pages_sent": [2],
         "parsed": {"fulltext_decision": {"decision": "include", "reason_code": "in-scope", "reason_text": "y"},
                    "rows": [model_row("PRESENT", 1650, 2, "needs 1650 GE")], "code_links": []}},
    ]
    calls.write_text("".join(json.dumps(e, sort_keys=True) + "\n" for e in entries))
    papers = [{"cand_id": "cX", "title": "PRESENT on a budget", "doi": "10.1/x", "year": "2020", "venue": "V",
               "primitive_type": "block-cipher", "sources": "openalex:bc-present"},
              {"cand_id": "cY", "title": "A compact PRESENT core for RFID tags", "doi": "10.1/y", "year": "2015",
               "venue": "V", "primitive_type": "unknown", "sources": "openalex:bc-present"}]
    resolve = tmp_path / "resolve.jsonl"
    X.resolve_all(calls, papers, out=resolve)
    return {"text": text, "calls": calls, "papers": papers, "resolve": resolve, "tmp": tmp_path}


def build(w, srcs):
    return X.build(w["papers"], calls=w["calls"], resolve=w["resolve"], sec_decisions=w["tmp"] / "none.csv",
                   srcs=srcs, text_dir=w["text"], abstracts=w["tmp"] / "abs")


def test_ac7_secondary_row_linked_and_primary_wins(world):
    rec = X.read_jsonl(world["resolve"])
    assert len(rec) == 1 and rec[0]["paper_id"] == "cY" and rec[0]["how"] == "title in reference"
    # Y has a free copy and its own row: Y's value wins, the pair is counted
    b = build(world, {"cX": {"access": "open"}, "cY": {"access": "open"}})
    ids = {r["row_id"]: r for r in b["rows"]}
    assert set(ids) == {"cX-r01", "cY-r01"}
    assert b["pairs"] == [{"secondary_row": "cX-r02", "primary_row": "cY-r01", "fields": 2, "agree": 2}]
    # Y has no free copy: the secondary row is kept, linked to Y, quoted in X
    calls = [json.loads(x) for x in world["calls"].read_text().splitlines()]
    world["calls"].write_text(json.dumps(calls[0], sort_keys=True) + "\n")
    b = build(world, {"cX": {"access": "open"}, "cY": {"access": "abstract-only"}})
    sec = next(r for r in b["rows"] if r["provenance_type"] == "secondary")
    assert sec["secondary_of"] == "cY" and sec["paper_id"] == "cY" and sec["quoted_in"] == "cX"
    assert "secondary" in sec["flags"] and sec["status"] == "ok", sec["flags"]
    assert not schema.errors(sec)


def test_secondary_row_without_reference_is_dropped_not_pending(world):
    calls = [json.loads(x) for x in world["calls"].read_text().splitlines()]
    del calls[0]["parsed"]["rows"][1]["cites"]
    world["calls"].write_text("".join(json.dumps(c, sort_keys=True) + "\n" for c in calls))
    b = build(world, {"cX": {"access": "open"}, "cY": {"access": "abstract-only"}})
    assert not b["pending"] and b["dropped"]["no cited reference given"] == 1
    assert all(r["provenance_type"] == "primary" for r in b["rows"])


def test_secondary_row_for_paper_excluded_at_full_text_is_dropped(world):
    calls = [json.loads(x) for x in world["calls"].read_text().splitlines()]
    calls[1]["parsed"]["fulltext_decision"]["decision"] = "exclude"
    world["calls"].write_text("".join(json.dumps(c, sort_keys=True) + "\n" for c in calls))
    for srcs in ({"cX": {"access": "open"}, "cY": {"access": "open"}}, {"cX": {"access": "open"}}):
        b = build(world, srcs)   # whatever sources.csv says about Y, its exclusion wins
        assert [r["row_id"] for r in b["rows"]] == ["cX-r01"]
        assert b["dropped"]["cited paper excluded at full text"] == 1


def test_ac4_rows_rebuild_byte_for_byte(world):
    srcs = {"cX": {"access": "open"}, "cY": {"access": "open"}}
    a = X.dumps_rows(build(world, srcs)["rows"])
    checks.page_text.cache_clear()
    assert X.dumps_rows(build(world, srcs)["rows"]) == a


def test_ac6_disagreement_from_cross_call_flags_row(world):
    _, _, csha = X.load_prompt(X.CROSS_PROMPT)
    with world["calls"].open("a") as f:
        f.write(json.dumps({"kind": "cross", "paper_id": "cY", "prompt_sha256": csha,
                            "parsed": {"rows": {"cY-r01": {"area_ge": 1733, "node_nm": 65}}}}) + "\n")
    b = build(world, {"cX": {"access": "open"}, "cY": {"access": "open"}})
    y = next(r for r in b["rows"] if r["row_id"] == "cY-r01")
    assert "model-disagreement" in y["flags"] and y["status"] == "flagged"


def test_final_list_and_coverage_add_up(world):
    from paperc import sources as S
    b = build(world, {"cX": {"access": "open"}, "cY": {"access": "open"}})
    decisions = dict(b["decisions"])
    decisions["cX"] = {"mode": "fulltext", "decision": "exclude", "reason_code": "no-numbers"}
    final, excl = X.final_list(world["papers"], decisions, b["rows"], [])
    assert [e["paper_id"] for e in excl] == ["cX"] and [p["cand_id"] for p in final] == ["cY"]
    assert final[0]["primitive_type"] == "block-cipher"          # unknown filled from rows (F8)
    srcs = [{"paper_id": "cY", "access": "open", "version": "published"}]
    md = S.coverage(final, srcs, {}, "test")
    totals = [int(x) for x in re.findall(r"\| \*\*(\d+)\*\* \| \*\*\d+%\*\* \|$", md, re.M)]
    assert totals == [len(final)] * 3                            # AC-6: coverage adds up to the final list


def test_duplicates_kept_and_flagged():
    a = {**{f: None for f in schema.EXTRACTED}, "row_id": "p1-r01", "paper_id": "p1", "provenance_type": "primary",
         "cipher": "PRESENT", "platform": "asic", "device_or_node": "65nm", "area_ge": 1600, "fmax_mhz": 500,
         "quoted_in": None}
    b = {**a, "row_id": "p2-r03", "paper_id": "p2", "tool": "DC"}
    n = X.mark_duplicates([a, b])
    assert n == 1 and b["duplicates"] == ["p1"] and a["_extra_flags"] == ["duplicate"]


def test_select_pages_long_document():
    pg = {i: ("Table 1 area GE LUT MHz throughput " if i % 10 == 0 else "text ") * 50 for i in range(1, 201)}
    sel, how = X.select_pages(pg)
    assert sel[:2] == [1, 2] and all(i % 10 == 0 for i in sel[2:]) and "first 2" in how
    assert X.select_pages({1: "a", 2: "b"}) == ([1, 2], "all")


def test_parse_extract():
    ok, err = X.parse_extract('```json\n{"fulltext_decision": {"decision": "include"}, "rows": []}\n```')
    assert err is None and ok["rows"] == []
    assert X.parse_extract("no json")[0] is None
    assert X.parse_extract('{"fulltext_decision": {"decision": "maybe"}, "rows": []}')[1] == "bad fulltext_decision"


# ----------------------------------------------------------------------------- paid runners, mock only

def reply(body):
    if "Rows to check" in body["messages"][1]["content"]:
        return '{"rows": {"p1-r01": {"area_ge": 1600}}}'
    return json.dumps({"fulltext_decision": {"decision": "include", "reason_code": "in-scope", "reason_text": "x"},
                       "rows": [], "code_links": []})


def catalog():
    eps = {X.MODEL: {"data": {"id": X.MODEL, "endpoints": [
               {"provider_name": "Anthropic", "tag": "anthropic", "pricing": {"prompt": "0.000004", "completion": "0.00002"}}]}},
           X.CROSS_MODEL: {"data": {"id": X.CROSS_MODEL, "endpoints": [
               {"provider_name": "DeepInfra", "tag": X.CROSS_PROVIDER, "pricing": {"prompt": "0.0000013", "completion": "0.0000026"}}]}}}
    models = {"data": [{"id": k, "pricing": v["data"]["endpoints"][0]["pricing"]} for k, v in eps.items()]}
    return models, eps


def caller(m, tmp_path, kind, **kw):
    client = OpenRouter(api_key=FAKE_KEY, base_url=m.base_url)
    mc = tmp_path / "mc.json"
    assert X.model_check(client, out=mc) == 0
    if kind == "extract":
        return X.Caller("t", client, model=X.MODEL, provider={"order": ["anthropic"], "allow_fallbacks": False},
                        own_key=True, kind="extract", max_tokens=X.MAX_TOKENS, calls=tmp_path / "calls.jsonl",
                        requests=tmp_path / "req", ledger=tmp_path / "ledger.jsonl", model_check_file=mc,
                        generation_wait=0.01, **kw)
    return X.Caller("t", client, model=X.CROSS_MODEL,
                    provider={"order": [X.CROSS_PROVIDER], "allow_fallbacks": False, "data_collection": "deny"},
                    own_key=False, kind="cross", max_tokens=X.CROSS_MAX_TOKENS, calls=tmp_path / "calls.jsonl",
                    requests=tmp_path / "req", ledger=tmp_path / "ledger.jsonl", model_check_file=mc,
                    generation_wait=0.01, **kw)


def test_extract_runner_pins_logs_and_ledgers(tmp_path):
    models, eps = catalog()
    with MockOpenRouter(behaviors={X.MODEL: {"kind": "byok", "fee": 0.0001, "content_fn": reply}},
                        models=models, endpoints=eps) as m:
        m.key_limit, m.key_usage = 250.0, 1.0
        budget.ledger_append({"list_cost_usd": 0}, tmp_path / "ledger.jsonl")
        c = caller(m, tmp_path, "extract")
        s = c.run([("p1", "sys", "user page text", {"prompt_sha256": "x", "mode": "fulltext"})], X.parse_extract)
        assert s["stopped"] is None and len(m.chat_calls) == 1
        body = m.chat_calls[0]
        assert body["provider"] == {"order": ["anthropic"], "allow_fallbacks": False} and body["temperature"] == 0
        log = [json.loads(x) for x in (tmp_path / "calls.jsonl").read_text().splitlines()]
        assert log[0]["parsed"]["rows"] == [] and "user page text" not in (tmp_path / "calls.jsonl").read_text()
        led = [json.loads(x) for x in (tmp_path / "ledger.jsonl").read_text().splitlines()]
        assert led[-1]["prd"] == "PRD-04" and led[-1]["is_byok"] is True
        assert FAKE_KEY not in (tmp_path / "calls.jsonl").read_text()


def test_extract_runner_stops_when_not_on_own_key(tmp_path):
    models, eps = catalog()
    with MockOpenRouter(behaviors={X.MODEL: {"kind": "ok", "content_fn": reply}}, models=models, endpoints=eps) as m:
        m.key_limit, m.key_usage = 250.0, 1.0
        c = caller(m, tmp_path, "extract", workers=1)
        items = [(f"p{i}", "s", "u", {}) for i in range(3)]
        s = c.run(items, X.parse_extract)
        assert s["stopped"] and "not billed to Vijay's own key" in s["stopped"] and len(m.chat_calls) == 1


def test_cross_runner_denies_data_collection_and_skips_ledger(tmp_path):
    models, eps = catalog()
    with MockOpenRouter(behaviors={X.CROSS_MODEL: {"kind": "ok", "content_fn": reply}}, models=models, endpoints=eps) as m:
        m.key_limit, m.key_usage = 250.0, 1.0
        c = caller(m, tmp_path, "cross")
        s = c.run([("p1", "s", "Rows to check: ...", {})], X.parse_cross)
        assert s["stopped"] is None
        assert m.chat_calls[0]["provider"]["data_collection"] == "deny"
        assert not (tmp_path / "ledger.jsonl").exists()


def test_extract_refused_by_budget_before_any_call(tmp_path):
    models, eps = catalog()
    with MockOpenRouter(behaviors={X.MODEL: {"kind": "byok", "content_fn": reply}}, models=models, endpoints=eps) as m:
        m.key_limit, m.key_usage = 250.0, 1.0
        budget.ledger_append({"list_cost_usd": 149.99}, tmp_path / "ledger.jsonl")
        c = caller(m, tmp_path, "extract")
        with pytest.raises(budget.CapError):
            c.run([("p1", "s", "u" * 30000, {})], X.parse_extract)
        assert m.chat_calls == []


def test_match_reference_best_and_ambiguous():
    papers = [{"cand_id": "a", "doi": "", "title": "Lightweight Hardware Architectures for PRESENT Cipher in FPGA"},
              {"cand_id": "b", "doi": "", "title": "Lightweight Hardware Architectures for the Present Cipher in FPGA"},
              {"cand_id": "c", "doi": "10.1234/zz", "title": "Something else entirely about SPECK"}]
    ref = 'C. Lara-Nino, "Light-weight hardware architectures for the present cipher in FPGA," IEEE TCAS, 2017.'
    assert X.match_reference(ref, papers) == ("b", "title similarity >= 0.9")
    assert X.match_reference("X. Y, Lightweight hardware architectures for PRESENT and the cipher in FPGA. 2017.",
                             papers)[1] in ("ambiguous", "unmatched")
    assert X.match_reference("Z. Doe. Something. doi:10.1234/ZZ.", papers) == ("c", "doi")
    assert X.ref_title('A. B, "SIMON and SPECK: Block ciphers for the internet of things," NIST LWC, 2015.') == \
        "SIMON and SPECK: Block ciphers for the internet of things"


def test_ref_titles_skip_venue_lines():
    r = ("[19] El Hadj Youssef W, Abdelli A (2020) Hardware implemen- tation of secure lightweight cryptographic "
         "designs for iot applications. In: Security and Communication Networks 2020(1):8860598")
    assert X.ref_titles(r)[0] == "Hardware implementation of secure lightweight cryptographic designs for iot applications"
    r2 = ("David Knichel and Amir Moradi. Low-latency hardware private circuits. In Proceedings of the 2022 ACM SIGSAC "
          "Conference on Computer and Communications Security, pages 1799-1812")
    assert X.ref_titles(r2)[0] == "Low-latency hardware private circuits"


def test_line_end_hyphen_normalized_but_numbers_untouched():
    assert checks.on_text("algorithm on Transport-", ["the algorithm on TransportTriggered Architecture"])
    assert checks.on_text("on Transport- Triggered", ["on TransportTriggered"])
    assert not checks.on_text("from 10- 20 cycles", ["from 1020 cycles"])
    assert checks.on_text("Side-Channel Analysis", ["Side-\nChannel Analysis"])
    assert not checks.on_text("Iter-PreK   Iterative", ["This work (Iter-PreK)   Iterative"])   # dropped ")" stays a failure


def test_paper_with_new_full_text_is_extracted_again(tmp_path, monkeypatch):
    _, _, psha = X.load_prompt(X.PROMPT)
    calls = tmp_path / "calls.jsonl"
    calls.write_text("".join(json.dumps({"kind": "extract", "paper_id": p, "prompt_sha256": psha, "mode": m,
                                         "parsed": {"rows": []}}) + "\n"
                             for p, m in [("a", "abstract"), ("b", "abstract"), ("c", "fulltext")]))
    now = {"a": "fulltext", "b": "abstract", "c": "fulltext"}   # a got a free copy since
    monkeypatch.setattr(X, "sources_by_id", dict)
    monkeypatch.setattr(X, "text_layer", dict)
    monkeypatch.setattr(X, "job", lambda p, s, l, t: {"mode": now[p["cand_id"]], "source_kind": "k", "text": "t",
                                                       "pages_sent": [], "selection": "all"})
    papers = {p: {"cand_id": p, "title": p, "year": "2020", "venue": "V"} for p in now}
    items, skipped = X.extract_items(list(now), papers, calls=calls)
    assert [i[0] for i in items] == ["a"] and sorted(skipped) == [("b", "done"), ("c", "done")]
    # PRD-04 A7: a paper in `redo` is extracted again once; its call under the same label ends the redo
    items, _ = X.extract_items(list(now), papers, calls=calls, redo={"c"}, label="a7")
    assert [i[0] for i in items] == ["a", "c"]
    with calls.open("a") as f:
        f.write(json.dumps({"kind": "extract", "paper_id": "c", "prompt_sha256": psha, "mode": "fulltext",
                            "label": "a7", "parsed": {"rows": []}}) + "\n")
    items, _ = X.extract_items(list(now), papers, calls=calls, redo={"c"}, label="a7")
    assert [i[0] for i in items] == ["a"]
