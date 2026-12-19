"""PRD-10 FR-6b, FR-6c, edit L4: the static comparison page in docs/ and the checklist in checklist/.

    python -m paperc.webpage [--base .]       writes docs/spec.json, docs/data/*, checklist/*
    make web                                  (the same, in tool mode)

docs/index.html, docs/app.js, docs/compare.js and docs/style.css are hand-written and never generated.
spec.json carries compare.py's own filters, columns, footer and TeX escapes, so the page and
`python -m paperc.compare` share one spec (tests/test_webpage.py runs docs/compare.js under Node.js
against compare.py). The data files are byte copies of data/ and refs/included.bib. No network.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]


def spec(base: Path) -> dict:
    from paperc import analyze, compare, metrics  # noqa: PLC0415
    from paperc.analysis_c_tables import TEX_ESC  # noqa: PLC0415
    data = analyze.load(base)
    cite = compare.paper_cite(base)
    rel = yaml.safe_load((base / "config/release.yaml").read_text())
    rs = [r for r in data.used() if r.platform in ("asic", "fpga")]
    groups = {p: sorted({r.where for r in rs if r.platform == p and r.where}) for p in ("asic", "fpga")}
    fpga_where = {g: metrics.fpga_family(None, g, loose=True) for g in groups["fpga"]}
    years = sorted(r.year for r in rs if r.year)
    authors = rel.get("authors") or []
    return {
        "generated_by": "python -m paperc.webpage (PRD-10 FR-6b); do not edit",
        "filters": list(compare.FILTERS),
        "columns": [list(c) for c in compare.COLUMNS],
        "footer": compare.footer(data, cite[0] if cite else None),
        "footer_pre": compare.footer_parts(data)[0],
        "footer_post": compare.footer_parts(data)[1],
        "paper_cite": {"key": cite[0], "entry": cite[1]} if cite else None,   # edit L15
        "tex_escape": TEX_ESC,
        "fpga_where": fpga_where,
        "options": {
            "primitive": sorted({r.ptype for r in rs}),
            "cipher": sorted({r.cipher for r in rs if r.cipher}),
            "variant": sorted({r.variant for r in rs if r.variant}),
            "platform": ["asic", "fpga"],
            "where": groups,
            "arch": sorted({r.arch for r in rs}),
            "protection": sorted({r.prot for r in rs}),
            "year": [years[0], years[-1]] if years else [],
        },
        "dataset": {"name": data.dataset["name"], "short_name": data.dataset.get("short_name"),
                    "version": data.dataset["version"], "doi": data.dataset.get("doi")},
        "paper": {"title": rel["paper"]["title"], "year": rel["paper"]["year"], "eprint": rel["paper"].get("eprint"),
                  "authors": [f"{a['given-names']} {a['family-names']}" for a in authors]},
        "repo_url": rel.get("repo_url"),
        "checklist": rel.get("checklist_name"),
    }


def build(base: Path = REPO) -> dict[str, bytes]:
    files: dict[str, bytes] = {
        "docs/spec.json": (json.dumps(spec(base), indent=1, sort_keys=True, ensure_ascii=False) + "\n").encode(),
        "docs/data/implementations.csv": (base / "data/implementations.csv").read_bytes(),
        "docs/data/papers.csv": (base / "data/papers.csv").read_bytes(),
        "docs/data/included.bib": (base / "refs/included.bib").read_bytes(),
    }
    name = yaml.safe_load((base / "config/release.yaml").read_text()).get("checklist_name") or "checklist"
    pdf = (base / "results/checklist-onepage.pdf").read_bytes()
    md = (base / "results/checklist.md").read_bytes()
    for d in ("checklist", "docs/checklist"):
        files[f"{d}/{name}.pdf"] = pdf
        files[f"{d}/{name}.md"] = md
    return files


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="paperc.webpage", description=__doc__.split("\n")[0])
    ap.add_argument("--base", type=Path, default=REPO)
    ap.add_argument("--out", type=Path, default=None, help="write here instead of into --base")
    a = ap.parse_args(argv)
    out = a.out or a.base
    files = build(a.base)
    for rel, b in sorted(files.items()):
        p = out / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b)
    print(f"webpage: {len(files)} files -> {out}/docs, {out}/checklist")
    return 0


if __name__ == "__main__":
    sys.exit(main())
