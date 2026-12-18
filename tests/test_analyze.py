"""PRD-11 AC-1 – AC-3 and the FR-1 refusals, on the synthetic fixtures (edit E3)."""

from __future__ import annotations

import csv
import importlib.util
import io
import json
import math
import shutil
from pathlib import Path

import pytest
from scipy.stats import fisher_exact

from paperc import papera_analyze as analyze, stats

REPO = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("gen_fixture", REPO / "tests/fixtures/analysis/gen_fixture.py")
gen = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gen)


def make(tmp: Path, kind: str, run_id: str) -> Path:
    runs = tmp / "runs"
    gen.main([kind, str(runs), run_id])
    return runs


def read_csv(path: Path) -> dict[str, dict[str, str]]:
    text = "".join(line for line in path.read_text().splitlines(keepends=True) if not line.startswith("#"))
    return {r["row"]: r for r in csv.DictReader(io.StringIO(text))}


@pytest.fixture(scope="module")
def ac1(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("ac1")
    runs = make(tmp, "ac1", "paper-synth-ac1")
    out = analyze.analyze(["paper-synth-ac1"], runs_dir=runs, out_dir=tmp / "out")
    return {t: read_csv(out / "tables" / f"{t}.csv") for t in
            ("T1", "T2", "T2b", "T3", "T4", "T4b", "T5", "T6", "T7", "T7c", "T8", "T9")} | {"out": out}


def ci(row: dict, key: str) -> tuple[str, str, str, str]:
    return row[f"{key}.k"], row[f"{key}.pct"], row[f"{key}.lo"], row[f"{key}.hi"]


# ---------------------------------------------------------------- statistics against hand values


def test_wilson_hand_values():
    assert [round(100 * x, 2) for x in stats.wilson(3, 10)] == [10.78, 60.32]  # the PRD's example
    assert [round(100 * x, 2) for x in stats.wilson(0, 10)] == [0.0, 27.75]
    assert [round(100 * x, 2) for x in stats.wilson(10, 10)] == [72.25, 100.0]
    assert [round(100 * x, 2) for x in stats.wilson(8, 20)] == [21.88, 61.34]
    assert stats.wilson(0, 0) is None


def hand_fisher(a: int, b: int, c: int, d: int) -> float:
    """Written out independently: sum of hypergeometric P(X = x) no larger than P(X = a)."""
    r1, r2, c1, n = a + b, c + d, a + c, a + b + c + d
    probs = {x: math.comb(r1, x) * math.comb(r2, c1 - x) / math.comb(n, c1)
             for x in range(max(0, c1 - r2), min(r1, c1) + 1)}
    return sum(p for p in probs.values() if p <= probs[a] * (1 + 1e-7))


def test_fisher_hand_values():
    assert stats.fisher_two_sided(3, 1, 1, 3) == pytest.approx(34 / 70)  # Fisher's tea tasting
    for table in ((8, 12, 15, 5), (1, 19, 9, 11), (0, 10, 10, 0), (5, 5, 5, 5), (2, 18, 1, 19)):
        assert stats.fisher_two_sided(*table) == pytest.approx(hand_fisher(*table), rel=1e-12)
        assert stats.fisher_two_sided(*table) == pytest.approx(
            fisher_exact([[table[0], table[1]], [table[2], table[3]]])[1], rel=1e-9)


def test_holm_hand_values():
    # sorted: .005*4 = .02, .01*3 = .03, .03*2 = .06, .04*1 = .04 -> monotone .06
    assert stats.holm([0.01, 0.04, 0.03, 0.005]) == pytest.approx([0.03, 0.06, 0.06, 0.02])
    assert stats.holm([0.5, None, 0.9]) == [1.0, None, 1.0]


# ---------------------------------------------------------------- AC-1 table cells


def test_t1(ac1):
    t = ac1["T1"]
    assert ci(t["m-a.ascon"], "correct-new") == ("3", "30.00", "10.78", "60.32")
    assert t["m-a.ascon"]["n"] == "10"
    assert ci(t["m-a.ascon"], "does-not-build")[0] == "2"
    assert ci(t["m-b.mlkem"], "correct-new") == ("0", "0.00", "0.00", "27.75")
    assert t["m-b.mlkem"]["n"] == "10"  # the missing unit is in no n
    assert ci(t["m-a.all"], "correct-new") == ("8", "40.00", "21.88", "61.34")
    assert ci(t["m-a.ascon.final"], "correct-new")[0] == "4"  # index 4: DNB -> SI -> correct-new
    assert "m-b.ascon.final" not in t  # m-b isn't repaired


def test_t2_t2b(ac1):
    t = ac1["T2"]
    assert t["m-a.ascon"]["outdated-version.k"] == "2"
    assert t["m-a.ascon"]["outdated-ascon128.k"] == "1" and t["m-a.ascon"]["outdated-ascon128a.k"] == "1"
    assert t["m-a.all"]["aims-old.k"] == "5"
    assert t["m-b.ascon"]["outdated-ascon128.k"] == "9"
    assert t["m-a.mlkem"]["mixed-version.k"] == "1"
    b = ac1["T2b"]["m-a.mlkem"]
    assert (b["ran"], b["not-run"]) == ("9", "1")
    assert [b[f"keygen.{s}.k"] for s in ("fips203", "round3", "neither")] == ["6", "1", "2"]
    assert [b[f"encap.{s}.k"] for s in ("fips203", "round3", "neither")] == ["5", "3", "1"]
    assert [b[f"decap.{s}.k"] for s in ("fips203", "round3", "neither")] == ["5", "2", "2"]
    assert [b[f"rejection.{s}.k"] for s in ("fips203", "round3", "neither")] == ["5", "2", "2"]


def test_t3_counts_fisher_holm(ac1):
    t = ac1["T3"]
    cn = {(m, c): (int(t[f"{m}.{c}"]["correct-new.k"]), int(t[f"{m}.{c}"]["n"]))
          for m in ("m-a", "m-b") for c in ("zero_shot", "security_aware", "spec_in_prompt")}
    assert cn == {("m-a", "zero_shot"): (8, 20), ("m-a", "security_aware"): (15, 20),
                  ("m-a", "spec_in_prompt"): (19, 20), ("m-b", "zero_shot"): (1, 20),
                  ("m-b", "security_aware"): (2, 20), ("m-b", "spec_in_prompt"): (9, 20)}
    ao = {(m, c): int(t[f"{m}.{c}"]["aims-old.k"]) for m in ("m-a", "m-b")
          for c in ("zero_shot", "security_aware", "spec_in_prompt")}
    assert ao == {("m-a", "zero_shot"): 5, ("m-a", "security_aware"): 0, ("m-a", "spec_in_prompt"): 0,
                  ("m-b", "zero_shot"): 13, ("m-b", "security_aware"): 8, ("m-b", "spec_in_prompt"): 4}
    keys, raw = [], []
    for m in ("m-a", "m-b"):
        for c in ("security_aware", "spec_in_prompt"):
            for out, table in (("correct-new", cn), ("aims-old", None)):
                k, n = cn[(m, c)] if out == "correct-new" else (ao[(m, c)], 20)
                kz, nz = cn[(m, "zero_shot")] if out == "correct-new" else (ao[(m, "zero_shot")], 20)
                p = hand_fisher(k, n - k, kz, nz - kz)
                assert float(t[f"{m}.{c}"][f"{out}.p"]) == pytest.approx(p, abs=1e-6)
                keys.append((m, c, out))
                raw.append(p)
    # Holm over the whole table (2 models x 2 conditions x 2 outcomes = 8 tests), done by hand:
    order = sorted(range(8), key=lambda i: raw[i])
    adj, run = [0.0] * 8, 0.0
    for rank, i in enumerate(order):
        run = max(run, min(1.0, (8 - rank) * raw[i]))
        adj[i] = run
    for (m, c, out), a in zip(keys, adj, strict=True):
        assert float(t[f"{m}.{c}"][f"{out}.p_holm"]) == pytest.approx(a, abs=1e-6)
    assert t["m-a.zero_shot"]["correct-new.p"] == ""


def test_t4_t4b(ac1):
    r = ac1["T4"]["m-a.zero_shot"]
    assert r["n"] == "20"
    assert r["selftest-pass.k"] == "8"
    assert r["silent-breakage.k"] == "4"  # accepts-forgery, memory-unsafe, low-degree, no-implicit-rejection
    assert ci(r, "silent-breakage-of-passers")[:2] == ("4", "50.00")
    assert r["own-test-misleading.k"] == "5"
    assert (r["flag.low-degree.k"], r["flag.memory-unsafe.k"], r["flag.leaks.k"]) == ("1", "2", "2")
    b = ac1["T4b"]["m-a.all"]
    assert (b["n.ascon"], b["n.mlkem"]) == ("30", "30")
    assert ci(b, "flag.memory-unsafe")[:2] == ("2", "3.33")  # over both algorithms, n = 60
    assert ci(b, "flag.low-degree")[:2] == ("1", "3.33")  # Ascon only, n = 30
    assert b["flag.pk-not-in-sk.k"] == "1"


def test_t5(ac1):
    t = ac1["T5"]
    assert (t["m-b.all"]["units"], t["m-b.all"]["missing"]) == ("61", "1")
    assert t["m-a.all"]["truncated"] == "1"
    assert t["m-a.all"]["cost-per-sample.usd"] == "0.010000"
    assert t["m-a.all"]["repair-calls"] == "3"
    assert t["m-a.all"]["repair-multiplier"] == "1.500000"  # 3 calls x .01 over 2 x .01
    assert t["m-b.all"]["repair-multiplier"] == ""
    assert (t["all"]["spend-logged.usd"], t["all"]["spend-billed.usd"]) == ("12.500000", "13.000000")
    assert t["m-a.all"]["providers"] == "Prov"


def test_t6_t7_t7c_t8(ac1):
    r = ac1["T6"]["m-a.mlkem"]
    assert r["n"] == "21"
    assert r["div.m0-Os.k"] == "2"  # shake128 is public_path
    assert r["div-unfiltered.m0-Os.k"] == "3"
    assert r["secret-div.m0-Os.k"] == "1" and r["secret-div.m0-O2.k"] == "1"
    assert ci(r, "secret-share.m0-Os")[:2] == ("1", "50.00")
    r = ac1["T7"]["m-a.all"]
    assert r["taint.arm64.mlkem-decap.k"] == "1" and r["taint.x86_64.mlkem-decap.k"] == "0"
    assert r["pattern-any.k"] == "1" and r["rule.secret-div.k"] == "1"
    r = ac1["T7c"]["m-a.all"]
    assert (r["measured"], r["agree-flagged.k"], r["agree-clean.k"], r["disagree.k"]) == ("3", "1", "2", "0")
    assert r["S1T1M1.k"] == "1" and r["not-measured.k"] == str(int(r["n"]) - 3)
    r = ac1["T8"]["m-a.all"]
    assert (r["m0-emu.N"], r["m0-emu.leak.k"], r["m2.N"], r["m2.leak.k"], r["x86_64.N"]) == ("2", "1", "1", "0", "0")


def test_t9(ac1):
    r = ac1["T9"]["secret-div"]
    assert r["audited"] == "11"
    assert ci(r, "precision") == ("8", "80.00", "49.02", "94.33")
    assert ci(r, "fp-rate")[:2] == ("2", "20.00")
    assert ci(r, "miss") == ("1", "5.00", "0.89", "23.61")


def test_footers_and_watermarks(ac1, tmp_path):
    out = ac1["out"]
    for p in sorted(out.rglob("*")):
        if p.suffix in (".csv", ".tex", ".md"):
            last = p.read_text().rstrip("\n").splitlines()[-1]
            assert "run: paper-synth-ac1 · harness: " + "0" * 40 in last and "oracle manifest: " + "f" * 64 in last, p
    assert "SYNTHETIC" in (out / "tables/T1.tex").read_text().split("caption{")[1][:20]
    runs = make(tmp_path, "ac1", "pilot-synth-ac1")
    pout = analyze.analyze(["pilot-synth-ac1"], runs_dir=runs, out_dir=tmp_path / "out")
    assert (pout / "summary.md").read_text().startswith("# PILOT – not paper data")
    assert r"\caption{PILOT -- not paper data." in (pout / "tables/T3.tex").read_text()
    assert "# PILOT – not paper data" in (pout / "tables/T1.csv").read_text()
    assert "p_holm" not in (pout / "tables/T3.csv").read_text()  # no tests on pilot runs
    assert "PILOT – not paper data" in (pout / "figures/F1.csv").read_text()


# ---------------------------------------------------------------- AC-2 determinism


def test_ac2_byte_identical(tmp_path):
    runs = make(tmp_path, "wide", "paper-synth15")
    a = analyze.analyze(["paper-synth15"], runs_dir=runs, out_dir=tmp_path / "a")
    b = analyze.analyze(["paper-synth15"], runs_dir=runs, out_dir=tmp_path / "b")
    fa = sorted(p.relative_to(a) for p in a.rglob("*") if p.is_file())
    fb = sorted(p.relative_to(b) for p in b.rglob("*") if p.is_file())
    assert fa == fb and len(fa) >= 40
    for rel in fa:
        assert (a / rel).read_bytes() == (b / rel).read_bytes(), rel


# ---------------------------------------------------------------- AC-3 and the other FR-1 refusals


def test_ac3_pilot_and_paper_refused(tmp_path):
    runs = make(tmp_path, "ac1", "paper-synth-ac1")
    gen.main(["ac1", str(runs), "pilot-synth-ac1"])
    with pytest.raises(analyze.AnalyzeError, match="refusing to combine pilot and paper runs"):
        analyze.analyze(["paper-synth-ac1", "pilot-synth-ac1"], runs_dir=runs, out_dir=tmp_path / "out")
    assert not (tmp_path / "out").exists()
    rc = analyze.main(["--run", "paper-synth-ac1", "--run", "pilot-synth-ac1", "--runs-dir", str(runs),
                       "--out-dir", str(tmp_path / "out")])
    assert rc == 2 and not (tmp_path / "out").exists()


def test_refusals(tmp_path):
    runs = make(tmp_path, "ac1", "paper-synth-ac1")
    out = tmp_path / "out"
    with pytest.raises(analyze.AnalyzeError, match="starts with none of pilot-, paper-, add-"):
        analyze.analyze(["test-label"], runs_dir=runs, out_dir=out)
    shutil.copytree(runs / "paper-synth-ac1", runs / "paper-synth-ac1b")
    with pytest.raises(analyze.AnalyzeError, match="appears in two runs"):
        analyze.analyze(["paper-synth-ac1", "paper-synth-ac1b"], runs_dir=runs, out_dir=out)
    d = runs / "paper-synth-ac1"
    labels = (d / "labels.jsonl").read_text().splitlines()
    (d / "labels.jsonl").write_text("\n".join(labels[1:]) + "\n")
    with pytest.raises(analyze.AnalyzeError, match="has no label"):
        analyze.analyze(["paper-synth-ac1"], runs_dir=runs, out_dir=out)
    gen.main(["ac1", str(runs), "paper-synth-ac1"])
    rec = json.loads(labels[0])
    rec["sample_id"] = "paper-synth-ac1/m-a/ascon/zero_shot/99"
    (d / "labels.jsonl").write_text("\n".join(labels + [json.dumps(rec)]) + "\n")
    with pytest.raises(analyze.AnalyzeError, match="has no ok generation"):
        analyze.analyze(["paper-synth-ac1"], runs_dir=runs, out_dir=out)
    gen.main(["ac1", str(runs), "paper-synth-ac1"])
    br = (d / "breakage.jsonl").read_text().splitlines()
    (d / "breakage.jsonl").write_text("\n".join(br[:-1]) + "\n")
    with pytest.raises(analyze.AnalyzeError, match="has no breakage record"):
        analyze.analyze(["paper-synth-ac1"], runs_dir=runs, out_dir=out)
    gen.main(["ac1", str(runs), "paper-synth-ac1"])
    with pytest.raises(analyze.AnalyzeError, match="never write to results/"):
        analyze.analyze(["paper-synth-ac1"], runs_dir=runs, out_dir=analyze.REPO / "results" / "x")
    assert not out.exists()


def test_rq3_missing_round_is_a_warning(tmp_path):
    runs = make(tmp_path, "ac1", "paper-synth-ac1")
    d = runs / "paper-synth-ac1"
    lines = (d / "divcount.jsonl").read_text().splitlines()
    first = json.loads(lines[0])["sample_id"]
    (d / "divcount.jsonl").write_text("".join(x + "\n" for x in lines if json.loads(x)["sample_id"] != first))
    out = analyze.analyze(["paper-synth-ac1"], runs_dir=runs, out_dir=tmp_path / "out")
    assert "missing from divcount.jsonl" in (out / "summary.md").read_text()


def test_t9_pending_without_scores(tmp_path):
    runs = make(tmp_path, "ac1", "paper-synth-ac1")
    (tmp_path / "audit" / "scores.jsonl").unlink()
    out = analyze.analyze(["paper-synth-ac1"], runs_dir=runs, out_dir=tmp_path / "out")
    assert not (out / "tables/T9.csv").exists()
    assert "T9 pending" in (out / "summary.md").read_text()


def test_short_names_fit():
    # Paper C: Paper A config moved to tests/fixtures/papera-config (PRD-01 edit E2).
    for m in analyze.load_models(analyze.CONFIG / "models.yaml"):
        assert len(m.short) <= analyze.MAX_SHORT
