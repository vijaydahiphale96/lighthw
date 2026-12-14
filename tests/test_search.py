"""PRD-02 FR-5 (edits E1, E7): query rendering and the local boolean match (no network)."""

from __future__ import annotations

from pathlib import Path

import yaml

from paperc import search

ROOT = Path(__file__).resolve().parents[1]


def q(qid):
    return {x.id: x for x in search.load()[1]}[qid]


def test_rendered_file_matches_renderer():
    _, qs = search.load()
    committed = yaml.safe_load((ROOT / "protocol" / "queries-rendered.yaml").read_text())
    assert committed == {x.id: search.rendered(x) for x in qs}, "run `make queries`"


PHRASED = {"bc-present", "bc-led"}   # edit E8: phrases, which carry the cryptography context


def test_every_cipher_query_needs_a_crypto_and_a_hardware_term():
    doc, qs = search.load()
    for x in qs:
        if x.id in PHRASED:
            assert len(x.groups) == 2 and x.groups[1] == tuple(doc["term_groups"]["hardware"])
            assert all(" " in t or "-" in t for t in x.groups[0])
        elif x.id.startswith("bc-"):
            assert x.groups[1] == tuple(doc["term_groups"]["crypto"])
            assert x.groups[2] == tuple(doc["term_groups"]["hardware"])
    assert len([x for x in qs if x.id.startswith("bc-")]) == 24
    assert "bc-qarma" not in {x.id for x in qs}
    assert search.SOURCES == ("openalex", "arxiv", "eprint")
    assert {x.id for x in qs} >= {"generic-lwbc", "generic-lwc", "ascon"}
    assert all(x.years == (2012, 2026) for x in qs)


def test_render_openalex_and_arxiv():
    assert search.render_openalex(q("ascon")) == \
        '(Ascon) AND (FPGA OR ASIC OR hardware OR VLSI OR "gate equivalent" OR "hardware API")'
    a = search.render_arxiv(q("bc-katan-ktantan"))
    assert a.startswith("(ti:KATAN OR abs:KATAN OR ti:KTANTAN OR abs:KTANTAN) AND (ti:cipher OR abs:cipher")
    assert a.endswith("submittedDate:[201201010000 TO 202612312359]")


def test_local_match():
    present = q("bc-present")
    assert search.local_match(present, "An FPGA implementation of the PRESENT block cipher")
    assert search.local_match(present, "PRESENT-80 on an Artix-7 FPGA")
    assert not search.local_match(present, "We present an FPGA accelerator for image encryption")  # not the phrase
    assert not search.local_match(present, "PRESENT cipher in software on a microcontroller")       # no hardware term
    assert search.local_match(present, "present cipher with low gate-equivalents")                  # hyphen, plural
    simon = q("bc-simon")
    assert not search.local_match(simon, "We present an FPGA accelerator for Simon's algorithm")    # no crypto term
    anu = q("bc-anu")
    assert not search.local_match(anu, "ANU-II cipher on FPGA")       # ANU-II is its own query
    assert search.local_match(q("bc-anu-ii"), "the ANU II cipher on FPGA")
    assert not search.local_match(q("ascon"), "Ascona workshop on hardware")


def test_crossref_terms_are_deduplicated_in_order():
    assert search.render_crossref(q("ascon")) == "Ascon FPGA ASIC hardware VLSI gate equivalent hardware API"
