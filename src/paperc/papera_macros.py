"""PRD-14 FR-1 – FR-5: results/<run_id>/macros.tex, written by `make analyze` (PRD-11 FR-9).

Every key is `<table>.<row>.<column>` exactly as the CSV writes them (edit E2); figure CSVs
have no row column, so their row is the category columns joined with `.`. Each kc() group also
gets `<prefix>.n` (the Wilson denominator PRD-11 used, edit E4) and `<prefix>.ci`. Design keys
(FR-2, edit E5) come from the run's own config, models, env.json, generations and oracle pins;
derived numbers (FR-3, edit E6) from config/numbers.yaml. Values are formatted here, once, by
column type (edit E3), so the paper only prints them; the raw value and the source cell ride
along on each line so paperc.claims can evaluate without recomputing anything.

    \\resdef{<key>}{<raw number or empty>}{<formatted LaTeX>}% src: <file>|<row>|<column>
"""

from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path

import yaml

from paperc.papera_analyze import CONFIG, REPO, AnalyzeError, Ctx, Unit  # CONFIG: PRD-01 edit E2
from paperc.stats import wilson

FIG_VALUES = {"F1": ("k", "n"), "F2": ("k", "n"), "F3": ("k", "n"),
              "F4": ("k_divide", "k_secret_div", "n"), "F5": ("count",)}
KEY_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/+:-]*$")
INT_RE = re.compile(r"^-?\d+$")
NUM_RE = re.compile(r"^-?\d+(\.\d+)?$")
LINE_RE = re.compile(r"^\\resdef\{(?P<key>[^{}]*)\}\{(?P<raw>[^{}]*)\}\{(?P<fmt>.*)\}% src: (?P<src>.*)$")
FILTER_FIELDS = ("model", "role", "algo", "condition", "label", "breakage_flag", "divides", "secret_div",
                 "taint_finding", "pattern_rule", "timing_leak")
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def pfmt(p: float) -> str:
    from paperc.analysis_tables import pfmt as _p  # noqa: PLC0415
    return _p(p).replace("<", "$<$")


def tex_escape(s: str) -> str:
    from paperc.analysis_tables import tex_escape as _e  # noqa: PLC0415
    return _e(s)


class Keys:
    """Ordered key -> (raw, formatted, source); a duplicate key is an error (edit E2)."""

    def __init__(self) -> None:
        self.d: dict[str, tuple[str, str, str]] = {}

    def add(self, key: str, raw: str, fmt: str, src: str) -> None:
        if not KEY_OK.match(key):
            raise AnalyzeError(f"macros: key {key!r} has characters a \\csname key can't carry")
        if key in self.d:
            raise AnalyzeError(f"macros: duplicate key {key!r} ({self.d[key][2]} and {src})")
        self.d[key] = (raw, fmt, src)


def fmt_value(col: str, raw: str) -> tuple[str, str]:
    """(raw number or '', formatted) by column type (edit E3)."""
    last = col.rsplit(".", 1)[-1]
    if NUM_RE.match(raw):
        x = float(raw)
        if last == "pct":
            return raw, f"{x:.1f}\\%"
        if last in ("lo", "hi"):
            return raw, f"{x:.1f}"
        if last in ("p", "p_holm"):
            return raw, pfmt(x)
        return raw, raw
    return "", tex_escape(raw)


def group_values(k: int, n: int) -> dict[str, tuple[str, str]]:
    """Exact pct, lo, hi, ci for k/n (formatted from the exact value, not the 2-decimal CSV)."""
    ci = wilson(k, n)
    p = 100 * k / n
    lo, hi = 100 * ci[0], 100 * ci[1]
    return {"pct": (repr(p), f"{p:.1f}\\%"), "lo": (repr(lo), f"{lo:.1f}"), "hi": (repr(hi), f"{hi:.1f}"),
            "ci": ("", f"{lo:.1f}--{hi:.1f}\\%"), "n": (str(n), str(n))}


def table_keys(keys: Keys, tables) -> None:
    for t in tables:
        src_file = f"tables/{t.tid}.csv"
        for rid, cols in t.rows:
            denoms = t.denoms.get(rid, {})
            done: set[str] = set()
            for col in t.cols:
                raw = cols.get(col, "")
                if raw == "" or col in done:
                    continue  # edit E14: an empty cell defines no key
                prefix, _, last = col.rpartition(".")
                dn = denoms.get(f"{prefix}.n") if last in ("k", "pct", "lo", "hi") else None
                k_raw = cols.get(f"{prefix}.k", "")
                if dn is not None and int(dn) > 0 and INT_RE.match(k_raw):
                    # the whole group at once, exact values, checked against the CSV
                    g = group_values(int(k_raw), int(dn))
                    for part in ("k", "pct", "lo", "hi"):
                        c = f"{prefix}.{part}"
                        if c not in t.cols or cols.get(c, "") == "":
                            continue
                        if part != "k" and abs(float(cols[c]) - float(g[part][0])) > 0.0051:
                            raise AnalyzeError(f"macros: {t.tid} {rid} {c}: CSV {cols[c]} vs exact {g[part][0]}")
                        raw_v, fmt_v = (k_raw, k_raw) if part == "k" else g[part]
                        keys.add(f"{t.tid}.{rid}.{c}", raw_v, fmt_v, f"{src_file}|{rid}|{c}")
                        done.add(c)
                    for part in ("n", "ci"):
                        keys.add(f"{t.tid}.{rid}.{prefix}.{part}", *g[part],
                                 f"{src_file}|{rid}|{prefix}.{part} (PRD-14 E4)")
                    continue
                keys.add(f"{t.tid}.{rid}.{col}", *fmt_value(col, raw), f"{src_file}|{rid}|{col}")


def read_csv_bytes(data: bytes) -> list[dict[str, str]]:
    text = "".join(ln for ln in data.decode().splitlines(keepends=True) if not ln.startswith("#"))
    return list(csv.DictReader(io.StringIO(text)))


def figure_keys(keys: Keys, files: dict[str, bytes]) -> None:
    for fid, values in FIG_VALUES.items():
        data = files.get(f"figures/{fid}.csv")
        if data is None:
            continue
        rows = read_csv_bytes(data)
        if not rows:
            continue
        cats = [c for c in rows[0] if c not in values]
        for i, r in enumerate(rows):
            rid = ".".join(r[c] for c in cats)
            for v in values:
                if r.get(v, "") == "":
                    continue
                keys.add(f"{fid}.{rid}.{v}", *fmt_value(v, r[v]), f"figures/{fid}.csv|line {i + 2}|{v}")
            if "k" in values and INT_RE.match(r.get("k", "")) and INT_RE.match(r.get("n", "")) and int(r["n"]) > 0:
                g = group_values(int(r["k"]), int(r["n"]))
                for part in ("pct", "lo", "hi", "ci"):
                    keys.add(f"{fid}.{rid}.{part}", *g[part], f"figures/{fid}.csv|line {i + 2}|{part} (computed)")


# ---------------------------------------------------------------------------- design keys (FR-2)


def short(s: str | None, n: int = 12) -> str | None:
    return s[:n] if s else s


def run_config(ctx: Ctx, run) -> tuple[dict | None, str]:
    if ctx.synthetic:
        p = run.path / "run.yaml"
    else:
        p = REPO / "config" / f"run-{run.run_id}.yaml"
    return (yaml.safe_load(p.read_text()) if p.exists() else None), str(p.relative_to(p.parents[1]))


def model_entries(synthetic: bool, run_path: Path, repo: Path = REPO) -> dict[str, tuple[str, dict]]:
    """Each model key -> (source file, its entry): runs/<id>/models.yaml for a synthetic run, else
    config/models.yaml, then config/models-added.yaml (PRD-20 FR-7, `make add-model`) for keys the
    frozen file lacks, so an `add-` run finds its model and a paper run's entries are unchanged."""
    if synthetic:
        return {e["key"]: ("runs/<id>/models.yaml", e)
                for e in yaml.safe_load((run_path / "models.yaml").read_text())["models"]}
    out: dict[str, tuple[str, dict]] = {}
    for rel in ("config/models.yaml", "config/models-added.yaml"):
        f = repo / rel
        if f.exists():
            for e in yaml.safe_load(f.read_text()).get("models") or []:
                out.setdefault(e["key"], (rel, e))
    return out


def design_keys(ctx: Ctx) -> tuple[dict[str, tuple[str, str]], list[str]]:
    """key -> (value, source); keys whose value differs across combined runs are dropped."""
    notes: list[str] = []
    per_run: list[dict[str, tuple[str, str]]] = []
    for run in ctx.runs:
        d: dict[str, tuple[str, str]] = {}
        units = [u for u in ctx.units if u.run == run.run_id]
        cfg, cfg_src = run_config(ctx, run)
        if cfg is None:
            notes.append(f"design keys: no {cfg_src}; samples, conditions and repair keys undefined (FR-5)")
        else:
            d["design.samples"] = (str(cfg.get("samples")), cfg_src)
            d["design.conditions"] = (str(len(cfg.get("conditions") or [])), cfg_src)
            d["design.algorithms"] = (str(len(cfg.get("algorithms") or [])), cfg_src)
            d["design.cells-per-model"] = (str(len(cfg.get("conditions") or []) * len(cfg.get("algorithms") or [])
                                               * int(cfg.get("samples") or 0)), cfg_src)
            rep = cfg.get("repair")
            if rep:
                d["design.repair-rounds"] = (str(int(rep.get("max_rounds", 5))), cfg_src)
                d["design.repair-models"] = (str(len(rep.get("models") or [])), cfg_src)
            if cfg.get("budget_cap_usd") is not None:
                d["design.budget-cap-usd"] = (str(cfg["budget_cap_usd"]), cfg_src)
        d["design.generations"] = (str(len(units)), "generations.jsonl (units)")
        d["design.generations-ok"] = (str(sum(1 for u in units if not u.missing)), "generations.jsonl (round-0 ok)")
        dates = sorted(r["created_utc"][:10] for u in units for r in u.records if r.get("created_utc"))
        if dates:
            d["design.run-start"] = (dates[0], "generations.jsonl created_utc")
            d["design.run-end"] = (dates[-1], "generations.jsonl created_utc")
        else:
            notes.append(f"design keys: {run.run_id} generations carry no created_utc; run dates undefined")
        env = run.env
        if env.get("harness_commit"):
            d["design.harness-commit"] = (short(env["harness_commit"]), "env.json harness_commit")
        img = (env.get("toolchain") or {}).get("image_id")
        if img:
            d["design.image-digest"] = (img, "env.json toolchain.image_id")
            d["design.image-digest-short"] = (img.split(":")[-1][:12], "env.json toolchain.image_id")
        served: dict[str, set[str]] = {}
        for u in units:
            for r in u.records:
                if r.get("status") == "ok" and r.get("provider"):
                    served.setdefault(u.model, set()).add(r["provider"])
        for m, provs in served.items():
            d[f"design.model.{m}.served"] = (", ".join(sorted(provs)), "generations.jsonl provider")
        per_run.append(d)

    merged: dict[str, tuple[str, str]] = {}
    for k in sorted({k for d in per_run for k in d}):
        vals = {d[k][0] for d in per_run if k in d}
        if len(vals) == 1 and all(k in d for d in per_run):
            merged[k] = next(d[k] for d in per_run if k in d)
        elif k in ("design.generations", "design.generations-ok"):
            merged[k] = (str(sum(int(d[k][0]) for d in per_run if k in d)), per_run[0][k][1] + ", summed")
        else:
            notes.append(f"design keys: {k} differs across the combined runs; left undefined")

    merged["design.run-id"] = (ctx.run_name, "run ID")
    merged["design.models"] = (str(len(ctx.models)), "models in the run")
    for role in sorted({m.role for m in ctx.models}):
        merged[f"design.models-{role}"] = (str(sum(1 for m in ctx.models if m.role == role)), "models.yaml role")
    by_key = model_entries(ctx.synthetic, ctx.runs[0].path)
    for m in ctx.models:
        models_src, e = by_key[m.key]
        for field, col in (("slug", "slug"), ("short", "short"), ("role", "role"), ("effort", "reasoning_effort"),
                           ("max-tokens", "max_tokens"), ("provider", "provider_order")):
            if col in e:
                merged[f"design.model.{m.key}.{field}"] = (str(e[col]) if e[col] is not None else "none",
                                                           f"{models_src} {m.key}.{col}")
    merged["design.targets"] = (str(len(yaml.safe_load((CONFIG / "divcount.yaml").read_text())["targets"])),
                                "config/divcount.yaml targets")
    if ctx.oracles and ctx.oracles[0] != "unknown" and len(ctx.oracles) == 1:
        merged["design.oracle-manifest"] = (short(ctx.oracles[0]), "labels.jsonl oracle_manifest_sha256")
    pins = REPO / "oracles" / "pins.yaml"
    if pins.exists():
        for name, s in (yaml.safe_load(pins.read_text()).get("sources") or {}).items():
            for field in ("repo", "ref", "commit"):
                if s.get(field):
                    v = short(s[field]) if field == "commit" else str(s[field])
                    merged[f"design.oracle.{name}.{field}"] = (v, f"oracles/pins.yaml {name}.{field}")
    return merged, notes


# ---------------------------------------------------------------------------- derived (FR-3)


def as_list(v) -> list:
    return v if isinstance(v, list) else [v]


def unit_matches(ctx: Ctx, u: Unit, rnd: int, which: str, flt: dict) -> bool:
    from paperc import analysis_tables as T  # noqa: PLC0415
    for field, want in flt.items():
        want = [str(x) for x in as_list(want)]
        anyv = "any" in want
        if field == "model":
            ok = u.model in want
        elif field == "role":
            ok = ctx.model(u.model).role in want
        elif field == "algo":
            ok = u.algo in want
        elif field == "condition":
            ok = u.cond in want
        elif field == "label":
            ok = u.label_at(which)["label"] in want
        elif field == "breakage_flag":
            fl = T.bflags(u, rnd) if rnd in u.breakage else set()
            ok = bool(fl) if anyv else bool(fl & set(want))
        elif field == "divides":
            dc = T.div_counts(ctx, u, rnd) or {}
            ok = any(nonpub > 0 and (anyv or f"{t}-{o}-{c}" in want) for (t, o, c), (nonpub, _) in dc.items())
        elif field == "secret_div":
            sb = T.secret_builds(ctx, u, rnd)
            ok = bool(sb) if anyv else bool(sb & set(want))
        elif field == "taint_finding":
            ok = any(T.taint_finding(ctx, u, rnd, None if a == "any" else a, None) for a in want)
        elif field == "pattern_rule":
            pr = T.pattern_rules(ctx, u, rnd) or set()
            ok = bool(pr) if anyv else bool(pr & set(want))
        elif field == "timing_leak":
            ok = any(T.timing_state(ctx, u, rnd, None if p == "any" else p) == "leak" for p in want)
        else:
            raise AnalyzeError(f"numbers.yaml: unknown filter field {field!r} (edit E6: {', '.join(FILTER_FIELDS)})")
        if not ok:
            return False
    return True


def derived_keys(ctx: Ctx, keys: Keys, numbers: Path | None) -> None:
    if numbers is None or not numbers.exists():
        return
    raw = yaml.safe_load(numbers.read_text()) or {}
    for name, e in (raw.get("derived") or {}).items():
        if not NAME_RE.match(str(name)):
            raise AnalyzeError(f"numbers.yaml: bad name {name!r} (lowercase, digits, hyphens)")
        bad = set(e) - {"text", "round", "denominator", "numerator"}
        if bad:
            raise AnalyzeError(f"numbers.yaml {name}: unknown fields {sorted(bad)}")
        which = {"r0": "r0", "final": "final"}.get(e.get("round", "r0"))
        if which is None:
            raise AnalyzeError(f"numbers.yaml {name}: round must be r0 or final")
        den_f, num_f = e.get("denominator") or {}, e.get("numerator") or {}
        for f in (*den_f, *num_f):
            if f not in FILTER_FIELDS:
                raise AnalyzeError(f"numbers.yaml {name}: unknown filter field {f!r} (edit E6)")
        den = [u for u in ctx.present() if unit_matches(ctx, u, u.round_of(which), which, den_f)]
        num = [u for u in den if unit_matches(ctx, u, u.round_of(which), which, num_f)]
        k, n = len(num), len(den)
        src = f"config/numbers.yaml|{name}|"
        keys.add(f"derived.{name}.k", str(k), str(k), src + "k")
        keys.add(f"derived.{name}.n", str(n), str(n), src + "n")
        if n:
            g = group_values(k, n)
            for part in ("pct", "lo", "hi", "ci"):
                keys.add(f"derived.{name}.{part}", *g[part], src + part)


# ---------------------------------------------------------------------------- output


def build(ctx: Ctx, tables, files: dict[str, bytes], numbers: Path | None) -> tuple[bytes, Keys]:
    keys = Keys()
    table_keys(keys, tables)
    figure_keys(keys, files)
    design, notes = design_keys(ctx)
    for k, (v, src) in design.items():
        keys.add(k, *fmt_value(k, v), src)
    ctx.notes.extend(notes)
    derived_keys(ctx, keys, numbers)
    lines = ["% macros.tex: generated by paperc.analyze (PRD-14 FR-1 - FR-5); do not edit.",
             f"% {ctx.mark()}{len(keys.d)} keys",
             r"\providecommand{\resdef}[3]{\expandafter\gdef\csname res@#1\endcsname{#3}}"]
    for k, (raw, fmt, src) in keys.d.items():
        lines.append(f"\\resdef{{{k}}}{{{raw}}}{{{fmt}}}% src: {src}")
    lines.append("% " + ctx.footer().replace("%", r"\%"))
    return ("\n".join(lines) + "\n").encode(), keys


def read_macros(path: Path) -> dict[str, dict[str, str]]:
    """key -> {raw, fmt, src}, for paperc.claims."""
    out = {}
    for line in path.read_text().splitlines():
        m = LINE_RE.match(line)
        if m:
            out[m["key"]] = {"raw": m["raw"], "fmt": m["fmt"], "src": m["src"]}
    return out


def dumps_json(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))
