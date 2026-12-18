"""PRD-11: analysis, tables and figures.

    python -m paperc.analyze --run <run_id> [--run <run_id> ...]
        [--runs-dir DIR] [--out-dir DIR] [--audit FILE] [--controls-timing FILE] [--f5-sample ID]

Reads runs/<run_id>/ and writes results/<run_id>/ (combined runs: results/<id1>+<id2>/, IDs
sorted): tables/T*.{csv,tex}, figures/F*.{pdf,png,csv} and summary.md. Nothing is written when
an FR-1 check fails. Synthetic fixtures (env.json `synthetic: true`, edit E3) are read from
--runs-dir, may carry their own models.yaml, are stamped SYNTHETIC and are written under
build/analysis/, never results/.

macros.tex and claims.yaml (FR-9) are PRD-14's (edit E1): paperc.macros writes macros.tex from
the tables, figures, design keys and config/numbers.yaml (--numbers), and paperc.claims writes
claims.yaml when the paper's claim spec exists (--spec, default /paper/claims/spec.yaml, mounted
read-only by `make analyze`; --evidence for the novelty references).
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
# Paper C (PRD-01 edit E2): Paper A support code; its config lives with the copied test fixtures
# so it never mixes with Paper C's own config/. PRD-07 replaces this module.
CONFIG = REPO / "tests" / "fixtures" / "papera-config"

LABELS = ("does-not-build", "crashes", "self-inconsistent", "correct-new", "outdated-version",
          "targets-old", "wrong")
ALGOS = ("ascon", "mlkem")
ZERO_SHOT = "zero_shot"
SELF_CONSISTENT = frozenset({"correct-new", "outdated-version", "targets-old", "wrong"})
AIMS_OLD = frozenset({"outdated-version", "targets-old"})
PILOT_MARK = "PILOT – not paper data"
SYNTH_MARK = "SYNTHETIC"
RQ3_FILES = ("divcount", "patterns", "taint", "timing")
MAX_SHORT = 12  # FR-8


class AnalyzeError(Exception):
    """An FR-1 refusal: printed, exit 2, nothing written."""


def read_jsonl(path: Path) -> list[dict] | None:
    if not path.exists():
        return None
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def read_json(path: Path) -> dict | None:
    return json.loads(path.read_text()) if path.exists() else None


@dataclass
class ModelInfo:
    key: str
    short: str
    role: str


@dataclass
class Unit:
    """FR-3: one (model, algorithm, condition, index)."""
    run: str
    model: str
    algo: str
    cond: str
    idx: int
    sample_id: str
    records: list[dict] = field(default_factory=list)   # every generation record, file order
    gens: dict[int, dict] = field(default_factory=dict)  # round -> latest ok record (edit E5)
    labels: dict[int, dict] = field(default_factory=dict)
    breakage: dict[int, dict] = field(default_factory=dict)

    @property
    def missing(self) -> bool:
        return 0 not in self.gens

    def label_at(self, which: str) -> dict | None:
        """which = 'r0' or 'final' (edit E6: the last labeled round)."""
        if not self.labels:
            return None
        return self.labels[0] if which == "r0" else self.labels[max(self.labels)]

    def round_of(self, which: str) -> int | None:
        if not self.labels:
            return None
        return 0 if which == "r0" else max(self.labels)


@dataclass
class Run:
    run_id: str
    path: Path
    env: dict
    budget: dict | None
    repair: dict | None
    rq3: dict[str, list[dict] | None]
    timing_selection: list[tuple[str, str, int]] | None


@dataclass
class Ctx:
    run_ids: list[str]
    pilot: bool
    synthetic: bool
    models: list[ModelInfo]
    conds: list[str]
    units: list[Unit]
    runs: list[Run]
    rq3: dict[str, dict[tuple[str, int], list[dict]] | None]
    repaired: list[str]
    entered: set[str]
    public_path: set[str]
    controls_timing: list[dict] | None
    audit: list[dict] | None
    f5_sample: str | None
    commits: list[str]
    oracles: list[str]
    warnings: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def run_name(self) -> str:
        return "+".join(self.run_ids)

    def mark(self, sep: str = " – ") -> str:
        """FR-2 prefix for captions, titles, CSV footers and the summary header."""
        parts = ([PILOT_MARK] if self.pilot else []) + ([SYNTH_MARK] if self.synthetic else [])
        return "".join(p + sep for p in parts)

    def footer(self) -> str:
        """FR-6: run ID, harness commit and oracle manifest hash."""
        commit = self.commits[0] if len(self.commits) == 1 else "mixed (" + ", ".join(self.commits) + ")"
        oracle = self.oracles[0] if len(self.oracles) == 1 else "mixed (" + ", ".join(self.oracles) + ")"
        return f"run: {self.run_name} · harness: {commit} · oracle manifest: {oracle}"

    def model(self, key: str) -> ModelInfo:
        return next(m for m in self.models if m.key == key)

    def present(self, model: str | None = None, algo: str | None = None, cond: str | None = None) -> list[Unit]:
        """Units with a round-0 label (FR-3: missing units are in no n)."""
        return [u for u in self.units if not u.missing
                and (model is None or u.model == model)
                and (algo is None or u.algo == algo)
                and (cond is None or u.cond == cond)]

    def rq3_for(self, name: str, unit: Unit, rnd: int) -> list[dict] | None:
        table = self.rq3.get(name)
        if table is None:
            return None
        return table.get((unit.sample_id, rnd), [])


# ---------------------------------------------------------------------------- loading


def load_models(path: Path) -> list[ModelInfo]:
    raw = yaml.safe_load(path.read_text())
    out = [ModelInfo(e["key"], e["short"], e.get("role", "other")) for e in raw["models"]]
    for m in out:
        if len(m.short) > MAX_SHORT:
            raise AnalyzeError(f"model {m.key}: short name {m.short!r} is longer than {MAX_SHORT} characters (FR-8)")
    return out


def load_selection(path: Path) -> list[tuple[str, str, int]] | None:
    if not path.exists():
        return None
    out = []
    for line in path.read_text().splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        plat, sid, rnd = line.split("\t")[:3]
        out.append((plat, sid, int(rnd)))
    return out


def load_run(runs_dir: Path, run_id: str) -> tuple[Run, list[Unit]]:
    d = runs_dir / run_id
    if not d.is_dir():
        raise AnalyzeError(f"run folder {d} not found")
    gens = read_jsonl(d / "generations.jsonl")
    labels = read_jsonl(d / "labels.jsonl")
    if gens is None:
        raise AnalyzeError(f"{run_id}: generations.jsonl not found")
    if labels is None:
        raise AnalyzeError(f"{run_id}: labels.jsonl not found")
    breakage = read_jsonl(d / "breakage.jsonl") or []

    units: dict[tuple[str, str, str, int], Unit] = {}
    for r in gens:
        key = (r["model_key"], r["algo"], r["condition"], int(r["idx"]))
        u = units.get(key)
        if u is None:
            u = units[key] = Unit(run_id, *key, sample_id=r["sample_id"])
        elif u.sample_id != r["sample_id"]:
            raise AnalyzeError(f"{run_id}: unit {key} has two sample IDs ({u.sample_id}, {r['sample_id']})")
        u.records.append(r)
        if r.get("status") == "ok":
            u.gens[int(r["round"])] = r
    by_sid = {u.sample_id: u for u in units.values()}

    ok_keys = {(u.sample_id, rnd) for u in units.values() for rnd in u.gens}
    lab_keys: set[tuple[str, int]] = set()
    for rec in labels:
        k = (rec["sample_id"], int(rec["round"]))
        if k not in ok_keys:
            raise AnalyzeError(f"{run_id}: label {k[0]} round {k[1]} has no ok generation")
        lab_keys.add(k)
        by_sid[k[0]].labels[k[1]] = rec
    if ok_keys - lab_keys:
        sid, rnd = sorted(ok_keys - lab_keys)[0]
        raise AnalyzeError(f"{run_id}: ok generation {sid} round {rnd} has no label "
                           f"({len(ok_keys - lab_keys)} in all)")
    for rec in breakage:
        k = (rec["sample_id"], int(rec["round"]))
        if k in lab_keys:
            by_sid[k[0]].breakage[k[1]] = rec
    br_missing = sorted(k for k in lab_keys if k[1] not in by_sid[k[0]].breakage)
    if br_missing:
        sid, rnd = br_missing[0]
        raise AnalyzeError(f"{run_id}: labeled round {sid} round {rnd} has no breakage record "
                           f"({len(br_missing)} in all)")

    run = Run(run_id, d, read_json(d / "env.json") or {}, read_json(d / "budget.json"),
              read_json(d / "repair_summary.json"),
              {name: read_jsonl(d / f"{name}.jsonl") for name in RQ3_FILES},
              load_selection(d / "selection" / "timing.txt"))
    return run, list(units.values())


def rq3_warnings(run: Run, units: list[Unit]) -> list[str]:
    """FR-1 / edit E13: rounds an RQ3 file must hold but doesn't (warnings, not errors)."""
    out = []
    labeled = [(u.sample_id, rnd, rec["label"]) for u in units for rnd, rec in u.labels.items()]
    need = {
        "divcount": {(s, r) for s, r, lab in labeled if lab != "does-not-build"},
        "patterns": {(s, r) for s, r, lab in labeled if lab != "does-not-build"},
        "taint": {(s, r) for s, r, lab in labeled if lab in SELF_CONSISTENT},
    }
    for name, want in need.items():
        recs = run.rq3[name]
        if recs is None:
            continue
        have = {(r["sample_id"], int(r["round"])) for r in recs}
        miss = sorted(want - have)
        if miss:
            out.append(f"{run.run_id}: {len(miss)} round(s) missing from {name}.jsonl, first {miss[0][0]} round {miss[0][1]}")
    if run.rq3["timing"] is not None and run.timing_selection is not None:
        plat_of = {"m0": ("m0-emu",), "host": ("m2-container",)}
        have = {(r["sample_id"], int(r["round"]), r["platform"]) for r in run.rq3["timing"]}
        miss = sorted((s, r, p) for p, s, r in run.timing_selection
                      if not any((s, r, q) in have for q in plat_of.get(p, (p,))))
        if miss:
            out.append(f"{run.run_id}: {len(miss)} selected round(s) missing from timing.jsonl, "
                       f"first {miss[0][0]} round {miss[0][1]} ({miss[0][2]})")
    return out


def build_ctx(run_ids: list[str], runs_dir: Path, audit_path: Path | None,
              controls_timing: Path | None, f5_sample: str | None) -> Ctx:
    if not run_ids:
        raise AnalyzeError("no --run given")
    for rid in run_ids:
        if not rid.startswith(("pilot-", "paper-", "add-")):
            raise AnalyzeError(f"run ID {rid!r} starts with none of pilot-, paper-, add-")
    kinds = {rid.split("-", 1)[0] for rid in run_ids}
    if len(kinds) > 1:
        # PRD-20 edit E6: an added model's run never mixes with the paper or pilot runs either
        raise AnalyzeError("refusing to combine pilot and paper runs" if kinds == {"pilot", "paper"}
                           else f"refusing to combine {' and '.join(sorted(kinds))} runs")
    if len(set(run_ids)) != len(run_ids):
        raise AnalyzeError("the same run ID is given twice")
    run_ids = sorted(run_ids)

    runs, units = [], []
    for rid in run_ids:
        run, us = load_run(runs_dir, rid)
        runs.append(run)
        units.extend(us)
    synth = {bool(r.env.get("synthetic")) for r in runs}
    if len(synth) > 1:
        raise AnalyzeError("refusing to combine synthetic and real runs")
    synthetic = synth.pop()

    seen: dict[tuple, str] = {}
    for u in units:
        k = (u.model, u.algo, u.cond, u.idx)
        if k in seen:
            raise AnalyzeError(f"unit {k} appears in two runs ({seen[k]}, {u.run})")
        seen[k] = u.run

    models = load_models(runs_dir / run_ids[0] / "models.yaml" if synthetic else CONFIG / "models.yaml")
    if kinds == {"add"} and not synthetic:                 # PRD-20 FR-7: entries from make add-model
        models += load_models(CONFIG / "models-added.yaml")
    known = {m.key for m in models}
    unknown = sorted({u.model for u in units} - known)
    if unknown:
        raise AnalyzeError(f"model_key {unknown[0]!r} is not in models.yaml")
    conds = yaml.safe_load((CONFIG / "conditions.yaml").read_text())["conditions"]
    bad = sorted({u.cond for u in units} - set(conds))
    if bad:
        raise AnalyzeError(f"condition {bad[0]!r} is not in conditions.yaml")
    bad = sorted({u.algo for u in units} - set(ALGOS))
    if bad:
        raise AnalyzeError(f"algorithm {bad[0]!r} unknown")

    order = {m.key: i for i, m in enumerate(models)}
    cidx = {c: i for i, c in enumerate(conds)}
    units.sort(key=lambda u: (order[u.model], ALGOS.index(u.algo), cidx[u.cond], u.idx))
    models = [m for m in models if any(u.model == m.key for u in units)]

    rq3: dict[str, dict[tuple[str, int], list[dict]] | None] = {}
    for name in RQ3_FILES:
        if all(r.rq3[name] is None for r in runs):
            rq3[name] = None
            continue
        table: dict[tuple[str, int], list[dict]] = {}
        for r in runs:
            for rec in r.rq3[name] or []:
                table.setdefault((rec["sample_id"], int(rec["round"])), []).append(rec)
        rq3[name] = table

    repaired: set[str] = set()
    entered: set[str] = set()
    for r in runs:
        if r.repair:
            repaired |= set(r.repair.get("models") or [])
            entered |= {s["sample_id"] for s in r.repair.get("samples", []) if s.get("entered")}
    for u in units:
        if any(rnd > 0 for rnd in u.labels):
            repaired.add(u.model)
            if not any(r.repair for r in runs):
                entered.add(u.sample_id)
    repaired_list = [m.key for m in models if m.key in repaired]

    commits, oracles = set(), set()
    for u in units:
        for rec in list(u.labels.values()) + list(u.breakage.values()):
            if rec.get("harness_commit"):
                commits.add(rec["harness_commit"])
        for rec in u.labels.values():
            if rec.get("oracle_manifest_sha256"):
                oracles.add(rec["oracle_manifest_sha256"])
    for table in rq3.values():
        for recs in (table or {}).values():
            commits |= {x["harness_commit"] for x in recs if x.get("harness_commit")}

    dv = yaml.safe_load((CONFIG / "divcount.yaml").read_text())
    ctx = Ctx(run_ids=run_ids, pilot=run_ids[0].startswith("pilot-"), synthetic=synthetic, models=models,
              conds=conds, units=units, runs=runs, rq3=rq3, repaired=repaired_list, entered=entered,
              public_path={k.lower() for k in (dv.get("public_path") or {})},
              controls_timing=read_jsonl(controls_timing) if controls_timing else None,
              audit=read_jsonl(audit_path) if audit_path else None, f5_sample=f5_sample,
              commits=sorted(commits) or ["unknown"], oracles=sorted(oracles) or ["unknown"])
    if len(ctx.commits) > 1:
        ctx.warnings.append(f"FR-6: the run files come from {len(ctx.commits)} harness commits: "
                            + ", ".join(ctx.commits))
    if len(ctx.oracles) > 1:
        ctx.warnings.append("FR-6: labels use more than one oracle manifest: " + ", ".join(ctx.oracles))
    for r in runs:
        ctx.warnings.extend(rq3_warnings(r, [u for u in units if u.run == r.run_id]))
    return ctx


# ---------------------------------------------------------------------------- output


def render(ctx: Ctx, numbers: Path | None = None, spec: Path | None = None,
           evidence: Path | None = None) -> dict[str, bytes]:
    from paperc import analysis_figures, analysis_tables, claims
    from paperc import papera_macros as macros  # noqa: PLC0415 (matplotlib is slow)

    files: dict[str, bytes] = {}
    tables = analysis_tables.all_tables(ctx)
    for t in tables:
        files[f"tables/{t.tid}.csv"] = t.csv(ctx).encode()
        files[f"tables/{t.tid}.tex"] = t.tex(ctx).encode()
    for name, data in analysis_figures.all_figures(ctx).items():
        files[f"figures/{name}"] = data
    files["summary.md"] = analysis_tables.summary(ctx).encode()
    # PRD-14 FR-1 - FR-7
    files["macros.tex"], keys = macros.build(ctx, tables, files, numbers)
    if spec is not None and spec.exists():
        try:
            entries = claims.load_spec(spec)
        except claims.SpecError as e:
            raise AnalyzeError(f"claim spec: {e}") from e
        mac = {k: {"raw": r, "fmt": f, "src": s} for k, (r, f, s) in keys.d.items()}
        files["claims.yaml"] = claims.evaluate(ctx.run_name, mac, entries, claims.load_evidence(evidence),
                                               mark=ctx.mark(), footer=ctx.footer())
    return files


def write(out: Path, files: dict[str, bytes]) -> None:
    for sub, pats in (("tables", ("T*.csv", "T*.tex")), ("figures", ("F*.pdf", "F*.png", "F*.csv")),
                      (".", ("macros.tex", "claims.yaml"))):
        for pat in pats:
            for old in (out / sub).glob(pat):
                old.unlink()
    for rel, data in sorted(files.items()):
        p = out / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(p)


def analyze(run_ids: list[str], runs_dir: Path | None = None, out_dir: Path | None = None,
            audit: Path | None = None, controls_timing: Path | None = None,
            f5_sample: str | None = None, numbers: Path | None = None, spec: Path | None = None,
            evidence: Path | None = None) -> Path:
    runs_dir = runs_dir or REPO / "runs"
    if audit is None:
        audit = runs_dir.parent / "audit" / "scores.jsonl"
    if controls_timing is None:
        controls_timing = runs_dir / "controls" / "timing.jsonl"
    ctx = build_ctx(run_ids, runs_dir, audit, controls_timing, f5_sample)
    if out_dir is None:
        base = REPO / "build" / "analysis" / "results" if ctx.synthetic else REPO / "results"
        out_dir = base / ctx.run_name
    if ctx.synthetic and (REPO / "results") in out_dir.resolve().parents:
        raise AnalyzeError("synthetic runs never write to results/ (edit E3)")
    from paperc.claims import default_paths  # noqa: PLC0415
    if numbers is None:
        numbers = CONFIG / "numbers.yaml"
    if spec is None:
        spec, evidence = default_paths()[0], evidence or default_paths()[1]
    files = render(ctx, numbers, spec, evidence)
    write(out_dir, files)
    for w in ctx.warnings:
        print(f"WARNING {w}", file=sys.stderr)
    for n in ctx.notes:
        print(f"NOTE {n}")
    print(f"analyze: {len(files)} files in {out_dir}")
    return out_dir


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="paperc.analyze", description=__doc__.split("\n")[0])
    ap.add_argument("--run", action="append", default=[], required=True, help="run ID (repeatable)")
    ap.add_argument("--runs-dir", type=Path)
    ap.add_argument("--out-dir", type=Path)
    ap.add_argument("--audit", type=Path, help="audit/scores.jsonl (PRD-18 FR-5) for T9")
    ap.add_argument("--controls-timing", type=Path, help="runs/controls/timing.jsonl for F5")
    ap.add_argument("--f5-sample", help="sample_id for F5 (edit E12)")
    ap.add_argument("--numbers", type=Path, help="PRD-14 FR-3 derived numbers (default config/numbers.yaml)")
    ap.add_argument("--spec", type=Path, help="PRD-14 FR-6 claim spec (default /paper/claims/spec.yaml)")
    ap.add_argument("--evidence", type=Path, help="PRD-13 refs/evidence.yaml (default /paper/refs/evidence.yaml)")
    a = ap.parse_args(argv)
    try:
        analyze(a.run, a.runs_dir, a.out_dir, a.audit, a.controls_timing, a.f5_sample, a.numbers, a.spec,
                a.evidence)
    except AnalyzeError as e:
        print(f"analyze: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
