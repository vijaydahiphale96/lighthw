# Code reused from Paper A

PRD-01 FR-5. Copied (not imported) from `paper-a/harness/` at commit `2358557e5fb136666fdcaaafb4918b4493af0f5b`
(Dec 13, 2026). Paper A's folders were never edited. Every copy is renamed `papera` → `paperc`
and `/opt/papera/` → `/opt/paperc/`; nothing else changed unless listed below.

## Modules (`src/paperc/`)

| Module | From | Used by | Notes |
|---|---|---|---|
| `refs` | `src/papera/refs.py` | PRD-08 | Logged search, metadata-only bibliography, `refcheck`, references ledger (edit E1: `refbuild` is not copied; in Paper A it builds C controls) |
| `macros` | `src/papera/macros.py` | PRD-07 | |
| `claims` | `src/papera/claims.py` | PRD-07 | |
| `paperclaims` | `src/papera/paperclaims.py` | PRD-07, PRD-09 | |
| `datacard` | `src/papera/datacard.py` | PRD-10 | No Paper A test; import smoke test only (edit E2) |
| `release` | `src/papera/release.py` | PRD-10 | Purity rules still name Paper A runs; PRD-10 adapts |
| `tablescheck` | `src/papera/tablescheck.py` | PRD-07 | No Paper A test; import smoke test only (edit E2). Still calls tectonic and Paper A's classes; PRD-07 moves it to `latexmk` and `iacrj` (edit E7) |
| `anoncheck` | `src/papera/anoncheck.py` | PRD-09, PRD-10 | |
| `analyze` | `src/papera/analyze.py` | support | **Paper A support code** (edit E2): `macros`, `claims` and `tablescheck` import it. PRD-07 replaces it with Paper C's analysis |
| `stats` | `src/papera/stats.py` | support | **Paper A support code** (edit E2), imported by `macros` |
| `openrouter` | `src/papera/openrouter.py` | PRD-03, PRD-04 | Client for the `budget` cap guard (edit E4) |

Written fresh for Paper C (not copies): `budget` (FR-6, edit E4), `runmeta` (FR-3, edit E3;
Paper A's depends on its `sandbox`), `checkenv` (FR-7), `venue` (FR-9, FR-10).

Lazy imports in the copies that point at Paper A modules **not** copied (`analysis_tables`,
`analysis_figures`, `redact`, `release_parquet`) are left as they are; PRD-07 and PRD-10
replace the code paths that need them.

## Tests (`tests/`)

| Test | From | Notes |
|---|---|---|
| `test_refs.py`, `test_claims.py`, `test_analyze.py`, `test_release.py`, `test_anoncheck.py` | `tests/` | AC-3 |
| `fixtures/analysis/` | `tests/fixtures/analysis/` | Paper A's synthetic analysis fixture, for `test_claims` and `test_analyze` |
| `mock_openrouter.py` | `tests/mock_openrouter.py` | Paper A's catalog snapshot isn't copied: without one it serves a one-model catalog; `/key` limit and `limit_remaining` are settable (edit E4) |
| `test_budget.py`, `test_smoke.py` | new | AC-6 and the edit E2 smoke tests |

## Image (`docker/`)

`Dockerfile`, `write_toolchain.py`, `entrypoint.sh` and the `Makefile` modes are adapted from
Paper A's PRD-01 (same base image digest, APT snapshot approach, hashed lock, hardened run
flags). Paper C drops the C toolchains, Semgrep and dudect, and adds OSS CAD Suite, Node.js,
the Nangate45 liberty, the IACR classes and TeX Live (edit E7, in place of tectonic).
