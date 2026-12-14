"""PRD-03 AC-2 (dedup fixtures), edit P4 (abstract order), P5 (near-duplicates, stable IDs), P10."""

from __future__ import annotations

import json

from paperc import candidates as C
from paperc import search as S


def rec(source="openalex", **kw):
    r = {"source": source, "via": [kw.pop("via", "query:bc-gift")], "openalex": None, "doi": None, "arxiv": None,
         "eprint": None, "title": "A Tiny GIFT Core on FPGA for Constrained Devices", "year": 2020,
         "venue": "Some Journal", "type": "article", "language": "en", "abstract": "", "abstract_source": "",
         "referenced_works": []}
    r.update(kw)
    return r


QS = S.load()[1]


def build(recs):
    return C.build(recs, QS)[0]


def test_same_doi_collapses():
    a = rec(openalex="W1", doi="10.1/x")
    b = rec(source="arxiv", doi="10.1/x", arxiv="2001.00001", venue="arXiv", type="preprint")
    cs = build([a, b])
    assert len(cs) == 1 and cs[0]["doi"] == "10.1/x" and cs[0]["arxiv"] == "2001.00001"


def test_preprint_plus_published_collapses_keeping_published():
    pre = rec(source="eprint", eprint="2019/123", venue=C.EPRINT_VENUE, type="preprint", year=2019,
              title="A Tiny GIFT Core on FPGA for Constrained Devices.", abstract="preprint text",
              abstract_source="eprint")
    pub = rec(openalex="W2", doi="10.1109/abc", year=2020, venue="IEEE Access")
    cs = build([pre, pub])
    assert len(cs) == 1
    c = cs[0]
    assert c["doi"] == "10.1109/abc" and c["venue"] == "IEEE Access" and c["year"] == 2020
    assert c["eprint"] == "2019/123"
    assert c["abstract_source"] == "eprint"          # P4: no OpenAlex abstract, so ePrint's


def test_same_title_case_and_punctuation_collapses():
    a = rec(openalex="W3", title="Lightweight PRESENT Cores: An FPGA Study", doi="10.1/a")
    b = rec(source="arxiv", arxiv="2101.1", title="lightweight present cores -- an fpga study", venue="arXiv",
            type="preprint", year=2021)
    assert len(build([a, b])) == 1


def test_title_years_far_apart_not_merged_but_listed():
    a = rec(openalex="W4", doi="10.1/a", year=2014)
    b = rec(openalex="W5", doi="10.1/b", year=2018)
    cs = build([a, b])
    assert len(cs) == 2
    nd = C.near_duplicates(cs)
    assert len(nd) == 1 and nd[0]["similarity"] == "same-title"


def test_near_title_listed_not_merged():
    a = rec(openalex="W6", doi="10.1/a", title="Compact Hardware Implementations of the SIMON Block Cipher")
    b = rec(openalex="W7", doi="10.1/b", title="Compact Hardware Implementation of the SIMON Block Ciphers on FPGA")
    cs = build([a, b])
    assert len(cs) == 2
    assert [r["cand_b"] for r in C.near_duplicates(cs)] != []


def test_cand_id_stable_and_order_independent():
    a = rec(openalex="W1", doi="10.1/x")
    b = rec(source="arxiv", arxiv="2001.00001", venue="arXiv", type="preprint", doi="10.1/x")
    c1 = build([a, b])[0]["cand_id"]
    c2 = build([b, a])[0]["cand_id"]
    assert c1 == c2 and c1.startswith("c") and len(c1) == 9


def test_abstract_order_openalex_first():
    a = rec(openalex="W1", doi="10.1/x", abstract="oa text", abstract_source="openalex")
    b = rec(source="arxiv", arxiv="1", doi="10.1/x", abstract="arxiv text", abstract_source="arxiv",
            venue="arXiv", type="preprint")
    assert build([b, a])[0]["abstract_source"] == "openalex"


def test_arxiv_doi_is_not_a_published_version():
    assert C.split_doi("https://doi.org/10.48550/arXiv.2101.00001") == (None, "2101.00001")
    assert C.norm_eprint("https://eprint.iacr.org/2012/48.pdf") == "2012/048"


def test_primitive_type_from_queries():
    assert C.primitive_type("An Ascon core on FPGA hardware", QS) == "ascon"
    assert C.primitive_type("A GIFT block cipher in ASIC hardware", QS) == "block-cipher"
    assert C.primitive_type("Ascon and GIFT cipher hardware on FPGA", QS) == "both"
    assert C.primitive_type("lightweight cryptography on FPGA", QS) == "unknown"


def test_load_records_from_cache(tmp_path):
    raw = tmp_path / "raw"
    (raw / "openalex").mkdir(parents=True)
    w = {"id": "https://openalex.org/W9", "doi": "https://doi.org/10.1/Q", "title": "T one two three",
         "publication_year": 2020, "type": "article", "primary_location": {"source": {"display_name": "J"}},
         "locations": [{"landing_page_url": "https://eprint.iacr.org/2019/007"}],
         "abstract_inverted_index": {"hello": [0], "world": [1]}}
    for q in ("bc-gift", "generic-lwc"):
        (raw / "openalex" / f"{q}-p001.json").write_text(json.dumps({"results": [w]}))
    recs = C.load_records(raw)
    assert len(recs) == 1 and recs[0]["via"] == ["query:bc-gift", "query:generic-lwc"]
    assert recs[0]["doi"] == "10.1/q" and recs[0]["eprint"] == "2019/007" and recs[0]["abstract"] == "hello world"
