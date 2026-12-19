# Code reused from Paper A

PRD-01 FR-5. Copied (not imported) from `paper-a/harness/` at commit `2358557e5fb136666fdcaaafb4918b4493af0f5b`
(Dec 13, 2026). Paper A's folders were never edited. Every copy is renamed `papera` → `paperc`
and `/opt/papera/` → `/opt/paperc/`; nothing else changed unless listed below.

## Modules (`src/paperc/`)

| Module | From | Used by | Notes |
|---|---|---|---|
| `refs` | `src/papera/refs.py` | PRD-08 | Logged search, metadata-only bibliography, `refcheck`, references ledger (edit E1: `refbuild` is not copied; in Paper A it builds C controls) |
| `papera_macros` (was `macros`) | `src/papera/macros.py` | Paper A tests | PRD-07 edit N10 (Dec 18): renamed; Paper C's `macros` is new, same line format so `claims` reads it |
| `claims` | `src/papera/claims.py` | PRD-07, PRD-09 | `evaluate` used by Paper C's `macros.claims` (PRD-07 FR-6). PRD-09 FR-6 (Dec 18): audit mode `tables` (an `audit` entry names the results table behind the claim; Paper A's T9 mode kept for its tests); `macros.claims` passes `paper/refs/evidence.yaml` |
| `paperclaims` | `src/papera/paperclaims.py` | PRD-07, PRD-09 | PRD-09 FR-6 (Dec 18): no run IDs; abstract and `\input` order from `body.tex`; `generated/claims.yaml`; no `models.yaml` allowlist (only `checks/digits-allow.txt`); ledger titled C4 with a Tables line. `test_claims.py`'s two paper-tree tests use the Paper C layout (assertions unchanged), and four Paper C tests are added |
| `datacard` | `src/papera/datacard.py` | PRD-10 | PRD-10 (Dec 18): rewritten for Paper C (FR-4): the card's numbers come from the exported rows, `T6-summary.csv` and `config/*.yaml`; Paper A's LLM-benchmark card is gone |
| `release` | `src/papera/release.py` | PRD-10 | PRD-10 (Dec 18): rewritten for Paper C (FR-3, FR-7, FR-8, edits L2, L3, L6): FR-2 exclusions (also inside archives), schema-required provenance, fresh-output and history checks, dataset export, archive, Hugging Face folder. Paper A's run-ID, redaction and README-table code is gone, and `test_release.py` is replaced by Paper C tests |
| `papera_tablescheck` (was `tablescheck`) | `src/papera/tablescheck.py` | none | PRD-07 edit N10 (Dec 18): renamed; Paper C's `tablescheck` is new (latexmk, `iacrj` and `iacrcc`, same probe idea) |
| `anoncheck` | `src/papera/anoncheck.py` | PRD-09, PRD-10 | |
| `papera_analyze` (was `analyze`) | `src/papera/analyze.py` | support | **Paper A support code** (edit E2), renamed by PRD-07 edit N10 (Dec 18) for the copied Paper A tests; Paper C's `analyze` is new |
| `stats` | `src/papera/stats.py` | support | **Paper A support code** (edit E2), imported by `macros` |
| `analysis_tables`, `analysis_figures` | `src/papera/` | support | **Paper A support code** (edit E2), imported by `papera_analyze` (PRD-07 edit N10: import line changed only) |
| `redact` | `src/papera/redact.py` | support | **Paper A support code** (edit E2), lazily imported by `release.export_dataset` |
| `openrouter` | `src/papera/openrouter.py` | PRD-03, PRD-04 | Client for the `budget` cap guard (edit E4) |

Written fresh for Paper C (not copies): `budget` (FR-6, edit E4), `runmeta` (FR-3, edit E3;
Paper A's depends on its `sandbox`), `checkenv` (FR-7), `venue` (FR-9, FR-10).

PRD-10 (Dec 18) removed the last lazy import of an uncopied Paper A module (`release_parquet`).

**Paper A config kept out of Paper C's `config/`** (edit E2): `analyze` and `macros` read Paper A's
`conditions.yaml`, `models.yaml` and `divcount.yaml` from `analyze.CONFIG` =
`tests/fixtures/papera-config/`, not `config/`, so they never mix with the config PRD-02–04 write.
`test_release` gets Paper A's oracle manifest from `tests/fixtures/papera-repo/` through
`export_dataset`'s `repo=` argument.

## Tests (`tests/`)

| Test | From | Notes |
|---|---|---|
| `test_refs.py`, `test_claims.py`, `test_analyze.py`, `test_release.py`, `test_anoncheck.py` | `tests/` | PRD-07 edit N10: `test_claims` and `test_analyze` import `papera_analyze`/`papera_macros` (import lines only). AC-3. Changes, none to an assertion: the Paper A config and manifest paths above; three PDF fixtures built with `latexmk` and `article[twocolumn]` in place of tectonic and `IEEEtran` (edit E7), and a failed build now fails the test where Paper A skipped it |
| `fixtures/analysis/` | `tests/fixtures/analysis/` | Paper A's synthetic analysis fixture, for `test_claims` and `test_analyze` |
| `fixtures/papera-config/` | `config/conditions.yaml`, `models.yaml`, `divcount.yaml` | Read through `analyze.CONFIG` (edit E2) |
| `fixtures/papera-repo/oracles/manifest.json` | `oracles/manifest.json` | For `test_release` (edit E2) |
| `mock_openrouter.py` | `tests/mock_openrouter.py` | Paper A's catalog snapshot isn't copied: without one it serves a one-model catalog; `/key` limit and `limit_remaining` are settable (edit E4) |
| `test_budget.py`, `test_smoke.py` | new | AC-6 and the edit E2 smoke tests |

## Image (`docker/`)

`Dockerfile`, `write_toolchain.py`, `entrypoint.sh` and the `Makefile` modes are adapted from
Paper A's PRD-01 (same base image digest, APT snapshot approach, hashed lock, hardened run
flags). Paper C drops the C toolchains, Semgrep and dudect, and adds OSS CAD Suite, Node.js,
the Nangate45 liberty, the IACR classes and TeX Live (edit E7, in place of tectonic).
