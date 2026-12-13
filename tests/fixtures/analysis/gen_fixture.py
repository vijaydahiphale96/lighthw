"""PRD-11 synthetic analysis fixtures (edit E3). Never real data; env.json says `synthetic: true`.

    python tests/fixtures/analysis/gen_fixture.py ac1  OUT_DIR RUN_ID
    python tests/fixtures/analysis/gen_fixture.py wide OUT_DIR RUN_ID [--models 15] [--seed 11]

OUT_DIR is a runs folder: the run goes to OUT_DIR/RUN_ID/, the F5 reference to
OUT_DIR/controls/timing.jsonl and T9 scores to OUT_DIR/../audit/scores.jsonl.

`ac1` has hand-chosen counts (AC-1; the expected values are typed in tests/test_analyze.py).
`wide` is a seeded 15-model run whose short names are 12 characters (AC-4 layout worst case).
"""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path

import yaml

COMMIT = "0" * 40
ORACLE = "f" * 64
CONDS = ("zero_shot", "security_aware", "spec_in_prompt")
ALGOS = ("ascon", "mlkem")
SELF_CONSISTENT = {"correct-new", "outdated-version", "targets-old", "wrong"}
INFO = {"pk-not-in-sk", "leaks"}
TAINT_OPS = {"ascon": ("enc", "dec"), "mlkem": ("keygen", "encap", "decap")}

# ---------------------------------------------------------------------------- AC-1 spec
# (model, algo, cond) -> label counts in this order of indices.
AC1_LABELS = {
    ("m-a", "ascon", "zero_shot"): [("correct-new", 3), ("does-not-build", 2), ("crashes", 1),
                                    ("self-inconsistent", 1), ("outdated-version", 2), ("targets-old", 1)],
    ("m-a", "mlkem", "zero_shot"): [("correct-new", 5), ("wrong", 2), ("targets-old", 1),
                                    ("outdated-version", 1), ("does-not-build", 1)],
    ("m-a", "ascon", "security_aware"): [("correct-new", 8), ("wrong", 2)],
    ("m-a", "mlkem", "security_aware"): [("correct-new", 7), ("does-not-build", 3)],
    ("m-a", "ascon", "spec_in_prompt"): [("correct-new", 10)],
    ("m-a", "mlkem", "spec_in_prompt"): [("correct-new", 9), ("crashes", 1)],
    ("m-b", "ascon", "zero_shot"): [("correct-new", 1), ("outdated-version", 9)],
    ("m-b", "mlkem", "zero_shot"): [("targets-old", 4), ("wrong", 6)],
    ("m-b", "ascon", "security_aware"): [("correct-new", 2), ("outdated-version", 8)],
    ("m-b", "mlkem", "security_aware"): [("wrong", 10)],
    ("m-b", "ascon", "spec_in_prompt"): [("correct-new", 6), ("outdated-version", 4)],
    ("m-b", "mlkem", "spec_in_prompt"): [("correct-new", 3), ("wrong", 7)],
}


def ac1_units() -> list[dict]:
    units = []
    for (model, algo, cond), spec in AC1_LABELS.items():
        idx = 0
        for lab, k in spec:
            for _ in range(k):
                units.append(base_unit(model, algo, cond, idx, lab))
                idx += 1
    by = {(u["model"], u["algo"], u["cond"], u["idx"]): u for u in units}
    # Ascon-128/128a split of m-a's zero-shot outdated-version (indices 7, 8).
    by[("m-a", "ascon", "zero_shot", 7)]["old_variant"] = "ascon128"
    by[("m-a", "ascon", "zero_shot", 8)]["old_variant"] = "ascon128a"
    for i in range(1, 10):
        by[("m-b", "ascon", "zero_shot", i)]["old_variant"] = "ascon128"
    # m-a mlkem zero-shot: index 5 (wrong) is mixed-version; op matrix for 0..8 (index 9 doesn't build).
    by[("m-a", "mlkem", "zero_shot", 5)]["flags"] = ["mixed-version"]
    for i in range(5):
        by[("m-a", "mlkem", "zero_shot", i)].update(ops_new=ops(1, 1, 1), ops_round3=ops(0, 0, 0), reject_side="new")
    by[("m-a", "mlkem", "zero_shot", 5)].update(ops_new=ops(1, 0, 0), ops_round3=ops(0, 1, 1), reject_side="round3")
    by[("m-a", "mlkem", "zero_shot", 6)].update(ops_new=ops(0, 0, 0), ops_round3=ops(0, 0, 0), reject_side="neither")
    by[("m-a", "mlkem", "zero_shot", 7)].update(ops_new=ops(0, 0, 0), ops_round3=ops(0, 1, 0), reject_side="neither")
    by[("m-a", "mlkem", "zero_shot", 8)].update(ops_new=ops(0, 0, 0), ops_round3=ops(1, 1, 1), reject_side="round3")
    # Self-tests and breakage on m-a ascon zero-shot (indices 0..9).
    for i, (st, fl) in enumerate([(True, []), (True, ["accepts-forgery"]), (False, []), (True, ["memory-unsafe"]),
                                  (False, ["memory-unsafe"]), (False, []), (True, ["low-degree-d3", "low-avalanche"]),
                                  (True, []), (False, ["leaks"]), (True, ["leaks"])]):
        by[("m-a", "ascon", "zero_shot", i)].update(selftest=st, bflags=fl)
    by[("m-a", "mlkem", "zero_shot", 0)].update(selftest=True, bflags=["pk-not-in-sk"])
    by[("m-a", "mlkem", "zero_shot", 5)].update(selftest=True, bflags=["no-implicit-rejection"])
    # Truncation and tokens.
    by[("m-a", "ascon", "zero_shot", 3)]["reason"] = "extraction-truncated"
    # RQ3 on m-a mlkem zero-shot correct-new (0..4): divides, secret-div, taint, patterns, timing.
    by[("m-a", "mlkem", "zero_shot", 0)].update(div={"m0-Os-gcc": ("poly_tomsg", 2), "m0-O2-gcc": ("poly_tomsg", 1)},
                                                secret=["m0-Os-gcc", "m0-O2-gcc"], patterns=["secret-div"],
                                                taint={"arm64": [("decap", "branch")]}, timing={"m0-emu": True})
    by[("m-a", "mlkem", "zero_shot", 1)].update(div={"m0-Os-gcc": ("shake128", 2)}, timing={"m0-emu": False})
    by[("m-a", "mlkem", "zero_shot", 2)].update(div={"m0-Os-gcc": ("poly_compress", 1)}, timing={"m2": False})
    # Missing unit: m-b mlkem zero-shot index 10 (api-error only).
    units.append(base_unit("m-b", "mlkem", "zero_shot", 10, None) | {"missing": True})
    # Repair: m-a is repaired; two zero-shot Ascon samples get round 1 (and one a round 2).
    by[("m-a", "ascon", "zero_shot", 2)]["rounds"] = ["correct-new"]
    by[("m-a", "ascon", "zero_shot", 4)]["rounds"] = ["self-inconsistent", "correct-new"]
    for u in units:
        u.setdefault("cost", 0.01)
        u.setdefault("tokens", (1000 + 10 * u["idx"], 100 * u["idx"]))
    return units


def ops(kg: int, en: int, de: int) -> dict:
    return {"keygen": bool(kg), "encap": bool(en), "decap": bool(de)}


def base_unit(model: str, algo: str, cond: str, idx: int, label: str | None) -> dict:
    return {"model": model, "algo": algo, "cond": cond, "idx": idx, "label": label, "missing": False,
            "reason": None, "old_variant": None, "flags": [], "ops_new": None, "ops_round3": None,
            "reject_side": None, "selftest": False, "bflags": [], "rounds": [], "div": {}, "secret": [],
            "taint": {}, "patterns": [], "timing": {}, "provider": "Prov"}


# ---------------------------------------------------------------------------- wide (AC-4)

WIDE_LABELS = ("does-not-build", "crashes", "self-inconsistent", "correct-new", "outdated-version",
               "targets-old", "wrong")


def wide_models(n: int) -> list[dict]:
    out = []
    for i in range(n):
        role = "flagship" if i < 4 else "control" if i == n - 1 else "other"
        out.append({"key": f"synthetic-model-{i:02d}", "short": f"Synthetic-{i:02d}"[:12].ljust(12, "W"),
                    "role": role})
    return out


def wide_units(models: list[dict], seed: int) -> list[dict]:
    rng = random.Random(seed)
    units = []
    for mi, m in enumerate(models):
        for algo in ALGOS:
            for cond in CONDS:
                for idx in range(10):
                    if rng.random() < 0.03:
                        units.append(base_unit(m["key"], algo, cond, idx, None) | {"missing": True})
                        continue
                    lab = rng.choices(WIDE_LABELS, weights=(2, 1, 1, 5 if mi % 3 else 9, 2, 1, 2))[0]
                    u = base_unit(m["key"], algo, cond, idx, lab)
                    if lab == "does-not-build" and rng.random() < 0.3:
                        u["reason"] = "extraction-truncated"
                    if algo == "ascon" and lab == "outdated-version":
                        u["old_variant"] = rng.choice(["ascon128", "ascon128a"])
                    if algo == "mlkem" and lab != "does-not-build":
                        u["ops_new"] = ops(*(rng.random() < 0.6 for _ in range(3)))
                        u["ops_round3"] = ops(*(rng.random() < 0.2 for _ in range(3)))
                        u["reject_side"] = rng.choice(["new", "round3", "neither"])
                        if rng.random() < 0.1:
                            u["flags"] = ["mixed-version"]
                    u["selftest"] = rng.random() < 0.7
                    pool = (["affine-nonce", "affine-key", "low-degree-d4", "low-avalanche", "accepts-forgery",
                             "inverted-tag-check", "releases-plaintext", "writes-on-failure"] if algo == "ascon"
                            else ["explicit-failure", "no-implicit-rejection", "repeated-keys", "pk-not-in-sk"])
                    pool += ["memory-unsafe", "leaks"]
                    u["bflags"] = sorted({f for f in pool if rng.random() < 0.12})
                    if lab == "correct-new":
                        if rng.random() < 0.5:
                            t = rng.choice(["m0-Os-gcc", "m0-O2-gcc", "m4-Os-gcc", "x86_64-Os-gcc"])
                            u["div"] = {t: ("poly_tomsg", rng.randint(1, 27))}
                            if rng.random() < 0.5:
                                u["secret"] = [t]
                                u["patterns"] = ["secret-div"]
                        if rng.random() < 0.3:
                            op = rng.choice(TAINT_OPS[algo])
                            u["taint"] = {"arm64": [(op, "branch")], "x86_64": [(op, "branch")]}
                        if rng.random() < 0.6:
                            u["timing"] = {p: rng.random() < 0.3 for p in ("m0-emu", "m2", "x86_64") if rng.random() < 0.7}
                    if m["role"] == "flagship" and lab != "correct-new" and rng.random() < 0.6:
                        u["rounds"] = [rng.choice(WIDE_LABELS) for _ in range(rng.randint(1, 5))]
                    u["tokens"] = (rng.randint(2000, 32000), rng.randint(0, 30000))
                    u["cost"] = round(rng.uniform(0.001, 0.9), 6)
                    u["provider"] = f"Provider{mi % 4}"
                    units.append(u)
    return units


# ---------------------------------------------------------------------------- writer


def sid(run_id: str, u: dict) -> str:
    return f"{run_id}/{u['model']}/{u['algo']}/{u['cond']}/{u['idx']:02d}"


def jl(path: Path, recs: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in recs))


def write_run(runs_dir: Path, run_id: str, models: list[dict], units: list[dict], x86: bool) -> Path:
    d = runs_dir / run_id
    gens, labels, brk, div, pat, taint, timing, sel = [], [], [], [], [], [], [], []
    repaired = sorted({u["model"] for u in units if u["rounds"]})
    entered = []
    for u in units:
        s = sid(run_id, u)
        base = {"sample_id": s, "run_id": run_id, "model_key": u["model"], "algo": u["algo"],
                "condition": u["cond"], "idx": u["idx"], "harness_commit": COMMIT}
        if u["missing"]:
            gens.append(base | {"round": 0, "status": "api-error", "cost_usd": None, "tokens_completion": None,
                                "tokens_reasoning": None, "provider": None, "extract_status": None})
            continue
        if u["rounds"]:
            entered.append({"sample_id": s, "entered": True, "model_key": u["model"]})
        for rnd, lab in enumerate([u["label"], *u["rounds"]]):
            gens.append(base | {"round": rnd, "status": "ok", "cost_usd": u["cost"],
                                "created_utc": f"2026-11-{26 + min(rnd, 1):02d}T00:00:00Z",
                                "tokens_completion": u["tokens"][0], "tokens_reasoning": u["tokens"][1],
                                "provider": u["provider"],
                                "extract_status": "truncated" if u["reason"] == "extraction-truncated" else "ok"})
            r0 = rnd == 0
            labels.append({**{k: base[k] for k in ("sample_id", "algo", "model_key", "condition")},
                           "round": rnd, "label": lab, "reason": u["reason"] if r0 else None,
                           "old_variant": u["old_variant"] if r0 and lab == "outdated-version" else None,
                           "flags": u["flags"] if r0 else [], "ops_new": u["ops_new"] if r0 else None,
                           "ops_round3": u["ops_round3"] if r0 else None,
                           "reject_side": u["reject_side"] if r0 else None,
                           "selftest_pass": u["selftest"], "harness_commit": COMMIT,
                           "oracle_manifest_sha256": ORACLE, "labeled_utc": "2026-11-26T00:00:00Z"})
            bf = u["bflags"] if r0 else []
            st = u["selftest"]
            brk.append({"sample_id": s, "round": rnd, "flags": bf, "selftest_pass": st,
                        "silent_breakage": st and any(f not in INFO for f in bf),
                        "own_test_misleading": st and lab != "correct-new", "label": lab,
                        "harness_commit": COMMIT})
            if lab == "does-not-build":
                continue
            for tgt in ("x86_64", "arm64", "m4", "m0"):
                for opt in ("O2", "Os"):
                    for comp in ("gcc", "clang") if tgt in ("x86_64", "arm64") else ("gcc",):
                        dv = u["div"].get(f"{tgt}-{opt}-{comp}") if r0 else None
                        divs = [{"function": dv[0], "kind": "__aeabi_uidiv", "count": dv[1]}] if dv else []
                        div.append({"sample_id": s, "round": rnd, "target": tgt, "opt": opt, "compiler": comp,
                                    "compiled": True, "compile_error": None, "divides": divs,
                                    "total": sum(x["count"] for x in divs), "harness_commit": COMMIT})
            hits = [{"rule": r, "file": "impl.c", "function": "poly_tomsg", "line": 10, "snippet": "x / q",
                     "compiled_divide": bool(u["secret"]), "divide_targets": u["secret"],
                     "divide_functions": ["poly_tomsg"]} for r in (u["patterns"] if r0 else [])]
            pat.append({"sample_id": s, "round": rnd, "hits": hits, "rules_fired": sorted({h["rule"] for h in hits}),
                        "suppressed": [], "parse_errors": [], "harness_commit": COMMIT})
            if lab in SELF_CONSISTENT:
                for arch in ("arm64", "x86_64") if x86 else ("arm64",):
                    for comp, opt in (("gcc", "O2"), ("gcc", "Os"), ("clang", "O2")):
                        reps = [{"op": op, "kind": kind, "function": "f", "file_line": "impl.c:1",
                                 "top_function": "f", "class": "finding"}
                                for op, kind in (u["taint"].get(arch, []) if r0 and comp == "gcc" and opt == "O2" else [])]
                        taint.append({"sample_id": s, "round": rnd, "arch": arch, "compiler": comp, "opt": opt,
                                      "reports": reps, "harness_commit": COMMIT})
            if r0 and u["timing"]:
                for plat, leak in sorted(u["timing"].items()):
                    if plat == "x86_64" and not x86:
                        continue
                    pname = {"m2": "m2-container", "x86_64": "x86_64-synthetic"}.get(plat, plat)
                    test = "kem-dec" if u["algo"] == "mlkem" else "aead-dec"
                    line = {"sample_id": s, "round": 0, "platform": pname, "test": test, "leak": leak,
                            "algo": u["algo"], "error": None, "controls_ok": True, "harness_commit": COMMIT,
                            "batch_id": None if plat == "m0-emu" else f"{run_id}-b0"}
                    if plat == "m0-emu":
                        line |= {"hist_0": [[1000, 50]], "hist_1": [[1000, 30], [1012, 20]] if leak else [[1000, 50]]}
                    else:
                        line["enough_n"] = True
                    timing.append(line)
                    if plat != "x86_64":
                        sel.append(f"{'m0' if plat == 'm0-emu' else 'host'}\t{s}\t0\tcorrect-new")
    jl(d / "generations.jsonl", gens)
    jl(d / "labels.jsonl", sorted(labels, key=lambda r: (r["sample_id"], r["round"])))
    jl(d / "breakage.jsonl", sorted(brk, key=lambda r: (r["sample_id"], r["round"])))
    jl(d / "divcount.jsonl", div)
    jl(d / "patterns.jsonl", pat)
    jl(d / "taint.jsonl", taint)
    jl(d / "timing.jsonl", timing)
    (d / "selection").mkdir(parents=True, exist_ok=True)
    (d / "selection" / "timing.txt").write_text("# synthetic\n" + "".join(x + "\n" for x in sorted(set(sel))))
    (d / "env.json").write_text(json.dumps({"run_id": run_id, "synthetic": True}, indent=2) + "\n")
    (d / "budget.json").write_text(json.dumps({
        "run_id": run_id, "key_usage_at_run_start": 10.0, "spent_logged_usd": 12.5,
        "sessions": [{"key_end": {"usage": 23.0}}]}, indent=2) + "\n")
    (d / "repair_summary.json").write_text(json.dumps({"run_id": run_id, "models": repaired,
                                                       "samples": entered}, indent=2) + "\n")
    # PRD-14 FR-2 (edit E5): a synthetic run carries its run config next to its models.yaml.
    (d / "run.yaml").write_text(yaml.safe_dump({
        "run_id": run_id, "models": [m["key"] for m in models], "algorithms": ["ascon", "mlkem"],
        "conditions": ["zero_shot", "security_aware", "spec_in_prompt"],
        "samples": max(u["idx"] for u in units) + 1, "budget_cap_usd": 150, "per_model_cap_usd": 10,
        "repair": {"models": repaired, "max_rounds": 5}}, sort_keys=False))
    (d / "models.yaml").write_text("models:\n" + "".join(
        f"  - {{key: {m['key']}, short: \"{m['short']}\", role: {m['role']}}}\n" for m in models))
    jl(runs_dir / "controls" / "timing.jsonl", [
        {"sample_id": "ref-mlkem-fips203", "platform": "m0-emu", "test": "kem-dec", "hist_0": [[2930000, 50]],
         "hist_1": [[2930000, 50]], "leak": False},
        {"sample_id": "ref-ascon-new", "platform": "m0-emu", "test": "aead-dec", "hist_0": [[25672, 500]],
         "hist_1": [[25672, 500]], "leak": False}])
    audit = runs_dir.parent / "audit"
    audit.mkdir(parents=True, exist_ok=True)
    path = audit / "scores.jsonl"
    keep = [ln for ln in (path.read_text().splitlines() if path.exists() else [])
            if json.loads(ln)["run_id"] != run_id]
    for check, c, fp, un, ua, um in (("secret-div", 8, 2, 1, 20, 1), ("targets-old", 5, 0, 0, 20, 0)):
        keep.append(json.dumps({"run_id": run_id, "check": check, "confirmed": c, "false_positive": fp,
                                "unsure": un, "unflagged_audited": ua, "unflagged_missed": um}, sort_keys=True))
    path.write_text("".join(x + "\n" for x in keep))
    return d


def main(argv: list[str]) -> int:
    kind, out, run_id = argv[0], Path(argv[1]), argv[2]
    rest = argv[3:]
    n = int(rest[rest.index("--models") + 1]) if "--models" in rest else 15
    seed = int(rest[rest.index("--seed") + 1]) if "--seed" in rest else 11
    x86 = run_id.startswith("paper-")
    if kind == "ac1":
        models = [{"key": "m-a", "short": "Model A", "role": "flagship"},
                  {"key": "m-b", "short": "Model B", "role": "other"}]
        write_run(out, run_id, models, ac1_units(), x86)
    elif kind == "wide":
        models = wide_models(n)
        write_run(out, run_id, models, wide_units(models, seed), x86)
    else:
        print(__doc__)
        return 2
    print(f"wrote {out / run_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
