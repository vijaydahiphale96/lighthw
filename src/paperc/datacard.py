"""PRD-10 FR-4: the data card (data/README.md, and the Hugging Face card in build/release/hf/).

    python -m paperc.datacard            prints the card for the current data/

Written for Paper C in place of Paper A's PRD-20 card (REUSED.md). Every count, share and accuracy
figure is read from the files named next to it (screen/included-final.csv, the exported rows,
results/tables/T6-summary.csv, results/tables/amendments.csv, config/*.yaml); the prose around them
is fixed text. A name, URL or DOI that is not set yet prints as a placeholder, never a guess.
"""
from __future__ import annotations

import csv
import io
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
PENDING = "[pending]"


def _csv_rows(p: Path) -> list[dict]:
    if not p.exists():
        return []
    body = "\n".join(line for line in p.read_text().splitlines() if not line.startswith("#"))
    return list(csv.DictReader(io.StringIO(body)))


def _pct(k: int, n: int) -> str:
    return f"{100 * k / n:.1f}%" if n else "n/a"


def _tag_date(base: Path, tag: str) -> str:
    try:
        return subprocess.run(["git", "-C", str(base), "log", "-1", "--format=%ad", "--date=short", tag],
                              capture_output=True, text=True, check=True).stdout.strip() or PENDING
    except (subprocess.CalledProcessError, FileNotFoundError):
        return PENDING


def citation(rel: dict, ds: dict) -> str:
    authors = rel.get("authors") or []
    names = ", ".join(f"{a['given-names']} {a['family-names']}" for a in authors) or "[authors pending]"
    where = f"IACR ePrint {rel['paper']['eprint']}" if rel["paper"].get("eprint") else "preprint, ePrint ID pending"
    return (f"{names}. *{rel['paper']['title']}*. {rel['paper']['year']} ({where}).\n\n"
            f"Dataset: {ds['name']}, version {ds['version']}, DOI {ds.get('doi') or 'pending'}.")


def card(base: Path, data, flat: list[dict], hf: bool = False) -> str:
    rel = yaml.safe_load((base / "config/release.yaml").read_text())
    ds = data.dataset
    papers = list(data.papers.values())
    access = Counter(p.get("access") or "none" for p in papers)
    years = sorted(int(p["year"]) for p in papers if p.get("year"))
    used = [r for r in data.rows if r.excluded is None]
    comp = [r for r in data.rows if r.comparable]
    by_prim = Counter(r.ptype for r in used)
    by_plat = Counter(r.platform or "not stated" for r in used)
    excl = Counter(r.excluded for r in data.rows if r.excluded)
    t6 = {r["key"]: r for r in _csv_rows(base / "results/tables/T6-summary.csv")}
    amend = _csv_rows(base / "results/tables/amendments.csv")
    n_res = len(_csv_rows(base / "resynth/results.csv"))
    n_designs = len({r["design_id"] for r in _csv_rows(base / "resynth/results.csv")})
    from paperc.release import missing_provenance  # noqa: PLC0415
    schema = json.loads((base / "schema/row.json").read_text())
    no_prov = missing_provenance([r.raw for r in data.rows], schema)
    repo = rel.get("repo_url") or "[repository URL pending]"
    name = rel.get("repo_name") or ds["name"]

    def t6line(key: str) -> str:
        r = t6.get(key)
        if not r:
            return PENDING
        ci = f", 95% CI {r['lo']}–{r['hi']}%" if r.get("lo") and r.get("hi") else ""
        return f"{r['k']} of {r['n']} ({r['pct']}%{ci})"

    lines = []
    if hf:
        lines += ["---", "license: cc-by-4.0", "language: [en]", f"pretty_name: {json.dumps(name)}",
                  "tags: [cryptography, lightweight-cryptography, ascon, hardware, fpga, asic, benchmark, "
                  "systematic-review, reproducibility]",
                  f"size_categories: [{'1K<n<10K' if len(flat) >= 1000 else 'n<1K'}]", "configs:"]
        for t in ("implementations", "papers", "resynth"):
            lines += [f"  - config_name: {t}", f"    data_files: data/{t}.parquet"]
        lines += ["---", ""]
    lines += [
        f"# {name}: lightweight block-cipher and Ascon hardware results",
        "",
        f"Version {ds['version']} · DOI {ds.get('doi') or 'pending'} · data CC BY 4.0 · code Apache-2.0 · "
        f"repository {repo}",
        "",
        "One row per hardware implementation (ASIC or FPGA) of a lightweight block cipher or an Ascon variant, "
        "as reported in the published literature, with each value tied to a verbatim quote and the page it "
        "came from, and normalized metrics for comparisons within a node bucket or FPGA family. It comes with "
        "the paper below, a comparison-table tool (`python -m paperc.compare`) and a web page that writes a "
        "ready LaTeX comparison table with BibTeX.",
        "",
        "## What it covers",
        "",
        f"- **Papers:** {len(papers)} included papers (`papers.csv`, from `screen/included-final.csv`), "
        f"published {years[0]}–{years[-1]}; the systematic search covers 2012–2026, and each in-scope "
        "cipher's design paper is included whatever its year.",
        f"- **Rows:** {len(flat)} in `implementations.*`; {len(used)} used in the analysis "
        f"({', '.join(f'{k} {v}' for k, v in sorted(by_prim.items()))}; "
        f"{', '.join(f'{k} {v}' for k, v in sorted(by_plat.items()))}), of which {len(comp)} are comparable "
        "(a cipher on the protocol list, a platform and a node bucket or FPGA family). Left out of the analysis "
        f"and marked in `excluded_by`: {', '.join(f'{k} {v}' for k, v in sorted(excl.items()))}.",
        f"- **Re-synthesis:** {n_designs} open designs, {n_res} flow results (`resynth.csv`): Yosys and ABC on "
        "Nangate45 for gate equivalents, nextpnr out of context on ECP5, and Yosys Xilinx synthesis (LUT counts "
        "only, no timing).",
        "- **Scope:** lightweight block ciphers on the protocol list plus every Ascon variant. Ascon is compared "
        "only with Ascon; masked and threshold designs only with each other.",
        "",
        "## Coverage limits",
        "",
        f"Free copies only, no paid access. Of the {len(papers)} papers, {_pct(access['open'], len(papers))} have "
        f"free full text ({access['open']}), {_pct(access['secondary-only'], len(papers))} only values repeated "
        f"in other papers' comparison tables ({access['secondary-only']}, `provenance_type: secondary`), "
        f"{_pct(access['abstract-only'], len(papers))} only numbers stated in the abstract "
        f"({access['abstract-only']}), and {_pct(access['none'], len(papers))} neither ({access['none']}); "
        "per year and publisher in `sources/coverage.md`.",
        "",
        "## How it was made and how accurate it is",
        "",
        f"A frozen protocol (git tag `protocol-v1`, {_tag_date(base, 'protocol-v1')}; {len(amend)} dated "
        "amendments in `protocol/amendments.md`) defined the search, screening and extraction. A language model "
        "screened titles and abstracts and extracted the rows; a second model from another provider cross-checked "
        "every number; every quote was checked mechanically against the page text. A human then checked a random "
        "sample and every disagreement blind.",
        "",
        f"- Random sample, exact match of checked values: {t6line('random-all')}.",
        f"- Rows that are real implementations: {t6line('is-a-row')}; implementations missed: {t6line('missed')}.",
        f"- Expected wrong among the unchecked values used in comparisons: {t6line('expected-wrong')}. The "
        "`verified` column marks rows a human checked; values not checked may be wrong.",
        "",
        "## Using the files",
        "",
        "- `implementations.csv` / `.parquet`: the schema fields (`schema/row.json`), then `<field>__quote` and "
        "`<field>__page` (and `__from` for values taken from an abstract or the human check), then the analysis "
        "columns: `used`, `excluded_by`, `comparable`, `unusable_fields` (values the analysis does not use: a "
        "failed quote check or an out-of-range value that no human confirmed), and `norm_*` (list cipher, "
        "comparison group, area in kGE or the FPGA unit, throughput per area at fmax, bits per cycle per area, "
        "energy per bit). `cmp_*` are the display strings of the comparison tool. Lists are `;`-separated.",
        f"- **Values without a quote:** {len(no_prov)} values that `schema/row.json` says need provenance have "
        f"none ({', '.join(f'{k} {v}' for k, v in sorted(Counter(f for _, f in no_prov).items()))}); these "
        "rows fail the schema and are marked `schema-invalid`." if no_prov else
        "- Every value that `schema/row.json` says needs provenance has a quote and a page.",
        "- `implementations.jsonl`: the same rows in the nested form `schema/row.json` validates.",
        "- To reproduce the paper's comparisons, keep rows with `used` true and leave out the values named in "
        "`unusable_fields`; never compare across groups, block ciphers with Ascon, or protected with unprotected.",
        "- **Quotes:** the `__quote` columns are short verbatim excerpts of the source papers, included only to show "
        "where each value came from. Their copyright stays with the source papers' authors and publishers; the "
        "CC BY 4.0 licence covers the dataset's own content, not those excerpts.",
        "",
        "## Adding rows",
        "",
        "New rows come as pull requests (`CONTRIBUTING.md`): one paper with its DOI, each value with a quote and "
        "a page, checked by CI against the schema. They are marked `source: contributed` and merged into minor "
        "versions; the dataset is refreshed once a year.",
        "",
        "## How to cite",
        "",
        "If you use this dataset or the comparison tables it produces, please cite the paper and the source "
        "papers of the rows you use (each row's `bibtex_key` in `papers.csv`).",
        "",
        citation(rel, ds),
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    from paperc import analyze, release  # noqa: PLC0415
    data = analyze.load(REPO)
    flat, _, _ = release.export_rows(data)
    sys.stdout.write(card(REPO, data, flat))
    return 0


if __name__ == "__main__":
    sys.exit(main())
