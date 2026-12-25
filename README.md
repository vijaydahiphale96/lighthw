# LightHW: lightweight cryptography hardware dataset, PRESENT to Ascon

LightHW is a normalized, machine-readable dataset of published FPGA and ASIC implementation results for
lightweight block ciphers and Ascon, built by a logged systematic review. Every value carries a verbatim
quote and the page it came from. With it come a re-synthesis of open designs in one open
flow, a reproducibility audit, the LIGHTREP reporting checklist, and a tool that turns any slice of
the data into a ready LaTeX comparison table with BibTeX.

- **Comparison page:** `docs/`<!-- paper-id -->, live at <https://vijaydahiphale96.github.io/lighthw/><!-- /paper-id -->. Pick a cipher, platform and node or FPGA family, then
  copy the LaTeX or Markdown table and download the BibTeX.
- **Dataset:** `data/` (CSV, Parquet, JSON Lines). Read `data/README.md` first: it says what the
  columns mean, what is covered, how accurate the extraction is, and which rows and values the paper's
  comparisons leave out.
- **Checklist:** `checklist/` (one-page PDF and Markdown).
- **Paper:** *SoK: Lightweight Cryptography Hardware from PRESENT to Ascon — A Normalized Dataset
  and Reproducibility Audit*.<!-- paper-id --> [IACR ePrint 2026/3519](https://eprint.iacr.org/2026/3519).<!-- /paper-id -->

## How to cite

If you use LightHW, its comparison tables or the page, please cite the LightHW paper (GitHub's "Cite this
repository" button gives it, from `CITATION.cff`) and the source papers of the rows you use. `compare`
and the page write all of it for you: the table footer cites the paper, and `compare.bib` holds its entry
and every source paper's (each row's BibTeX key is also in `data/papers.csv`).

<!-- paper-id -->
```bibtex
@misc{dahiphale2026sok,
  author = {Dahiphale, Vijay},
  title = {{SoK: Lightweight Cryptography Hardware from PRESENT to Ascon --- A Normalized Dataset and Reproducibility Audit}},
  howpublished = {Cryptology ePrint Archive, Paper 2026/3519},
  year = {2026},
  url = {https://eprint.iacr.org/2026/3519},
}
```
<!-- /paper-id -->

## Comparison tables from the command line

```bash
make compare ARGS='--cipher PRESENT --platform fpga --where Artix-7'
```

This writes `build/compare/compare.{tex,md,csv,bib}`. The page and this command share one filter
spec and give the same output byte for byte (`make web-test`). Compare only within one node bucket or
FPGA family, never block ciphers with Ascon, and never protected with unprotected designs.

## Reproduce

Everything runs in one pinned Docker image (`make image`; building it needs the network once). The
host needs only `make`, `git` and Docker.

```bash
scripts/reproduce.sh
```

This reruns the analysis from the released data with no network and no keys, and checks that every
table, figure, macro and dataset file is identical to the committed ones. The re-synthesis
(`make flow-fetch`, then `make resynth-all`) is separate: it refetches the third-party designs at
their pinned commits and takes hours.

## What is here

| Folder | What it holds |
|---|---|
| `protocol/`, `schema/` | The review protocol (frozen as git tag `protocol-v1` before the search), its dated amendments, and the row schema |
| `search/`, `screen/` | The logged searches, the screening decisions with reasons, and the PRISMA counts |
| `sources/` | Where each paper's free copy came from, and the coverage report |
| `extract/` | The extracted rows (`rows-verified.jsonl`), the second-model cross-check and the call logs |
| `audit/` | The manual blind audit: sampling plans, sheets, scores and applied corrections |
| `designs/`, `flow/`, `resynth/` | The open designs, the open synthesis flow (Icarus, Yosys, ABC, nextpnr) and its results |
| `results/` | Every table, figure and number in the paper (`make analyze`) |
| `data/`, `docs/`, `checklist/` | The released dataset, the comparison page and the checklist |
| `contrib/` | Rows contributed after the review (see `CONTRIBUTING.md`) |

Not included: PDFs and page texts of the papers, the model request bodies (they hold page text), the
search's raw responses and abstracts, and third-party designs whose license forbids redistribution or
that have none (linked by URL and commit in their `FETCHED.json`).

## Adding results

New rows come as pull requests: one folder per paper with a DOI and, for every value, a quote and a
page. CI checks each pull request. See `CONTRIBUTING.md`. The dataset is versioned (one Zenodo DOI
per version), contributed rows enter minor versions, and it is refreshed once a year.

## How the data was made

A language model screened titles and abstracts and extracted the rows under the frozen protocol; a
second model from another provider cross-checked every number; quotes were checked mechanically
against the page text; and a human checked a random sample and every disagreement blind. The measured
agreement is in `data/README.md` and the paper. An AI assistant also wrote much of the analysis code
under the author's direction.

## Licences

Code: Apache-2.0 (`LICENSE`). Data: CC BY 4.0 (`LICENSE-DATA`, which also covers the quotes and the
third-party designs).
