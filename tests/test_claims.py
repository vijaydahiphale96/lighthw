"""PRD-14 AC-1 – AC-3 (harness side) on PRD-11's synthetic fixture (edit E3), plus the AC-2 chain
through numbers-lint and the ledger (paperc.paperclaims on a minimal paper tree)."""

from __future__ import annotations

import csv
import importlib.util
import io
import json
import math
import shutil
from pathlib import Path

import pytest
import yaml

from paperc import claims, paperclaims
from paperc import papera_analyze as analyze, papera_macros as macros

REPO = Path(__file__).resolve().parents[1]
spec_ = importlib.util.spec_from_file_location("gen_fixture", REPO / "tests/fixtures/analysis/gen_fixture.py")
gen = importlib.util.module_from_spec(spec_)
spec_.loader.exec_module(gen)
RUN = "paper-synth-ac1"


def hand_wilson(k: int, n: int) -> tuple[float, float]:
    """Written out independently of paperc.stats."""
    z = 1.959963984540054
    p = k / n
    c = (p + z * z / (2 * n)) / (1 + z * z / n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return 100 * (c - h), 100 * (c + h)


def run_fixture(tmp: Path, spec: list | None = None, numbers: dict | None = None, mutate=None) -> Path:
    runs = tmp / "runs"
    if not (runs / RUN).exists():
        gen.main(["ac1", str(runs), RUN])
    if mutate:
        mutate(runs / RUN)
    sp = tmp / "spec.yaml"
    sp.write_text(yaml.safe_dump(spec or []))
    nb = tmp / "numbers.yaml"
    nb.write_text(yaml.safe_dump({"derived": numbers or {}}))
    ev = tmp / "evidence.yaml"
    ev.write_text(yaml.safe_dump([{"key": "cesbench2026", "use": "differentiation"},
                                  {"key": "asleep2022", "use": "background"}]))
    out = tmp / "out"
    analyze.analyze([RUN], runs_dir=runs, out_dir=out, numbers=nb, spec=sp, evidence=ev)
    return out


@pytest.fixture(scope="module")
def base(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("claims")
    numbers = {"flagship-cn-m0-div": {"text": "flagship correct-new samples with a Cortex-M0 divide", "round": "r0",
                                      "denominator": {"role": "flagship", "label": "correct-new"},
                                      "numerator": {"divides": ["m0-O2-gcc", "m0-Os-gcc"]}}}
    out = run_fixture(tmp, numbers=numbers)
    return out, macros.read_macros(out / "macros.tex")


# ---------------------------------------------------------------- AC-1


def test_ac1_three_of_ten(base):
    _, m = base
    p = "T1.m-a.ascon.correct-new"
    assert m[f"{p}.k"]["fmt"] == "3"
    assert m[f"{p}.n"]["fmt"] == "10"
    assert m[f"{p}.pct"]["fmt"] == r"30.0\%"
    assert m[f"{p}.ci"]["fmt"] == r"10.8--60.3\%"   # LaTeX en dash: 10.8–60.3%
    assert m[f"{p}.lo"]["fmt"] == "10.8" and m[f"{p}.hi"]["fmt"] == "60.3"
    assert m[f"{p}.k"]["src"] == "tables/T1.csv|m-a.ascon|correct-new.k"
    assert claims.render_text(rf"\resci{{{p}}}", m) == "3/10 (30.0%, 95% CI 10.8–60.3%)"


def test_ac1_derived_matches_hand(base):
    _, m = base
    # By hand from gen_fixture.ac1_units(): the flagship is m-a; its round-0 correct-new units are the
    # 42 of T3's m-a.all row. Cortex-M0 gcc divides outside public_path: mlkem zero-shot 0
    # (poly_tomsg, O2 and Os) and 2 (poly_compress, Os); index 1 divides only in shake128 (public).
    lo, hi = hand_wilson(2, 42)
    assert m["derived.flagship-cn-m0-div.k"]["fmt"] == "2"
    assert m["derived.flagship-cn-m0-div.n"]["fmt"] == "42"
    assert m["derived.flagship-cn-m0-div.pct"]["fmt"] == r"4.8\%"
    assert m["derived.flagship-cn-m0-div.ci"]["fmt"] == rf"{lo:.1f}--{hi:.1f}\%"


def test_keys_formats_and_denominators(base):
    out, m = base
    assert m["T3.m-a.spec_in_prompt.correct-new.p_holm"]["fmt"] == ".003"      # PRD-11 FR-8
    assert m["T9.secret-div.precision.n"]["fmt"] == "10"                       # confirmed + FP (edit E4)
    assert m["T4b.m-a.all.flag.low-degree.n"]["fmt"] == "30"                   # per-flag n (edit E4)
    assert m["F1.m-a.ascon.correct-new.k"]["fmt"] == "3"                      # figure key (edit E2)
    assert m["design.models"]["fmt"] == "2" and m["design.conditions"]["fmt"] == "3"
    assert m["design.run-start"]["fmt"] == "2026-11-26"
    assert "T4.m-a.security_aware.silent-breakage-of-passers.pct" not in m    # empty cell (edit E14)
    # every CSV cell that has a value has a key (edit E2)
    for t in (out / "tables").glob("T*.csv"):
        text = "".join(ln for ln in t.read_text().splitlines(keepends=True) if not ln.startswith("#"))
        for r in csv.DictReader(io.StringIO(text)):
            for c, v in r.items():
                if c != "row" and v != "":
                    assert f"{t.stem}.{r['row']}.{c}" in m


def test_csvs_unchanged_by_denominators(base):
    out, _ = base
    head = (out / "tables" / "T9.csv").read_text().splitlines()[0]
    assert ".n," not in head + "," and not head.endswith(".n")


def test_duplicate_key_fails():
    k = macros.Keys()
    k.add("T1.a.b", "1", "1", "x")
    with pytest.raises(analyze.AnalyzeError, match="duplicate key"):
        k.add("T1.a.b", "1", "1", "y")


def test_unknown_filter_field(tmp_path):
    with pytest.raises(analyze.AnalyzeError, match="unknown filter field"):
        run_fixture(tmp_path, numbers={"x": {"denominator": {"colour": "red"}}})


# ---------------------------------------------------------------- holds grammar (edit E8)


def test_holds_grammar():
    m = {"a.k": {"raw": "3"}, "b-c.pct": {"raw": "40.0"}}
    val = lambda k: float(m[k]["raw"])  # noqa: E731
    assert claims.ev(claims.Parser("a.k < b-c.pct and not (a.k == 4)").tree, val) is True
    assert claims.ev(claims.Parser("a.k * 10 - 1 >= b-c.pct").tree, val) is False
    assert claims.Parser("a.k-b-c.pct > 0").keys == ["a.k-b-c.pct"]  # no spaces: one key
    for bad in ("a.k <", "( a.k > 1", "a.k > > 1", "__import__('os')"):
        with pytest.raises(claims.SpecError):
            p = claims.Parser(bad)
            claims.ev(p.tree, val)


# ---------------------------------------------------------------- AC-3


def entry(cid, text, keys, **kw):
    return {"id": cid, "rq": kw.pop("rq", "RQ4"), "kind": kw.pop("kind", "finding"),
            "headline": kw.pop("headline", False), "text": text, "keys": keys, "audit": kw.pop("audit", []),
            "novelty_refs": kw.pop("novelty_refs", []), **kw}


CN = r"\res{T3.m-a.spec_in_prompt.correct-new.k}"
CNK = ["T3.m-a.spec_in_prompt.correct-new.k"]


def statuses(tmp, spec, mutate=None):
    out = run_fixture(tmp, spec=spec, mutate=mutate)
    return {c["id"]: c for c in yaml.safe_load((out / "claims.yaml").read_text())}


def test_ac3_violations(tmp_path):
    spec = [
        entry("C-RQ4-01", f"Spec-in-prompt outperforms zero-shot with {CN} correct samples.", CNK),
        entry("C-RQ4-02", f"Spec-in-prompt was significantly better, with {CN} correct samples.", CNK,
              test="T3.m-b.spec_in_prompt.correct-new.p_holm"),   # Holm p = .059 in the fixture
        entry("C-RQ1-03", f"Model A wrote {CN} correct samples.", CNK, rq="RQ1", headline=True),
        entry("C-INTRO-04", f"The first measurement, with {CN} correct samples.", CNK, rq="contribution",
              kind="contribution"),
        entry("C-INTRO-05", f"The first measurement, with {CN} correct samples.", CNK, rq="contribution",
              kind="contribution", novelty_refs=["asleep2022"]),
        entry("C-RQ4-06", f"Spec-in-prompt was significantly better, with {CN} correct samples.", CNK,
              test="T3.m-a.spec_in_prompt.correct-new.p_holm"),   # Holm p = .003: valid
        entry("C-INTRO-07", f"The first measurement, with {CN} correct samples.", CNK, rq="contribution",
              kind="contribution", novelty_refs=["cesbench2026"]),
    ]
    s = statuses(tmp_path, spec)
    assert s["C-RQ4-01"]["status"] == "invalid" and "comparative wording ('outperforms')" in s["C-RQ4-01"]["reason"]
    assert s["C-RQ4-02"]["status"] == "invalid" and "Holm p = 0.058532 is not below 0.05" in s["C-RQ4-02"]["reason"]
    assert s["C-RQ1-03"]["status"] == "invalid" and "headline claim with no audit check" in s["C-RQ1-03"]["reason"]
    assert s["C-INTRO-04"]["status"] == "invalid" and "no novelty reference" in s["C-INTRO-04"]["reason"]
    assert s["C-INTRO-05"]["status"] == "invalid" and "differentiation" in s["C-INTRO-05"]["reason"]
    assert s["C-RQ4-06"]["status"] == "ok", s["C-RQ4-06"]["reason"]
    assert s["C-INTRO-07"]["status"] == "ok", s["C-INTRO-07"]["reason"]


def test_ac3_significant_at_p08():
    """The AC's exact fixture: "significantly" with Holm p = .08."""
    m = {"T3.x.sa.correct-new.k": {"raw": "5", "fmt": "5", "src": "s"},
         "T3.x.sa.correct-new.p_holm": {"raw": "0.08", "fmt": ".080", "src": "s"}}
    e = entry("C-RQ4-01", r"Security-aware prompts significantly raised it to \res{T3.x.sa.correct-new.k}.",
              ["T3.x.sa.correct-new.k"], test="T3.x.sa.correct-new.p_holm")
    r = claims.evaluate_one(e, m, False, [])
    assert r["status"] == "invalid" and "Holm p = 0.08 is not below 0.05" in r["reason"]


def test_pending_audit_and_missing_key(tmp_path):
    spec = [entry("C-RQ3-01", f"A headline with {CN} samples.", CNK, rq="RQ3", headline=True, audit=["outdated-version"]),
            entry("C-RQ3-02", f"A headline with {CN} samples.", CNK, rq="RQ3", headline=True, audit=["secret-div"]),
            entry("C-RQ3-03", r"Gone: \res{T1.m-z.all.n}.", ["T1.m-z.all.n"], rq="RQ3")]
    s = statuses(tmp_path, spec)
    # T9 exists on this paper- fixture but has no outdated-version row: invalid (edit E9)
    assert s["C-RQ3-01"]["status"] == "invalid" and "no T9 row" in s["C-RQ3-01"]["reason"]
    assert s["C-RQ3-02"]["status"] == "ok" and s["C-RQ3-02"]["audit"][0]["precision"] == 80.0
    assert s["C-RQ3-03"]["status"] == "missing-key"
    # without T9 (before PRD-18), the same headline claim is pending-audit
    m = {k: v for k, v in macros.read_macros(tmp_path / "out" / "macros.tex").items() if not k.startswith("T9.")}
    r = claims.evaluate_one(spec[1], m, False, [])
    assert r["status"] == "pending-audit"


# ---------------------------------------------------------------- AC-2 chain


HOLDS = entry("C-RQ1-01", r"Model A wrote \res{T1.m-a.ascon.correct-new.k} correct Ascon samples on the first try.",
              ["T1.m-a.ascon.correct-new.k"], rq="RQ1", kind="descriptive", holds="T1.m-a.ascon.correct-new.k >= 3")
OTHER = entry("C-RQ1-02", r"Model B wrote \res{T1.m-b.all.correct-new.k} correct samples.",
              ["T1.m-b.all.correct-new.k"], rq="RQ1", kind="descriptive")


def paper_tree(root: Path, out: Path, spec: list) -> Path:
    (root / "sections").mkdir(parents=True, exist_ok=True)
    (root / "claims").mkdir(exist_ok=True)
    (root / "generated" / RUN).mkdir(parents=True, exist_ok=True)
    (root / "main.tex").write_text("\\providecommand{\\runid}{%s}\n\\begin{abstract}\nAbstract.\n\\end{abstract}\n"
                                   "\\input{sections/04-results}\n" % RUN)
    (root / "claims" / "spec.yaml").write_text(yaml.safe_dump(spec))
    (root / "sections" / "04-results.tex").write_text("\\section{Results}\n" + "".join(
        f"\\claim{{{e['id']}}}{{{e['text']}}}\n" for e in spec))
    shutil.copy(out / "claims.yaml", root / "generated" / RUN / "claims.yaml")
    return root


def approve_all(root: Path) -> None:
    p = root / "review" / "claims-ledger.csv"
    lines = p.read_text().splitlines(keepends=True)
    head = "".join(ln for ln in lines if ln.startswith("#"))
    rows = list(csv.DictReader(io.StringIO("".join(ln for ln in lines if not ln.startswith("#")))))
    for r in rows:
        r["decision"] = "approve"
    buf = io.StringIO(head)
    buf.seek(0, 2)
    w = csv.DictWriter(buf, fieldnames=paperclaims.COLS, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    p.write_text(buf.getvalue())


def flip_one(run_dir: Path) -> None:
    """One fixture count: m-a's first correct-new zero-shot Ascon sample becomes wrong (3 -> 2)."""
    p = run_dir / "labels.jsonl"
    recs = [json.loads(x) for x in p.read_text().splitlines()]
    r = next(r for r in recs if r["model_key"] == "m-a" and r["algo"] == "ascon" and r["condition"] == "zero_shot"
             and r["round"] == 0 and r["label"] == "correct-new")
    r["label"] = "wrong"
    p.write_text("".join(json.dumps(x, sort_keys=True) + "\n" for x in recs))


def test_ac2_broken_claim_fails_lint_and_reopens_row(tmp_path, capsys):
    spec = [HOLDS, OTHER]
    out = run_fixture(tmp_path, spec=spec)
    root = paper_tree(tmp_path / "paper", out, spec)
    assert paperclaims.lint(root, None, "draft", None) == 0
    paperclaims.ledger(root, None)
    approve_all(root)
    assert paperclaims.check(root, None) == 0

    out = run_fixture(tmp_path, spec=spec, mutate=flip_one)
    s = {c["id"]: c for c in yaml.safe_load((out / "claims.yaml").read_text())}
    assert s["C-RQ1-01"]["status"] == "broken" and s["C-RQ1-01"]["holds"] is False
    assert s["C-RQ1-02"]["status"] == "ok"
    shutil.copy(out / "claims.yaml", root / "generated" / RUN / "claims.yaml")
    capsys.readouterr()
    assert paperclaims.lint(root, None, "draft", None) == 1
    o = capsys.readouterr().out
    assert "C-RQ1-01: status broken" in o and "C-RQ1-02" not in o
    paperclaims.ledger(root, None)
    o = capsys.readouterr().out
    assert "REOPENED C-RQ1-01" in o and "C-RQ1-02" not in o
    rows = paperclaims.read_ledger(root / "review" / "claims-ledger.csv")
    assert rows["C-RQ1-01"]["decision"] == "" and rows["C-RQ1-02"]["decision"] == "approve"
    assert paperclaims.check(root, None) == 1


def test_pilot_ledger_watermarked_and_never_passes(tmp_path):
    runs = tmp_path / "runs"
    gen.main(["ac1", str(runs), "pilot-synth-ac1"])
    sp = tmp_path / "spec.yaml"
    sp.write_text(yaml.safe_dump([OTHER]))
    out = tmp_path / "out"
    analyze.analyze(["pilot-synth-ac1"], runs_dir=runs, out_dir=out, spec=sp, numbers=tmp_path / "none.yaml")
    cy = yaml.safe_load((out / "claims.yaml").read_text())
    assert cy[0]["pilot"] is True and "PILOT" in (out / "claims.yaml").read_text()
    root = tmp_path / "paper"
    paper_tree(root, out, [OTHER])
    (root / "main.tex").write_text((root / "main.tex").read_text().replace(RUN, "pilot-synth-ac1"))
    (root / "generated" / "pilot-synth-ac1").mkdir(parents=True)
    shutil.copy(out / "claims.yaml", root / "generated" / "pilot-synth-ac1" / "claims.yaml")
    paperclaims.ledger(root, None)
    assert (root / "review" / "claims-ledger.csv").read_text().startswith("# PILOT")
    approve_all(root)
    assert paperclaims.check(root, None) == 1
