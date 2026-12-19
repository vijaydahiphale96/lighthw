"""PRD-05: blind verification of the extracted rows.

Commands (`python -m paperc.audit <cmd>`):
  sheet   FR-1, FR-2: draw the sample from `config/audit.yaml` (fixed seed) and write the blind
          `audit/sheet.csv`, the draw `audit/plan.json` (row ids and counts, no values) and the
          answer key `audit/key.json` (AI values; git-ignored; never opened before gate C3).
  check   AC-1: the sheet holds no AI value and its answer columns are empty (prints counts only).
  score   FR-5: per-field exact match and Cohen's kappa, Wilson intervals, which model Vijay sided
          with, missed implementations, outliers -> `audit/scores.csv`. Refuses before C3.
  apply   FR-6: Vijay's values into `extract/rows-verified.jsonl` (amendment A4 provenance), with the
          change log `audit/changes.csv`. Refuses before C3. `--check` tests AC-3 afterwards.

The draw (edits V1-V3, Option A):
  * random part: papers drawn at random from all papers with rows until they hold `min_rows` rows,
    then Ascon papers until `min_ascon_papers`; every row checked in full (11 row lines), plus 7
    paper lines for the RQ3 reporting fields and one "how many implementations" line per paper;
  * targeted part, rows outside the random part: one line per suspect value, each value in one
    stratum by precedence: quote-fail, out-of-range, both-differ (the two models gave different
    values), one-null (one model null; `one_null_each` drawn per side);
  * FR-11 outliers outside the random part, checked in full;
  * papers with no rows: every one with full text, plus `abstract_only` random abstract-only ones.

The sheet locates a row without any AI value (edit V4): paper, page, table label and the line of
`sources/text/<paper>/<page>.txt` where the row's cipher quote (else another of its quotes) starts;
for an abstract row, `abstract` and the sentence number.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import os
import random
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import yaml

from paperc import checks, metrics, schema
from paperc.refs import sim

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "config" / "audit.yaml"
ROWS = ROOT / "extract" / "rows.jsonl"
CROSS = ROOT / "extract" / "crosscheck.jsonl"
FINAL = ROOT / "screen" / "included-final.csv"
AUDIT = ROOT / "audit"
VERIFIED = ROOT / "extract" / "rows-verified.jsonl"
README = Path(os.environ.get("PAPERC_README", ROOT.parent / "README.md"))

SHEET_COLUMNS = ["line", "paper_id", "title", "page", "table", "text_line", "item", "field", "question",
                 "my_value", "minutes", "note"]
ANSWER_COLUMNS = ("my_value", "minutes", "note")
LOCATOR_COLUMNS = ("line", "paper_id", "title", "page", "table", "text_line", "item")

# ----------------------------------------------------------------------------- sheet fields (V5)

ROW_LINES = [
    ("cipher", "Cipher and variant, as `cipher | variant` (variant: Ascon only, else blank)"),
    ("architecture", "Architecture: unrolled, round-based, serialized, bit-serial or other"),
    ("datapath_bits", "Datapath width in bits"),
    ("platform", "Platform: asic or fpga"),
    ("device", "FPGA device or family, or ASIC process node (and library), as the paper writes it"),
    ("area", "Every area figure, as `value unit; value unit` (units: GE, kGE, LUT, FF, slice, LE, ALM, BRAM)"),
    ("fmax_mhz", "Maximum clock frequency, with its unit"),
    ("latency_cycles", "Latency in clock cycles"),
    ("throughput_mbps", "Throughput, with its unit"),
    ("power_uw", "Power, with its unit"),
    ("protection", "Side-channel protection: none, masked, threshold or other"),
]
PAPER_LINES = [
    ("tool", "Synthesis or implementation tool, as written (several: separate with `;`)"),
    ("tool_version", "Tool version, as written (several: separate with `;`)"),
    ("speed_grade_reported", "FPGA speed grade reported: yes or no"),
    ("constraints_reported", "Timing or other constraints reported: yes or no"),
    ("result_stage", "Results are: synthesis, post-place-and-route or silicon (several: separate with `;`)"),
    ("test_vectors_reported", "Test vectors reported or checked: yes or no"),
    ("code_url", "Link to the HDL code (several: separate with `;`)"),
]
COUNT_LINE = ("implementations", "How many in-scope implementations does this paper report? (a number)")
FULL_PARTS = ("random", "outlier")   # rows checked in full
ROW_EXISTS = ("row", "Does the paper report this implementation here? yes, or NOT-A-ROW")

LABELS = {
    "block_bits": "Block size in bits", "key_bits": "Key size in bits",
    "function": "Function (enc, dec, aead, hash, xof, cxof, permutation; join with +)",
    "rounds_per_cycle": "Rounds per clock cycle", "key_schedule": "Key schedule: on-the-fly, precomputed or none",
    "device_or_node": "FPGA device, or ASIC process node, as written", "device_family": "FPGA device family",
    "node_nm": "ASIC process node, with its unit", "cell_library": "Cell library", "area_ge": "Area in GE, with unit",
    "luts": "LUTs", "ffs": "Flip-flops", "slices": "Slices", "les": "Logic elements (LEs)", "alms": "ALMs",
    "brams": "Block RAMs", "freq_reported_mhz": "Clock frequency the results are reported at, with its unit",
    "latency_basis": "Latency counted per: block or message", "throughput_freq_mhz":
    "Clock frequency the throughput is given at, with its unit", "message_bytes": "Message length in bytes",
    "power_type": "Power: total or dynamic", "power_freq_mhz": "Clock frequency the power is given at, with its unit",
    "energy_per_bit_pj": "Energy per bit, with its unit", "lwc_api_compliant": "NIST LWC API compliant: yes or no",
    "variant": "Ascon variant",
    # A secondary row whose cited-reference quote failed (PRD-04 FR-2): scored by title, never applied.
    "reference": "Which paper is this result cited from? Its title as in the reference list (NR if none is cited)",
    **{f: q for f, q in ROW_LINES}, **{f: q for f, q in PAPER_LINES},
}
AREA_FIELDS = ["area_ge", "luts", "ffs", "slices", "les", "alms", "brams"]
DEVICE_FIELDS = ["device_or_node", "device_family", "node_nm"]
# The schema fields each row line covers (strata, key values, scoring units).
LINE_FIELDS = {"cipher": ["cipher", "variant"], "area": AREA_FIELDS, "device": DEVICE_FIELDS}
CATEGORICAL = {"architecture", "platform", "protection", "key_schedule", "latency_basis", "power_type",
               "result_stage", "speed_grade_reported", "constraints_reported", "test_vectors_reported",
               "lwc_api_compliant", "tool_reported", "tool_version_reported", "code_url_reported"}
BOOLS = {"speed_grade_reported", "constraints_reported", "test_vectors_reported", "lwc_api_compliant"}
STRATA = ("quote-fail", "out-of-range", "both-differ", "one-null")

# ----------------------------------------------------------------------------- inputs


def load_config(path: Path = CONFIG) -> dict:
    return yaml.safe_load(path.read_text())


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()] if path.exists() else []


def load_inputs(root: Path = ROOT) -> dict:
    rows = read_jsonl(root / "extract" / "rows.jsonl")
    cross = {c["row_id"]: c["disagreements"] for c in read_jsonl(root / "extract" / "crosscheck.jsonl")}
    with open(root / "screen" / "included-final.csv", newline="") as f:
        final = list(csv.DictReader(f))
    return {"rows": rows, "cross": cross, "final": final}


# ----------------------------------------------------------------------------- the draw (FR-1)


def row_fields(line_field: str) -> list[str]:
    return LINE_FIELDS.get(line_field, [line_field])


def value_strata(row: dict, cross: dict) -> dict[str, str]:
    """field -> stratum for the row's suspect values (precedence: STRATA order)."""
    out: dict[str, str] = {}
    for f in row["flags"]:
        if f.startswith("quote-fail:"):
            out.setdefault(f.split(":")[1], "quote-fail")
    for f in row["flags"]:
        if f == "ge-out-of-range":
            out.setdefault("area_ge", "out-of-range")
        elif f.startswith("out-of-range:"):
            out.setdefault(f.split(":", 1)[1], "out-of-range")
    for d in cross.get(row["row_id"], []):
        if d["field"] == "*" or (d["first"] is not None and d["second"] is not None):
            out.setdefault(d["field"], "both-differ")
        else:
            out.setdefault(d["field"], "one-null")
    return out


def one_null_side(row_id: str, field: str, cross: dict) -> str:
    d = next(d for d in cross.get(row_id, []) if d["field"] == field)
    return "first-null" if d["first"] is None else "second-null"


def draw(inputs: dict, cfg: dict) -> dict:
    """The sample, as ids only. Deterministic for a given seed and inputs."""
    rows, cross, final = inputs["rows"], inputs["cross"], inputs["final"]
    rnd = random.Random(cfg["seed"])
    by_paper: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_paper[r["paper_id"]].append(r)
    ascon = {p for p, rs in by_paper.items() if any(r["primitive_type"] == "ascon" for r in rs)}

    # Random part.
    order = sorted(by_paper)
    rnd.shuffle(order)
    rp = cfg["random_part"]
    chosen: list[str] = []
    n = 0
    for p in order:
        if n >= rp["min_rows"]:
            break
        chosen.append(p)
        n += len(by_paper[p])
    for p in order:
        if sum(1 for c in chosen if c in ascon) >= rp["min_ascon_papers"]:
            break
        if p in ascon and p not in chosen:
            chosen.append(p)
    random_rows = [r["row_id"] for p in chosen for r in by_paper[p]]
    in_random = set(random_rows)

    # Outliers outside the random part: checked in full.
    out_rows: list[str] = []
    rep = metrics.outliers(rows)
    if cfg.get("outliers", True):
        out_rows = sorted(rid for rid in rep.outliers if rid not in in_random)
    in_full = in_random | set(out_rows)

    # Targeted part.
    population: Counter = Counter()
    pools: dict[str, list[tuple[str, str]]] = {s: [] for s in STRATA}
    one_null: dict[str, list[tuple[str, str]]] = {"first-null": [], "second-null": []}
    for r in rows:
        for field, s in sorted(value_strata(r, cross).items()):
            population[s] += 1
            if r["row_id"] in in_full:
                continue
            pools[s].append((r["row_id"], field))
            if s == "one-null":
                one_null[one_null_side(r["row_id"], field, cross)].append((r["row_id"], field))
    targeted = [{"row_id": rid, "field": f, "stratum": s}
                for s in ("quote-fail", "out-of-range", "both-differ") for rid, f in pools[s]]
    k = cfg["targeted"]["one_null_each"]
    for side in ("first-null", "second-null"):
        pool = sorted(one_null[side])
        for rid, f in sorted(rnd.sample(pool, min(k, len(pool)))):
            targeted.append({"row_id": rid, "field": f, "stratum": "one-null", "side": side})

    # Papers with no rows of their own (edit V3; rows a paper only repeats from others don't count).
    with_rows = set(by_paper)
    no_rows_open = sorted(f["cand_id"] for f in final if f["access"] == "open" and f["cand_id"] not in with_rows)
    abs_pool = sorted(f["cand_id"] for f in final if f["access"] == "abstract-only" and f["cand_id"] not in with_rows)
    no_rows_abs = sorted(rnd.sample(abs_pool, min(cfg["no_rows"]["abstract_only"], len(abs_pool))))

    return {
        "seed": cfg["seed"],
        "inputs": {"rows_sha256": hashlib.sha256((ROOT / "extract" / "rows.jsonl").read_bytes()).hexdigest()
                   if (ROOT / "extract" / "rows.jsonl").exists() else None,
                   "rows": len(rows), "papers_with_rows": len(by_paper)},
        "random_papers": chosen,
        "random_ascon_papers": [p for p in chosen if p in ascon],
        "random_rows": random_rows,
        "outlier_rows": out_rows,
        "outliers_total": len(rep.outliers),
        "outlier_small_groups": len(rep.small_groups),
        "outlier_small_group_rows": sum(rep.small_groups.values()),
        "outlier_no_group_rows": len(rep.no_group),
        "targeted": targeted,
        "population": {s: population[s] for s in STRATA},
        "pool_sizes": {s: len(pools[s]) for s in STRATA}
        | {"one-null:first-null": len(one_null["first-null"]), "one-null:second-null": len(one_null["second-null"])},
        "no_rows_open": no_rows_open,
        "no_rows_abstract": no_rows_abs,
    }


# ----------------------------------------------------------------------------- locators (V4)

TABLE_LABEL = re.compile(r"^\s*((?:table|tab\.|fig(?:ure|\.)?|algorithm)\s*[A-Za-z]?[0-9IVXLivxl]+[a-z]?)", re.I)


def table_label(t: str | None) -> str:
    """Only the `Table N` / `Fig. N` label, so no free text from the model reaches the sheet."""
    m = TABLE_LABEL.match(t or "")
    return " ".join(m.group(1).split()) if m else ""


SENT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9])")


def locate(row: dict, text_dir: Path, abstracts: Path) -> tuple[int | None, str]:
    """(page, text_line) for the row: where its cipher quote (else another quote) starts."""
    prov = row.get("provenance") or {}
    paper = row.get("quoted_in") or row["paper_id"]
    order = ["cipher"] + sorted(f for f in prov if f != "cipher")
    for f in order:
        e = prov.get(f)
        if not e or not e.get("quote"):
            continue
        if e.get("from") == "abstract":
            ab = checks.abstract_text(row["paper_id"], abstracts)
            if ab:
                for i, s in enumerate(SENT.split(" ".join(ab.split())), 1):
                    if checks.on_text(e["quote"], (s,)):
                        return None, f"abstract, sentence {i}"
            continue
        page = e.get("page")
        if not page:
            continue
        for name, tag in ((f"{page}.txt", ""), (f"{page}.plain.txt", "plain ")):
            p = text_dir / paper / name
            if not p.exists():
                continue
            for i, line in enumerate(p.read_text().splitlines(), 1):
                if checks.on_text(e["quote"], (line,)):
                    return page, f"{tag}line {i}"
    return row.get("page"), ""


# ----------------------------------------------------------------------------- AI values for the key


def paper_value(rows: list[dict], field: str):
    """The AI's paper-level value for an RQ3 field: reported if any row reports it (V5)."""
    if field in BOOLS:
        vals = [r.get(field) for r in rows]
        return True if any(v is True for v in vals) else (False if any(v is False for v in vals) else None)
    vals = sorted({str(r[field]) for r in rows if r.get(field) not in (None, "")})
    return vals or None


def second_values(row_id: str, cross: dict) -> dict:
    return {d["field"]: d["second"] for d in cross.get(row_id, [])}


def build(inputs: dict, cfg: dict, text_dir: Path = checks.TEXT, abstracts: Path = checks.ABSTRACTS):
    """(sheet lines, key, plan)."""
    plan = draw(inputs, cfg)
    rows = {r["row_id"]: r for r in inputs["rows"]}
    cross = inputs["cross"]
    titles = {f["cand_id"]: f["title"] for f in inputs["final"]}
    by_paper: dict[str, list[dict]] = defaultdict(list)
    for r in inputs["rows"]:
        by_paper[r["paper_id"]].append(r)

    items: dict[str, str] = {}
    def item_of(rid: str) -> str:
        return items.setdefault(rid, f"R{len(items) + 1:04d}")

    # Blocks of lines, one block per paper opened (rows grouped under the paper the reader opens).
    blocks: dict[tuple[int, str], list[tuple[dict, dict]]] = defaultdict(list)

    def row_line(rid: str, field: str, question: str, part: str, extra: dict | None = None):
        r = rows[rid]
        page, tl = locate(r, text_dir, abstracts)
        open_paper = r.get("quoted_in") or r["paper_id"]
        fields = row_fields(field) if field != "row" else ["*"]
        ai = {f: r.get(f) for f in fields if f != "*"}
        if field == "device":
            ai["platform"] = r.get("platform")
        if field == "cipher":
            ai["primitive_type"] = r.get("primitive_type")
        if field == "reference":
            ai = {"secondary_of": r.get("secondary_of"), "title": titles.get(r.get("secondary_of") or "")}
        sec = second_values(rid, cross)
        line = {"paper_id": open_paper, "title": titles.get(open_paper, ""), "page": "" if page is None else page,
                "table": table_label(r.get("table_or_figure")), "text_line": tl, "item": item_of(rid),
                "field": field, "question": question}
        key = {"kind": "row", "part": part, "row_id": rid, "field": field, "ai": ai,
               "second": {f: sec[f] for f in fields if f in sec}, "platform": r.get("platform"),
               "primitive_type": r.get("primitive_type"), "page": page, "text_line": tl, **(extra or {})}
        rank = {"random": 0, "outlier": 1, "targeted": 2}[part]
        blocks[(rank, open_paper)].append((line, key))

    for p in plan["random_papers"]:
        prs = by_paper[p]
        first = {"paper_id": p, "title": titles.get(p, ""), "page": "", "table": "", "text_line": "", "item": "P"}
        blocks[(0, p)].append(({**first, "field": COUNT_LINE[0], "question": COUNT_LINE[1]},
                               {"kind": "count", "part": "random", "paper_id": p,
                                "ai": sum(1 for r in prs if r["provenance_type"] == "primary")}))
        for f, q in PAPER_LINES:
            blocks[(0, p)].append(({**first, "field": f, "question": q},
                                   {"kind": "paper", "part": "random", "paper_id": p, "field": f,
                                    "primitive_type": "ascon" if any(r["primitive_type"] == "ascon" for r in prs) else "block-cipher",
                                    "ai": paper_value(prs, f), "row_ids": [r["row_id"] for r in prs]}))
        for r in prs:
            for f, q in ROW_LINES:
                row_line(r["row_id"], f, q, "random")
    for rid in plan["outlier_rows"]:
        for f, q in ROW_LINES:
            row_line(rid, f, q, "outlier")
    for t in plan["targeted"]:
        f = t["field"]
        q = ROW_EXISTS[1] if f == "*" else LABELS.get(f, f)
        row_line(t["row_id"], "row" if f == "*" else f, q, "targeted",
                 {"stratum": t["stratum"], **({"side": t["side"]} if "side" in t else {})})
    for kind, ids in (("open", plan["no_rows_open"]), ("abstract-only", plan["no_rows_abstract"])):
        for p in ids:
            blocks[(3, p)].append(({"paper_id": p, "title": titles.get(p, ""), "page": "abstract" if kind != "open" else "",
                                    "table": "", "text_line": "", "item": "P", "field": COUNT_LINE[0],
                                    "question": COUNT_LINE[1]},
                                   {"kind": "no-rows", "part": "no-rows", "access": kind, "paper_id": p, "ai": 0}))

    lines, key = [], {}
    for _, blk in sorted(blocks.items(), key=lambda kv: kv[0]):
        for line, k in blk:
            lid = f"L{len(lines) + 1:04d}"
            lines.append({"line": lid, **{c: line.get(c, "") for c in SHEET_COLUMNS[1:9]},
                          "my_value": "", "minutes": "", "note": ""})
            key[lid] = k
    plan["lines"] = len(lines)
    plan["lines_by_part"] = dict(sorted(Counter(k["part"] for k in key.values()).items()))
    plan["items"] = {v: k for k, v in sorted(items.items(), key=lambda kv: kv[1])}
    return lines, key, plan


def sheet_csv(lines: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=SHEET_COLUMNS, lineterminator="\n")
    w.writeheader()
    w.writerows(lines)
    return buf.getvalue()


def write_sheet(out: Path = AUDIT, root: Path = ROOT, cfg_path: Path = CONFIG) -> dict:
    lines, key, plan = build(load_inputs(root), load_config(cfg_path))
    out.mkdir(parents=True, exist_ok=True)
    (out / "sheet.csv").write_text(sheet_csv(lines))
    (out / "key.json").write_text(json.dumps(key, indent=1, sort_keys=True) + "\n")
    (out / "plan.json").write_text(json.dumps(plan, indent=1, sort_keys=True) + "\n")
    return plan


# ----------------------------------------------------------------------------- AC-1 blind check


def _tokens(v) -> set[str]:
    """Strings an AI value could show up as in the sheet."""
    if v is None or isinstance(v, bool):
        return set()
    if isinstance(v, list):
        return set().union(*(_tokens(x) for x in v)) if v else set()
    if isinstance(v, (int, float)):
        out = {repr(v), str(v)}
        if float(v).is_integer():
            out |= {str(int(v)), f"{int(v):,}"}
        return out
    s = str(v).strip()
    return {s} if len(s) >= 2 else set()


def _value_tokens(k: dict) -> set[str]:
    if k["kind"] in ("count", "no-rows"):
        return set()
    out = set()
    for v in (k.get("ai") if isinstance(k.get("ai"), dict) else {"v": k.get("ai")}).values():
        out |= _tokens(v)
    for v in (k.get("second") or {}).values():
        out |= _tokens(v)
    return out


def blind_problems(sheet_text: str, key: dict, rows: list[dict]) -> list[str]:
    """AC-1: answer columns empty; no AI value (or second-model value) of a line's row in its
    non-locator columns; no AI text value in the table label."""
    by_id = {r["row_id"]: r for r in rows}
    probs = []
    reader = list(csv.DictReader(io.StringIO(sheet_text)))
    if not reader or list(reader[0].keys()) != SHEET_COLUMNS:
        return ["sheet columns differ from SHEET_COLUMNS"]
    if [l["line"] for l in reader] != sorted(key):
        probs.append("sheet lines and key lines differ")
    for l in reader:
        lid = l["line"]
        for c in ANSWER_COLUMNS:
            if l[c].strip():
                probs.append(f"{lid}: {c} is not empty")
        k = key.get(lid)
        if k is None:
            continue
        if l["question"] != {**dict(ROW_LINES), **dict(PAPER_LINES), COUNT_LINE[0]: COUNT_LINE[1],
                             "row": ROW_EXISTS[1], **LABELS}.get(l["field"]):
            probs.append(f"{lid}: question is not the fixed text for {l['field']}")
        rids = [k["row_id"]] if k.get("row_id") else k.get("row_ids", [])
        toks: set[str] = set()
        for rid in rids:
            r = by_id.get(rid, {})
            for f in schema.EXTRACTED:
                toks |= _tokens(r.get(f))
        toks |= _value_tokens(k)
        free = " ".join(l[c] for c in ("field", "question"))
        hits = [t for t in toks if re.search(r"(?<![\w.])" + re.escape(t) + r"(?![\w])", free)]
        # Field names and fixed questions are constants; a value equal to a word of them
        # (e.g. architecture "other", protection "none") is not a leak.
        hits = [t for t in hits if not re.fullmatch(r"[a-z+-]+", t)]
        if hits:
            probs.append(f"{lid}: AI value text in field/question ({len(hits)} tokens)")
        tl = l["table"]
        if tl and table_label(tl) != tl:
            probs.append(f"{lid}: table column is not a bare label")
        for rid in rids:
            r = by_id.get(rid, {})
            for f in ("cipher", "variant", "device_or_node", "device_family", "tool", "cell_library"):
                v = r.get(f)
                if isinstance(v, str) and len(v) >= 3 and v.lower() in tl.lower():
                    probs.append(f"{lid}: table label contains an AI {f}")
    return probs


# ----------------------------------------------------------------------------- parsing Vijay's values

NR = {"nr", "not reported", "n/a", "na", "-", "none reported", "null"}
UNITS = {
    "mhz": {"hz": 1e-6, "khz": 1e-3, "mhz": 1.0, "ghz": 1e3},
    "mbps": {"bps": 1e-6, "b/s": 1e-6, "kbps": 1e-3, "kb/s": 1e-3, "mbps": 1.0, "mb/s": 1.0, "gbps": 1e3,
             "gb/s": 1e3},
    "uw": {"nw": 1e-3, "uw": 1.0, "µw": 1.0, "μw": 1.0, "mw": 1e3, "w": 1e6},
    "pj": {"fj": 1e-3, "fj/bit": 1e-3, "pj": 1.0, "pj/bit": 1.0, "nj": 1e3, "nj/bit": 1e3},
    "nm": {"nm": 1.0, "um": 1e3, "µm": 1e3, "μm": 1e3},
}
AREA_UNITS = {"ge": ("area_ge", 1.0), "kge": ("area_ge", 1e3), "lut": ("luts", 1.0), "luts": ("luts", 1.0),
              "ff": ("ffs", 1.0), "ffs": ("ffs", 1.0), "flip-flops": ("ffs", 1.0), "registers": ("ffs", 1.0),
              "slice": ("slices", 1.0), "slices": ("slices", 1.0), "le": ("les", 1.0), "les": ("les", 1.0),
              "alm": ("alms", 1.0), "alms": ("alms", 1.0), "bram": ("brams", 1.0), "brams": ("brams", 1.0)}
NUM = re.compile(r"^\s*([-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][-+]?\d+)?)\s*(.*?)\s*$")


def unit_family(field: str) -> str | None:
    for suffix, fam in (("_mhz", "mhz"), ("_mbps", "mbps"), ("_uw", "uw"), ("_pj", "pj"), ("_nm", "nm")):
        if field.endswith(suffix):
            return fam
    return None


def is_nr(s: str) -> bool:
    return s.strip().lower() in NR


def parse_number(text: str, field: str) -> float | None:
    """A number in the field's unit. NR -> None. Raises ValueError if unreadable."""
    if is_nr(text):
        return None
    m = NUM.match(text)
    if not m:
        raise ValueError(f"not a number: {text!r}")
    x = float(m.group(1).replace(",", ""))
    unit = m.group(2).strip().lower().replace(" ", "")
    fam = unit_family(field)
    if unit in ("", "cycles", "cycle", "bits", "bit", "bytes", "byte", "b", "x"):
        return x
    if fam and unit in UNITS[fam]:
        return x * UNITS[fam][unit]
    if field in AREA_FIELDS and unit in AREA_UNITS and AREA_UNITS[unit][0] == field:
        return x * AREA_UNITS[unit][1]
    raise ValueError(f"unit {unit!r} not known for {field}")


def parse_area(text: str) -> dict[str, float] | None:
    if is_nr(text):
        return {}
    out: dict[str, float] = {}
    for part in [p for p in text.split(";") if p.strip()]:
        m = NUM.match(part)
        unit = m.group(2).strip().lower() if m else ""
        if not m or unit not in AREA_UNITS:
            raise ValueError(f"area part not `value unit`: {part!r}")
        f, s = AREA_UNITS[unit]
        out[f] = float(m.group(1).replace(",", "")) * s
    return out


def canon(s: str | None) -> str:
    return re.sub(r"[^a-z0-9+]", "", (s or "").lower())


STAGE_WORDS = {"synthesis": "synthesis", "syn": "synthesis", "postsynthesis": "synthesis",
               "postplaceandroute": "post-place-and-route", "placeandroute": "post-place-and-route",
               "par": "post-place-and-route", "postpar": "post-place-and-route", "pnr": "post-place-and-route",
               "implementation": "post-place-and-route", "postlayout": "silicon", "silicon": "silicon",
               "asic": "silicon", "chip": "silicon"}


def parse_cat(text: str, field: str):
    t = text.strip().lower()
    if field in BOOLS:
        if t in ("yes", "y", "true"):
            return True
        if t in ("no", "n", "false") or is_nr(t):
            return False
        raise ValueError(f"{field}: yes or no, not {text!r}")
    if is_nr(t):
        return None
    if field == "result_stage":
        vals = sorted({STAGE_WORDS.get(canon(p), "?" + canon(p)) for p in t.split(";") if p.strip()})
        if any(v.startswith("?") for v in vals):
            raise ValueError(f"result_stage: {text!r}")
        return vals
    enums = {"architecture": schema.ARCHITECTURES, "protection": schema.PROTECTIONS, "platform": ["asic", "fpga"],
             "key_schedule": schema.KEY_SCHEDULES, "latency_basis": ["block", "message"],
             "power_type": ["total", "dynamic"]}.get(field)
    if enums is not None:
        if t not in enums:
            raise ValueError(f"{field}: one of {enums}, not {text!r}")
        return t
    return text.strip()


# ----------------------------------------------------------------------------- comparing (FR-5)


def num_eq(a, b, tol: float) -> bool:
    if a is None or b is None:
        return a is None and b is None
    a, b = float(a), float(b)
    return abs(a - b) <= tol * max(abs(a), abs(b)) or a == b


def units_for(lid: str, k: dict, answer: str, tol: float) -> list[dict]:
    """The scored units of one filled line: [{field, ai, human, match, second?}]. ValueError if the
    answer can't be read; [] for ambiguous / NOT-A-ROW (handled by the caller)."""
    f = k.get("field")
    out = []
    if k["kind"] == "paper":
        if f in BOOLS:
            h, a = parse_cat(answer, f), bool(k["ai"])
            return [{"field": f, "ai": a, "human": h, "match": a == h}]
        if f == "result_stage":
            h = parse_cat(answer, f)
            a = sorted(set(k["ai"] or [])) or None
            out.append({"field": f, "ai": "; ".join(a) if a else "NR", "human": "; ".join(h) if h else "NR",
                        "match": (a or None) == (h or None)})
            return out
        h = None if is_nr(answer) else sorted({p.strip() for p in answer.split(";") if p.strip()})
        a = k["ai"]
        out.append({"field": f + "_reported", "ai": a is not None, "human": h is not None,
                    "match": (a is not None) == (h is not None)})
        out.append({"field": f, "ai": "; ".join(a) if a else None, "human": "; ".join(h) if h else None,
                    "match": {canon(x) for x in (a or [])} == {canon(x) for x in (h or [])}})
        return out
    ai = k["ai"]
    sec = k.get("second") or {}
    if f == "cipher":
        c, _, v = answer.partition("|")
        hc, hv = c.strip(), v.strip() or None
        ac, av = ai.get("cipher"), ai.get("variant")
        if k.get("primitive_type") == "ascon" and canon(ac) == "ascon":
            cm = canon(hc).startswith("ascon")
        else:
            cm = canon(hc) == canon(ac)
        out.append({"field": "cipher", "ai": ac, "human": hc, "match": cm})
        if k.get("primitive_type") == "ascon" and (av or hv):
            out.append({"field": "variant", "ai": av, "human": hv, "match": canon(av) == canon(hv)})
        return out
    if f == "area":
        h = parse_area(answer)
        for af in AREA_FIELDS:
            if ai.get(af) is None and af not in h:
                continue
            u = {"field": af, "ai": ai.get(af), "human": h.get(af), "match": num_eq(ai.get(af), h.get(af), tol)}
            if af in sec:
                u["second"] = sec[af]
            out.append(u)
        return out
    if f == "device":
        if is_nr(answer):
            hv = None
        else:
            hv = answer.strip()
        if k.get("platform") == "asic":
            m = re.search(r"(\d+(?:\.\d+)?)\s*(nm|um|µm|μm)", hv or "", re.I)
            hn = float(m.group(1)) * UNITS["nm"][m.group(2).lower()] if m else None
            u = {"field": "node_nm", "ai": ai.get("node_nm"), "human": hn, "match": num_eq(ai.get("node_nm"), hn, tol)}
            if "node_nm" in sec:
                u["second"] = sec["node_nm"]
            return [u]
        af = metrics.fpga_family(ai.get("device_or_node"), ai.get("device_family"))
        hf = metrics.fpga_family(hv, None) if hv else None
        if hv and hf is None:
            hf = hv
        return [{"field": "device_family", "ai": af, "human": hf, "match": canon(af) == canon(hf)}]
    if f == "reference":
        h = None if is_nr(answer) else answer.strip()
        a = ai.get("title") or None
        return [{"field": "reference", "ai": a, "human": h,
                 "match": (a is None and h is None) or bool(a and h and sim(a, h) >= 0.9)}]
    if f == "row":
        h = answer.strip()
        if h.upper() != "NOT-A-ROW" and h.lower() not in ("yes", "y"):
            raise ValueError(f"row: yes or NOT-A-ROW, not {answer!r}")
        exists = h.lower() in ("yes", "y")
        return [{"field": "row", "ai": True, "human": exists, "match": exists, "second": False}]
    if f in CATEGORICAL or f not in checks.NUMERIC:
        h = parse_cat(answer, f)
        a = ai.get(f)
        u = {"field": f, "ai": a, "human": h,
             "match": (canon(str(a)) == canon(str(h))) if (a is not None and h is not None) else a is None and h is None}
    else:
        h = parse_number(answer, f)
        u = {"field": f, "ai": ai.get(f), "human": h, "match": num_eq(ai.get(f), h, tol)}
    if f in sec:
        u["second"] = sec[f]
    return [u]


def wilson(k: int, n: int, z: float = 1.959963984540054) -> tuple[float, float]:
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def kappa(pairs: list[tuple]) -> float | None:
    """Cohen's kappa for two raters' labels; None when chance agreement is 1."""
    n = len(pairs)
    if n == 0:
        return None
    po = sum(1 for a, b in pairs if a == b) / n
    ca, cb = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    pe = sum(ca[c] * cb[c] for c in set(ca) | set(cb)) / (n * n)
    return None if pe == 1 else (po - pe) / (1 - pe)


def label(v) -> str:
    if v is None:
        return "NR"
    if isinstance(v, list):
        return "; ".join(map(str, v)) or "NR"
    return canon(str(v)) if not isinstance(v, bool) else str(v)


# ----------------------------------------------------------------------------- gate C3


def c3_ticked(readme: Path = README) -> bool:
    """C3's row in the README's "Gate checklist" section (the gates table earlier in the
    README also has a C3 row, with no Approved column); its last cell starts with [x]."""
    if not readme.exists():
        return False
    in_checklist = False
    for line in readme.read_text().splitlines():
        if line.startswith("#"):
            in_checklist = "gate checklist" in line.lower()
            continue
        if not in_checklist:
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 4 and cells[0] == "C3":
            return cells[-1].lower().startswith("[x]")
    return False


def require_c3(readme: Path = README):
    if not c3_ticked(readme):
        raise SystemExit("gate C3 is not ticked in the README gate checklist (PRD-05 FR-3): "
                         "Vijay fills audit/sheet.csv and ticks C3 first")


# ----------------------------------------------------------------------------- reading the filled sheet


def read_sheet(text: str) -> list[dict]:
    return list(csv.DictReader(io.StringIO(text)))


def blank_answers(text: str) -> str:
    """The sheet with its answer columns emptied, written as sheet_csv writes it."""
    reader = read_sheet(text)
    if not reader or list(reader[0].keys()) != SHEET_COLUMNS:
        return text
    return sheet_csv([{**l, **{c: "" for c in ANSWER_COLUMNS}} for l in reader])


def evaluate(sheet: list[dict], key: dict, tol: float) -> dict:
    """Every line read and compared. Refuses (ValueError) if a line is blank or unreadable."""
    blank, bad = [], []
    res = {"units": [], "ambiguous": [], "not_a_row": set(), "counts": [], "minutes": 0.0, "minutes_lines": 0}
    for l in sheet:
        lid = l["line"]
        k = key[lid]
        ans = (l.get("my_value") or "").strip()
        if l.get("minutes", "").strip():
            try:
                res["minutes"] += float(l["minutes"])
                res["minutes_lines"] += 1
            except ValueError:
                bad.append(f"{lid}: minutes {l['minutes']!r}")
        if not ans:
            blank.append(lid)
            continue
        if ans.lower() == "ambiguous":
            res["ambiguous"].append(lid)
            continue
        if ans.upper() == "NOT-A-ROW" and k["kind"] == "row":
            res["not_a_row"].add(k["row_id"])
            if k["field"] == "row" or (k["field"] == "cipher" and k["part"] not in FULL_PARTS):
                res["units"].append({"line": lid, "key": k, "field": "row", "ai": True, "human": False,
                                     "match": False, **({"second": False} if k["field"] == "row" else {})})
            continue
        if k["kind"] in ("count", "no-rows"):
            try:
                res["counts"].append({"line": lid, "key": k, "human": int(ans)})
            except ValueError:
                bad.append(f"{lid}: count {ans!r}")
            continue
        try:
            for u in units_for(lid, k, ans, tol):
                res["units"].append({"line": lid, "key": k, **u})
        except ValueError as e:
            bad.append(f"{lid}: {e}")
    if blank or bad:
        raise ValueError(f"sheet not complete: {len(blank)} blank lines (first: {blank[:5]}), "
                         f"{len(bad)} unreadable (first: {bad[:5]})")
    # rows Vijay rejected: their other units are not scored
    res["units"] = [u for u in res["units"] if not (u["key"].get("row_id") in res["not_a_row"] and u["field"] != "row")]
    # A row checked in full has no "row" line: one "row" unit each, on its cipher line, a match
    # unless Vijay marked it NOT-A-ROW (the share of extracted rows that are real implementations).
    for lid in sorted(key):
        k = key[lid]
        if k["kind"] == "row" and k["part"] in FULL_PARTS and k["field"] == "cipher":
            real = k["row_id"] not in res["not_a_row"]
            res["units"].append({"line": lid, "key": k, "field": "row", "ai": True, "human": real, "match": real})
    return res


# ----------------------------------------------------------------------------- scoring (FR-5)

SCORE_COLUMNS = ["metric", "part", "subset", "field", "n", "k", "value", "ci_lo", "ci_hi", "note"]


def _fmt(x):
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return ""
    return f"{x:.4f}" if isinstance(x, float) else str(x)


def score(sheet: list[dict], key: dict, plan: dict, tol: float) -> list[dict]:
    ev = evaluate(sheet, key, tol)
    units = ev["units"]
    out: list[dict] = []

    def add(metric, part, subset, field, n, k=None, value=None, ci=(None, None), note=""):
        out.append({"metric": metric, "part": part, "subset": subset, "field": field, "n": n,
                    "k": "" if k is None else k, "value": _fmt(value), "ci_lo": _fmt(ci[0]),
                    "ci_hi": _fmt(ci[1]), "note": note})

    def part_of(u):
        k = u["key"]
        return f"targeted:{k['stratum']}" if k["part"] == "targeted" else k["part"]

    groups = {"random": [u for u in units if u["key"]["part"] == "random"],
              "outlier": [u for u in units if u["key"]["part"] == "outlier"]}
    for s in STRATA:
        groups[f"targeted:{s}"] = [u for u in units if part_of(u) == f"targeted:{s}"]
    groups["all"] = units
    for part, us in groups.items():
        for subset in ("all", "ascon", "block-cipher"):
            su = [u for u in us if subset == "all" or u["key"].get("primitive_type") == subset]
            fields = sorted({u["field"] for u in su})
            for f in fields + (["*all"] if su else []):
                fu = su if f == "*all" else [u for u in su if u["field"] == f]
                k = sum(1 for u in fu if u["match"])
                add("exact_match", part, subset, f, len(fu), k, k / len(fu) if fu else None, wilson(k, len(fu)))
                if f in CATEGORICAL and part in ("random", "all"):
                    kp = kappa([(label(u["ai"]), label(u["human"])) for u in fu])
                    add("kappa", part, subset, f, len(fu), None, kp, note="" if kp is not None else "undefined")

    # PRD-07 N26 (review round 2, D4): per targeted stratum, the sheet lines drawn and what became of
    # them: scored, answered `ambiguous`, or on a row Vijay rejected (NOT-A-ROW).
    unit_lines = {u["line"] for u in units}
    amb = set(ev["ambiguous"])
    for s in STRATA:
        ls = [l["line"] for l in sheet if key[l["line"]].get("part") == "targeted" and key[l["line"]].get("stratum") == s]
        if not ls:
            continue
        sc = sum(1 for x in ls if x in unit_lines)
        am = sum(1 for x in ls if x not in unit_lines and x in amb)
        add("sheet_lines", f"targeted:{s}", "all", "drawn", len(ls))
        add("sheet_lines", f"targeted:{s}", "all", "scored", sc)
        add("sheet_lines", f"targeted:{s}", "all", "ambiguous", am)
        add("sheet_lines", f"targeted:{s}", "all", "row-rejected", len(ls) - sc - am)

    # Which model Vijay sided with, on values where the models disagreed (FR-5).
    dis = [u for u in units if "second" in u]
    for f in sorted({u["field"] for u in dis}) + ["*all"]:
        fu = dis if f == "*all" else [u for u in dis if u["field"] == f]
        tally = Counter(sided(u, tol) for u in fu)
        for side in ("first", "second", "neither"):
            add("sided_with", "disagreement", "all", f, len(fu), tally[side],
                tally[side] / len(fu) if fu else None, wilson(tally[side], len(fu)), note=side)
    for s in ("both-differ", "one-null"):
        fu = [u for u in dis if u["key"].get("stratum") == s]
        tally = Counter(sided(u, tol) for u in fu)
        for side in ("first", "second", "neither"):
            add("sided_with", f"targeted:{s}", "all", "*all", len(fu), tally[side],
                tally[side] / len(fu) if fu else None, wilson(tally[side], len(fu)), note=side)

    # PRD-07 N30 (review round 2, D4b): the random part was drawn by paper, so its lines are clustered;
    # a percentile bootstrap that resamples papers (fixed seed, 2,000 draws) gives a second interval.
    paper_of = {l["line"]: l.get("paper_id") for l in sheet}
    rnd_units = groups["random"]
    for subset in ("all", "ascon", "block-cipher"):
        su = [u for u in rnd_units if subset == "all" or u["key"].get("primitive_type") == subset]
        if not su:
            continue
        byp: dict[str, list[bool]] = defaultdict(list)
        for u in su:
            byp[paper_of[u["line"]]].append(bool(u["match"]))
        ps = sorted(byp)
        rng = random.Random(plan.get("seed", 0))
        stats = []
        for _ in range(2000):
            pick = [ps[rng.randrange(len(ps))] for _ in ps]
            k = sum(sum(byp[p]) for p in pick)
            n = sum(len(byp[p]) for p in pick)
            stats.append(k / n)
        stats.sort()
        k = sum(1 for u in su if u["match"])
        add("exact_match_paper_bootstrap", "random", subset, "*all", len(ps), k, k / len(su),
            (stats[int(0.025 * len(stats))], stats[int(0.975 * len(stats)) - 1]),
            note=f"{len(su)} lines")

    # Missed implementations.
    for acc in ("open", "abstract-only"):
        cs = [c for c in ev["counts"] if c["key"]["kind"] == "no-rows" and c["key"]["access"] == acc]
        k = sum(1 for c in cs if c["human"] > 0)
        add("no_rows_papers_with_implementations", f"no-rows:{acc}", "all", "implementations", len(cs), k,
            k / len(cs) if cs else None, wilson(k, len(cs)), note=f"implementations found: {sum(c['human'] for c in cs)}")
    cs = [c for c in ev["counts"] if c["key"]["kind"] == "count"]
    human = sum(c["human"] for c in cs)
    missed = sum(max(0, c["human"] - c["key"]["ai"]) for c in cs)
    add("missed_implementation_rate", "random", "all", "implementations", human, missed,
        missed / human if human else None, wilson(missed, human), note=f"{len(cs)} papers; AI rows {sum(c['key']['ai'] for c in cs)}")

    # Outliers: real (every value confirmed) versus extraction errors.
    orows = defaultdict(list)
    for u in units:
        if u["key"]["part"] == "outlier":
            orows[u["key"]["row_id"]].append(u["match"])
    real = sum(1 for v in orows.values() if all(v))
    add("outliers", "outlier", "all", "*row", plan.get("outliers_total", 0), real,
        real / len(orows) if orows else None, note=f"checked {len(orows)}; real {real}, errors {len(orows) - real}; "
        f"{plan.get('outlier_small_groups', 0)} groups ({plan.get('outlier_small_group_rows', 0)} rows) skip the IQR test; "
        f"{plan.get('outlier_no_group_rows', 0)} rows have no group or no main throughput per area")

    # Strata weights for T6: population of suspect values per stratum (the rest are 'other').
    for s in STRATA:
        add("population", f"targeted:{s}", "all", "*values", plan["population"].get(s, 0))
    add("unscored", "all", "all", "ambiguous", len(ev["ambiguous"]))
    add("unscored", "all", "all", "not-a-row", len(ev["not_a_row"]),
        note="rows Vijay marked NOT-A-ROW (scored only as field 'row')")
    add("minutes", "all", "all", "*", ev["minutes_lines"], value=ev["minutes"])
    return out


def sided(u: dict, tol: float) -> str:
    h, a, b = u["human"], u["ai"], u.get("second")
    if u["field"] == "row":
        return "first" if h else "second"
    eq = (lambda x, y: num_eq(x, y, tol)) if isinstance(h, (int, float)) or h is None else (lambda x, y: canon(str(x)) == canon(str(y)))
    if eq(h, a):
        return "first"
    if eq(h, b):
        return "second"
    return "neither"


def scores_csv(rows: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=SCORE_COLUMNS, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue()


# ----------------------------------------------------------------------------- corrections (FR-6)

CHANGE_COLUMNS = ["sheet_line", "row_id", "field", "ai_value", "new_value", "action", "ai_provenance"]
RECOMPUTED = ("quote-fail:", "schema-invalid", "no-node", "no-device-family", "ge-out-of-range", "out-of-range:",
              "throughput-mismatch")


def _int_if(field: str, x):
    if x is None:
        return None
    if field in checks.NUMERIC and schema.EXTRACTED[field].get("type") == "integer":
        return int(round(x))
    return x


REEXTRACTED = ROOT / "extract" / "a7-ids.txt"


def reextracted(path: Path | None = None) -> set[str]:
    """PRD-04 amendment A7: papers extracted again from a replaced copy. Their rows are new, so a sheet
    line written for an old row (matched by row ID) must not touch them."""
    p = path or REEXTRACTED
    return set(p.read_text().split()) if p.exists() else set()


def _pid(rid: str) -> str:
    return rid.rsplit("-r", 1)[0]


def corrections(sheet: list[dict], key: dict, tol: float) -> tuple[list[tuple], set[str], list[str]]:
    """[(line, row_id, field, new value)], rejected row ids, ambiguous lines. Lines on rows of papers
    re-extracted under A7 are left out (see stale_lines)."""
    ev = evaluate(sheet, key, tol)
    out = []
    for u in ev["units"]:
        k = u["key"]
        f = u["field"]
        if k["kind"] == "row" and f == "reference":
            out.append((u["line"], k["row_id"], f, ("REF", u["match"], u["human"])))
        elif k["kind"] == "row" and f != "row":
            if f == "device_family" and k.get("platform") == "fpga":
                if u["match"]:
                    continue
                ans = next(l["my_value"] for l in sheet if l["line"] == u["line"]).strip()
                out.append((u["line"], k["row_id"], "device_or_node", None if is_nr(ans) else ans))
                out.append((u["line"], k["row_id"], "device_family", u["human"]))
            elif f == "cipher":
                if not (k.get("primitive_type") == "ascon" and u["match"]):
                    out.append((u["line"], k["row_id"], f, u["human"]))
            else:
                out.append((u["line"], k["row_id"], f, _int_if(f, u["human"])))
        elif k["kind"] == "paper":
            for rid in k["row_ids"]:
                if f in BOOLS:
                    out.append((u["line"], rid, f, u["human"]))
                elif f.endswith("_reported"):
                    continue
                else:
                    h = u["human"]
                    vals = [] if h in (None, "NR") else [x.strip() for x in str(h).split(";")]
                    out.append((u["line"], rid, f, ("SEVERAL", vals) if len(vals) > 1 else (vals[0] if vals else None)))
    gone = reextracted()
    return ([c for c in out if _pid(c[1]) not in gone], {r for r in ev["not_a_row"] if _pid(r) not in gone},
            [lid for lid in ev["ambiguous"] if _pid(key[lid].get("row_id") or "") not in gone])


def stale_lines(key: dict) -> list[tuple[str, str, str]]:
    """(line, row_id, field) of every sheet line on a row of a paper re-extracted under A7."""
    gone = reextracted()
    out = []
    for lid, k in sorted(key.items()):
        rids = [k["row_id"]] if k.get("row_id") else list(k.get("row_ids") or [])
        for rid in rids:
            if _pid(rid) in gone:
                out.append((lid, rid, k.get("field", "")))
    return out


def apply(rows: list[dict], sheet: list[dict], key: dict, plan: dict, tol: float,
          text_dir: Path = checks.TEXT, abstracts: Path = checks.ABSTRACTS) -> tuple[list[dict], list[dict]]:
    """(rows-verified, change log). Nothing in `rows` is changed in place."""
    cors, rejected, ambiguous = corrections(sheet, key, tol)
    # Paper-level answers scored as a match: rows of that paper the AI left empty are filled in.
    paper_matched = {(u["line"], u["field"]) for u in evaluate(sheet, key, tol)["units"]
                     if u["key"]["kind"] == "paper" and u["match"]}
    loc = {lid: (k.get("page"), k.get("text_line")) for lid, k in key.items()}
    gone = reextracted()
    full = {r for r in set(plan["random_rows"]) | set(plan["outlier_rows"]) if _pid(r) not in gone}
    targeted_fields = defaultdict(set)
    for lid, k in key.items():
        if k["kind"] == "row" and k["part"] == "targeted" and _pid(k["row_id"]) not in gone:
            targeted_fields[k["row_id"]].update(row_fields(k["field"]) if k["field"] != "row" else ["row"])
    changes: list[dict] = []
    by_row = defaultdict(list)
    for c in cors:
        by_row[c[1]].append(c)
    out = []
    v = schema.validator()
    for r in rows:
        rid = r["row_id"]
        touched = rid in full or rid in targeted_fields or rid in rejected
        if not touched:
            out.append({**r, "verified": False})
            continue
        new = json.loads(json.dumps(r))
        new["provenance"] = dict(new.get("provenance") or {})
        ai_value = dict(new.get("ai_value") or {})
        failing = {q["field"] for q in checks.check_quotes(r, text_dir, abstracts) if not q["ok"]}
        corrected = False
        for lid, _, f, h in by_row.get(rid, []):
            old = r.get(f)
            prov_old = (r.get("provenance") or {}).get(f)
            if isinstance(h, tuple) and h[0] == "REF":
                changes.append(_change(lid, rid, f, r.get("secondary_of"), h[2],
                                       "reference-match" if h[1] else "reference-mismatch: not applied", None))
                continue
            if isinstance(h, tuple) and h[0] == "SEVERAL":
                vals = h[1]
                if old is not None and canon(str(old)) in {canon(x) for x in vals}:
                    action, h = "confirmed", old
                else:
                    changes.append(_change(lid, rid, f, old, "; ".join(vals), "not-applied: several values", prov_old))
                    continue
            if f == "code_url" and h is not None and not re.match(r"^https?://\S+$", str(h)):
                changes.append(_change(lid, rid, f, old, h, "not-applied: not a URL", prov_old))
                continue
            if f == "variant" and h is not None and new.get("primitive_type") != "ascon":
                changes.append(_change(lid, rid, f, old, h, "not-applied: variant is for Ascon rows", prov_old))
                continue
            # Filled, not corrected: a yes/no RQ3 field the AI left empty means "not reported" (edit
            # V5; scored as no), so Vijay's "no" agrees with it; and a paper-level answer scored as a
            # match goes onto that paper's rows the AI left empty. Neither is logged as a correction.
            same = (num_eq(old, h, tol) if f in checks.NUMERIC else
                    (bool(old) == h if f in BOOLS else canon(str(old)) == canon(str(h)) if old is not None and h is not None
                     else old is None and h is None))
            filled = old is None and h is not None and ((f in BOOLS and same) or (lid, f) in paper_matched)
            same = same or filled
            page, tl = loc[lid]
            m = re.search(r"line (\d+)", tl or "")
            audit_prov = {"from": "audit", "sheet_line": lid, "page": page if isinstance(page, int) else None,
                          "line": int(m.group(1)) if m else None}
            if same and f not in failing and not filled:
                changes.append(_change(lid, rid, f, old, h, "confirmed", prov_old))
                continue
            if not same:
                new[f] = h
                ai_value[f] = old
                corrected = True
            elif filled:
                new[f] = h
            new["provenance"][f] = audit_prov
            changes.append(_change(lid, rid, f, old, h, "corrected" if not same else
                                   "confirmed-filled" if filled else "confirmed-requoted", prov_old))
        keep = [f for f in r["flags"] if not f.startswith(RECOMPUTED)]
        if rid in full:
            new["verified"] = True
            keep = [f for f in keep if f != "model-disagreement"]
        else:
            new["verified"] = False
            keep += [f"audit-checked:{f}" for f in sorted(targeted_fields.get(rid, ()))]
        if rid in rejected:
            keep.append("audit-rejected")
            changes.append(_change("", rid, "row", True, False, "rejected", None))
        if corrected:
            keep.append("audit-corrected")
        if ai_value:
            new["ai_value"] = ai_value
        checked = checks.apply({k2: v2 for k2, v2 in new.items() if k2 not in ("status", "flags")},
                               keep, v, text_dir, abstracts)
        out.append(checked)
    for lid in ambiguous:
        k = key[lid]
        changes.append(_change(lid, k.get("row_id", ""), k.get("field", ""), None, None, "ambiguous", None))
    for lid, rid, f in stale_lines(key):
        changes.append(_change(lid, rid, f, None, None, "stale: paper re-extracted (PRD-04 A7)", None))
    return out, changes


def _change(lid, rid, f, old, new, action, prov):
    return {"sheet_line": lid, "row_id": rid, "field": f, "ai_value": json.dumps(old), "new_value": json.dumps(new),
            "action": action, "ai_provenance": json.dumps(prov, sort_keys=True) if prov is not None else ""}


def apply_problems(verified: list[dict], sheet: list[dict], key: dict, changes: list[dict], tol: float) -> list[str]:
    """AC-3: every sampled value carries Vijay's value; every correction is in the change log."""
    cors, rejected, _ = corrections(sheet, key, tol)
    by_id = {r["row_id"]: r for r in verified}
    logged = {(c["sheet_line"], c["row_id"], c["field"]) for c in changes if c["action"] == "corrected"}
    notapplied = {(c["sheet_line"], c["row_id"], c["field"]) for c in changes if c["action"].startswith("not-applied")}
    probs = []
    for lid, rid, f, h in cors:
        if (lid, rid, f) in notapplied or f == "reference":
            continue
        r = by_id[rid]   # corrections() has already left out rows of re-extracted papers (A7)
        if isinstance(h, tuple):
            ok = r.get(f) is not None and canon(str(r[f])) in {canon(x) for x in h[1]}
        elif f in checks.NUMERIC:
            ok = num_eq(r.get(f), h, tol)
        elif f == "cipher" and r.get("primitive_type") == "ascon" and canon(r.get(f)) == "ascon":
            ok = True
        else:
            ok = r.get(f) == h or (r.get(f) is not None and h is not None and canon(str(r[f])) == canon(str(h)))
        if not ok:
            probs.append(f"{rid} {f}: row has {r.get(f)!r}, sheet {lid} has {h!r}")
        if f in (r.get("ai_value") or {}) and (r["provenance"].get(f) or {}).get("sheet_line") == lid \
                and (lid, rid, f) not in logged:
            probs.append(f"{rid} {f}: corrected but not in the change log")
    for rid in rejected:
        if "audit-rejected" not in by_id[rid]["flags"]:
            probs.append(f"{rid}: NOT-A-ROW but not flagged audit-rejected")
    return probs


# ----------------------------------------------------------------------------- CLI


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="paperc.audit")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("sheet")
    sub.add_parser("check")
    sub.add_parser("score")
    a = sub.add_parser("apply")
    a.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)
    cfg = load_config()
    tol = cfg.get("tolerance", 0.01)

    if args.cmd == "sheet":
        plan = write_sheet()
        print(json.dumps({"lines": plan["lines"], "by_part": plan["lines_by_part"],
                          "random_papers": len(plan["random_papers"]), "random_rows": len(plan["random_rows"]),
                          "random_ascon_papers": len(plan["random_ascon_papers"]),
                          "outlier_rows": len(plan["outlier_rows"]), "targeted_values": len(plan["targeted"]),
                          "targeted_by_stratum": dict(Counter(t["stratum"] for t in plan["targeted"])),
                          "targeted_papers": len({t["row_id"].rsplit("-r", 1)[0] for t in plan["targeted"]}),
                          "no_rows_open": len(plan["no_rows_open"]), "no_rows_abstract": len(plan["no_rows_abstract"])},
                         indent=1))
        return 0
    if args.cmd == "check":
        # AC-1: rebuild in memory and compare bytes (determinism); blind check. Counts only.
        # Once Vijay has filled the sheet, its answer columns are blanked first: the check then
        # proves the fixed columns are the drawn ones, unchanged. Counts only, no values printed.
        lines, key, _ = build(load_inputs(), cfg)
        again = sheet_csv(lines)
        on_disk = (AUDIT / "sheet.csv").read_text()
        filled = sum(1 for l in read_sheet(on_disk) if (l.get("my_value") or "").strip())
        blank = blank_answers(on_disk)
        key_disk = json.loads((AUDIT / "key.json").read_text())
        same = again == blank and json.dumps(key, sort_keys=True) == json.dumps(key_disk, sort_keys=True)
        probs = blind_problems(blank, key_disk, read_jsonl(ROWS))
        print(f"deterministic (same seed -> same sheet and key): {'yes' if same else 'NO'}")
        print(f"blind check: {len(probs)} problems in {len(key_disk)} lines")
        print(f"answered lines (my_value not empty): {filled} of {len(key_disk)}")
        for p in probs[:20]:
            print("  " + p)
        return 0 if same and not probs else 1
    require_c3()
    sheet = read_sheet((AUDIT / "sheet.csv").read_text())
    key = json.loads((AUDIT / "key.json").read_text())
    plan = json.loads((AUDIT / "plan.json").read_text())
    if args.cmd == "score":
        rows = score(sheet, key, plan, tol)
        (AUDIT / "scores.csv").write_text(scores_csv(rows))
        print(f"wrote audit/scores.csv ({len(rows)} lines)")
        return 0
    rows = read_jsonl(ROWS)
    if args.check:
        verified = read_jsonl(VERIFIED)
        with open(AUDIT / "changes.csv", newline="") as f:
            changes = list(csv.DictReader(f))
        probs = apply_problems(verified, sheet, key, changes, tol)
        print(f"AC-3: {len(probs)} problems")
        for p in probs[:20]:
            print("  " + p)
        return 1 if probs else 0
    verified, changes = apply(rows, sheet, key, plan, tol)
    VERIFIED.write_text("".join(json.dumps(r, sort_keys=True, ensure_ascii=False) + "\n" for r in verified))
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=CHANGE_COLUMNS, lineterminator="\n")
    w.writeheader()
    w.writerows(changes)
    (AUDIT / "changes.csv").write_text(buf.getvalue())
    print(json.dumps({"rows": len(verified), "verified": sum(1 for r in verified if r["verified"]),
                      "changes": dict(Counter(c["action"] for c in changes))}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
