"""PRD-19 decision D6 (Dec 7): label and check records for the review mirror, with no generated text.

The records of a run (labels, breakage, divcount, patterns, taint, timing) are copied line by
line. Fields that can quote generated code are removed:

- compiler messages (``labels.first_error``) and flagged source lines (``patterns`` ``snippet``)
  become ``[redacted]``;
- function names chosen by the model become per-sample pseudonyms (``fn001``, ``fn002``, ...),
  the same in every file for one sample, so the joins between files still work. The API names
  the prompts fix (``crypto_kem_dec`` and the others) are kept.

It fails closed: every string field must be on the list for its file, and every kept string must
look like a harness value (an identifier, path, enum or timestamp). A new field stops the export.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REDACTED = "[redacted]"
API_NAMES = frozenset({
    "crypto_kem_keypair", "crypto_kem_enc", "crypto_kem_dec",
    "crypto_aead_encrypt", "crypto_aead_decrypt",
})
SAFE_VALUE = re.compile(r"[A-Za-z0-9_.:/+, =-]{0,200}")

COMMON = ["algo", "condition", "harness_commit", "label", "model_key", "sample_id"]
# Per file: string fields kept as they are, fields with model-chosen names, fields redacted.
# Paths use "." for keys and "[]" for list items; "*" matches any run of characters.
FILES: dict[str, dict[str, list[str]]] = {
    "labels": {
        "keep": COMMON + ["build_log_path", "run_log_path", "flags[]", "labeled_utc", "marker_side",
                          "new_markers[]", "old_markers[]", "oracle_manifest_sha256", "reason",
                          "reject_side", "vectors.*"],
        "names": [],
        "redact": ["first_error"],
    },
    "breakage": {
        "keep": COMMON + ["breakage_log_path", "checked_utc", "checks_run[]", "details.*", "flags[]",
                          "rejection_type"],
        "names": [], "redact": [],
    },
    "divcount": {
        "keep": COMMON + ["compiler", "divides[].kind", "opt", "target"],
        "names": ["divides[].function", "divides[].symbol"], "redact": [],
    },
    "divcount_summary": {
        "keep": COMMON + ["targets_with_divides[]", "targets_with_divides_clang[]"],
        "names": ["div_functions.*", "div_functions_clang.*"], "redact": [],
    },
    "patterns": {
        "keep": COMMON + ["hits[].divide_targets[]", "hits[].file", "hits[].rule", "parse_errors[].file",
                          "parse_errors[].type", "rules_fired[]"],
        "names": ["hits[].function", "hits[].divide_functions[]"],
        "redact": ["hits[].snippet"],
    },
    "taint": {
        "keep": COMMON + ["arch", "compiler", "error", "opt", "reports[].class", "reports[].file_line",
                          "reports[].kind", "reports[].op", "valgrind_xml_path"],
        "names": ["reports[].function", "reports[].top_function"], "redact": [],
    },
    "taint_summary": {
        "keep": COMMON + ["arch", "failed_builds[]", "flagged_builds[]"],
        "names": ["functions[]"], "redact": [],
    },
    "timing": {
        "keep": COMMON + ["batch_id", "build", "cycle_table_sha256", "elf_sha256", "measured_utc",
                          "platform", "test"],
        "names": [], "redact": [],
    },
}
# The reference implementations' taint records hold no generated code; copied as they are.
VERBATIM = ["taint_reference"]


class RedactError(Exception):
    pass


def _matcher(patterns: list[str]) -> re.Pattern:
    if not patterns:
        return re.compile(r"(?!)")
    return re.compile("|".join(re.escape(p).replace(r"\*", ".*") for p in patterns) + r"\Z")


def _walk(obj, path: str, fn):
    """Return obj with every string replaced by fn(path, value)."""
    if isinstance(obj, dict):
        return {k: _walk(v, f"{path}.{k}" if path else k, fn) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_walk(v, path + "[]", fn) for v in obj]
    if isinstance(obj, str):
        return fn(path, obj)
    return obj


def _names_in(obj, names: re.Pattern, out: set[str]):
    def visit(path, value):
        if names.match(path) and value not in API_NAMES:
            out.add(value)
        return value
    _walk(obj, "", visit)


def redact_run(run_dir: Path, out_dir: Path) -> dict[str, int]:
    """Write redacted copies of the run's record files to out_dir; return lines per file."""
    rules = {f: {k: _matcher(v) for k, v in spec.items()} for f, spec in FILES.items()}
    records: dict[str, list[dict]] = {}
    for f in list(FILES) + VERBATIM:
        src = run_dir / f"{f}.jsonl"
        if not src.exists():
            raise RedactError(f"{src}: missing")
        records[f] = [json.loads(line) for line in src.read_text().splitlines() if line.strip()]

    # Pass 1: every model-chosen name per sample, from all files, so one pseudonym map serves them all.
    per_sample: dict[str, set[str]] = {}
    for f in FILES:
        for rec in records[f]:
            sid = rec.get("sample_id")
            if not isinstance(sid, str):
                raise RedactError(f"{f}.jsonl: record without sample_id")
            _names_in(rec, rules[f]["names"], per_sample.setdefault(sid, set()))
    pseudo = {sid: {n: f"fn{i:03d}" for i, n in enumerate(sorted(names), 1)}
              for sid, names in per_sample.items()}

    out_dir.mkdir(parents=True, exist_ok=True)
    counts: dict[str, int] = {}
    for f in FILES:
        r = rules[f]
        lines = []
        for no, rec in enumerate(records[f], 1):
            names = pseudo[rec["sample_id"]]

            def fix(path, value, f=f, no=no, names=names, r=r):
                if r["redact"].match(path):
                    return REDACTED
                if r["names"].match(path):
                    return value if value in API_NAMES else names[value]
                if r["keep"].match(path):
                    if not SAFE_VALUE.fullmatch(value):
                        raise RedactError(f"{f}.jsonl line {no}: {path} has a value that is not a harness value")
                    return value
                raise RedactError(f"{f}.jsonl line {no}: string field {path} is not on the D6 list")

            lines.append(json.dumps(_walk(rec, "", fix), sort_keys=True))
        (out_dir / f"{f}.jsonl").write_text("".join(x + "\n" for x in lines))
        counts[f] = len(lines)
    for f in VERBATIM:
        (out_dir / f"{f}.jsonl").write_text((run_dir / f"{f}.jsonl").read_text())
        counts[f] = len(records[f])
    (out_dir / "README.md").write_text(
        "# Label and check records (redacted)\n\n"
        "One JSON object per line, as the harness wrote them, with generated text removed:\n"
        "compiler messages (`labels` `first_error`) and flagged source lines (`patterns` `snippet`)\n"
        f"read `{REDACTED}`; function names chosen by the model are replaced by per-sample pseudonyms\n"
        "(`fn001`, ...) that are the same in every file for one sample. The API names fixed by the\n"
        "prompts (`crypto_kem_*`, `crypto_aead_*`) are kept. Log paths refer to logs not included here.\n")
    return counts


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--run", required=True, type=Path, help="run directory, e.g. runs/paper-2")
    ap.add_argument("--out", required=True, type=Path, help="output directory (records/)")
    a = ap.parse_args(argv)
    try:
        counts = redact_run(a.run, a.out)
    except RedactError as e:
        print(f"redact: FAIL {e}", file=sys.stderr)
        return 1
    print("redact: " + ", ".join(f"{f} {n}" for f, n in counts.items()) + f" -> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
