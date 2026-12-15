"""PRD-02 AC-1: schema/row.json accepts the valid fixtures and rejects the invalid ones."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from paperc import schema

FIX = Path(__file__).parent / "fixtures" / "rows"
VALID = sorted((FIX / "valid").glob("*.json"))
INVALID = sorted((FIX / "invalid").glob("*.json"))


@pytest.fixture(scope="module")
def v():
    return schema.validator()


def load(name: str) -> dict:
    return json.loads((FIX / name).read_text())


def test_committed_schema_matches_generator():
    assert schema.SCHEMA_PATH.read_text() == schema.dumps(schema.build()), "run `make schema`"


def test_fixture_set_is_the_one_ac1_names():
    assert [p.stem for p in VALID] == ["ascon-aead128", "asic-present", "bookkeeping", "fpga-simon", "masked-present-ti"]
    assert [p.stem for p in INVALID] == ["missing-quote", "unknown-architecture", "zero-not-null"]


@pytest.mark.parametrize("path", VALID, ids=lambda p: p.stem)
def test_valid_fixture_validates(v, path):
    assert schema.errors(json.loads(path.read_text()), v) == []


def test_fixtures_cover_ac1(v):
    asic, fpga = load("valid/asic-present.json"), load("valid/fpga-simon.json")
    masked, ascon = load("valid/masked-present-ti.json"), load("valid/ascon-aead128.json")
    book = load("valid/bookkeeping.json")
    assert asic["platform"] == "asic" and fpga["platform"] == "fpga"
    assert masked["protection"] in ("masked", "threshold")
    assert ascon["variant"] == "Ascon-AEAD128" and ascon["message_bytes"] is not None
    assert set(schema.BOOKKEEPING) <= set(book)


@pytest.mark.parametrize("path,expect", [
    ("invalid/missing-quote.json", "provenance: 'area_ge' is a required property"),
    ("invalid/zero-not-null.json", "luts: 0 is less than the minimum of 1"),
    ("invalid/unknown-architecture.json", "architecture: 'pipelined' is not one of"),
], ids=["missing-quote", "zero-not-null", "unknown-architecture"])
def test_invalid_fixture_rejected_for_its_reason(v, path, expect):
    errs = schema.errors(load(path), v)
    assert errs, "fixture should be rejected"
    assert any(expect in e for e in errs), errs


# Further negatives, each a one-field change to a valid fixture.
def mutate(name, **changes):
    r = copy.deepcopy(load(name))
    for k, val in changes.items():
        if val is KeyError:
            r.pop(k)
        else:
            r[k] = val
    return r


@pytest.mark.parametrize("row", [
    mutate("valid/asic-present.json", unknown_field=1),                        # unknown field
    mutate("valid/asic-present.json", area_ge=KeyError),                        # core field absent, not null
    mutate("valid/asic-present.json", area_ge=0),                               # 0 for area
    mutate("valid/asic-present.json", power_uw=0),                              # 0 for power
    mutate("valid/asic-present.json", variant="Ascon-128",
           provenance={**load("valid/asic-present.json")["provenance"], "variant": {"quote": "x", "page": 1}}),
    mutate("valid/asic-present.json", function="aead"),                         # Ascon function on a block cipher
    mutate("valid/asic-present.json", luts=10,
           provenance={**load("valid/asic-present.json")["provenance"], "luts": {"quote": "10", "page": 7}}),
    mutate("valid/asic-present.json", page=0),                                  # pages are 1-based
    mutate("valid/asic-present.json", provenance_type="secondary"),            # secondary without its papers
    mutate("valid/asic-present.json", secondary_of="T0009"),                   # primary naming an original
    mutate("valid/asic-present.json", provenance={**load("valid/asic-present.json")["provenance"],
                                                  "area_ge": {"quote": "", "page": 7}}),   # empty quote
    mutate("valid/asic-present.json", provenance={**load("valid/asic-present.json")["provenance"],
                                                  "bogus": {"quote": "x", "page": 7}}),    # quote for no field
    mutate("valid/ascon-aead128.json", cipher="Ascon"),                         # Ascon rows use cipher "ascon"
    mutate("valid/ascon-aead128.json", function="enc+dec"),                     # block-cipher function on Ascon
    mutate("valid/ascon-aead128.json", function="hash+aead"),                   # tokens out of order
    mutate("valid/ascon-aead128.json", variant="Ascon-AEAD256"),                # no such variant
    mutate("valid/ascon-aead128.json", latency_basis="per-round"),
    mutate("valid/fpga-simon.json", speed_grade_reported="yes"),
], ids=lambda r: "")
def test_other_bad_rows_rejected(v, row):
    assert schema.errors(row, v)


def test_absences_need_no_quote_but_values_do(v):
    r = load("valid/fpga-simon.json")
    assert r["constraints_reported"] is False and "constraints_reported" not in r["provenance"]
    r2 = copy.deepcopy(r)
    r2["constraints_reported"] = True
    assert any("constraints_reported" in e for e in schema.errors(r2, v))
    r3 = copy.deepcopy(load("valid/masked-present-ti.json"))
    del r3["provenance"]["protection"]
    assert schema.errors(r3, v)


def test_zero_allowed_where_it_is_a_value(v):
    r = load("valid/ascon-aead128.json")
    assert r["brams"] == 0 and schema.errors(r, v) == []
    r["message_bytes"] = 0
    r["provenance"]["message_bytes"] = {"quote": "empty message", "page": 11}
    assert schema.errors(r, v) == []


def test_multi_function_and_variant_ascon_row(v):
    r = load("valid/ascon-aead128.json")
    r["function"], r["variant"] = "aead+hash+xof", "Ascon-AEAD128+Ascon-Hash256+Ascon-XOF128"
    assert schema.errors(r, v) == []


# Amendment A2 (PRD-04 edit F4): a value stated only in an abstract has page null and from "abstract".
def _prov(**entry):
    base = load("valid/asic-present.json")
    return mutate("valid/asic-present.json", provenance={**base["provenance"], "area_ge": entry})


def test_abstract_provenance_allowed(v):
    assert not schema.errors(_prov(quote="occupies only 1,570 GE", page=None, **{"from": "abstract"}), v)


@pytest.mark.parametrize("entry", [
    {"quote": "x", "page": None},                              # null page without from: abstract
    {"quote": "x", "page": 3, "from": "abstract"},             # a PDF page and from: abstract
    {"quote": "x", "page": None, "from": "figure"},            # only "abstract" is allowed
])
def test_abstract_provenance_rules(v, entry):
    assert schema.errors(_prov(**entry), v)


# Amendment A4 (PRD-05 edit V6): a value set from the audit sheet has from "audit" and no quote.
def test_audit_provenance_allowed(v):
    assert not schema.errors(_prov(**{"from": "audit", "sheet_line": "L0001", "page": 3, "line": 12}), v)
    assert not schema.errors(_prov(**{"from": "audit", "sheet_line": "L0001", "page": None, "line": None}), v)


@pytest.mark.parametrize("entry", [
    {"from": "audit", "page": 3, "line": 12},                                # no sheet line
    {"from": "audit", "sheet_line": "L1", "page": 3, "line": 1, "quote": "x"},  # audit has no quote
    {"quote": "x", "page": 3, "from": "audit"},                              # quote entry cannot say audit
])
def test_audit_provenance_rules(v, entry):
    assert schema.errors(_prov(**entry), v)

