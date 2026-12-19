"""PRD-07 FR-7: the comparison-table generator.

    python -m paperc.compare [--primitive block-cipher|ascon] [--cipher NAME] [--variant NAME]
        [--platform asic|fpga] [--where NODE-BUCKET-OR-FAMILY] [--arch NAME] [--protection CLASS]
        [--year-from Y] [--year-to Y] [--out DIR] [--base DIR]
    make compare ARGS='--cipher PRESENT --where Artix-7'

Writes <out>/compare.{tex,md,csv} (the same columns and values in each) and <out>/compare.bib,
whose entries are copied from refs/included.bib (PRD-08's fetched metadata via `make sync-bib`,
never typed). Rows follow the analysis rules (FR-4, edit N4): duplicates and audit-rejected rows
are left out, and values that failed their checks without the audit's confirmation are blank.
`rows()` and `render()` are the one shared function PRD-10's web page uses (FR-7).
"""

from __future__ import annotations

import argparse
import csv
import io
import re
import sys
from pathlib import Path

from paperc import metrics
from paperc.analyze import REPO, AnalyzeError, Data, Row, load, num

FILTERS = ("primitive", "cipher", "variant", "platform", "where", "arch", "protection", "year_from", "year_to")
COLUMNS = [  # (id, LaTeX header, Markdown/CSV header)
    ("ref", "Ref.", "ref"), ("year", "Year", "year"), ("cipher", "Cipher", "cipher"), ("variant", "Variant", "variant"),
    ("arch", "Arch.", "architecture"), ("datapath", "Width", "datapath_bits"), ("device", "Device/node", "device_or_node"),
    ("group", "Group", "group"), ("protection", "Prot.", "protection"), ("area", "Area", "area"),
    ("unit", "Unit", "area_unit"), ("fmax", "Fmax", "fmax_mhz"), ("tput", "Tput", "throughput_mbps"),
    ("tput_f", "at MHz", "throughput_freq_mhz"), ("tpa", "T/A", "tput_per_area_at_fmax"),
    ("energy", "pJ/bit", "energy_per_bit_pj"), ("stage", "Stage", "result_stage"), ("pages", "Pages", "pages"),
    ("source", "Source", "source"), ("row_id", "Row", "row_id")]
PAGE_FIELDS = ("area_ge", "luts", "slices", "les", "alms", "fmax_mhz", "throughput_mbps", "power_uw", "latency_cycles")


def match(r: Row, f: dict) -> bool:
    low = lambda s: (s or "").lower()  # noqa: E731
    if f.get("primitive") and r.ptype != f["primitive"]:
        return False
    if f.get("cipher") and low(f["cipher"]) not in (low(r.cipher), low(r.raw.get("cipher"))):
        return False
    if f.get("variant") and low(f["variant"]) != low(r.variant):
        return False
    if f.get("platform") and r.platform != f["platform"]:
        return False
    if f.get("where"):
        w = f["where"]
        want = metrics.fpga_family(None, w, loose=True) if r.platform == "fpga" else w
        if low(r.where) != low(want):
            return False
    if f.get("arch") and low(r.arch) != low(f["arch"]):
        return False
    if f.get("protection") and r.prot != f["protection"]:
        return False
    if f.get("year_from") and (r.year is None or r.year < int(f["year_from"])):
        return False
    if f.get("year_to") and (r.year is None or r.year > int(f["year_to"])):
        return False
    return True


def pages(r: Row) -> str:
    prov = r.raw.get("provenance") or {}
    out = []
    for fld in PAGE_FIELDS:
        if r.clean.get(fld) is None or fld not in prov:
            continue
        p = prov[fld].get("page")
        src = prov[fld].get("from")
        out.append(f"{fld}:{'abstract' if src == 'abstract' else ('audit' if src == 'audit' else p)}")
    return " ".join(out)


def rows(data: Data, f: dict) -> list[dict[str, str]]:
    """The matching rows as display strings, sorted (group, cipher, year, row)."""
    sel = [r for r in data.used() if r.platform in ("asic", "fpga") and match(r, f)]
    sel.sort(key=lambda r: (r.where or "", r.cipher or "", r.year or 0, r.row_id))
    out = []
    for r in sel:
        c = r.clean
        key = data.keys.get(r.paper_id)
        notes = []
        if not key:
            notes.append("no BibTeX entry")
        if "abstract-only" in (r.raw.get("flags") or []):
            notes.append("abstract-only")
        src = r.raw.get("provenance_type") or "primary"
        if r.secondary:
            src += f" (quoted in {r.raw.get('quoted_in')})"
        src += ", verified" if r.verified else ""
        if notes:
            src += "; " + "; ".join(notes)
        out.append({
            "ref": key or "", "year": str(r.year or ""), "cipher": r.cipher or (r.raw.get("cipher") or ""),
            "variant": r.variant or "", "arch": r.arch, "datapath": num(c.get("datapath_bits")),
            "device": str(c.get("device_or_node") or c.get("device_family") or (f"{num(c['node_nm'])} nm" if c.get("node_nm") else "")),
            "group": r.where or "", "protection": r.prot,
            "area": num(r.area * 1000 if r.area is not None and r.area_unit == "kGE" else r.area),
            "unit": "GE" if r.area_unit == "kGE" else (r.area_unit or ""),
            "fmax": num(c.get("fmax_mhz")), "tput": num(c.get("throughput_mbps")),
            "tput_f": num(c.get("throughput_freq_mhz")), "tpa": num(r.tpa), "energy": num(r.energy),
            "stage": c.get("result_stage") or "", "pages": pages(r), "source": src, "row_id": r.row_id})
    return out


def footer_parts(data: Data) -> tuple[str, str]:
    """The footer around the place where the paper's own citation goes (PRD-10 edit L15)."""
    ds = data.dataset
    name = ds.get("short_name") or ds["name"]
    pre = f"Data: {name}, version {ds['version']}, DOI: {ds.get('doi') or 'pending'}. Please cite the {name} paper"
    post = (" and the source papers. T/A = Mbps per area unit (kGE or the FPGA unit) at fmax. "
            # N23 (PRD-09 S16): the expected error of unchecked values travels with every table
            "Values not checked by a human may be wrong (see the paper's extraction-accuracy table); "
            "the verified column marks the checked rows.")
    return pre, post


def footer(data: Data, key: str | None = None) -> str:
    pre, post = footer_parts(data)
    return pre + (f" ({key})" if key else "") + post


def paper_cite(base: Path) -> tuple[str, str] | None:
    """PRD-10 edit L15: (key, BibTeX entry) of the paper itself, once config/release.yaml `paper.bibtex_key`
    is set and release/paper.bib (built from the ePrint record by paperc.refs, never typed) holds it."""
    import yaml  # noqa: PLC0415
    p = base / "config/release.yaml"
    if not p.exists():
        return None
    key = ((yaml.safe_load(p.read_text()) or {}).get("paper") or {}).get("bibtex_key")
    if not key:
        return None
    bp = base / "release/paper.bib"
    entry = bib_entries(bp.read_text()).get(key) if bp.exists() else None
    if not entry:
        raise AnalyzeError(f"compare: paper.bibtex_key {key!r} has no entry in release/paper.bib")
    return key, entry


def bib_entries(bib: str) -> dict[str, str]:
    out = {}
    for chunk in re.split(r"\n(?=@)", bib):
        m = re.match(r"@\w+\{([^,\s]+),", chunk.strip())
        if m:
            out[m.group(1)] = chunk.strip() + "\n"
    return out


def render(data: Data, rs: list[dict[str, str]], cite: tuple[str, str] | None = None) -> dict[str, bytes]:
    """`cite`: the paper's own (key, entry) (edit L15), cited in the footer and first in compare.bib."""
    from paperc.analysis_c_tables import tex  # noqa: PLC0415
    b = io.StringIO()
    w = csv.writer(b, lineterminator="\n")
    w.writerow([c[2] for c in COLUMNS])
    for r in rs:
        w.writerow([r[c[0]] for c in COLUMNS])
    md = ["| " + " | ".join(c[2] for c in COLUMNS) + " |", "|" + "---|" * len(COLUMNS)]
    md += ["| " + " | ".join(r[c[0]].replace("|", "\\|") for c in COLUMNS) + " |" for r in rs]
    key = cite[0] if cite else None
    md += ["", footer(data, key)]
    spec = "l" * len(COLUMNS)
    tx = ["% compare.tex: generated by paperc.compare (PRD-07 FR-7). Needs booktabs and longtable.",
          r"\begingroup\scriptsize\setlength{\tabcolsep}{2pt}", rf"\begin{{longtable}}{{{spec}}}", r"\toprule",
          " & ".join(c[1] for c in COLUMNS) + r" \\", r"\midrule", r"\endhead", r"\bottomrule", r"\endfoot"]
    for r in rs:
        cells = [rf"\cite{{{r['ref']}}}" if (c[0] == "ref" and r["ref"]) else tex(r[c[0]]) for c in COLUMNS]
        tx.append(" & ".join(cells) + r" \\")
    pre, post = footer_parts(data)
    tx += [r"\end{longtable}", r"\par\noindent " + tex(pre) + (rf"~\cite{{{key}}}" if key else "") + tex(post),
           r"\endgroup"]
    entries = bib_entries(data.bib)
    used = sorted({r["ref"] for r in rs if r["ref"]})
    missing = [k for k in used if k not in entries]
    if missing:
        raise AnalyzeError(f"compare: keys not in refs/included.bib: {missing[:5]} (run make sync-bib)")
    own = [cite[1]] if cite else []
    head = ("% compare.bib: entries copied from release/paper.bib (the dataset paper) and refs/included.bib "
            "(fetched metadata); do not edit.\n\n") if cite else \
        "% compare.bib: entries copied from refs/included.bib (PRD-08 fetched metadata); do not edit.\n\n"
    bibtxt = head + \
        "\n".join(own + [entries[k] for k in used if k != key])
    return {"compare.csv": b.getvalue().encode(), "compare.md": ("\n".join(md) + "\n").encode(),
            "compare.tex": ("\n".join(tx) + "\n").encode(), "compare.bib": bibtxt.encode()}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="paperc.compare", description=__doc__.split("\n")[0])
    for f in FILTERS:
        ap.add_argument("--" + f.replace("_", "-"))
    ap.add_argument("--base", type=Path, default=REPO)
    ap.add_argument("--out", type=Path, default=REPO / "build" / "compare")
    ap.add_argument("--no-paper-cite", action="store_true",
                    help="leave the paper's own citation out (edit L15; the anonymous paper never cites itself)")
    a = ap.parse_args(argv)
    try:
        data = load(a.base)
        if not data.bib:
            raise AnalyzeError("refs/included.bib is missing (run make sync-bib)")
        rs = rows(data, {f: getattr(a, f) for f in FILTERS})
        files = render(data, rs, None if a.no_paper_cite else paper_cite(a.base))
    except AnalyzeError as e:
        print(f"compare: {e}", file=sys.stderr)
        return 2
    a.out.mkdir(parents=True, exist_ok=True)
    for name, b in files.items():
        (a.out / name).write_bytes(b)
    print(f"compare: {len(rs)} rows -> {a.out}/compare.{{tex,md,csv,bib}}")
    return 0


if __name__ == "__main__":
    from paperc.compare import main as _main
    sys.exit(_main())
