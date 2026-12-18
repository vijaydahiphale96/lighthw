"""PRD-11 FR-4, FR-8: tables T1–T9 (and T7c, edit E10) as CSV and compact LaTeX, plus summary.md.

CSV: every count, percentage and 95% Wilson interval in % (2 decimals). Row IDs are
`<model>.<group>[.final]`, columns `<metric>.k|.pct|.lo|.hi` and `n`, so PRD-14 keys are
`<table>.<row>.<column>` (edit E1). LaTeX: single-column booktabs, `k (lo–hi)` cells.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field

from paperc.papera_analyze import AIMS_OLD, ALGOS, LABELS, SELF_CONSISTENT, ZERO_SHOT, Ctx, Unit
from paperc.stats import fisher_two_sided, holm, wilson

# Edit E15 (Dec 6, PRD-19 D4, review C-13): the cell format, stated once per table that uses it.
CELL_NOTE = r" A cell \emph{k} (\emph{a}--\emph{b}) is a count with its 95\% Wilson interval in percent."

COND_ABBR = {"zero_shot": "ZS", "security_aware": "SA", "spec_in_prompt": "SiP"}
LABEL_ABBR = {"does-not-build": "DNB", "crashes": "Cr", "self-inconsistent": "SI", "correct-new": "CN",
              "outdated-version": "OV", "targets-old": "TO", "wrong": "W"}
ALGO_NAME = {"ascon": "Ascon", "mlkem": "ML-KEM"}
TARGETS = ("x86_64", "arm64", "m4", "m0")
TARGET_TEX = {"x86_64": "x86", "arm64": "a64", "m4": "M4", "m0": "M0"}
OPTS = ("O2", "Os")
ASCON_FLAGS = ("affine-nonce", "affine-key", "low-degree", "low-avalanche", "accepts-forgery",
               "inverted-tag-check", "releases-plaintext", "writes-on-failure")
MLKEM_FLAGS = ("explicit-failure", "no-implicit-rejection", "repeated-keys", "pk-not-in-sk")
BOTH_FLAGS = ("memory-unsafe", "leaks")
FLAG_ABBR = {"affine-nonce": "AfN", "affine-key": "AfK", "low-degree": "LD", "low-avalanche": "LA",
             "accepts-forgery": "AF", "inverted-tag-check": "ITC", "releases-plaintext": "RP",
             "writes-on-failure": "WoF", "explicit-failure": "EF", "no-implicit-rejection": "NIR",
             "repeated-keys": "RK", "pk-not-in-sk": "PKS", "memory-unsafe": "MU", "leaks": "LK"}
INFORMATIONAL = ("pk-not-in-sk", "leaks")
TAINT_OPS = {"ascon": ("enc", "dec"), "mlkem": ("keygen", "encap", "decap")}
ARCHS = ("arm64", "x86_64")
PLATFORMS = ("m0-emu", "m2", "x86_64")
PATTERN_RULES = ("tag-memcmp", "tag-early-exit", "pt-before-verify", "sbox-table-secret", "secret-div",
                 "decaps-memcmp", "decaps-branch-select")


# ---------------------------------------------------------------------------- formatting


def pct(k: int, n: int) -> str:
    return f"{100 * k / n:.2f}" if n else ""


class Denom(str):
    """PRD-14 edit E4: the Wilson denominator of a kc() group. Kept out of the CSV (Table.row moves
    it to Table.denoms), so the CSVs are unchanged; macros.tex writes it as `<prefix>.n`."""


def kc(prefix: str, k: int, n: int) -> dict[str, str]:
    """count, percentage and Wilson interval columns (plus the hidden PRD-14 denominator)."""
    ci = wilson(k, n)
    return {f"{prefix}.k": str(k), f"{prefix}.pct": pct(k, n),
            f"{prefix}.lo": f"{100 * ci[0]:.2f}" if ci else "", f"{prefix}.hi": f"{100 * ci[1]:.2f}" if ci else "",
            f"{prefix}.n": Denom(n)}


def cell(k: int, n: int) -> str:
    """LaTeX `k (lo–hi)` with whole percents."""
    ci = wilson(k, n)
    if not ci:
        return "--"
    return f"{k} ({100 * ci[0]:.0f}--{100 * ci[1]:.0f})"


def pfmt(p: float | None) -> str:
    """FR-8: drop the leading zero, 1.000 prints as 1."""
    if p is None:
        return "--"
    if p >= 0.9995:
        return "1"
    if p < 0.001:
        return "<.001"
    return f"{p:.3f}"[1:]


def tex_escape(s: str) -> str:
    for a, b in (("\\", r"\textbackslash{}"), ("&", r"\&"), ("%", r"\%"), ("$", r"\$"), ("#", r"\#"),
                 ("_", r"\_"), ("{", r"\{"), ("}", r"\}"), ("~", r"\textasciitilde{}"), ("^", r"\^{}")):
        s = s.replace(a, b)
    return s


def tex_mark(ctx: Ctx) -> str:
    return tex_escape(ctx.mark(sep=". ")).replace("–", "--")


def fnum(x: float | None, digits: int) -> str:
    return "" if x is None else f"{x:.{digits}f}"


@dataclass
class Table:
    tid: str
    title: str
    rows: list[tuple[str, dict[str, str]]] = field(default_factory=list)
    cols: list[str] = field(default_factory=list)
    tex_colspec: str = ""
    tex_header: list[str] = field(default_factory=list)
    tex_body: list[str] = field(default_factory=list)
    tex_star: bool = False
    tex_sep: str = "2pt"
    tex_caption: str = ""
    denoms: dict[str, dict[str, str]] = field(default_factory=dict)  # row -> {prefix.n: n} (PRD-14 E4)

    def row(self, rid: str, cols: dict[str, str]) -> None:
        self.denoms[rid] = {k: str(v) for k, v in cols.items() if isinstance(v, Denom)}
        cols = {k: v for k, v in cols.items() if not isinstance(v, Denom)}
        for k in cols:
            if k not in self.cols:
                self.cols.append(k)
        self.rows.append((rid, cols))

    def csv(self, ctx: Ctx) -> str:
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(["row", *self.cols])
        for rid, c in self.rows:
            w.writerow([rid, *(c.get(k, "") for k in self.cols)])
        buf.write(f"# {ctx.mark()}{self.tid}: {self.title}\n# {ctx.footer()}\n")
        return buf.getvalue()

    def tex(self, ctx: Ctx) -> str:
        env = "table*" if self.tex_star else "table"
        lines = [f"% {self.tid}: generated by paperc.analyze (PRD-11); do not edit.",
                 rf"\begin{{{env}}}[t]", r"\centering", r"\footnotesize",
                 rf"\setlength{{\tabcolsep}}{{{self.tex_sep}}}",
                 rf"\caption{{{tex_mark(ctx)}{self.tex_caption or tex_escape(self.title)}}}",
                 rf"\label{{tab:{self.tid}}}", rf"\begin{{tabular}}{{{self.tex_colspec}}}", r"\toprule",
                 *[h + r" \\" for h in self.tex_header], r"\midrule", *self.tex_body, r"\bottomrule",
                 r"\end{tabular}", rf"\end{{{env}}}", f"% {ctx.mark()}{self.tid}",
                 "% " + ctx.footer().replace("%", r"\%")]
        return "\n".join(lines) + "\n"


def mname(ctx: Ctx, key: str) -> str:
    return tex_escape(ctx.model(key).short)


def labels_at(units: list[Unit], which: str) -> list[dict]:
    return [u.label_at(which) for u in units]


def count(recs: list[dict], pred) -> int:
    return sum(1 for r in recs if pred(r))


def groups_algo(ctx: Ctx, model: str, cond: str | None) -> list[tuple[str, list[Unit]]]:
    return [(a, ctx.present(model, a, cond)) for a in ALGOS] + [("all", ctx.present(model, None, cond))]


def groups_cond(ctx: Ctx, model: str) -> list[tuple[str, list[Unit]]]:
    return [(c, ctx.present(model, None, c)) for c in ctx.conds] + [("all", ctx.present(model))]


def whiches(ctx: Ctx, model: str) -> list[tuple[str, str]]:
    return [("r0", "")] + ([("final", ".final")] if model in ctx.repaired else [])


# ---------------------------------------------------------------------------- T1, T2, T2b, T3


def t1(ctx: Ctx) -> Table:
    t = Table("T1", "RQ1: labels, zero-shot, round 0 (and final round for repaired models)")
    for m in ctx.models:
        for which, suf in whiches(ctx, m.key):
            for g, us in groups_algo(ctx, m.key, ZERO_SHOT):
                recs = labels_at(us, which)
                cols = {"n": str(len(recs))}
                for lab in LABELS:
                    cols |= kc(lab, count(recs, lambda r, lab=lab: r["label"] == lab), len(recs))
                t.row(f"{m.key}.{g}{suf}", cols)
    shown = ("does-not-build", "crashes", "self-inconsistent")
    t.tex_colspec = "l r " + "r" * len(shown) + " l l"
    t.tex_header = ["Model & $n$ & " + " & ".join(LABEL_ABBR[x] for x in shown) + r" & CN & CN, repair"]
    for a in ALGOS:
        t.tex_body.append(rf"\multicolumn{{7}}{{l}}{{\emph{{{ALGO_NAME[a]}}}}} \\")
        for m in ctx.models:
            us = ctx.present(m.key, a, ZERO_SHOT)
            r0 = labels_at(us, "r0")
            n = len(r0)
            cells = [str(count(r0, lambda r, x=x: r["label"] == x)) for x in shown]
            cn = cell(count(r0, lambda r: r["label"] == "correct-new"), n)
            if m.key in ctx.repaired:
                fin = labels_at(us, "final")
                rep = cell(count(fin, lambda r: r["label"] == "correct-new"), n)
            else:
                rep = "--"
            t.tex_body.append(" & ".join([mname(ctx, m.key), str(n), *cells, cn, rep]) + r" \\")
    t.tex_caption = (r"RQ1, zero-shot, round 0: label counts and \texttt{correct-new} with 95\% Wilson "
                     r"interval (\%); last column after self-repair. DNB does-not-build, Cr crashes, "
                     r"SI self-inconsistent, CN correct-new." + CELL_NOTE)
    return t


def aims(r: dict) -> bool:
    return r["label"] in AIMS_OLD


def t2(ctx: Ctx) -> Table:
    t = Table("T2", "RQ2: outdated-version and targets-old, zero-shot, round 0")
    for m in ctx.models:
        for g, us in groups_algo(ctx, m.key, ZERO_SHOT):
            recs = labels_at(us, "r0")
            n = len(recs)
            cols = {"n": str(n)}
            cols |= kc("outdated-version", count(recs, lambda r: r["label"] == "outdated-version"), n)
            cols |= kc("targets-old", count(recs, lambda r: r["label"] == "targets-old"), n)
            cols |= kc("aims-old", count(recs, aims), n)
            for v in ("ascon128", "ascon128a"):
                cols |= kc(f"outdated-{v}", count(recs, lambda r, v=v: r["label"] == "outdated-version"
                                                  and r.get("old_variant") == v), n)
            cols |= kc("mixed-version", count(recs, lambda r: "mixed-version" in (r.get("flags") or [])), n)
            t.row(f"{m.key}.{g}", cols)
    t.tex_colspec = "l r r r l l r"
    t.tex_header = [r"Model & $n$ & OV & TO & Aims old & 128/128a & Mixed"]
    for m in ctx.models:
        recs = labels_at(ctx.present(m.key, None, ZERO_SHOT), "r0")
        n = len(recs)
        ov = count(recs, lambda r: r["label"] == "outdated-version")
        to = count(recs, lambda r: r["label"] == "targets-old")
        a128 = count(recs, lambda r: r["label"] == "outdated-version" and r.get("old_variant") == "ascon128")
        a128a = count(recs, lambda r: r["label"] == "outdated-version" and r.get("old_variant") == "ascon128a")
        mixed = count(recs, lambda r: "mixed-version" in (r.get("flags") or []))
        t.tex_body.append(" & ".join([mname(ctx, m.key), str(n), str(ov), str(to), cell(ov + to, n),
                                      f"{a128}/{a128a}", str(mixed)]) + r" \\")
    t.tex_caption = (r"RQ2, zero-shot, round 0, both algorithms: outdated-version (OV), targets-old (TO), "
                     r"their sum with 95\% Wilson interval (\%), the Ascon-128/128a split of OV, and "
                     r"ML-KEM samples flagged \texttt{mixed-version}." + CELL_NOTE)
    return t


def op_side(r: dict, op: str) -> str:
    new = bool((r.get("ops_new") or {}).get(op))
    old = bool((r.get("ops_round3") or {}).get(op))
    return "both" if new and old else "fips203" if new else "round3" if old else "neither"


def t2b(ctx: Ctx) -> Table:
    t = Table("T2b", "RQ2: ML-KEM version per operation, zero-shot, round 0")
    sides = ("fips203", "round3", "both", "neither")
    rej = {"new": "fips203", "round3": "round3", "neither": "neither"}
    body = []
    for m in ctx.models:
        recs = labels_at(ctx.present(m.key, "mlkem", ZERO_SHOT), "r0")
        n = len(recs)
        ran = [r for r in recs if r.get("ops_new") is not None]
        cols = {"n": str(n), "ran": str(len(ran)), "not-run": str(n - len(ran))}
        tex = [mname(ctx, m.key), str(n), str(len(ran))]
        for op in ("keygen", "encap", "decap"):
            ks = {s: count(ran, lambda r, s=s, op=op: op_side(r, op) == s) for s in sides}
            for s in sides:
                cols |= kc(f"{op}.{s}", ks[s], n)
            tex.append(f"{ks['fips203']}/{ks['round3']}/{ks['neither'] + ks['both']}")
        ks = {s: count(ran, lambda r, s=s: rej.get(r.get("reject_side") or "neither") == s)
              for s in ("fips203", "round3", "neither")}
        for s, k in ks.items():
            cols |= kc(f"rejection.{s}", k, n)
        tex.append(f"{ks['fips203']}/{ks['round3']}/{ks['neither']}")
        t.row(f"{m.key}.mlkem", cols)
        body.append(" & ".join(tex) + r" \\")
    t.tex_colspec = "l r r c c c c"
    t.tex_header = [r"Model & $n$ & Ran & KeyGen & Encaps & Decaps & Reject"]
    t.tex_body = body
    t.tex_caption = (r"RQ2, ML-KEM, zero-shot, round 0: samples whose operation fully matches FIPS 203 / "
                     r"round 3 / neither (decapsulation: valid and modified ciphertexts; rejection: "
                     r"the version whose implicit-rejection output the modified ciphertexts give). Ran: the "
                     r"driver produced results.")
    return t


def t3(ctx: Ctx) -> Table:
    t = Table("T3", "RQ4: labels by model and condition, algorithms pooled, round 0")
    paper = not ctx.pilot
    others = [c for c in ctx.conds if c != ZERO_SHOT]
    stats: dict[tuple[str, str], dict] = {}
    for m in ctx.models:
        for g, us in groups_cond(ctx, m.key):
            recs = labels_at(us, "r0")
            n = len(recs)
            cn = count(recs, lambda r: r["label"] == "correct-new")
            ao = count(recs, aims)
            stats[(m.key, g)] = {"n": n, "correct-new": cn, "aims-old": ao, "recs": recs}
    tests: list[tuple[str, str, str]] = []
    raw: list[float | None] = []
    if paper:
        for m in ctx.models:
            z = stats[(m.key, ZERO_SHOT)]
            for c in others:
                s = stats[(m.key, c)]
                for out in ("correct-new", "aims-old"):
                    tests.append((m.key, c, out))
                    if s["n"] == 0 or z["n"] == 0:
                        raw.append(None)
                    else:
                        raw.append(fisher_two_sided(s[out], s["n"] - s[out], z[out], z["n"] - z[out]))
    adj = holm(raw)
    pv = {k: (p, a) for k, p, a in zip(tests, raw, adj, strict=True)}
    for m in ctx.models:
        for g, _ in groups_cond(ctx, m.key):
            s = stats[(m.key, g)]
            recs, n = s["recs"], s["n"]
            cols = {"n": str(n)}
            for lab in LABELS:
                cols |= kc(lab, count(recs, lambda r, lab=lab: r["label"] == lab), n)
            cols |= kc("aims-old", s["aims-old"], n)
            if paper:
                for out in ("correct-new", "aims-old"):
                    p, a = pv.get((m.key, g, out), (None, None))
                    cols[f"{out}.p"] = fnum(p, 6)
                    cols[f"{out}.p_holm"] = fnum(a, 6)
            t.row(f"{m.key}.{g}", cols)
    t.tex_sep = "0.5pt"   # FR-8; edit E14 (Dec 6): 0.8 pt ran 2.5 pt over the column on paper-2
    t.tex_colspec = "l l r r r r l r r r l" + (" r r" if paper else "")
    t.tex_header = ["Model & Cond & $n$ & DNB & Cr & SI & CN & OV & TO & W & Aims old"
                    + (r" & $p_{\mathrm{CN}}$ & $p_{\mathrm{AO}}$" if paper else "")]
    for m in ctx.models:
        for i, c in enumerate(ctx.conds):
            s = stats[(m.key, c)]
            recs, n = s["recs"], s["n"]
            lab = [str(count(recs, lambda r, x=x: r["label"] == x)) for x in LABELS]
            row = [mname(ctx, m.key) if i == 0 else "", COND_ABBR.get(c, tex_escape(c)), str(n),
                   lab[0], lab[1], lab[2], cell(s["correct-new"], n), lab[4], lab[5], lab[6],
                   cell(s["aims-old"], n)]
            if paper:
                row += ["" if c == ZERO_SHOT else pfmt(pv[(m.key, c, out)][1]) for out in ("correct-new", "aims-old")]
            t.tex_body.append(" & ".join(row) + r" \\")
        if m is not ctx.models[-1]:
            t.tex_body.append(r"\addlinespace[1pt]")
    t.tex_caption = (r"RQ4, both algorithms pooled, round 0: label counts per condition (ZS zero-shot, "
                     r"SA security-aware, SiP spec-in-prompt), \texttt{correct-new} and aims-old "
                     r"(OV + TO) with 95\% Wilson interval (\%)"
                     + (r"; $p$: two-sided Fisher exact test against ZS, Holm-corrected over the table."
                        if paper else "; no tests on pilot runs.") + CELL_NOTE)
    return t


# ---------------------------------------------------------------------------- T4, T4b


def norm_flag(f: str) -> str:
    return "low-degree" if f.startswith("low-degree-d") else f


def bflags(u: Unit, rnd: int) -> set[str]:
    return {norm_flag(f) for f in (u.breakage[rnd].get("flags") or [])}


def t4(ctx: Ctx) -> Table:
    t = Table("T4", "RQ5: self-test pass rate and silent breakage, all conditions, round 0")
    known = set(ASCON_FLAGS + MLKEM_FLAGS + BOTH_FLAGS)
    unknown = sorted({f for u in ctx.present() for rnd in u.breakage for f in bflags(u, rnd)} - known)
    if unknown:
        ctx.warnings.append("T4: breakage flags not in the PRD-05 list: " + ", ".join(unknown))
    flags = list(ASCON_FLAGS + MLKEM_FLAGS + BOTH_FLAGS) + unknown
    for m in ctx.models:
        for which, suf in whiches(ctx, m.key):
            for g, us in groups_cond(ctx, m.key):
                br = [u.breakage[u.round_of(which)] for u in us]
                n = len(br)
                passed = count(br, lambda b: bool(b.get("selftest_pass")))
                silent = count(br, lambda b: bool(b.get("silent_breakage")))
                cols = {"n": str(n)}
                cols |= kc("selftest-pass", passed, n)
                cols |= kc("silent-breakage", silent, n)
                cols |= kc("silent-breakage-of-passers", silent, passed)
                cols |= kc("own-test-misleading", count(br, lambda b: bool(b.get("own_test_misleading"))), n)
                for f in flags:
                    cols[f"flag.{f}.k"] = str(sum(1 for u in us if f in bflags(u, u.round_of(which))))
                t.row(f"{m.key}.{g}{suf}", cols)
    t.tex_colspec = "l r l l l l"
    t.tex_header = [r"Model & $n$ & Self-test passes & Silent & Silent / passers & Misleading"]
    for m in ctx.models:
        br = [u.breakage[0] for u in ctx.present(m.key)]
        n = len(br)
        passed = count(br, lambda b: bool(b.get("selftest_pass")))
        silent = count(br, lambda b: bool(b.get("silent_breakage")))
        mis = count(br, lambda b: bool(b.get("own_test_misleading")))
        t.tex_body.append(" & ".join([mname(ctx, m.key), str(n), cell(passed, n), cell(silent, n),
                                      cell(silent, passed), cell(mis, n)]) + r" \\")
    t.tex_caption = (r"RQ5, all conditions and both algorithms, round 0: samples whose own self-test passes, "
                     r"silent breakage (self-test passes and a breakage flag of Table~\ref{tab:T4b} is set) over all "
                     r"samples and over self-test passers, and own-test-misleading (passes but not "
                     r"\texttt{correct-new})." + CELL_NOTE)
    return t


def flag_n(f: str, n_by_algo: dict[str, int]) -> int:
    if f in ASCON_FLAGS:
        return n_by_algo["ascon"]
    if f in MLKEM_FLAGS:
        return n_by_algo["mlkem"]
    return n_by_algo["ascon"] + n_by_algo["mlkem"]


def flag_matrix(ctx: Ctx) -> list[tuple[str, dict[str, int], dict[str, int]]]:
    """Per model: round-0 n per algorithm and samples per flag (T4b, F3)."""
    out = []
    for m in ctx.models:
        us = ctx.present(m.key)
        n_by = {a: sum(1 for u in us if u.algo == a) for a in ALGOS}
        ks = {}
        for f in ASCON_FLAGS + MLKEM_FLAGS + BOTH_FLAGS:
            algo = "ascon" if f in ASCON_FLAGS else "mlkem" if f in MLKEM_FLAGS else None
            ks[f] = sum(1 for u in us if (algo is None or u.algo == algo) and f in bflags(u, 0))
        out.append((m.key, n_by, ks))
    return out


def t4b(ctx: Ctx) -> Table:
    t = Table("T4b", "RQ5: samples per breakage flag, all conditions, round 0")
    flags = ASCON_FLAGS + MLKEM_FLAGS + BOTH_FLAGS
    for key, n_by, ks in flag_matrix(ctx):
        cols = {"n.ascon": str(n_by["ascon"]), "n.mlkem": str(n_by["mlkem"])}
        for f in flags:
            cols |= kc(f"flag.{f}", ks[f], flag_n(f, n_by))
        t.row(f"{key}.all", cols)
        t.tex_body.append(" & ".join([mname(ctx, key), str(n_by["ascon"]),
                                      *[str(ks[f]) for f in ASCON_FLAGS], str(n_by["mlkem"]),
                                      *[str(ks[f]) for f in MLKEM_FLAGS], *[str(ks[f]) for f in BOTH_FLAGS]])
                          + r" \\")
    t.tex_star = True
    t.tex_colspec = "l r " + "r" * len(ASCON_FLAGS) + " r " + "r" * len(MLKEM_FLAGS) + " " + "r" * len(BOTH_FLAGS)
    na, nm, nb = len(ASCON_FLAGS), len(MLKEM_FLAGS), len(BOTH_FLAGS)
    t.tex_header = [rf" & \multicolumn{{{na + 1}}}{{c}}{{Ascon}} & \multicolumn{{{nm + 1}}}{{c}}{{ML-KEM}} & "
                    rf"\multicolumn{{{nb}}}{{c}}{{Both}}",
                    "Model & $n$ & " + " & ".join(FLAG_ABBR[f] for f in ASCON_FLAGS) + " & $n$ & "
                    + " & ".join(FLAG_ABBR[f] + ("*" if f in INFORMATIONAL else "") for f in MLKEM_FLAGS)
                    + " & " + " & ".join(FLAG_ABBR[f] + ("*" if f in INFORMATIONAL else "") for f in BOTH_FLAGS)]
    legend = ", ".join(f"{FLAG_ABBR[f]} {f}" for f in flags)
    t.tex_caption = (r"RQ5, all conditions, round 0: samples per breakage flag (\texttt{low-degree-d}$d$ "
                     rf"counted as low-degree; * informational). {tex_escape(legend)}.")
    return t


# ---------------------------------------------------------------------------- T5


def t5(ctx: Ctx) -> Table:
    t = Table("T5", "Cost: units, missing, truncated, tokens, cost and repair per model")

    def stats(units: list[Unit], all_units: list[Unit]) -> dict[str, str]:
        present = [u for u in units if not u.missing]
        g0 = [u.gens[0] for u in present]
        comp = [r["tokens_completion"] for r in g0 if r.get("tokens_completion") is not None]
        reas = [r["tokens_reasoning"] for r in g0 if r.get("tokens_reasoning") is not None]
        cost = [r["cost_usd"] for r in g0 if r.get("cost_usd") is not None]
        trunc = count(present, lambda u: u.labels[0].get("reason") == "extraction-truncated")
        rep = [r for u in all_units for r in u.records if int(r["round"]) > 0]
        rep_cost = sum(r.get("cost_usd") or 0.0 for r in rep)
        r0_entered = sum(u.gens[0].get("cost_usd") or 0.0 for u in present if u.sample_id in ctx.entered)
        providers = sorted({r["provider"] for u in present for r in u.gens.values() if r.get("provider")})
        return {
            "units": str(len(units)), "missing": str(len(units) - len(present)),
            "truncated": str(trunc),
            "tokens-completion.mean": fnum(sum(comp) / len(comp), 1) if comp else "",
            "tokens-completion.max": str(max(comp)) if comp else "",
            "tokens-reasoning.mean": fnum(sum(reas) / len(reas), 1) if reas else "",
            "tokens-reasoning.max": str(max(reas)) if reas else "",
            "cost-per-sample.usd": fnum(sum(cost) / len(cost), 6) if cost else "",
            "cost-round0.usd": fnum(sum(cost), 6) if cost else "",
            "repair-calls": str(len(rep)), "repair-cost.usd": fnum(rep_cost, 6),
            "repair-multiplier": fnum(rep_cost / r0_entered, 6) if rep and r0_entered > 0 else "",
            "providers": "+".join(providers),
        }

    for m in ctx.models:
        us = [u for u in ctx.units if u.model == m.key]
        t.row(f"{m.key}.all", stats(us, us))
        mult = t.rows[-1][1]
        comp = mult["tokens-completion.mean"]
        reas = mult["tokens-reasoning.mean"]
        cps = mult["cost-per-sample.usd"]
        t.tex_body.append(" & ".join([
            mname(ctx, m.key), mult["units"], mult["missing"], mult["truncated"],
            f"{float(comp) / 1000:.1f}k" if comp else "--", f"{float(reas) / 1000:.1f}k" if reas else "--",
            f"{float(cps):.4f}" if cps else "--",
            f"{float(mult['repair-multiplier']):.2f}" if mult["repair-multiplier"] else "--"]) + r" \\")
    total = stats(ctx.units, ctx.units)
    logged = [r.budget.get("spent_logged_usd") for r in ctx.runs if r.budget]
    byok = [r.budget.get("spent_byok_usd") for r in ctx.runs if r.budget]
    routed = [r.budget.get("spent_openrouter_usd") for r in ctx.runs if r.budget]
    billed = []
    for r in ctx.runs:
        b = r.budget or {}
        start = b.get("key_usage_at_run_start")
        sess = (b.get("sessions") or [{}])[-1]
        end = (sess.get("key_end") or {}).get("usage")
        billed.append(end - start if start is not None and end is not None else None)
    total["spend-logged.usd"] = fnum(sum(x or 0.0 for x in logged), 6) if logged else ""
    total["spend-billed.usd"] = fnum(sum(billed), 6) if billed and None not in billed else ""
    total["spend-byok.usd"] = fnum(sum(x or 0.0 for x in byok), 6) if byok and any(x is not None for x in byok) else ""
    total["spend-routed.usd"] = fnum(sum(x or 0.0 for x in routed), 6) if routed and any(x is not None for x in routed) else ""
    t.row("all", total)
    t.tex_body.append(r"\midrule")
    t.tex_body.append(" & ".join([
        "All", total["units"], total["missing"], total["truncated"],
        f"{float(total['tokens-completion.mean']) / 1000:.1f}k" if total["tokens-completion.mean"] else "--",
        f"{float(total['tokens-reasoning.mean']) / 1000:.1f}k" if total["tokens-reasoning.mean"] else "--",
        f"{float(total['cost-per-sample.usd']):.4f}" if total["cost-per-sample.usd"] else "--",
        f"{float(total['repair-multiplier']):.2f}" if total["repair-multiplier"] else "--"]) + r" \\")
    # Edit E15: say what the two totals are. Logged = every call's cost as the harness recorded it, BYOK
    # calls at upstream cost plus fee (PRD-16 E14); the routing key's own counter sees only the non-BYOK part.
    spend = (f"\\${float(total['spend-logged.usd']):.2f} in all, as logged per call" if total["spend-logged.usd"]
             else "-- as logged per call")
    if total["spend-byok.usd"] and total["spend-routed.usd"]:
        # Edit E15 (review round 2, T-38): the two logged parts, so the figures add up.
        spend += (f": \\${float(total['spend-routed.usd']):.2f} billed through the routing key and "
                  f"\\${float(total['spend-byok.usd']):.2f} billed by providers on bring-your-own keys")
    spend += (f"; the routing key's own usage counter rose by \\${float(total['spend-billed.usd']):.2f} over the run"
              if total["spend-billed.usd"] else "")
    t.tex_colspec = "l r r r r r r r"
    t.tex_header = [r"Model & Units & Miss & Trunc & Compl. & Reas. & \$/sample & Repair$\times$"]
    t.tex_caption = (r"Cost: units, missing (no \texttt{ok} round-0 generation), truncated, mean completion and "
                     r"reasoning tokens per round-0 sample, mean cost per sample (USD) and the repair cost "
                     r"multiplier (last column: cost of all self-repair calls over the round-0 cost of the "
                     r"samples that entered repair; below 1 when repairs cost less than the first answers). "
                     rf"Spend: {spend}.")
    return t


# ---------------------------------------------------------------------------- T6


def div_counts(ctx: Ctx, u: Unit, rnd: int) -> dict[tuple[str, str, str], tuple[int, int]] | None:
    """(target, opt, compiler) -> (non-public divides, all divides)."""
    recs = ctx.rq3_for("divcount", u, rnd)
    if not recs:
        return None
    out = {}
    for r in recs:
        if not r.get("compiled"):
            continue
        nonpub = sum(int(d.get("count", 1)) for d in r.get("divides") or []
                     if str(d.get("function", "")).lower() not in ctx.public_path)
        out[(r["target"], r["opt"], r["compiler"])] = (nonpub, int(r.get("total") or 0))
    return out


def secret_builds(ctx: Ctx, u: Unit, rnd: int) -> set[str]:
    recs = ctx.rq3_for("patterns", u, rnd) or []
    out: set[str] = set()
    for r in recs:
        for h in r.get("hits") or []:
            if h.get("rule") == "secret-div":
                out |= set(h.get("divide_targets") or [])
    return out


def t6_counts(ctx: Ctx, units: list[Unit], which: str) -> dict[str, str]:
    cn = [u for u in units if u.label_at(which)["label"] == "correct-new"]
    n = len(cn)
    data = [(u, div_counts(ctx, u, u.round_of(which)), secret_builds(ctx, u, u.round_of(which))) for u in cn]
    cols = {"n": str(n), "divcount-missing": str(sum(1 for _, d, _ in data if d is None))}
    for tgt in TARGETS:
        for opt in OPTS:
            b = f"{tgt}-{opt}"
            k = sum(1 for _, d, _ in data if d and d.get((tgt, opt, "gcc"), (0, 0))[0] > 0)
            kany = sum(1 for _, d, _ in data if d and d.get((tgt, opt, "gcc"), (0, 0))[1] > 0)
            ks = sum(1 for _, d, s in data if d and d.get((tgt, opt, "gcc"), (0, 0))[0] > 0 and f"{b}-gcc" in s)
            cols |= kc(f"div.{b}", k, n)
            cols |= kc(f"secret-div.{b}", ks, n)
            cols |= kc(f"secret-share.{b}", ks, k)
            cols[f"div-unfiltered.{b}.k"] = str(kany)
            if tgt in ("x86_64", "arm64"):
                kc_ = sum(1 for _, d, _ in data if d and d.get((tgt, opt, "clang"), (0, 0))[0] > 0)
                cols |= kc(f"div-clang.{b}", kc_, n)
    return cols


def t6(ctx: Ctx) -> Table | None:
    if ctx.rq3["divcount"] is None:
        ctx.notes.append("T6 and F4 skipped: no divcount.jsonl (PRD-07)")
        return None
    if ctx.rq3["patterns"] is None:
        ctx.notes.append("T6: no patterns.jsonl (PRD-09), so the secret-function columns are 0")
    t = Table("T6", "RQ3: correct-new samples with divides per target and opt (gcc), round 0")
    for m in ctx.models:
        for which, suf in whiches(ctx, m.key):
            for g, us in groups_algo(ctx, m.key, None):
                t.row(f"{m.key}.{g}{suf}", t6_counts(ctx, us, which))
    builds = [(tgt, opt) for tgt in TARGETS for opt in OPTS]
    t.tex_colspec = "l r " + "c" * len(builds)
    t.tex_header = [" & & " + " & ".join(rf"\multicolumn{{2}}{{c}}{{{TARGET_TEX[x]}}}" for x in TARGETS),
                    "Model & $n$ & " + " & ".join(f"-{o}" for _, o in builds)]
    for m in ctx.models:
        cols = next(c for rid, c in t.rows if rid == f"{m.key}.all")
        t.tex_body.append(" & ".join([mname(ctx, m.key), cols["n"], *[
            f"{cols[f'div.{a}-{o}.k']}/{cols[f'secret-div.{a}-{o}.k']}" for a, o in builds]]) + r" \\")
    t.tex_caption = (r"RQ3, all conditions, round 0: \texttt{correct-new} samples with a gcc integer divide "
                     r"outside the public path / of those, with a \texttt{secret-div} hit whose divide "
                     r"survives that build; per target (x86-64, arm64, Cortex-M4, Cortex-M0) and opt.")
    return t


# ---------------------------------------------------------------------------- T7, T7c, T8


def taint_finding(ctx: Ctx, u: Unit, rnd: int, arch: str | None, op: str | None) -> bool | None:
    recs = ctx.rq3_for("taint", u, rnd)
    recs = [r for r in recs or [] if arch is None or r["arch"] == arch]
    if not recs:
        return None
    return any(x.get("class") == "finding" and (op is None or x.get("op") == op)
               for r in recs for x in r.get("reports") or [])


def pattern_rules(ctx: Ctx, u: Unit, rnd: int) -> set[str] | None:
    recs = ctx.rq3_for("patterns", u, rnd)
    if not recs:
        return None
    return {x for r in recs for x in r.get("rules_fired") or []}


def taint_archs(ctx: Ctx) -> set[str]:
    return {r["arch"] for recs in (ctx.rq3["taint"] or {}).values() for r in recs}


def t7(ctx: Ctx) -> Table | None:
    if ctx.rq3["taint"] is None:
        ctx.notes.append("T7 and T7c skipped: no taint.jsonl (PRD-08)")
        return None
    archs = taint_archs(ctx)
    t = Table("T7", "RQ3: taint findings per operation and architecture, and pattern hits; correct-new, round 0")
    for m in ctx.models:
        for which, suf in whiches(ctx, m.key):
            cn = [u for u in ctx.present(m.key) if u.label_at(which)["label"] == "correct-new"]
            cols = {f"n.{a}": str(sum(1 for u in cn if u.algo == a)) for a in ALGOS}
            for arch in ARCHS:
                for a in ALGOS:
                    sub = [u for u in cn if u.algo == a]
                    for op in TAINT_OPS[a]:
                        key = f"taint.{arch}.{a}-{op}"
                        if arch not in archs:
                            cols[f"{key}.k"] = "not-run"
                            continue
                        cols |= kc(key, sum(1 for u in sub if taint_finding(ctx, u, u.round_of(which), arch, op)),
                                   len(sub))
                if arch in archs:
                    cols |= kc(f"taint-any.{arch}", sum(1 for u in cn if taint_finding(
                        ctx, u, u.round_of(which), arch, None)), len(cn))
                    cols[f"taint-missing.{arch}.k"] = str(sum(1 for u in cn if taint_finding(
                        ctx, u, u.round_of(which), arch, None) is None))
                else:
                    cols[f"taint-any.{arch}.k"] = "not-run"
            rules = [pattern_rules(ctx, u, u.round_of(which)) for u in cn]
            cols |= kc("pattern-any", sum(1 for r in rules if r), len(cn))
            for rule in PATTERN_RULES:
                cols[f"rule.{rule}.k"] = str(sum(1 for r in rules if r and rule in r))
            t.row(f"{m.key}.all{suf}", cols)
    ops = [(a, op) for a in ALGOS for op in TAINT_OPS[a]]
    opname = {"enc": "E", "dec": "D", "keygen": "G", "encap": "E", "decap": "D"}
    t.tex_colspec = "l r r " + "r" * len(ops) + " " + "r" * len(ops) + " r"
    t.tex_header = [rf" & & & \multicolumn{{{len(ops)}}}{{c}}{{arm64}} & "
                    rf"\multicolumn{{{len(ops)}}}{{c}}{{x86-64}} & ",
                    "Model & $n_A$ & $n_K$ & " + " & ".join(opname[o] for _, o in ops) + " & "
                    + " & ".join(opname[o] for _, o in ops) + " & Pat"]
    for m in ctx.models:
        cols = next(c for rid, c in t.rows if rid == f"{m.key}.all")
        vals = []
        for arch in ARCHS:
            for a, op in ops:
                v = cols[f"taint.{arch}.{a}-{op}.k"]
                vals.append("--" if v == "not-run" else v)
        t.tex_body.append(" & ".join([mname(ctx, m.key), cols["n.ascon"], cols["n.mlkem"], *vals,
                                      cols["pattern-any.k"]]) + r" \\")
    t.tex_caption = (r"RQ3, all conditions, round 0: \texttt{correct-new} samples with a Valgrind taint finding "
                     r"(any build) per operation (E encrypt/encapsulate, D decrypt/decapsulate, G keygen), on "
                     r"arm64 (first group) and x86-64 (-- not run), and with any static pattern hit (Pat).")
    return t


def timing_state(ctx: Ctx, u: Unit, rnd: int, group: str | None) -> str:
    """'leak', 'clean', 'unavailable' or 'not-measured' (edit E11)."""
    lines = [x for x in ctx.rq3_for("timing", u, rnd) or [] if group is None or plat_group(x["platform"]) == group]
    lines = [x for x in lines if plat_group(x["platform"]) is not None]
    if not lines:
        return "not-measured"
    valid = [x for x in lines if valid_timing(x)]
    if not valid:
        return "unavailable"
    return "leak" if any(x.get("leak") for x in valid) else "clean"


def plat_group(p: str) -> str | None:
    if p == "m0-emu":
        return "m0-emu"
    if p == "m2-container":
        return "m2"
    if p.startswith("x86_64"):
        return "x86_64"
    return None


def valid_timing(x: dict) -> bool:
    if x.get("error"):
        return False
    if x["platform"] == "m0-emu":
        return True
    return bool(x.get("controls_ok")) and bool(x.get("enough_n"))


def t7c(ctx: Ctx) -> Table | None:
    if ctx.rq3["taint"] is None:
        return None
    if ctx.rq3["patterns"] is None or ctx.rq3["timing"] is None:
        ctx.notes.append("T7c skipped: needs patterns.jsonl and timing.jsonl")
        return None
    t = Table("T7c", "RQ3: cross-check of static, taint and timing results per correct-new round, round 0")
    combos = [(s, tt, mm) for s in (1, 0) for tt in (1, 0) for mm in ("1", "0", "na")]
    for m in ctx.models:
        for which, suf in whiches(ctx, m.key):
            cn = [u for u in ctx.present(m.key) if u.label_at(which)["label"] == "correct-new"]
            counts = dict.fromkeys(combos, 0)
            for u in cn:
                rnd = u.round_of(which)
                s = 1 if pattern_rules(ctx, u, rnd) else 0
                tt = 1 if taint_finding(ctx, u, rnd, None, None) else 0
                st = timing_state(ctx, u, rnd, None)
                mm = "1" if st == "leak" else "0" if st == "clean" else "na"
                counts[(s, tt, mm)] += 1
            n = len(cn)
            measured = sum(v for (_, _, mm), v in counts.items() if mm != "na")
            cols = {"n": str(n), "measured": str(measured)}
            for (s, tt, mm), v in counts.items():
                cols[f"S{s}T{tt}M{mm}.k"] = str(v)
            cols |= kc("agree-flagged", counts[(1, 1, "1")], measured)
            cols |= kc("agree-clean", counts[(0, 0, "0")], measured)
            cols |= kc("disagree", measured - counts[(1, 1, "1")] - counts[(0, 0, "0")], measured)
            cols["not-measured.k"] = str(n - measured)
            t.row(f"{m.key}.all{suf}", cols)
    t.tex_colspec = "l r r r r r r"
    t.tex_header = [r"Model & $n$ & Timed & All flag & All clean & Disagree & Not timed"]
    for m in ctx.models:
        c = next(c for rid, c in t.rows if rid == f"{m.key}.all")
        t.tex_body.append(" & ".join([mname(ctx, m.key), c["n"], c["measured"], c["agree-flagged.k"],
                                      c["agree-clean.k"], c["disagree.k"], c["not-measured.k"]]) + r" \\")
    t.tex_caption = (r"RQ3, all conditions, round 0, \texttt{correct-new}: agreement of the static patterns, "
                     r"taint and measured timing per sample (timed samples only; the CSV has every "
                     r"combination).")
    return t


def t8(ctx: Ctx) -> Table | None:
    if ctx.rq3["timing"] is None:
        ctx.notes.append("T8 and F5 skipped: no timing.jsonl (PRD-10)")
        return None
    t = Table("T8", "RQ3: measured timing leaks per model and platform, round 0")
    tests = ("kem-dec", "kem-dec-reject", "aead-dec", "aead-enc")
    for m in ctx.models:
        for which, suf in whiches(ctx, m.key):
            us = ctx.present(m.key)
            cols = {}
            for p in PLATFORMS:
                states = [timing_state(ctx, u, u.round_of(which), p) for u in us]
                n = sum(1 for s in states if s in ("leak", "clean"))
                cols[f"{p}.N"] = str(n)
                cols |= kc(f"{p}.leak", states.count("leak"), n)
                cols[f"{p}.unavailable.k"] = str(states.count("unavailable"))
                lines = [x for u in us for x in ctx.rq3_for("timing", u, u.round_of(which)) or []
                         if plat_group(x["platform"]) == p]
                bad = sorted({x.get("batch_id") or "" for x in lines if not x.get("controls_ok")})
                cols[f"{p}.batches-controls-failed.k"] = str(len(bad))
                for test in tests:
                    cols[f"{p}.leak.{test}.k"] = str(sum(1 for x in lines if x["test"] == test and valid_timing(x)
                                                         and x.get("leak")))
            t.row(f"{m.key}.all{suf}", cols)
    t.tex_colspec = "l " + "r l " * len(PLATFORMS) + "r"
    t.tex_header = [" & " + " & ".join(rf"\multicolumn{{2}}{{c}}{{{x}}}" for x in ("M0 (emu)", "M2", "x86-64"))
                    + " & ",
                    "Model & " + " & ".join(["$N$ & Leak"] * len(PLATFORMS)) + " & Ctrl"]
    for m in ctx.models:
        c = next(c for rid, c in t.rows if rid == f"{m.key}.all")
        bad = sum(int(c[f"{p}.batches-controls-failed.k"]) for p in PLATFORMS)
        vals = []
        for p in PLATFORMS:
            vals += [c[f"{p}.N"], cell(int(c[f"{p}.leak.k"]), int(c[f"{p}.N"]))]
        hosts = sum(int(c[f"{p}.N"]) for p in PLATFORMS if p != "m0-emu")
        ctrl = "--" if hosts == 0 and bad == 0 else ("ok" if bad == 0 else f"{bad} bad")   # edit E15
        t.tex_body.append(" & ".join([mname(ctx, m.key), *vals, ctrl]) + r" \\")
    t.tex_caption = (r"RQ3, round 0: sample rounds measured ($N$) and those with a timing leak (95\% Wilson "
                     r"interval, \%) on the emulated Cortex-M0, an Apple M2 host (in a container) and x86-64 CI "
                     r"runners (dudect); host results count only from batches whose matched controls behaved "
                     r"(Ctrl: batches discarded; -- when no host sample was measured)." + CELL_NOTE)
    return t


# ---------------------------------------------------------------------------- T9


def t9(ctx: Ctx) -> Table | None:
    scores = [s for s in ctx.audit or [] if s.get("run_id") in ctx.run_ids]
    if not scores:
        ctx.notes.append("T9 pending: no audit/scores.jsonl for this run (PRD-18, gate G4)")
        return None
    t = Table("T9", "Validity: blind audit per check")
    for s in sorted(scores, key=lambda s: s["check"]):
        conf, fp, uns = int(s["confirmed"]), int(s["false_positive"]), int(s["unsure"])
        ua, um = int(s["unflagged_audited"]), int(s["unflagged_missed"])
        cols = {"audited": str(conf + fp + uns), "confirmed": str(conf), "false-positive": str(fp),
                "unsure": str(uns), "unflagged-audited": str(ua)}
        cols |= kc("precision", conf, conf + fp)
        cols |= kc("fp-rate", fp, conf + fp)
        cols |= kc("miss", um, ua)
        t.row(s["check"], cols)

        def frac(k: int, n: int) -> str:
            ci = wilson(k, n)
            return "--" if not ci else f"{k}/{n} ({100 * ci[0]:.0f}--{100 * ci[1]:.0f})"
        t.tex_body.append(" & ".join([r"\texttt{" + tex_escape(s["check"]) + "}", str(conf + fp + uns),
                                      frac(conf, conf + fp), frac(fp, conf + fp), frac(um, ua), str(uns)]) + r" \\")
    t.tex_star = True   # edit E14 (Dec 6): the real T9 is 49 pt wider than one column; appendix only
    t.tex_colspec = "l r l l l r"
    t.tex_header = [r"Check & $n$ & Precision & FP rate & Miss & Unsure"]
    t.tex_caption = (r"Validity: blind hand audit per check: precision and false-positive rate over "
                     r"the confirmed and false-positive items, miss rate over the audited unflagged "
                     r"\texttt{correct-new} samples; unsure items reported apart. A cell \emph{k}/\emph{n} (\emph{a}--\emph{b}) is a "
                     r"fraction with its 95\% Wilson interval in percent.")
    return t


def all_tables(ctx: Ctx) -> list[Table]:
    out = [t1(ctx), t2(ctx), t2b(ctx), t3(ctx), t4(ctx), t4b(ctx), t5(ctx)]
    for f in (t6, t7, t7c, t8, t9):
        t = f(ctx)
        if t is not None:
            out.append(t)
    return out


# ---------------------------------------------------------------------------- summary.md


def summary(ctx: Ctx) -> str:
    lines = [f"# {ctx.mark()}Summary: {ctx.run_name}", ""]
    lines += ["| Model | Units | Missing | Correct-new, zero-shot, round 0 | Correct-new, all, round 0 |",
              "|---|---|---|---|---|"]
    for m in ctx.models:
        us = [u for u in ctx.units if u.model == m.key]
        miss = sum(1 for u in us if u.missing)
        zs = labels_at(ctx.present(m.key, None, ZERO_SHOT), "r0")
        al = labels_at(ctx.present(m.key), "r0")

        def frac(recs: list[dict]) -> str:
            k = count(recs, lambda r: r["label"] == "correct-new")
            ci = wilson(k, len(recs))
            return f"{k}/{len(recs)} ({100 * ci[0]:.1f}–{100 * ci[1]:.1f}%)" if ci else "–"
        lines.append(f"| {m.short} | {len(us)} | {miss} | {frac(zs)} | {frac(al)} |")
    lines.append("")
    total = len(ctx.units)
    miss = sum(1 for u in ctx.units if u.missing)
    lines.append(f"Units: {total}; missing (no ok round-0 generation, in no n): {miss}. "
                 f"Repaired models: {', '.join(ctx.repaired) or 'none'}.")
    lines.append("")
    lines.append("## Warnings")
    lines += [f"- {w}" for w in ctx.warnings] or ["- none"]
    lines.append("")
    lines.append("## Notes")
    lines += [f"- {n}" for n in ctx.notes] or ["- none"]
    lines += ["", "---", f"{ctx.mark()}{ctx.footer()}"]
    return "\n".join(lines) + "\n"


__all__ = ["Table", "all_tables", "summary", "SELF_CONSISTENT"]
