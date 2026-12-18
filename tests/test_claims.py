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
    (root / "generated").mkdir(parents=True, exist_ok=True)
    # PRD-09 FR-6: Paper C layout, body.tex with the abstract and the \\input order; no run IDs.
    (root / "body.tex").write_text("\\begin{abstract}\nAbstract.\n\\end{abstract}\n"
                                   "\\input{sections/04-results}\n")
    (root / "claims" / "spec.yaml").write_text(yaml.safe_dump(spec))
    (root / "sections" / "04-results.tex").write_text("\\section{Results}\n" + "".join(
        f"\\claim{{{e['id']}}}{{{e['text']}}}\n" for e in spec))
    shutil.copy(out / "claims.yaml", root / "generated" / "claims.yaml")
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
    assert paperclaims.lint(root, "draft") == 0
    paperclaims.ledger(root)
    approve_all(root)
    assert paperclaims.check(root) == 0

    out = run_fixture(tmp_path, spec=spec, mutate=flip_one)
    s = {c["id"]: c for c in yaml.safe_load((out / "claims.yaml").read_text())}
    assert s["C-RQ1-01"]["status"] == "broken" and s["C-RQ1-01"]["holds"] is False
    assert s["C-RQ1-02"]["status"] == "ok"
    shutil.copy(out / "claims.yaml", root / "generated" / "claims.yaml")
    capsys.readouterr()
    assert paperclaims.lint(root, "draft") == 1
    o = capsys.readouterr().out
    assert "C-RQ1-01: status broken" in o and "C-RQ1-02" not in o
    paperclaims.ledger(root)
    o = capsys.readouterr().out
    assert "REOPENED C-RQ1-01" in o and "C-RQ1-02" not in o
    rows = paperclaims.read_ledger(root / "review" / "claims-ledger.csv")
    assert rows["C-RQ1-01"]["decision"] == "" and rows["C-RQ1-02"]["decision"] == "approve"
    assert paperclaims.check(root) == 1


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
    paperclaims.ledger(root)
    assert (root / "review" / "claims-ledger.csv").read_text().startswith("# PILOT")
    approve_all(root)
    assert paperclaims.check(root) == 1


# ---------------------------------------------------------------- PRD-09 FR-6: Paper C layout

def c_macros():
    return {"T4.5.papers_k": {"raw": "58", "fmt": "58", "src": "tables/T4.csv"},
            "T4.5.papers_n": {"raw": "153", "fmt": "153", "src": "tables/T4.csv"},
            "num.papers.included": {"raw": "587", "fmt": "587", "src": "derived (paperc.macros.derived)"}}


def test_c_tables_audit_mode():
    """Paper C (audit mode "tables"): an audit entry names a results table; a headline claim needs one."""
    m = c_macros()
    ok = entry("C-RQ3-01", r"Tool versions: \res{T4.5.papers_k} of \res{T4.5.papers_n} papers.",
               ["T4.5.papers_k", "T4.5.papers_n"], rq="RQ3", headline=True, audit=["T4"])
    r = claims.evaluate_one(ok, m, False, [], "tables")
    assert r["status"] == "ok", r["reason"]
    assert r["audit"] == [{"table": "T4", "found": True}]
    gone = dict(ok, audit=["T9"])
    r = claims.evaluate_one(gone, m, False, [], "tables")
    assert r["status"] == "invalid" and "audit table T9 is not in the results" in r["reason"]
    none = dict(ok, audit=[])
    r = claims.evaluate_one(none, m, False, [], "tables")
    assert r["status"] == "invalid" and "headline claim with no audit check" in r["reason"]
    assert "pending-audit" not in (r["reason"] or "")


def c_paper(tmp: Path, abstract: str, body: str, spec: list) -> Path:
    root = tmp / "paper"
    (root / "sections").mkdir(parents=True)
    (root / "claims").mkdir()
    (root / "generated").mkdir()
    (root / "checks").mkdir()
    (root / "checks" / "digits-allow.txt").write_text("# test\n\\bRQ[1-4]\\b\n")
    (root / "body.tex").write_text(f"\\begin{{abstract}}\n{abstract}\n\\end{{abstract}}\n"
                                   "\\input{sections/01-introduction}\n")
    (root / "sections" / "01-introduction.tex").write_text(body)
    (root / "claims" / "spec.yaml").write_text(yaml.safe_dump(spec))
    (root / "generated" / "claims.yaml").write_bytes(claims.evaluate("paperc", c_macros(), spec, [],
                                                                     audit_mode="tables"))
    return root


def test_c_lint_reads_body_abstract_and_generated_claims(tmp_path, capsys):
    e = entry("C-ABS-01", r"We include \res{num.papers.included} papers.", ["num.papers.included"],
              rq="design", kind="descriptive")
    root = c_paper(tmp_path, f"\\claim{{C-ABS-01}}{{{e['text']}}} RQ1 to RQ4.",
                   "\\section{Introduction}\nNo numbers here.\n", [e])
    assert paperclaims.lint(root, "submit") == 0
    # a hand-typed number in the abstract (body.tex) and in a section both fail
    (root / "body.tex").write_text((root / "body.tex").read_text().replace("RQ1 to RQ4.", "about 600 papers."))
    (root / "sections" / "01-introduction.tex").write_text("\\section{Introduction}\nWe read 153 papers.\n")
    capsys.readouterr()
    assert paperclaims.lint(root, "draft") == 1
    o = capsys.readouterr().out
    assert "body.tex:2: bare digit" in o and "sections/01-introduction.tex:2: bare digit" in o
    # a \res outside a claim fails; so does a missing generated/claims.yaml
    (root / "sections" / "01-introduction.tex").write_text("\\section{Introduction}\n\\res{num.papers.included}\n")
    (root / "generated" / "claims.yaml").unlink()
    capsys.readouterr()
    assert paperclaims.lint(root, "draft") == 1
    o = capsys.readouterr().out
    assert "outside a \\claim" in o and "generated/claims.yaml not found" in o


def test_c_ledger_names_tables_and_check_needs_approval(tmp_path, capsys):
    e = entry("C-RQ3-01", r"Tool versions: \res{T4.5.papers_k} of \res{T4.5.papers_n} papers.",
              ["T4.5.papers_k", "T4.5.papers_n"], rq="RQ3", headline=True, audit=["T4"])
    root = c_paper(tmp_path, "Abstract.", f"\\section{{Results}}\n\\claim{{C-RQ3-01}}{{{e['text']}}}\n", [e])
    assert paperclaims.ledger(root) == 0
    md = (root / "review" / "claims-ledger.md").read_text()
    assert "Claims ledger (C4)" in md and "- Tables: T4" in md and "T4.5.papers_k = 58 [tables/T4.csv]" in md
    assert paperclaims.check(root) == 1
    approve_all(root)
    capsys.readouterr()
    assert paperclaims.check(root) == 0
    assert "claims-check: PASS (1 claims in the paper)" in capsys.readouterr().out


def test_c_analyze_passes_evidence_and_tables_mode(tmp_path):
    """macros.claims (Paper C's make analyze) reads refs/evidence.yaml beside claims/ and uses audit
    mode "tables", so a contribution claim with a differentiation reference is ok."""
    from paperc import macros as cmacros  # noqa: PLC0415
    (tmp_path / "claims").mkdir()
    (tmp_path / "refs").mkdir()
    (tmp_path / "refs" / "evidence.yaml").write_text(yaml.safe_dump([{"key": "thakor2021lightweight",
                                                                      "use": "differentiation"}]))
    e = entry("C-INT-01", r"A dataset of \res{num.papers.included} papers.", ["num.papers.included"],
              rq="contribution", kind="contribution", headline=True, audit=["num"],
              novelty_refs=["thakor2021lightweight"])
    sp = tmp_path / "claims" / "spec.yaml"
    sp.write_text(yaml.safe_dump([e]))
    out = yaml.safe_load(cmacros.claims(c_macros(), sp))
    assert out[0]["status"] == "ok", out[0]["reason"]


def test_c_sync_fills_body_abstract_and_sections(tmp_path):
    """PRD-09 FR-6: claims-sync writes the spec text into body.tex's abstract as well as sections/."""
    e = entry("C-ABS-01", r"We include \res{num.papers.included} papers.", ["num.papers.included"],
              rq="design", kind="descriptive")
    f = entry("C-INT-01", r"Also \res{num.papers.included}.", ["num.papers.included"], rq="design", kind="descriptive")
    root = c_paper(tmp_path, "\\claim{C-ABS-01}{}", "\\section{Introduction}\n\\claim{C-INT-01}{}\n", [e, f])
    assert paperclaims.sync(root) == 0
    assert "\\claim{C-ABS-01}{We include \\res{num.papers.included} papers.}" in (root / "body.tex").read_text()
    assert "\\claim{C-INT-01}{Also \\res{num.papers.included}.}" in (root / "sections" / "01-introduction.tex").read_text()
    assert paperclaims.lint(root, "draft") == 0
