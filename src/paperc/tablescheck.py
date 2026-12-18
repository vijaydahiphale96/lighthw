"""PRD-07 AC-4 (edit N10): `make tables-check`.

Compiles every results/tables/*.tex in both venue classes, `iacrj` (TCHES, journal=tches,
version=submission) and `iacrcc` (CiC, version=submission), with latexmk from the image's TeX Live,
and fails on any `Overfull \\hbox` or `Float too large` inside a table, or on a failed build.
Tables with up to analysis_c_tables.LONG body rows sit in a float; longer ones are longtables.
Negative controls first: a too-wide and a too-tall probe must each be caught in each class, or the
scan is not seeing warnings. Paper A's version is `papera_tablescheck`.

    python -m paperc.tablescheck [--tables results/tables] [--work build/tablescheck]
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CLASSES = {
    "iacrj": "\\documentclass[journal=tches,version=submission]{iacrj}\n\\license{CC-BY-4.0}\n",
    "iacrcc": "\\documentclass[version=submission]{iacrcc}\n\\license{CC-by}\n",
}
PREAMBLE = ("\\usepackage{booktabs}\n\\usepackage{longtable}\n\\usepackage{array}\n\\title{Tables check}\n"
            "\\begin{document}\n\\maketitle\n")
BAD = re.compile(r"(Overfull \\hbox.*|Float too large.*)")
PROBE_WIDE = ("\\begin{table}[p]\\centering\\begin{tabular}{l}" + "x" * 400 +
              "\\end{tabular}\\caption{probe}\\end{table}\\clearpage\n")
PROBE_TALL = "\\begin{table}[p]\\rule{1pt}{2\\textheight}\\caption{probe}\\end{table}\\clearpage\n"
MARK = "TABLECHECK:"


def is_long(tex: str) -> bool:
    return "\\begin{longtable}" in tex


def body(tables: dict[str, str], probes: bool) -> str:
    parts = []
    if probes:
        parts += [f"\\typeout{{{MARK}probe-wide}}\n", PROBE_WIDE, f"\\typeout{{{MARK}probe-tall}}\n", PROBE_TALL]
    for name, tex in tables.items():
        parts.append(f"\\typeout{{{MARK}{name}}}\n")
        if is_long(tex):
            parts.append(f"\\input{{{name}}}\n\\clearpage\n")
        else:
            parts.append(f"\\begin{{table}}[p]\\centering\n\\input{{{name}}}\n\\caption{{{name}}}\\end{{table}}\n"
                         "\\clearpage\n")
    parts.append(f"\\typeout{{{MARK}end}}\n")
    return "".join(parts)


def compile_doc(work: Path, cls: str, tables: dict[str, str], probes: bool) -> tuple[int, str]:
    work.mkdir(parents=True, exist_ok=True)
    for name, tex in tables.items():
        (work / f"{name}.tex").write_text(tex)
    extra = "\\addkeywords{x}\n" if cls == "iacrj" else "\\keywords{x}\n"
    doc = CLASSES[cls] + PREAMBLE + extra + body(tables, probes) + "\\end{document}\n"
    (work / "check.tex").write_text(doc)
    r = subprocess.run(["latexmk", "-pdf", "-interaction=nonstopmode", "-quiet", "check.tex"], cwd=work,
                       capture_output=True, text=True)
    log = (work / "check.log").read_text(errors="replace") if (work / "check.log").exists() else ""
    return r.returncode, log


def problems(log: str) -> dict[str, list[str]]:
    """Problem lines per table, by the marker printed before each one."""
    out: dict[str, list[str]] = {}
    cur = "preamble"
    for line in log.splitlines():
        if line.startswith(MARK):
            cur = line[len(MARK):].strip()
            continue
        m = BAD.search(line)
        if m:
            out.setdefault(cur, []).append(m.group(1)[:160])
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="paperc.tablescheck", description=__doc__.split("\n")[0])
    ap.add_argument("--tables", type=Path, default=REPO / "results" / "tables")
    ap.add_argument("--work", type=Path, default=REPO / "build" / "tablescheck")
    a = ap.parse_args(argv)
    if not shutil.which("latexmk"):
        print("tables-check: latexmk not found (run make tables-check)", file=sys.stderr)
        return 2
    tables = {p.stem: p.read_text() for p in sorted(a.tables.glob("*.tex"))}
    if not tables:
        print(f"tables-check: no tables in {a.tables} (run make analyze first)", file=sys.stderr)
        return 2
    rc = 0
    for cls in CLASSES:
        # Negative control: both probes must be reported, or the scan is blind.
        _, plog = compile_doc(a.work / f"{cls}-probe", cls, {}, probes=True)
        pp = problems(plog)
        if not any("Overfull" in x for x in pp.get("probe-wide", [])) or \
                not any("Float too large" in x for x in pp.get("probe-tall", [])):
            print(f"tables-check: FAIL {cls}: the probes were not caught ({pp}); the scan can't be trusted")
            rc = 1
            continue
        code, log = compile_doc(a.work / cls, cls, tables, probes=False)
        if code != 0 or f"{MARK}end" not in log:
            print(f"tables-check: FAIL {cls}: build failed (exit {code}); see {a.work / cls / 'check.log'}")
            rc = 1
            continue
        bad = {k: v for k, v in problems(log).items() if k in tables}
        for name, lines in sorted(bad.items()):
            print(f"tables-check: FAIL {cls} {name}: {lines[0]}" + (f" (+{len(lines) - 1})" if len(lines) > 1 else ""))
        if bad:
            rc = 1
        else:
            print(f"tables-check: PASS {cls}: {len(tables)} tables fit (probes caught)")
    return rc


if __name__ == "__main__":
    sys.exit(main())
