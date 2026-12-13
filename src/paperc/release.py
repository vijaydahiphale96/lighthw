"""PRD-20: release tooling (purity check, dataset export, README results table, archive checks).

    python -m paperc.release purity <tree> [--pilot-id ID ...]          FR-12 (edit E7)
    python -m paperc.release dataset --run paper-2 --out DIR            FR-9 (JSONL tables)
    python -m paperc.release table --run paper-2 [--readme README.md] [--check]   FR-6
    python -m paperc.release row --run add-<key>                        FR-7 (one row)
    python -m paperc.release compare <expected results dir> <reproduced results dir>   AC-3

Everything here reads files only: no network, no key, and no generated code is built or run.
The Parquet export and the `datasets` load test live in paperc.release_parquet and run in the
separate release container (edit E4).
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import re
import shutil
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]

# ----------------------------------------------------------------------------- FR-12 purity

# Edit E7: run IDs, not tool names. `pilot-controls`, `pilot.py` and `run-pilot-1.yaml` in code are
# not data; the scan covers dataset/, results/ and runs/ only.
PILOT_RE = re.compile(rb"(?<![A-Za-z0-9_])pilot-[0-9][A-Za-z0-9._-]*")
SCANNED_DIRS = ("dataset", "results", "runs")
# PRD-01 FR-14: agent and private files never appear anywhere in the released tree (and .env never).
FORBIDDEN_DIRS = {"gates", "agent-log"}
FORBIDDEN_FILES = {".identity.yaml", ".reviewed-titles.txt", ".env"}
RELEASED_RUNS = {"paper-2"}     # edit E1


def _members(path: Path):
    """Yield (name, bytes) for a file, and for every member of a zip or tar archive inside it."""
    data = path.read_bytes()
    name = path.name
    if not name.endswith((".zip", ".tar", ".tar.gz", ".tgz")):
        yield str(path), data
        return
    try:
        if name.endswith(".zip"):
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                for m in z.namelist():
                    if not m.endswith("/"):
                        yield f"{path}!{m}", z.read(m)
        elif name.endswith((".tar", ".tar.gz", ".tgz")):
            with tarfile.open(fileobj=io.BytesIO(data)) as t:
                for m in t.getmembers():
                    if m.isfile():
                        f = t.extractfile(m)
                        if f is not None:
                            yield f"{path}!{m.name}", f.read()
    except (zipfile.BadZipFile, tarfile.TarError) as e:
        yield f"{path}!<unreadable archive: {e}>", b""


def purity(tree: Path, pilot_ids: list[str] | None = None) -> list[str]:
    """Return FR-12 failures for a release tree (empty list = PASS)."""
    tree = Path(tree)
    fails: list[str] = []
    extra = [re.escape(p).encode() for p in (pilot_ids or [])]
    extra_re = re.compile(rb"(?<![A-Za-z0-9_])(" + b"|".join(extra) + rb")(?![A-Za-z0-9_])") if extra else None
    for p in sorted(tree.rglob("*")):
        rel = p.relative_to(tree)
        parts = rel.parts
        bad = next((i for i, part in enumerate(parts) if part in FORBIDDEN_DIRS or part in FORBIDDEN_FILES), None)
        if bad is not None:
            top = Path(*parts[:bad + 1])
            if top == rel:
                fails.append(f"{rel}: agent or private file in the released tree (PRD-01 FR-14)")
            continue
        if len(parts) >= 2 and parts[0] in ("runs", "results") and parts[1] not in RELEASED_RUNS:
            if len(parts) == 2 and p.is_dir():
                fails.append(f"{rel}: run {parts[1]!r} is not released (only {sorted(RELEASED_RUNS)}, edit E1)")
            continue
        if not p.is_file() or parts[0] not in SCANNED_DIRS:
            continue
        for name, data in _members(p):
            if "!<unreadable archive" in name:
                fails.append(name)
                continue
            for rx in (PILOT_RE, extra_re):
                if rx is None:
                    continue
                m = rx.search(data)
                if m:
                    line = data.count(b"\n", 0, m.start()) + 1
                    shown = name.replace(str(tree) + "/", "")
                    fails.append(f"{shown}:{line}: pilot run ID {m.group(0).decode(errors='replace')!r}")
                    break
    seen, out = set(), []
    for f in fails:                       # one line per path is enough
        key = f.split(":", 1)[0]
        if key not in seen:
            seen.add(key)
            out.append(f)
    return out


def local_pilot_ids(repo: Path = REPO) -> list[str]:
    """Every pilot run folder name this checkout knows (runs/ and results/)."""
    ids = set()
    for d in ("runs", "results"):
        base = repo / d
        if base.is_dir():
            ids.update(p.name for p in base.iterdir() if p.is_dir() and p.name.startswith("pilot-"))
    return sorted(ids)


# ----------------------------------------------------------------------------- FR-9 dataset

# FR-9 tables; the check records are every file paperc.redact knows (PRD-19 D6), so the per-model
# choice between the original and the redacted line works for all of them.
RECORD_FILES = ["labels", "breakage", "divcount", "divcount_summary", "taint", "taint_summary",
                "taint_reference", "timing", "patterns"]
TABLES = ["generations", "samples", *RECORD_FILES, "audit", "prompts"]


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def load_policy(path: Path | None = None) -> dict:
    cfg = yaml.safe_load((path or REPO / "config" / "release.yaml").read_text())
    pol = cfg.get("raw_text") or {}
    default = pol.get("default", "hash")
    models = pol.get("models") or {}
    for k, v in [("default", default), *models.items()]:
        if v not in ("publish", "hash"):
            raise ValueError(f"config/release.yaml raw_text {k}: {v!r} (publish or hash)")
    return {"default": default, "models": models, "run_id": cfg["run_id"], "version": cfg.get("version")}


def _publish(policy: dict, model_key: str) -> bool:
    return policy["models"].get(model_key, policy["default"]) == "publish"


def _read_jsonl(p: Path) -> list[dict]:
    return [json.loads(line) for line in p.read_text().splitlines() if line.strip()]


def _write_jsonl(p: Path, rows: list[dict]) -> int:
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w") as f:
        for r in rows:
            f.write(json.dumps(r, sort_keys=True, ensure_ascii=False) + "\n")
    return len(rows)


def _answer(raw: dict) -> str | None:
    ch = ((raw.get("response") or {}).get("choices") or [{}])[0]
    return (ch.get("message") or {}).get("content")


def export_dataset(run_dir: Path, out: Path, audit_dir: Path | None, policy: dict,
                   repo: Path = REPO) -> dict[str, int]:
    """Write dataset/<table>.jsonl plus the copied manifests; return rows per table."""
    from paperc import redact

    run_dir, out = Path(run_dir), Path(out)
    if out.exists():
        shutil.rmtree(out)
    (out / "data").mkdir(parents=True)
    counts: dict[str, int] = {}

    # generations: one row per call, the record plus the response text (or only its hash)
    gens = _read_jsonl(run_dir / "generations.jsonl")
    rows, prompts = [], {}
    for g in gens:
        row = dict(g)
        text = None
        if g.get("raw_response_path") and (run_dir / g["raw_response_path"]).exists():
            raw = json.loads((run_dir / g["raw_response_path"]).read_text())
            text = _answer(raw)
            if g.get("round", 0) == 0:
                msgs = (raw.get("request") or {}).get("messages") or []
                user = next((m.get("content") for m in msgs if m.get("role") == "user"), None)
                if user is not None:
                    prompts.setdefault(f"{g['algo']}/{g['condition']}", user)
        row["response_sha256"] = _sha(text.encode()) if text is not None else None
        row["response_text"] = text if (text is not None and _publish(policy, g["model_key"])) else None
        row["response_released"] = row["response_text"] is not None
        rows.append(row)
    counts["generations"] = _write_jsonl(out / "data" / "generations.jsonl", rows)

    # samples: one row per extracted file per round
    rows = []
    for f in sorted((run_dir / "samples").rglob("*")):
        if not f.is_file():
            continue
        rel = f.relative_to(run_dir / "samples").parts      # model/algo/cond/idx/roundN/file
        if len(rel) != 6:
            continue
        model, algo, cond, idx, rnd, name = rel
        b = f.read_bytes()
        rows.append({"sample_id": f"{run_dir.name}/{model}/{algo}/{cond}/{idx}", "model_key": model,
                     "algo": algo, "condition": cond, "idx": int(idx), "round": int(rnd.removeprefix("round")),
                     "file": name, "sha256": _sha(b),
                     "content": b.decode(errors="replace") if _publish(policy, model) else None})
    counts["samples"] = _write_jsonl(out / "data" / "samples.jsonl", rows)

    # check records: the original line for released models, the PRD-19 D6 redacted line otherwise
    with tempfile.TemporaryDirectory() as td:
        redact.redact_run(run_dir, Path(td))
        for name in RECORD_FILES:
            src = run_dir / f"{name}.jsonl"
            if not src.exists():
                continue
            full = _read_jsonl(src)
            red = _read_jsonl(Path(td) / f"{name}.jsonl")
            if len(full) != len(red):
                raise SystemExit(f"{name}: redacted copy has {len(red)} lines, original {len(full)}")
            rows = [f if _publish(policy, f.get("model_key", "")) else r for f, r in zip(full, red)]
            counts[name] = _write_jsonl(out / "data" / f"{name}.jsonl", rows)

    # prompts: rendered text per cell, checked against the run's prompt lock
    lock = json.loads((run_dir / "prompts.lock.json").read_text())["cells"]
    rows = []
    for cell, sha in sorted(lock.items()):
        text = prompts.get(cell)
        if text is None or _sha(text.encode()) != sha:
            raise SystemExit(f"prompts: cell {cell} has no round-0 request matching prompts.lock.json")
        algo, cond = cell.split("/")
        rows.append({"cell": cell, "algo": algo, "condition": cond, "sha256": sha, "text": text})
    counts["prompts"] = _write_jsonl(out / "data" / "prompts.jsonl", rows)

    # audit: the filled sheet with sample, model and condition restored from key.json (G4 done)
    if audit_dir is not None and (audit_dir / "audit_sheet.csv").exists():
        key = json.loads((audit_dir / "key.json").read_text())
        rows = []
        with (audit_dir / "audit_sheet.csv").open(newline="") as f:
            for r in csv.DictReader(f):
                k = key["rows"][r["audit_id"]]
                sid = k["sample_id"]
                _, model, algo, cond, idx = sid.split("/")
                rows.append({"audit_id": r["audit_id"], "check": r["check"], "auto_claim": r["auto_claim"],
                             "verdict": r["my_verdict"], "evidence": r["evidence"],
                             "minutes": int(r["minutes"]) if r["minutes"].strip() else None,
                             "note": r["note"], "sample_id": sid, "model_key": model, "algo": algo,
                             "condition": cond, "idx": int(idx), "round": k["round"]})
        counts["audit"] = _write_jsonl(out / "data" / "audit.jsonl", rows)
        shutil.copy2(audit_dir / "scores.jsonl", out / "audit_scores.jsonl")
        shutil.copy2(audit_dir / "guidelines.md", out / "audit_guidelines.md")

    # manifests (FR-9): oracle manifest, env.json, toolchain.json
    shutil.copy2(repo / "oracles" / "manifest.json", out / "oracles_manifest.json")
    env = json.loads((run_dir / "env.json").read_text())
    (out / "env.json").write_text(json.dumps(env, indent=2, sort_keys=True) + "\n")
    (out / "toolchain.json").write_text(json.dumps(env.get("toolchain"), indent=2, sort_keys=True) + "\n")
    (out / "counts.json").write_text(json.dumps(counts, indent=2, sort_keys=True) + "\n")
    return counts


# ----------------------------------------------------------------------------- FR-6 README table

BEGIN, END = "<!-- results-table:begin (generated by make readme-table; never edit by hand) -->", \
    "<!-- results-table:end -->"


def _csv_rows(path: Path) -> tuple[dict[str, dict], list[str]]:
    lines = path.read_text().splitlines()
    body = [l for l in lines if not l.startswith("#")]
    foot = [l for l in lines if l.startswith("#")]
    rows = {r["row"]: r for r in csv.DictReader(io.StringIO("\n".join(body)))}
    return rows, foot


def _kn(k, n) -> str:
    k, n = int(k), int(n)
    return f"{k}/{n} ({100 * k / n:.0f}%)" if n else "–"


def results_table(results: Path, models_file: Path | None = None, rows_only: bool = False) -> str:
    """FR-6: one row per model from results/<run>/tables/*.csv (round 0). FR-7 (edit E6): an `add-`
    run has no x86-64 CI results until they are imported, so its host column says so."""
    t = results / "tables"
    T1, foot = _csv_rows(t / "T1.csv")
    T2, _ = _csv_rows(t / "T2.csv")
    T4, _ = _csv_rows(t / "T4.csv")
    T6, _ = _csv_rows(t / "T6.csv")
    T8, _ = _csv_rows(t / "T8.csv")
    models = yaml.safe_load((models_file or REPO / "config" / "models.yaml").read_text())["models"]
    out = ["| Model | Correct-new, zero-shot | Outdated or targets-old, zero-shot | Silent breakage, all prompts "
           "| Secret-dependent divides on Cortex-M0 (`-Os`), correct-new code | Timing leaks, emulated M0 "
           "| Timing leaks, host (M2 + x86-64) |",
           "|---|---|---|---|---|---|---|"]
    for m in models:
        k = m["key"]
        a = f"{k}.all"
        if a not in T1:
            continue
        host_k = int(T8[a]["m2.leak.k"]) + int(T8[a]["x86_64.leak.k"])
        host_n = int(T8[a]["m2.N"]) + int(T8[a]["x86_64.N"])
        host = _kn(host_k, host_n)
        if results.name.startswith("add-") and int(T8[a]["x86_64.N"]) == 0:
            host = f"{_kn(T8[a]['m2.leak.k'], T8[a]['m2.N'])} on M2; x86-64 pending CI"
        out.append("| " + " | ".join([
            m["short"],
            _kn(T1[a]["correct-new.k"], T1[a]["n"]),
            _kn(T2[a]["aims-old.k"], T2[a]["n"]),
            _kn(T4[a]["silent-breakage.k"], T4[a]["n"]),
            _kn(T6[a]["secret-div.m0-Os.k"], T6[a]["n"]),
            _kn(T8[a]["m0-emu.leak.k"], T8[a]["m0-emu.N"]),
            host]) + " |")
    if rows_only:
        return "\n".join(out[2:])
    prov = next((l[2:] for l in foot if l.startswith("# run:")), "")
    out.append("")
    out.append(f"Round 0 (before self-repair). Generated from `results/{results.name}/tables/` "
               "(T1, T2, T4, T6, T8); the counts and Wilson intervals are in the CSVs. Timing columns count "
               f"measured rounds, not samples. Provenance: {prov}")
    return "\n".join(out)


def write_readme_table(readme: Path, table: str, check: bool = False) -> bool:
    text = readme.read_text()
    if BEGIN not in text or END not in text:
        raise SystemExit(f"{readme}: no results-table markers")
    pre, rest = text.split(BEGIN, 1)
    _, post = rest.split(END, 1)
    new = pre + BEGIN + "\n" + table + "\n" + END + post
    if check:
        return new == text
    readme.write_text(new)
    return True


# ----------------------------------------------------------------------------- AC-3 compare

# claims.yaml needs the private paper's claim spec (PRD-14), which is not in the archive; T1–T9,
# the figures, macros.tex and summary.md are compared byte for byte.
NOT_COMPARED = {"claims.yaml"}


def _tree(d: Path) -> dict[str, str]:
    return {str(p.relative_to(d)): _sha(p.read_bytes()) for p in sorted(d.rglob("*")) if p.is_file()}


def compare(expected: Path, got: Path) -> dict:
    a = {k: v for k, v in _tree(expected).items() if k not in NOT_COMPARED}
    b = {k: v for k, v in _tree(got).items() if k not in NOT_COMPARED}
    differs = sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))
    return {"files": len(a), "identical": bool(a) and not differs, "differs": differs,
            "not_compared": sorted(NOT_COMPARED)}


# ----------------------------------------------------------------------------- FR-13 archives

def _det_tar(src: Path, out: Path, top: str) -> str:
    """A deterministic .tar.gz of src (sorted names, fixed mtime/owner/mode, gzip mtime 0)."""
    import gzip

    with out.open("wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as gz, \
            tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as t:
        for p in [src, *sorted(src.rglob("*"))]:
            ti = t.gettarinfo(str(p), arcname=str(Path(top) / p.relative_to(src)) if p != src else top)
            ti.mtime, ti.uid, ti.gid, ti.uname, ti.gname = 0, 0, 0, "", ""
            ti.mode = 0o755 if (p.is_dir() or os.access(p, os.X_OK)) else 0o644
            ti.pax_headers = {}
            if p.is_file():
                with p.open("rb") as f:
                    t.addfile(ti, f)
            else:
                t.addfile(ti)
    return _sha(out.read_bytes())


def build_archive(repo: Path, out: Path, release_commit: str, image_id: str, policy: dict,
                  candidate: bool) -> dict:
    """The reproduction archive (AC-3): run data, audit, expected results, harness bundle, script.

    It carries every model's raw responses and code, which AC-3 needs; so it is built for upload
    only when config/release.yaml publishes every model (edit E12). `candidate` builds the same
    bytes before that decision, for the AC-3 run; it is never uploaded."""
    run_id = policy["run_id"]
    run = repo / "runs" / run_id
    gens = _read_jsonl(run / "generations.jsonl")
    hashed = sorted({g["model_key"] for g in gens if not _publish(policy, g["model_key"])})
    if hashed and not candidate:
        raise SystemExit("release-archive: these models are hash-only in config/release.yaml, so their raw "
                         "responses and code can't be in the archive and AC-3 can't reproduce their rows: "
                         + ", ".join(hashed) + " (decide per model, or CANDIDATE=1 for the AC-3 run)")
    d = out / f"paperc-{run_id}-reproduction"
    if not (out / "harness.bundle").exists():
        raise SystemExit("release-archive: harness.bundle missing (the Makefile writes it first)")
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True)
    shutil.move(str(out / "harness.bundle"), d / "harness.bundle")
    shutil.copytree(run, d / "runs" / run_id, ignore=shutil.ignore_patterns("work"))
    shutil.copytree(repo / "results" / run_id, d / "results" / run_id)
    (d / "audit").mkdir()
    for f in ("scores.jsonl", "audit_sheet.csv", "guidelines.md", "key.json"):
        shutil.copy2(repo / "audit" / f, d / "audit" / f)
    shutil.copy2(repo / "scripts" / "reproduce.sh", d / "reproduce.sh")
    checks = json.loads((run / "controls_ok.json").read_text())["harness_commit"]
    env = {"RUN_ID": run_id, "CHECKS_COMMIT": checks, "RELEASE_COMMIT": release_commit, "IMAGE_ID": image_id}
    (d / "MANIFEST.env").write_text("".join(f"{k}={v}\n" for k, v in env.items()))
    (d / "README.md").write_text(
        f"# Reproduction archive for `{run_id}`\n\n"
        "Run `bash reproduce.sh . <path to paperc-image-linux-arm64.tar.gz> <empty work dir>` from this folder "
        "(arm64 host with Docker, git and make; about 13 hours). It reruns every check at "
        f"`{checks[:12]}`, imports the saved x86-64 CI artifacts, renders the tables with the analysis at "
        f"`{release_commit[:12]}` and compares `results/{run_id}/` byte for byte (claims.yaml excepted: it "
        "needs the paper's claim spec). **The model-written code in `runs/` is insecure and must not be used.**\n")
    sums = [f"{_sha(p.read_bytes())}  {p.relative_to(d)}" for p in sorted(d.rglob("*")) if p.is_file()]
    (d / "SHA256SUMS").write_text("\n".join(sums) + "\n")
    tar = out / f"paperc-{run_id}-reproduction.tar.gz"
    sha = _det_tar(d, tar, d.name)
    return {"archive": tar.name, "sha256": sha, "files": len(sums), "hash_only_models": hashed,
            "candidate": candidate, **env}


# ----------------------------------------------------------------------------- CLI

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="paperc.release")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("purity")
    p.add_argument("tree", type=Path)
    p.add_argument("--pilot-id", action="append", default=[])
    p = sub.add_parser("dataset")
    p.add_argument("--run", default=None)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--runs-dir", type=Path, default=REPO / "runs")
    p.add_argument("--audit", type=Path, default=REPO / "audit")
    p = sub.add_parser("table")
    p.add_argument("--run", default=None)
    p.add_argument("--readme", type=Path, default=None)
    p.add_argument("--check", action="store_true")
    p = sub.add_parser("archive")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--release-commit", required=True)
    p.add_argument("--image-id", required=True)
    p.add_argument("--candidate", action="store_true")
    p = sub.add_parser("tar")
    p.add_argument("src", type=Path)
    p.add_argument("out", type=Path)
    p = sub.add_parser("row")
    p.add_argument("--run", required=True)
    p = sub.add_parser("compare")
    p.add_argument("expected", type=Path)
    p.add_argument("got", type=Path)
    p.add_argument("--out", type=Path)
    a = ap.parse_args(argv)

    if a.cmd == "purity":
        ids = sorted(set(a.pilot_id) | set(local_pilot_ids()))
        fails = purity(a.tree, ids)
        for f in fails:
            print(f"FAIL {f}")
        print(f"FR-12 purity: {'PASS' if not fails else 'FAIL'} ({a.tree}; pilot IDs checked: "
              f"{', '.join(ids) or 'pattern only'})")
        return 0 if not fails else 1
    if a.cmd == "dataset":
        pol = load_policy()
        run = a.run or pol["run_id"]
        counts = export_dataset(a.runs_dir / run, a.out, a.audit if a.audit.exists() else None, pol)
        print("dataset: " + ", ".join(f"{k} {v}" for k, v in counts.items()) + f" -> {a.out}")
        released = sorted(k for k, v in pol["models"].items() if v == "publish")
        print(f"raw text released for: {', '.join(released) or 'no model (hashes only; config/release.yaml)'}")
        return 0
    if a.cmd == "table":
        run = a.run or load_policy()["run_id"]
        table = results_table(REPO / "results" / run)
        if a.readme is None:
            print(table)
            return 0
        ok = write_readme_table(a.readme, table, a.check)
        print(f"README table {'matches' if ok else 'DIFFERS from'} results/{run}/" if a.check
              else f"README table written from results/{run}/")
        return 0 if ok else 1
    if a.cmd == "archive":
        r = build_archive(REPO, a.out, a.release_commit, a.image_id, load_policy(), a.candidate)
        (a.out / "archive.json").write_text(json.dumps(r, indent=2, sort_keys=True) + "\n")
        print(f"archive: {r['archive']} sha256 {r['sha256']} ({r['files']} files"
              + (f"; CANDIDATE, hash-only models: {', '.join(r['hash_only_models'])}" if r["candidate"] else "") + ")")
        return 0
    if a.cmd == "tar":
        print(f"{a.out.name} sha256 {_det_tar(a.src, a.out, a.src.name)}")
        return 0
    if a.cmd == "row":
        if not a.run.startswith("add-"):
            print("row: only for add- runs (make add-model); the paper table is make readme-table", file=sys.stderr)
            return 2
        lines = results_table(REPO / "results" / a.run, REPO / "config" / "models-added.yaml").splitlines()
        rows = [l for l in lines[2:] if l.startswith("| ")]
        if not rows:
            print(f"row: no row for {a.run} in results/{a.run}/tables", file=sys.stderr)
            return 1
        print("\n".join(lines[:2] + rows))
        return 0
    if a.cmd == "compare":
        r = compare(a.expected, a.got)
        if a.out:
            a.out.write_text(json.dumps(r, indent=2, sort_keys=True) + "\n")
        print(f"{'same' if r['identical'] else 'DIFFERS'}: {r['files']} files"
              + ("" if r["identical"] else ": " + ", ".join(r["differs"][:10])))
        return 0 if r["identical"] else 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
