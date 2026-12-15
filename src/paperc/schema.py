"""PRD-02 FR-7/FR-8 (edit E4): the JSON Schema for one implementation row.

    python -m paperc.schema write [--out F]  regenerate schema/row.json (`make schema` writes it
                                             to build/ in tool mode and copies it in)
    python -m paperc.schema check FILE...    validate rows (.json, or .jsonl one row per line)

`schema/row.json` is generated from the field lists below, so the rules are written once;
`tests/test_schema.py` fails if the committed file and this module disagree. PRD-04 validates
every extracted row with `validate()`, PRD-10's pull-request check with the committed file.

Rules (PRD-02 FR-7, FR-8 and edit E4, Dec 13):
- one row per reported implementation; every core field is present, `null` when missing;
- values stay flat; `provenance` maps a field name to `{quote, page}`; every filled design,
  platform, result or reporting value needs a non-empty quote (absences need none: a
  `*_reported` value of false, `protection: none`, `key_schedule: none`);
- 0 is rejected where it can only mean "missing" (it must be `null`); 0 is allowed only for
  `ffs`, `brams` and `message_bytes`;
- `page` is the 1-based page of the PDF file, not the printed page number;
- unknown fields and unknown enum values are rejected.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = ROOT / "schema" / "row.json"
SCHEMA_ID = "https://paperc.invalid/schema/row.json"  # placeholder id; the release sets the URL

ARCHITECTURES = ["unrolled", "round-based", "serialized", "bit-serial", "other"]
KEY_SCHEDULES = ["on-the-fly", "precomputed", "none"]
PROTECTIONS = ["none", "masked", "threshold", "other"]
STAGES = ["synthesis", "post-place-and-route", "silicon"]
FUNCTION_TOKENS = ["enc", "dec", "aead", "hash", "xof", "cxof", "permutation"]
ASCON_VARIANTS = [
    # CAESAR and NIST LWC round versions
    "Ascon-128", "Ascon-128a", "Ascon-80pq", "Ascon-Hash", "Ascon-Hasha", "Ascon-Xof", "Ascon-Xofa",
    # NIST SP 800-232
    "Ascon-AEAD128", "Ascon-Hash256", "Ascon-XOF128", "Ascon-CXOF128",
    # the bare permutation
    "permutation",
]


def _ordered_plus_regex(tokens: list[str]) -> str:
    # ^(t1)?(+t2)?...: an ordered, non-empty, '+'-joined subset
    alts = []
    n = len(tokens)
    # Each match is: first token i, then any ordered subset of tokens after i.
    for i in range(n):
        rest = "".join(f"(?:\\+{re.escape(t)})?" for t in tokens[i + 1:])
        alts.append(re.escape(tokens[i]) + rest)
    return "^(?:" + "|".join(alts) + ")$"


BLOCK_FUNCTION = _ordered_plus_regex(["enc", "dec"])
ASCON_FUNCTION = _ordered_plus_regex(["aead", "hash", "xof", "cxof", "permutation"])
ANY_FUNCTION = _ordered_plus_regex(FUNCTION_TOKENS)
ASCON_VARIANT = _ordered_plus_regex(ASCON_VARIANTS)


def nullable(schema: dict) -> dict:
    t = schema["type"]
    out = dict(schema)
    out["type"] = [t, "null"] if isinstance(t, str) else [*t, "null"]
    if "enum" in out:
        out["enum"] = [*out["enum"], None]
    return out


POS_NUM = {"type": "number", "exclusiveMinimum": 0}
POS_INT = {"type": "integer", "minimum": 1}
NONNEG_INT = {"type": "integer", "minimum": 0}
TEXT = {"type": "string", "minLength": 1}
FLAG = {"type": "boolean"}

# Extracted fields: (name, schema before nulling, needs a quote when filled?).
# A quote is needed for every filled value except absences (see quote_rule below).
DESIGN = {
    "cipher": TEXT,
    "variant": {"type": "string", "pattern": ASCON_VARIANT},
    "block_bits": POS_INT,
    "key_bits": POS_INT,
    "function": {"type": "string", "pattern": ANY_FUNCTION},
    "architecture": {"type": "string", "enum": ARCHITECTURES},
    "datapath_bits": POS_INT,
    "rounds_per_cycle": POS_NUM,
    "key_schedule": {"type": "string", "enum": KEY_SCHEDULES},
    "protection": {"type": "string", "enum": PROTECTIONS},
}
PLATFORM = {
    "device_or_node": TEXT,
    "device_family": TEXT,
    "node_nm": POS_NUM,
    "cell_library": TEXT,
    "tool": TEXT,
    "tool_version": TEXT,
    "result_stage": {"type": "string", "enum": STAGES},
}
RESULTS = {
    "area_ge": POS_NUM,
    "luts": POS_INT,
    "ffs": NONNEG_INT,
    "slices": POS_INT,
    "les": POS_INT,
    "alms": POS_INT,
    "brams": {"type": "number", "minimum": 0},
    "fmax_mhz": POS_NUM,
    "freq_reported_mhz": POS_NUM,
    "latency_cycles": POS_NUM,
    "latency_basis": {"type": "string", "enum": ["block", "message"]},
    "throughput_mbps": POS_NUM,
    "throughput_freq_mhz": POS_NUM,
    "message_bytes": NONNEG_INT,
    "power_uw": POS_NUM,
    "power_type": {"type": "string", "enum": ["total", "dynamic"]},
    "power_freq_mhz": POS_NUM,
    "energy_per_bit_pj": POS_NUM,
}
REPORTING = {
    "speed_grade_reported": FLAG,
    "constraints_reported": FLAG,
    "test_vectors_reported": FLAG,
    "code_url": {"type": "string", "pattern": "^https?://\\S+$"},
    "lwc_api_compliant": FLAG,
}
EXTRACTED = {**DESIGN, **PLATFORM, **RESULTS, **REPORTING}

# Values that record an absence, so there is no text to quote.
ABSENCE = {
    "speed_grade_reported": False,
    "constraints_reported": False,
    "test_vectors_reported": False,
    "protection": "none",
    "key_schedule": "none",
}

IDENTITY = {
    "row_id": {"type": "string", "pattern": "^\\S+-r[0-9]{2,}$"},
    "paper_id": {"type": "string", "pattern": "^\\S+$"},
    "table_or_figure": nullable(TEXT),
    "page": nullable(POS_INT),
}

BOOKKEEPING = {
    "status": {"type": "string", "enum": ["ok", "quote-fail", "flagged"]},
    "flags": {"type": "array", "items": TEXT, "uniqueItems": True},
    "note": nullable(TEXT),
    "duplicates": {"type": "array", "items": TEXT, "uniqueItems": True},
    "verified": FLAG,
    "ai_value": {"type": "object", "propertyNames": {"enum": sorted(EXTRACTED)}},
    "source": {"type": "string", "enum": ["extracted", "contributed"]},
}

# Amendment A2 (PRD-04 edit F4, Vijay, in chat, Dec 14): a value stated only in the abstract of a
# paper with no free copy has no PDF page: its provenance is {quote, page: null, from: "abstract"}.
# A value from the PDF keeps a 1-based page and no `from`.
QUOTED_ENTRY = {
    "type": "object",
    "additionalProperties": False,
    "required": ["quote", "page"],
    "properties": {"quote": TEXT, "page": nullable(POS_INT), "from": {"const": "abstract"}},
    "if": {"properties": {"page": {"type": "null"}}},
    "then": {"required": ["from"]},
    "else": {"not": {"required": ["from"]}},
}

# Amendment A4 (PRD-05 edit V6, Vijay, in chat, Dec 15): a value set from Vijay's blind verification
# sheet by `audit-apply` has no verbatim quote. Its provenance is {from: "audit", sheet_line, page,
# line}: the sheet line it came from and the locator shown there (page null for an abstract row,
# line null when the sheet gave none). The AI's value is kept in `ai_value` (field -> value, as
# frozen in protocol-v1); its provenance stays in rows.jsonl and audit/changes.csv.
AUDIT_ENTRY = {
    "type": "object",
    "additionalProperties": False,
    "required": ["from", "sheet_line", "page", "line"],
    "properties": {"from": {"const": "audit"}, "sheet_line": TEXT,
                   "page": nullable(POS_INT), "line": nullable(POS_INT)},
}

PROVENANCE_ENTRY = {"oneOf": [QUOTED_ENTRY, AUDIT_ENTRY]}


def quote_rule(field: str) -> dict:
    """If `field` holds a value (not null, not an absence), provenance must have its quote."""
    filled: dict = {"not": {"type": "null"}}
    if field in ABSENCE:
        filled = {"allOf": [filled, {"not": {"const": ABSENCE[field]}}]}
    return {
        "if": {"required": [field], "properties": {field: filled}},
        "then": {"required": ["provenance"], "properties": {"provenance": {"required": [field]}}},
    }


def build() -> dict:
    props: dict = {}
    props.update(IDENTITY)
    props["primitive_type"] = {"type": "string", "enum": ["block-cipher", "ascon"]}
    props["platform"] = {"type": "string", "enum": ["asic", "fpga"]}
    for name, sch in EXTRACTED.items():
        props[name] = nullable(sch)
    props["provenance"] = {
        "type": "object",
        "propertyNames": {"enum": sorted(EXTRACTED)},
        "additionalProperties": PROVENANCE_ENTRY,
    }
    props["provenance_type"] = {"type": "string", "enum": ["primary", "secondary"]}
    props["secondary_of"] = nullable(TEXT)
    props["quoted_in"] = nullable(TEXT)
    props.update(BOOKKEEPING)

    required = [*IDENTITY, "primitive_type", "platform", *EXTRACTED,
                "provenance", "provenance_type", "secondary_of", "quoted_in"]

    rules = [quote_rule(f) for f in EXTRACTED]
    rules += [
        # Ascon rows: cipher is "ascon", Ascon function tokens.
        {"if": {"properties": {"primitive_type": {"const": "ascon"}}},
         "then": {"properties": {"cipher": {"const": "ascon"},
                                 "function": {"type": ["string", "null"], "pattern": ASCON_FUNCTION}}},
         # Block-cipher rows: no Ascon-only fields, enc/dec functions only.
         "else": {"properties": {"cipher": {"not": {"const": "ascon"}},
                                 "variant": {"type": "null"},
                                 "message_bytes": {"type": "null"},
                                 "lwc_api_compliant": {"type": "null"},
                                 "function": {"type": ["string", "null"], "pattern": BLOCK_FUNCTION}}}},
        # ASIC rows have no FPGA resources.
        {"if": {"properties": {"platform": {"const": "asic"}}},
         "then": {"properties": {k: {"type": "null"} for k in ("luts", "slices", "les", "alms", "brams")}}},
        # Secondary rows name the original paper and the paper that repeats it; primary rows don't.
        {"if": {"properties": {"provenance_type": {"const": "secondary"}}},
         "then": {"properties": {"secondary_of": TEXT, "quoted_in": TEXT}},
         "else": {"properties": {"secondary_of": {"type": "null"}, "quoted_in": {"type": "null"}}}},
    ]
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": SCHEMA_ID,
        "title": "Paper C implementation row (PRD-02 FR-7)",
        "description": "One reported hardware implementation of a lightweight block cipher or an Ascon "
                       "variant. Missing values are null, never 0. Every filled value carries a verbatim "
                       "quote and its 1-based PDF page in `provenance`. Generated by paperc.schema.",
        "type": "object",
        "additionalProperties": False,
        "required": required,
        "properties": props,
        "allOf": rules,
    }


def dumps(schema: dict) -> str:
    return json.dumps(schema, indent=2, ensure_ascii=False) + "\n"


def validator(schema: dict | None = None):
    from jsonschema import Draft202012Validator
    s = schema or json.loads(SCHEMA_PATH.read_text())
    Draft202012Validator.check_schema(s)
    return Draft202012Validator(s)


def errors(row: dict, v=None) -> list[str]:
    v = v or validator()
    return sorted(f"{'/'.join(map(str, e.absolute_path)) or '<row>'}: {e.message}" for e in v.iter_errors(row))


def _rows(path: Path):
    if path.suffix == ".jsonl":
        for i, line in enumerate(path.read_text().splitlines(), 1):
            if line.strip():
                yield f"{path}:{i}", json.loads(line)
    else:
        yield str(path), json.loads(path.read_text())


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="paperc.schema")
    sub = ap.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("write")
    w.add_argument("--out", type=Path, default=SCHEMA_PATH)
    c = sub.add_parser("check")
    c.add_argument("files", nargs="+", type=Path)
    a = ap.parse_args(argv)
    if a.cmd == "write":
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(dumps(build()))
        print(f"wrote {a.out}")
        return 0
    v = validator()
    bad = 0
    for f in a.files:
        for where, row in _rows(f):
            errs = errors(row, v)
            bad += bool(errs)
            for e in errs:
                print(f"{where}: {e}")
    print("OK" if not bad else f"{bad} invalid row(s)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
