"""PRD-04 FR-7 (edit F7) and FR-8: the quote check and the schema and consistency checks.

Quote check, per filled field in a row's `provenance`:
  1. the quote must be on its stated page: the page text from `sources/text/<paper>/<page>.txt`
     (`pdftotext -layout`) or `<page>.plain.txt` (no `-layout`, which keeps two-column sentences
     together), whitespace- and hyphenation-normalized; numbers are never changed by the
     normalization, so they must match exactly. `page: null, from: abstract` quotes are checked
     against the stored abstract (amendment A2). The paper is `quoted_in` for secondary rows.
  2. for numeric fields, the value must appear in the quote: one of the quote's numbers (thousands
     separators allowed) times a fixed scale factor of the same quantity (edit F7: kGE to GE; mW, nW or
     W to µW; GHz, kHz or Hz to MHz; Gbps, kbps or bps to Mbps; nJ or fJ to pJ; µm to nm). A factor
     other than 1 counts only if its unit is written in the quote or on the same page. A value
     calculated from two or more numbers fails. Categorical and text fields: step 1 only.
  Reasons: `wrong-page` (the quote is on another page), `quote-not-in-text` (on no page),
  `value-not-in-quote`, `no-page-text`.

Consistency (FR-8): schema validation, recomputed vs reported throughput (PRD-02 FR-10/FR-11, 10%),
FPGA rows with no device family, ASIC rows with no node, values outside plausible unit ranges.

Status: `quote-fail` if any quote fails; else `flagged` if any check flag is set; else `ok`.
Informational flags (`secondary`, `abstract-only`, `duplicate`, `no-text-layer`) are listed in
`flags` but do not change the status by themselves.
"""

from __future__ import annotations

import math
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

from paperc import metrics, schema

ROOT = Path(__file__).resolve().parents[2]
TEXT = ROOT / "sources" / "text"
ABSTRACTS = ROOT / "search" / "abstracts"

INFO_FLAGS = {"secondary", "abstract-only", "duplicate", "no-text-layer", "audit-corrected"}
# PRD-05 FR-6 (edit V6): `audit-checked:<field>` records a value Vijay checked; informational too.
INFO_PREFIXES = ("audit-checked:",)

NUMERIC = {k for k, v in {**schema.DESIGN, **schema.PLATFORM, **schema.RESULTS}.items()
           if v.get("type") in ("number", "integer")}

# Field -> {factor: unit regex}. Factor 1 needs no unit.
_K = r"(?<![a-z])"
SCALES: dict[str, dict[float, str]] = {
    "area_ge": {1000.0: r"\bk\s*-?\s*ge\b|\bkges?\b"},
    "power_uw": {1000.0: r"\bmw\b", 0.001: r"\bnw\b", 1e6: _K + r"w\b"},
    "energy_per_bit_pj": {1000.0: r"\bnj\b", 0.001: r"\bfj\b"},
    "node_nm": {1000.0: r"[µμu]m\b"},
}
for _f in ("fmax_mhz", "freq_reported_mhz", "throughput_freq_mhz", "power_freq_mhz"):
    SCALES[_f] = {1000.0: r"\bghz\b", 0.001: r"\bkhz\b", 1e-6: _K + r"hz\b"}
SCALES["throughput_mbps"] = {1000.0: r"\bgb(it)?/?p?s\b|\bgbps\b", 0.001: r"\bkb(it)?/?p?s\b|\bkbps\b",
                             1e-6: _K + r"b(it)?/?p?s\b|\bbps\b"}


# ----------------------------------------------------------------------------- normalization

def normalize(s: str) -> str:
    """NFKC (ligatures, µ), typographic dashes and quotes to ASCII, hyphenation at line ends joined,
    every whitespace run to one space. Digits are never touched."""
    s = unicodedata.normalize("NFKC", s or "")
    s = s.replace("−", "-").replace("–", "-").replace("—", "-").replace("­", "")
    s = s.replace("‘", "'").replace("’", "'").replace("“", '"').replace("”", '"')
    s = re.sub(r"([A-Za-z])-[ \t]*\n[ \t]*([a-z])", r"\1\2", s)
    return " ".join(s.split())


def loose(s: str, keep_hyphen: bool = False) -> str:
    """normalize() in a space-free form (pdftotext -layout can split or join table cells). A hyphen right
    after a letter and before a break or the end is a line-end hyphenation: dropped with the break
    ("Transport- Triggered" -> "TransportTriggered", as pdftotext without -layout writes it), or, with
    keep_hyphen, kept while the break goes ("Side- Channel" -> "Side-Channel"). A hyphen after a digit
    is never touched, so numbers and ranges stay as written."""
    s = re.sub(r"(?<=[A-Za-z])-(?:\s+|$)", "-" if keep_hyphen else "", normalize(s))
    return s.replace(" ", "")


@lru_cache(maxsize=4096)
def page_text(paper: str, page: int, text_dir: str = str(TEXT)) -> tuple[str, ...] | None:
    d = Path(text_dir) / paper
    out = []
    for name in (f"{page}.txt", f"{page}.plain.txt"):
        p = d / name
        if p.exists():
            out.append(p.read_text())
    return tuple(out) or None


def pages_of(paper: str, text_dir: str = str(TEXT)) -> list[int]:
    d = Path(text_dir) / paper
    return sorted(int(p.name.split(".")[0]) for p in d.glob("*.txt") if p.name.split(".")[0].isdigit()) \
        if d.exists() else []


def on_text(quote: str, texts) -> bool:
    """The quote is in one of the texts, with the same normalization applied to both sides."""
    q, qa, qb = normalize(quote), loose(quote), loose(quote, True)
    if not qa:
        return False
    for t in texts:
        if q in normalize(t) or qa in loose(t) or qb in loose(t, True):
            return True
    return False


# ----------------------------------------------------------------------------- numbers

GROUPED = re.compile(r"(?<![\d.,])\d{1,3}(?:[,\u2009\u202f ]\d{3})+(?:\.\d+)?(?!\d)")


def numbers_in(quote: str) -> list[float]:
    """Every number in the quote: as written, with thousands separators (",", thin or plain space)
    joined, and a decimal comma ("1,5 mW") read as a point. Extra readings only add candidates."""
    q = unicodedata.normalize("NFKC", quote)
    out = [float(m.group(0)) for m in re.finditer(r"\d+(?:\.\d+)?", q)]
    out += [float(re.sub(r"[,\u2009\u202f ]", "", m.group(0))) for m in GROUPED.finditer(q)]
    out += [float(f"{m.group(1)}.{m.group(2)}") for m in re.finditer(r"(?<![\d,])(\d+),(\d{1,2})(?![\d,])", q)]
    # a small whole number written as a word ("one round per clock cycle") is formatting, not a calculation
    out += [float(WORDS[w]) for w in re.findall(r"[a-z]+", q.lower()) if w in WORDS]
    return out


WORDS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve "
                                    "thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split())}


def same(a: float, b: float) -> bool:
    return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12)


def value_in_quote(field: str, value, quote: str, page_texts=()) -> tuple[bool, str]:
    """(ok, how). `how` names the factor used, and whether its unit came from the quote or the page."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return True, "not numeric"
    nums = numbers_in(quote)
    if any(same(n, value) for n in nums):
        return True, "as written"
    ql = normalize(quote).lower()
    pl = " ".join(normalize(t).lower() for t in page_texts)
    for factor, unit in SCALES.get(field, {}).items():
        if any(same(n * factor, value) for n in nums):
            if re.search(unit, ql):
                return True, f"x{factor:g}, unit in quote"
            if pl and re.search(unit, pl):
                return True, f"x{factor:g}, unit on page"
    return False, "value-not-in-quote"


# ----------------------------------------------------------------------------- quote check

def abstract_text(paper: str, abstracts: Path = ABSTRACTS) -> str | None:
    p = abstracts / f"{paper}.txt"
    return p.read_text() if p.exists() else None


def check_quotes(row: dict, text_dir: Path = TEXT, abstracts: Path = ABSTRACTS) -> list[dict]:
    """One result per provenance entry: {field, ok, reason, detail}."""
    paper = row.get("quoted_in") or row["paper_id"]
    out = []
    for field, prov in sorted((row.get("provenance") or {}).items()):
        if prov.get("from") == "audit":   # amendment A4: set by Vijay from the audit sheet, no quote
            out.append({"field": field, "ok": True, "reason": "", "detail": "audit"})
            continue
        quote, page = prov.get("quote") or "", prov.get("page")
        if prov.get("from") == "abstract":
            ab = abstract_text(row["paper_id"], abstracts)
            texts = (ab,) if ab else None
        else:
            texts = page_text(paper, page, str(text_dir)) if page else None
        if texts is None:
            out.append({"field": field, "ok": False, "reason": "no-page-text", "detail": f"{paper} p{page}"})
            continue
        if not on_text(quote, texts):
            other = None
            if prov.get("from") != "abstract":
                for pg in pages_of(paper, str(text_dir)):
                    if pg != page and on_text(quote, page_text(paper, pg, str(text_dir)) or ()):
                        other = pg
                        break
            out.append({"field": field, "ok": False, "reason": "wrong-page" if other else "quote-not-in-text",
                        "detail": f"found on page {other}" if other else ""})
            continue
        if field in NUMERIC:
            ok, how = value_in_quote(field, row.get(field), quote, texts)
            out.append({"field": field, "ok": ok, "reason": "" if ok else "value-not-in-quote",
                        "detail": how if ok else f"{row.get(field)!r} not in {quote!r}"})
        else:
            out.append({"field": field, "ok": True, "reason": "", "detail": "quote on page"})
    return out


# ----------------------------------------------------------------------------- consistency (FR-8)

GE_MIN, GE_MAX = 300, 100_000
RANGES = {  # plausible bounds; outside -> flagged for the audit, never changed
    "area_ge": (GE_MIN, GE_MAX),
    "fmax_mhz": (0.001, 3000), "freq_reported_mhz": (0.001, 3000), "throughput_freq_mhz": (0.0001, 3000),
    "power_freq_mhz": (0.0001, 3000), "throughput_mbps": (1e-5, 1e6), "luts": (1, 2_000_000),
    "slices": (1, 500_000), "node_nm": (3, 1000), "power_uw": (1e-3, 1e7), "energy_per_bit_pj": (1e-3, 1e6),
}


def consistency(row: dict, v=None) -> list[str]:
    flags = []
    if schema.errors(row, v):
        flags.append("schema-invalid")
        return flags
    gap = metrics.recompute_gap(row)
    if gap is not None and gap > metrics.RECOMPUTE_TOL:
        flags.append("throughput-mismatch")
    if row.get("platform") == "fpga" and metrics.fpga_family(row.get("device_or_node"), row.get("device_family")) is None:
        flags.append("no-device-family")
    if row.get("platform") == "asic" and row.get("node_nm") is None:
        flags.append("no-node")
    for f, (lo, hi) in RANGES.items():
        x = row.get(f)
        if isinstance(x, (int, float)) and not isinstance(x, bool) and not (lo <= x <= hi):
            flags.append("ge-out-of-range" if f == "area_ge" else f"out-of-range:{f}")
    return flags


def apply(row: dict, extra_flags=(), v=None, text_dir: Path = TEXT, abstracts: Path = ABSTRACTS) -> dict:
    """The row with `status` and `flags` set from the quote check, FR-8 and any extra flags."""
    qs = check_quotes(row, text_dir, abstracts)
    flags = [f"quote-fail:{q['field']}:{q['reason']}" for q in qs if not q["ok"]]
    flags += consistency({**row, "status": "ok", "flags": []}, v)
    flags += list(extra_flags)
    flags = list(dict.fromkeys(flags))
    if any(f.startswith("quote-fail:") for f in flags):
        status = "quote-fail"
    elif any(f not in INFO_FLAGS and not f.startswith(INFO_PREFIXES) for f in flags):
        status = "flagged"
    else:
        status = "ok"
    return {**row, "status": status, "flags": flags}
