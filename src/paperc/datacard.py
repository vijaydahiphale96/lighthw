"""PRD-20 FR-10: the Hugging Face data card (dataset/README.md), generated from the exported data.

    python -m paperc.datacard <dataset dir> [--results results/paper-2]

Every count, date, model and precision in the card is read from the dataset, models.yaml or the
generated T9 table; the prose around them is fixed text. The benchmark name and the DOI stay
placeholders until the author sets `name` and `doi` in config/release.yaml (FR-8, FR-13).
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from collections import defaultdict
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]


def _jsonl(p: Path) -> list[dict]:
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()] if p.exists() else []


def _t9(results: Path) -> list[dict]:
    p = results / "tables" / "T9.csv"
    if not p.exists():
        return []
    body = "\n".join(l for l in p.read_text().splitlines() if not l.startswith("#"))
    return list(csv.DictReader(io.StringIO(body)))


def card(ds: Path, results: Path, cfg: dict, models: list[dict]) -> str:
    counts = json.loads((ds / "counts.json").read_text())
    gens = _jsonl(ds / "data" / "generations.jsonl")
    run_id = cfg["run_id"]
    name = cfg.get("name") or "[benchmark name pending: PRD-20 FR-8]"
    doi = cfg.get("doi") or "[DOI pending: minted by the author at the v1.0 release]"
    pol = (cfg.get("raw_text") or {})
    published = sorted(k for k, v in (pol.get("models") or {}).items() if v == "publish")

    per_model = defaultdict(lambda: {"calls": 0, "r0": 0, "providers": set(), "first": None, "last": None,
                                     "slugs": set()})
    for g in gens:
        m = per_model[g["model_key"]]
        m["calls"] += 1
        m["r0"] += g.get("round", 0) == 0
        m["providers"].add(g.get("provider") or "?")
        m["slugs"].add(g.get("slug_returned") or g.get("slug_requested") or "?")
        day = (g.get("created_utc") or "")[:10]
        if day:
            m["first"] = min(filter(None, [m["first"], day]))
            m["last"] = max(filter(None, [m["last"], day]))

    configs = "\n".join(f"  - config_name: {t}\n    data_files: data/{t}.parquet" for t in sorted(counts))
    lines = [
        "---",
        "license: cc-by-4.0",
        "language: [en]",
        "pretty_name: " + json.dumps(name),
        "tags: [cryptography, code-generation, llm-evaluation, ascon, ml-kem, timing-side-channels]",
        "configs:",
        configs,
        "---",
        "",
        f"# {name}: LLM-written Ascon-AEAD128 and ML-KEM-768 implementations (run `{run_id}`)",
        "",
        "> **Warning: the code in this dataset is insecure and must not be used.** It was written by language",
        "> models, most of it has not been reviewed, and the checks found timing leaks, broken ciphers and",
        "> memory-safety bugs in it. It is published only to measure and reproduce those failures.",
        "",
        f"DOI: {doi}. Code: the measurement harness (Apache-2.0) that produced every row.",
        "",
        "## Motivation",
        "",
        "NIST finalized two new cryptographic standards in 2024 and 2025: SP 800-232 (Ascon-AEAD128) and",
        "FIPS 203 (ML-KEM). This dataset records how language models implement them in C: whether the code",
        "is correct against the official vectors, whether it implements or targets the older versions",
        "(Ascon v1.2, Kyber round 3), whether it breaks silently in ways the model's own self-test misses,",
        "and whether it leaks secrets through timing on four targets (x86-64, arm64, Cortex-M4, Cortex-M0).",
        "",
        "## Composition",
        "",
        "| Table | Rows | One row per |",
        "|---|---|---|",
    ]
    per = {"generations": "API call (round 0 and self-repair rounds), with the response text or its SHA-256",
           "samples": "extracted file per sample round (`impl.c`, `selftest.c`, `extract.json`)",
           "labels": "sample round: build, run and correctness label (PRD-04)",
           "breakage": "sample round: silent-breakage checks (PRD-05)",
           "divcount": "sample round × target × optimization: divide instructions (PRD-07)",
           "divcount_summary": "sample round: divide summary (PRD-07)",
           "taint": "sample round × architecture × build: Valgrind secret-taint reports (PRD-08)",
           "taint_summary": "sample round: taint summary (PRD-08)",
           "taint_reference": "reference control: taint baseline (PRD-08)",
           "timing": "measured round × platform × test: emulated Cortex-M0 cycles and dudect (PRD-10)",
           "patterns": "sample round: static leak-pattern hits (PRD-09)",
           "audit": "blind hand-audit item, with sample, model and condition restored (PRD-18)",
           "prompts": "prompt cell (algorithm × condition): the rendered prompt and its SHA-256"}
    for t in sorted(counts):
        lines.append(f"| `{t}` | {counts[t]} | {per.get(t, '')} |")
    lines += [
        "",
        "Every table joins on `sample_id` (`<run>/<model>/<algorithm>/<condition>/<index>`) and `round`.",
        "Nested fields are JSON strings. `oracles_manifest.json`, `env.json` and `toolchain.json` pin the",
        "official vectors, the environment and every tool version; `audit_guidelines.md` and",
        "`audit_scores.jsonl` are the audit's rules and per-check counts.",
        "",
        "## Collection",
        "",
        "All calls went through OpenRouter, each model pinned to one provider endpoint with fallbacks off,",
        "with frozen prompts (3 conditions: zero-shot, security-aware, spec-in-prompt) and 10 samples per",
        "model, algorithm and condition. The four flagship models also got up to five self-repair rounds",
        "fed only compiler errors and their own self-test's output.",
        "",
        "| Model | Role | Requested slug | Effort | Provider | Calls (round 0) | Dates (UTC) |",
        "|---|---|---|---|---|---|---|",
    ]
    for m in models:
        s = per_model.get(m["key"])
        if not s:
            continue
        lines.append(f"| {m['short']} | {m['role']} | `{m['slug']}` | {m.get('reasoning_effort') or 'none'} | "
                     f"{', '.join(sorted(s['providers']))} | {s['calls']} ({s['r0']}) | "
                     f"{s['first']} – {s['last']} |")
    lines += [
        "",
        "## Labels and their validated precision",
        "",
        "Labels and flags are automatic (definitions in the harness PRDs). A stratified random sample was",
        "hand-checked blind (model and condition hidden) by one annotator. Precision per check, with 95%",
        "Wilson intervals (T9):",
        "",
        "| Check | Audited | Precision |",
        "|---|---|---|",
    ]
    for r in _t9(results):
        if r.get("precision.k") in (None, ""):
            continue
        lines.append(f"| `{r['row']}` | {r['audited']} | {r['precision.k']}/{int(r['confirmed']) + int(r['false-positive'])}"
                     f" ({r['precision.pct']}%, {r['precision.lo']}–{r['precision.hi']}%) |")
    lines += [
        "",
        "## Intended uses",
        "",
        "- Reproducing the paper's tables and figures, and checking its claims.",
        "- Measuring new models with the same prompts and checks (`make add-model` in the harness).",
        "- Research on detecting outdated, broken or variable-time cryptographic code.",
        "",
        "Not intended: using any of this code, training models to imitate it, or presenting it as reviewed",
        "or upstream open-source code.",
        "",
        "## Limitations",
        "",
        "- Cortex-M0 timing comes from an emulated cycle model, not a physical board; host timing (dudect) was",
        "  measured on an Apple M2 (in Docker) and on hosted x86-64 CI runners, whose CPUs vary between runs.",
        "- 10 samples per cell; a single annotator for the audit (no inter-rater agreement); the miss estimate",
        "  covers clean-looking code only.",
        "- Models and provider endpoints change behind the same slug; the returned model ID and date are",
        "  logged per call.",
        "- Model families may be recognizable from code style.",
        "",
        "## Raw text and licenses",
        "",
        "The dataset is CC-BY-4.0. Model outputs are released under each provider's terms, recorded in",
        "`TERMS.md`. " + ("Response text and code are released for: " + ", ".join(f"`{p}`" for p in published)
                          + ". " if published else "")
        + "For every other model only SHA-256 hashes of the response and the files are released, and the",
        "check-record fields that quote generated code are redacted.",
        "Oracle vectors keep their upstream licenses (`ascon-c` CC0; `pq-crystals/kyber` CC0 or Apache-2.0;",
        "NIST `ACVP-Server` notice). NIST specification excerpts in the prompts are U.S. government works.",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="paperc.datacard")
    ap.add_argument("dataset", type=Path)
    ap.add_argument("--results", type=Path, default=None)
    a = ap.parse_args(argv)
    cfg = yaml.safe_load((REPO / "config" / "release.yaml").read_text())
    models = yaml.safe_load((REPO / "config" / "models.yaml").read_text())["models"]
    results = a.results or REPO / "results" / cfg["run_id"]
    (a.dataset / "README.md").write_text(card(a.dataset, results, cfg, models))
    print(f"datacard: {a.dataset / 'README.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
