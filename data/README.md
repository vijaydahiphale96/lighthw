# Lightweight cryptography hardware dataset (Paper C): lightweight block-cipher and Ascon hardware results

Version 0.1.0-dev · DOI pending · data CC BY 4.0 · code Apache-2.0 · repository [repository URL pending]

One row per hardware implementation (ASIC or FPGA) of a lightweight block cipher or an Ascon variant, as reported in the published literature, with each value tied to a verbatim quote and the page it came from, and normalized metrics for comparisons within a node bucket or FPGA family. It comes with the paper below, a comparison-table tool (`python -m paperc.compare`) and a web page that writes a ready LaTeX comparison table with BibTeX.

## What it covers

- **Papers:** 587 included papers (`papers.csv`, from `screen/included-final.csv`), published 2006–2026; the systematic search covers 2012–2026, and each in-scope cipher's design paper is included whatever its year.
- **Rows:** 1400 in `implementations.*`; 1312 used in the analysis (ascon 218, block-cipher 1094; asic 619, fpga 692, not stated 1), of which 902 are comparable (a cipher on the protocol list, a platform and a node bucket or FPGA family). Left out of the analysis and marked in `excluded_by`: audit-rejected 20, duplicate 64, wrong-source 4.
- **Re-synthesis:** 35 open designs, 140 flow results (`resynth.csv`): Yosys and ABC on Nangate45 for gate equivalents, nextpnr out of context on ECP5, and Yosys Xilinx synthesis (LUT counts only, no timing).
- **Scope:** lightweight block ciphers on the protocol list plus every Ascon variant. Ascon is compared only with Ascon; masked and threshold designs only with each other.

## Coverage limits

Free copies only, no paid access. Of the 587 papers, 27.4% have free full text (161), 8.2% only values repeated in other papers' comparison tables (48, `provenance_type: secondary`), 56.6% only numbers stated in the abstract (332), and 7.8% neither (46); per year and publisher in `sources/coverage.md`.

## How it was made and how accurate it is

A frozen protocol (git tag `protocol-v1`, set before the search; 8 dated amendments in `protocol/amendments.md`) defined the search, screening and extraction. A language model screened titles and abstracts and extracted the rows; a second model from another provider cross-checked every number; every quote was checked mechanically against the page text. A human then checked a random sample and every disagreement blind.

- Random sample, exact match of checked values: 472 of 561 (84.1%, 95% CI 80.9–86.9%).
- Rows that are real implementations: 35 of 40 (87.5%, 95% CI 73.9–94.5%); implementations missed: 3 of 33 (9.1%, 95% CI 3.1–23.6%).
- Expected wrong among the unchecked values used in comparisons: 967 of 4811 (20.1%). The `verified` column marks rows a human checked; values not checked may be wrong.

## Using the files

- `implementations.csv` / `.parquet`: the schema fields (`schema/row.json`), then `<field>__quote` and `<field>__page` (and `__from` for values taken from an abstract or the human check), then the analysis columns: `used`, `excluded_by`, `comparable`, `unusable_fields` (values the analysis does not use: a failed quote check or an out-of-range value that no human confirmed), and `norm_*` (list cipher, comparison group, area in kGE or the FPGA unit, throughput per area at fmax, bits per cycle per area, energy per bit). `cmp_*` are the display strings of the comparison tool. Lists are `;`-separated.
- **Values without a quote:** 114 values that `schema/row.json` says need provenance have none (architecture 17, function 13, latency_basis 78, power_type 4, protection 1, result_stage 1); these rows fail the schema and are marked `schema-invalid`.
- `implementations.jsonl`: the same rows in the nested form `schema/row.json` validates.
- To reproduce the paper's comparisons, keep rows with `used` true and leave out the values named in `unusable_fields`; never compare across groups, block ciphers with Ascon, or protected with unprotected.
- **Quotes:** the `__quote` columns are short verbatim excerpts of the source papers, included only to show where each value came from. Their copyright stays with the source papers' authors and publishers; the CC BY 4.0 licence covers the dataset's own content, not those excerpts.

## Adding rows

New rows come as pull requests (`CONTRIBUTING.md`): one paper with its DOI, each value with a quote and a page, checked by CI against the schema. They are marked `source: contributed` and merged into minor versions; the dataset is refreshed once a year.

## How to cite

If you use this dataset or the comparison tables it produces, please cite the paper and the source papers of the rows you use (each row's `bibtex_key` in `papers.csv`).

[authors pending]. *SoK: Lightweight Cryptography Hardware from PRESENT to Ascon: A Normalized Dataset, Reproducibility Audit, and Reporting Checklist*. 2027 (preprint, ePrint ID pending).

Dataset: Lightweight cryptography hardware dataset (Paper C), version 0.1.0-dev, DOI pending.
