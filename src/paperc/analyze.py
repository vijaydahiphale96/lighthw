"""PRD-07: Paper C's analysis (FR-1 - FR-6). Replaces Paper A's `analyze` (edit N10), which is
kept as `papera_analyze` only for the copied Paper A tests.

    python -m paperc.analyze [--base DIR] [--out DIR] [--spec FILE] [--no-onepage]

Reads (FR-1, edit N8), all paths under --base (default: the harness):
  extract/rows-verified.jsonl, extract/rows.jsonl, extract/crosscheck.jsonl, extract/secondary-pairs.csv,
  audit/scores.csv, audit/changes.csv, extract/lwc-api.jsonl and lwc-api-check.csv (PRD-04 A5, when present), resynth/results.csv, resynth/rank.json, search/prisma.json,
  screen/included-final.csv, protocol/ciphers.yaml, config/checklist.yaml, config/dataset.yaml
and writes results/tables/*.{csv,tex}, results/figures/*.{pdf,png}, results/checklist.{md,tex}
(checklist.tex also in tables/, edit N9), results/checklist-onepage.pdf, results/macros.tex and
results/claims.yaml. Tool mode, no network. Every output is a pure function of the inputs, so a
rerun is byte-identical (AC-2).

The row rules (FR-4, edit N4) live here, once, and `paperc.compare` uses the same `load()`.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from paperc import metrics

REPO = Path(__file__).resolve().parents[2]

EXCLUDE_FLAGS = ("duplicate", "audit-rejected", "wrong-source")   # PRD-04 edit F10, PRD-05 edit V6, PRD-04 A6
ARCHS = ("round-based", "unrolled", "serialized", "bit-serial", "other")
NOT_REPORTED = "not reported"
OFF_LIST = "other (not on the protocol list)"
VARIANT_NOT_STATED = "variant not stated"
PERIODS = (("before 2012", None, 2011), ("2012-2016", 2012, 2016), ("2017-2021", 2017, 2021),
           ("2022-2026", 2022, 2026))
TREND_PERIODS = tuple(p[0] for p in PERIODS[1:])

# Fields a comparison (T2, T3, T7, F2) reads; N13 counts their unchecked values.
COMPARE_FIELDS = ("area_ge", "luts", "slices", "les", "alms", "fmax_mhz", "throughput_mbps",
                  "throughput_freq_mhz", "latency_cycles", "latency_basis", "block_bits", "power_uw",
                  "power_freq_mhz", "power_type", "node_nm", "device_or_node", "device_family")
OUT_OF_RANGE_FIELD = {"ge-out-of-range": "area_ge"}


class AnalyzeError(Exception):
    """An input problem: printed, exit 2, nothing written."""


# --- inputs ------------------------------------------------------------------------------

def read_jsonl(p: Path) -> list[dict]:
    if not p.exists():
        raise AnalyzeError(f"missing input {p}")
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()]


def read_csv(p: Path) -> list[dict[str, str]]:
    if not p.exists():
        raise AnalyzeError(f"missing input {p}")
    with p.open(newline="") as f:
        return list(csv.DictReader(f))


def read_yaml(p: Path):
    if not p.exists():
        raise AnalyzeError(f"missing input {p}")
    return yaml.safe_load(p.read_text())


# --- cipher names ------------------------------------------------------------------------

def _k(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


class CipherNames:
    """Map a row's cipher to a name on protocol/ciphers.yaml, or None (off the list).

    A name matches its list entry exactly (case and punctuation ignored), or followed by a size
    (PRESENT-80, Midori64, GIFT-128), or as one half of a combined entry (KATAN/KTANTAN, also
    written KATANTAN). Anything else stays off the list: it is never guessed.
    """

    def __init__(self, ciphers_yaml: dict):
        self.names: list[tuple[str, str]] = []
        for c in ciphers_yaml["block_ciphers"]:
            for q in c["name"].split("/"):
                self.names.append((c["name"], _k(q)))
            for q in c.get("query", []):
                self.names.append((c["name"], _k(q)))
        self.names.sort(key=lambda t: -len(t[1]))

    # Spellings the extraction used for a combined list entry, written out (never inferred).
    ALIASES = {"katantan": "KATAN/KTANTAN"}

    def canon(self, cipher: str | None) -> str | None:
        if not cipher:
            return None
        k = _k(cipher)
        if k in self.ALIASES:
            return self.ALIASES[k]
        for name, q in self.names:
            if k == q or re.fullmatch(re.escape(q) + r"\d+", k):
                return name
        return None


# --- rows --------------------------------------------------------------------------------

def flag_set(row: dict) -> list[str]:
    return list(row.get("flags") or [])


# PRD-05's sheet asks area and device each on one line; their `ambiguous` answers cover these fields.
SHEET_LINE_FIELDS = {"area": ("area_ge", "luts", "slices", "les", "alms"),
                     "device": ("device_or_node", "device_family", "node_nm")}


def ambiguous_values(changes: list[dict]) -> set[tuple[str, str]]:
    """(row_id, field) that Vijay answered `ambiguous` in the PRD-05 sheet (audit/changes.csv).
    audit-apply still flags those values `audit-checked`, so the flag alone doesn't say confirmed."""
    out = set()
    for c in changes:
        if c.get("action") != "ambiguous" or not c.get("row_id"):
            continue
        for f in SHEET_LINE_FIELDS.get(c["field"], (c["field"],)):
            out.add((c["row_id"], f))
    return out


def unusable_fields(row: dict, ambiguous: set[tuple[str, str]] = frozenset()) -> dict[str, str]:
    """Edit N4: values that failed their quote check or a range check and that the audit did not
    confirm: no `audit-checked:<field>` flag, or Vijay's answer was `ambiguous`."""
    flags = flag_set(row)
    checked = {f.split(":", 1)[1] for f in flags if f.startswith("audit-checked:")}
    if row.get("verified"):
        checked |= set(row)          # a row checked in full carries Vijay's values
    out: dict[str, str] = {}

    def bad(fld: str, why: str) -> None:
        if fld not in checked or (row["row_id"], fld) in ambiguous:
            out[fld] = why
    for f in flags:
        parts = f.split(":")
        if parts[0] == "quote-fail" and len(parts) >= 2:
            bad(parts[1], "quote-fail")
        elif parts[0] in OUT_OF_RANGE_FIELD:
            bad(OUT_OF_RANGE_FIELD[parts[0]], "out-of-range")
        elif parts[0] == "out-of-range" and len(parts) >= 2:
            bad(parts[1], "out-of-range")
    return out


def period_of(year: int | None) -> str | None:
    if year is None:
        return None
    for label, lo, hi in PERIODS:
        if (lo is None or year >= lo) and year <= hi:
            return label
    return None


@dataclass
class Row:
    raw: dict
    clean: dict                       # raw with unusable values set to None (edit N4)
    row_id: str
    paper_id: str
    year: int | None
    access: str | None
    ptype: str                        # block-cipher | ascon
    cipher: str | None                # canonical list name, 'Ascon', or None (off the list)
    variant: str | None               # Ascon only
    label: str                        # T1 row label
    arch: str
    platform: str | None
    prot: str                         # unprotected (none or not stated) | masked | threshold | other
    prot_stated: bool
    secondary: bool
    verified: bool
    excluded: str | None
    unusable: dict[str, str]
    group: metrics.Group | None = None
    area_unit: str | None = None
    area: float | None = None         # kGE for ASIC; native units for FPGA
    tpa: float | None = None          # throughput per area at fmax (PRD-02 "main")
    bpc: float | None = None          # bits per cycle per area
    energy: float | None = None       # pJ/bit
    power_type: str | None = None
    tput_fmax: float | None = None    # Mbps at fmax (F2)

    @property
    def on_list(self) -> bool:
        return self.cipher is not None

    @property
    def comparable(self) -> bool:
        """Enters T2, T3, T7 and F2 (FR-4, edit N4)."""
        return self.excluded is None and self.on_list and self.platform in ("asic", "fpga") and self.group is not None

    @property
    def where(self) -> str | None:
        return self.group.where if self.group else None


def make_row(r: dict, papers: dict, names: CipherNames, ambiguous: set = frozenset()) -> Row:
    flags = [f.split(":")[0] for f in flag_set(r)]
    excluded = next((f for f in EXCLUDE_FLAGS if f in flags), None)
    un = unusable_fields(r, ambiguous)
    clean = {k: (None if k in un else v) for k, v in r.items()}
    p = papers.get(r["paper_id"], {})
    year = int(p["year"]) if p.get("year") else None
    ptype = r.get("primitive_type") or "block-cipher"
    if ptype == "ascon":
        cipher = "Ascon"
        variant = r.get("variant") or VARIANT_NOT_STATED
        label = f"Ascon: {variant}"
    else:
        cipher, variant = names.canon(r.get("cipher")), None
        label = cipher or OFF_LIST
    prot_raw = r.get("protection")
    row = Row(raw=r, clean=clean, row_id=r["row_id"], paper_id=r["paper_id"], year=year,
              access=p.get("access"), ptype=ptype, cipher=cipher, variant=variant, label=label,
              arch=r.get("architecture") or NOT_REPORTED, platform=r.get("platform"),
              prot="unprotected" if prot_raw in (None, "none") else prot_raw, prot_stated=prot_raw is not None,
              secondary=r.get("provenance_type") == "secondary", verified=bool(r.get("verified")),
              excluded=excluded, unusable=un)
    if row.platform in ("asic", "fpga"):
        g = metrics.group(clean, loose=True)
        a = metrics.area(clean)
        row.group = g
        if a:
            row.area_unit, row.area = a
        row.tpa = metrics.tpa_fmax(clean)
        row.bpc = metrics.bits_per_cycle_per_area(clean)
        row.energy = metrics.energy_per_bit(clean)
        row.power_type = clean.get("power_type")
        row.tput_fmax = metrics.throughput_at_fmax(clean)
    return row


# --- the whole dataset -------------------------------------------------------------------

@dataclass
class Data:
    base: Path
    rows: list[Row]
    papers: dict[str, dict]
    scores: list[dict]
    results: list[dict]
    rank: dict
    prisma: dict
    pairs: list[dict]
    cross: list[dict]
    rows_orig: list[dict]
    checklist: dict
    dataset: dict
    keys: dict[str, str] = field(default_factory=dict)       # paper_id -> BibTeX key
    ambiguous: set = field(default_factory=set)              # (row_id, field) answered ambiguous
    designs: dict[str, dict] = field(default_factory=dict)   # design id -> designs/<id>/design.yaml
    bib: str = ""

    def used(self) -> list[Row]:
        return [r for r in self.rows if r.excluded is None]

    def comparable(self) -> list[Row]:
        return [r for r in self.rows if r.comparable]


def merge_lwc_api(raw: list[dict], base: Path) -> int:
    """PRD-04 amendment A5: `lwc_api_compliant` for Ascon rows from extract/lwc-api.jsonl (quote-checked,
    status ok), minus values Vijay marked `no` in extract/lwc-api-check.csv. The value gets the schema's
    provenance ({quote, page}, or the A2 abstract form) and the flag `a5-lwc-api`. Without the file
    nothing changes."""
    p = base / "extract/lwc-api.jsonl"
    if not p.exists():
        return 0
    rejected = set()
    cp = base / "extract/lwc-api-check.csv"
    if cp.exists():
        rejected = {r["row_id"] for r in read_csv(cp) if (r.get("confirm") or "").strip().lower() == "no"}
    vals = {v["row_id"]: v for v in read_jsonl(p) if v.get("status") == "ok" and v["row_id"] not in rejected}
    n = 0
    for r in raw:
        v = vals.get(r["row_id"])
        if v is None or r.get("lwc_api_compliant") is not None:
            continue
        r["lwc_api_compliant"] = v["lwc_api_compliant"]
        # The schema's own provenance forms (PRD-02 FR-7; A2 for an abstract): the `a5-lwc-api` flag
        # records where the value came from, so the row still validates against schema/row.json.
        prov = ({"quote": v["quote"], "page": None, "from": "abstract"} if v.get("from") == "abstract"
                else {"quote": v["quote"], "page": int(v["page"])})
        r["provenance"] = {**(r.get("provenance") or {}), "lwc_api_compliant": prov}
        r["flags"] = list(r.get("flags") or []) + ["a5-lwc-api"]
        n += 1
    return n


STALE_ROUND2: list[str] = []


def same_value(a, b) -> bool:
    if a is None or b is None:
        return a is None and b is None
    try:
        return abs(float(a) - float(b)) <= 1e-9 * max(abs(float(a)), abs(float(b)), 1.0)
    except (TypeError, ValueError):
        return str(a) == str(b)


def merge_round2(raw: list[dict], base: Path) -> int:
    """PRD-09 edit S17: Vijay's second blind check (audit/round2/changes.csv, written by
    `paperc.humancheck score`). `corrected` sets his value, with audit provenance and the old value kept
    in ai_value (as PRD-05's audit-apply does); `confirmed` marks the value checked; `rejected` marks the
    row audit-rejected. Flags audit2-* record the origin. Without the file nothing changes."""
    STALE_ROUND2.clear()
    by = {r["row_id"]: r for r in raw}
    n = 0
    # round2: the second blind check (S17); round3: the PRINCE paper's unrolled PRESENT/LED values (Dec 18)
    # round4: Vijay's re-read of one row (PRD-09 S23, review round 2 D3)
    files = (("audit2", "round2/changes.csv"), ("audit2", "round2/changes-a7.csv"), ("audit3", "round3/changes.csv"),
             ("audit4", "round4/changes.csv"))
    lines = [(tag, c) for tag, f in files if (base / "audit" / f).exists() for c in read_csv(base / "audit" / f)]
    for tag, c in lines:
        r = by.get(c["row_id"])
        f, act = c["field"], c["action"]
        # PRD-04 A7: a line applies only while the row still holds the value Vijay checked; a row
        # re-extracted since (new row, or the same ID for another implementation) is left alone.
        if r is None or not same_value(r.get(f), json.loads(c["ai_value"] or "null")):
            STALE_ROUND2.append(c["sheet_line"])
            continue
        flags = list(r.get("flags") or [])
        if act == "rejected":
            flags += ["audit-rejected", f"{tag}-rejected"]
        elif act == "confirmed":
            flags += [f"audit-checked:{f}", f"{tag}-checked:{f}"]
        elif act == "corrected":
            ai = dict(r.get("ai_value") or {})
            ai.setdefault(f, r.get(f))
            r["ai_value"] = ai
            r[f] = json.loads(c["new_value"])
            page = int(c["page"]) if (c.get("page") or "").strip().isdigit() else None
            r["provenance"] = {**(r.get("provenance") or {}),
                               f: {"from": "audit", "sheet_line": c["sheet_line"], "page": page, "line": None}}
            flags += [f"audit-checked:{f}", f"{tag}-corrected:{f}"]
        else:
            continue
        r["flags"] = flags
        n += 1
    return n


def merge_wrong_source(raw: list[dict], base: Path) -> int:
    """PRD-04 amendment A6 (PRD-09 S21): rows of a paper whose stored copy is the wrong document are
    flagged `wrong-source` and left out. Without the file nothing changes."""
    p = base / "extract/wrong-source.csv"
    if not p.exists():
        return 0
    bad = {r["paper_id"] for r in read_csv(p)}
    n = 0
    for r in raw:
        if r["paper_id"] in bad:
            r["flags"] = list(r.get("flags") or []) + ["wrong-source"]
            n += 1
    return n


def merge_prov(raw: list[dict], base: Path) -> int:
    """PRD-04 amendment A9: quotes for values the extraction gave without one (extract/prov-ask.jsonl,
    written by `paperc.provask rows`). `ok`: the quote-checked quote becomes the value's provenance (flag
    `a9-prov:<field>`); any other status: the value is set to null and the old one kept in `ai_value`
    (flag `a9-not-stated:<field>`). A line applies only while the row still holds the value that was
    asked about (as A7's rule). Without the file nothing changes."""
    p = base / "extract/prov-ask.jsonl"
    if not p.exists():
        return 0
    by = {r["row_id"]: r for r in raw}
    n = 0
    for v in read_jsonl(p):
        r = by.get(v["row_id"])
        f = v["field"]
        if r is None or r.get(f) != v["value"]:
            continue
        flags = list(r.get("flags") or [])
        if v["status"] == "ok":
            prov = ({"quote": v["quote"], "page": None, "from": "abstract"} if v.get("from") == "abstract"
                    else {"quote": v["quote"], "page": int(v["page"])})
            r["provenance"] = {**(r.get("provenance") or {}), f: prov}
            flags.append(f"a9-prov:{f}")
        else:
            ai = dict(r.get("ai_value") or {})
            ai.setdefault(f, r.get(f))
            r["ai_value"] = ai
            r[f] = None
            flags.append(f"a9-not-stated:{f}")
        r["flags"] = flags
        n += 1
    return n


def load(base: Path = REPO, a9: bool = True) -> Data:
    papers = {p["cand_id"]: p for p in read_csv(base / "screen/included-final.csv")}
    names = CipherNames(read_yaml(base / "protocol/ciphers.yaml"))
    raw = read_jsonl(base / "extract/rows-verified.jsonl")
    merge_lwc_api(raw, base)
    merge_round2(raw, base)
    merge_wrong_source(raw, base)
    if a9:
        merge_prov(raw, base)
    amb = ambiguous_values(read_csv(base / "audit/changes.csv"))
    rows = [make_row(r, papers, names, amb) for r in raw]
    missing = sorted({r.paper_id for r in rows} - set(papers))
    if missing:
        raise AnalyzeError(f"rows of {len(missing)} papers not in screen/included-final.csv: {missing[:5]}")
    designs = {}
    for p in sorted((base / "designs").glob("*/design.yaml")):
        designs[p.parent.name] = yaml.safe_load(p.read_text()) or {}
    keys, bib = {}, ""
    kp, bp = base / "refs/included-keys.csv", base / "refs/included.bib"
    if kp.exists():
        keys = {k["cand_id"]: k["key"] for k in read_csv(kp)}
    if bp.exists():
        bib = bp.read_text()
    return Data(base=base, rows=rows, papers=papers, scores=read_csv(base / "audit/scores.csv"),
                results=read_csv(base / "resynth/results.csv"),
                rank=json.loads((base / "resynth/rank.json").read_text()),
                prisma=json.loads((base / "search/prisma.json").read_text()),
                pairs=read_csv(base / "extract/secondary-pairs.csv"),
                cross=read_jsonl(base / "extract/crosscheck.jsonl"),
                rows_orig=read_jsonl(base / "extract/rows.jsonl"),
                checklist=read_yaml(base / "config/checklist.yaml"),
                dataset=read_yaml(base / "config/dataset.yaml"), keys=keys, bib=bib, ambiguous=amb,
                designs=designs)


# --- design labels (anonymity) -------------------------------------------------------------

def design_labels(data: "Data") -> dict[str, str]:
    """Display label per design id. The authors' own designs (`own: true` in design.yaml) get a
    neutral label (variant, architecture, datapath width), never their `own-...` id, so an anonymous
    submission cites them in the third person like any other design (PRD-06 FR-8, PRD-09 FR-3).
    A corrected copy (`derived_from`) says so; equal labels get ", version 2", ... in id order."""
    out: dict[str, str] = {}
    seen: dict[str, int] = {}
    for did in sorted(data.designs):
        d = data.designs[did]
        if not d.get("own"):
            out[did] = did
            continue
        lab = f"{d.get('variant') or d.get('cipher')} ({d.get('architecture')}, {d.get('datapath_bits')}-bit)"
        if d.get("derived_from"):
            lab += ", corrected copy"
        seen[lab] = seen.get(lab, 0) + 1
        out[did] = lab if seen[lab] == 1 else f"{lab}, version {seen[lab]}"
    return out


def design_source(data: "Data", did: str) -> str:
    """The dataset ID (`paper_id`) of an own design's paper, '' otherwise. Not the BibTeX key: the
    authors' keys carry their surname, and table cells become macro text. PRD-09 cites the paper
    through refs/included-keys.csv; the column stays out of the printed TeX."""
    d = data.designs.get(did, {})
    return (d.get("paper_id") or "") if d.get("own") else ""


def design_label(data: "Data", did: str) -> str:
    return design_labels(data).get(did, did)


# --- small statistics --------------------------------------------------------------------

def median(xs: list[float]) -> float:
    s = sorted(xs)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def kendall_tau_b(x: dict[str, float], y: dict[str, float]) -> float:
    """Kendall's tau-b of two rankings over the same keys (AC-1)."""
    ks = sorted(set(x) & set(y))
    conc = disc = tx = ty = 0
    for i in range(len(ks)):
        for j in range(i + 1, len(ks)):
            dx = x[ks[i]] - x[ks[j]]
            dy = y[ks[i]] - y[ks[j]]
            if dx == 0 and dy == 0:
                continue
            if dx == 0:
                tx += 1
            elif dy == 0:
                ty += 1
            elif (dx > 0) == (dy > 0):
                conc += 1
            else:
                disc += 1
    denom = math.sqrt((conc + disc + tx) * (conc + disc + ty))
    return (conc - disc) / denom if denom else float("nan")


# --- formatting (one string per cell: the CSV, the TeX and the macro carry the same text) --

def num(x: float | None) -> str:
    """Integers for |x| >= 100, else 3 significant digits; '' for missing."""
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return ""
    if x == 0:
        return "0"
    if abs(x) >= 100:
        return str(int(round(x)))
    d = 2 - int(math.floor(math.log10(abs(x))))
    s = f"{x:.{max(d, 0)}f}"
    return s


def pct(k: int, n: int) -> str:
    return f"{100 * k / n:.1f}" if n else ""


def ci(k: int, n: int) -> tuple[str, str]:
    from paperc.stats import wilson
    w = wilson(k, n) if n else None
    return (f"{100 * w[0]:.1f}", f"{100 * w[1]:.1f}") if w else ("", "")


# --- entry point ---------------------------------------------------------------------------

def run(base: Path, out: Path, spec: Path | None, onepage: bool = True) -> dict[str, bytes]:
    from paperc import analysis_c_figures as F, analysis_c_tables as T, checklist as CL, macros as M  # noqa: PLC0415
    data = load(base)
    tables = T.build_all(data)
    files: dict[str, bytes] = {}
    for name, tab in tables.items():
        files[f"tables/{name}.csv"] = tab.csv_bytes()
        files[f"tables/{name}.tex"] = tab.tex_bytes()
    files.update(F.build_all(data, tables))
    cl_md, cl_tex = CL.build(data, tables)
    files["checklist.md"] = cl_md
    files["checklist.tex"] = cl_tex
    files["tables/checklist.tex"] = cl_tex
    if onepage:
        files["checklist-onepage.pdf"] = CL.onepage_pdf(data, tables, out.parent / "build" / "checklist")
    macros_tex, values = M.build(data, tables)
    bad = M.check_tables(files, values)
    if bad:
        raise AnalyzeError("AC-6: table cells without a macro:\n  " + "\n  ".join(bad[:20]))
    files["macros.tex"] = macros_tex
    files["claims.yaml"] = M.claims(values, spec)
    return files


def write(out: Path, files: dict[str, bytes]) -> None:
    for sub in ("tables", "figures"):
        d = out / sub
        if d.is_dir():
            for f in sorted(d.iterdir()):
                if f.is_file():
                    f.unlink()
    for rel, data in sorted(files.items()):
        p = out / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="paperc.analyze", description=__doc__.split("\n")[0])
    ap.add_argument("--base", type=Path, default=REPO)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--spec", type=Path, default=Path("/paper/claims/spec.yaml"))
    ap.add_argument("--no-onepage", action="store_true")
    a = ap.parse_args(argv)
    out = a.out or a.base / "results"
    try:
        files = run(a.base, out, a.spec if a.spec.exists() else None, onepage=not a.no_onepage)
    except AnalyzeError as e:
        print(f"analyze: {e}", file=sys.stderr)
        return 2
    write(out, files)
    print(f"analyze: {len(files)} files -> {out}")
    return 0


if __name__ == "__main__":
    # Run through the package module, so AnalyzeError is the class the table code raises.
    from paperc.analyze import main as _main
    sys.exit(_main())
