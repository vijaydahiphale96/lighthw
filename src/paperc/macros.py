"""PRD-07 FR-6: results/macros.tex (every table cell and every derived number) and claims.yaml.

Paper C's version (edit N10); Paper A's is `papera_macros`, kept for its copied tests. The line
format is Paper A's, so `paperc.claims` and `paperc.paperclaims` read it unchanged:

    \\resdef{<key>}{<raw number or empty>}{<text the table prints>}% src: <file>

Keys: `<table>.<row key>.<column>` for table cells, `num.<...>` for derived numbers. The paper
prints a value with \\res{<key>}; no number is typed by hand.
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from paperc.analyze import AnalyzeError, Data

KEY_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/+:-]*$")
NUM_RE = re.compile(r"^-?\d+(\.\d+)?$")
LINE_RE = re.compile(r"^\\resdef\{(?P<key>[^{}]*)\}\{(?P<raw>[^{}]*)\}\{(?P<fmt>.*)\}% src: (?P<src>.*)$")
SLUG = {"≥": "ge", "≤": "le", "/": "-", " ": "-", "<": "lt", ">": "gt", "+": "+", "&": "and"}


def slug(s: str) -> str:
    out = "".join(SLUG.get(ch, ch) if not re.match(r"[A-Za-z0-9._:-]", ch) else ch for ch in s)
    out = re.sub(r"[^A-Za-z0-9._+:-]", "-", out)
    out = re.sub(r"-+", "-", out).strip("-")
    return out or "x"


class Keys:
    def __init__(self) -> None:
        self.d: dict[str, dict[str, str]] = {}

    def add(self, key: str, value: str, src: str) -> None:
        from paperc.analysis_c_tables import tex  # noqa: PLC0415
        if not KEY_OK.match(key):
            raise AnalyzeError(f"macros: key {key!r} has characters a \\csname key can't carry")
        if key in self.d:
            raise AnalyzeError(f"macros: duplicate key {key!r} ({self.d[key]['src']} and {src})")
        self.d[key] = {"raw": value if NUM_RE.match(value) else "", "fmt": tex(value), "src": src}


def table_keys(keys: Keys, tables) -> None:
    for name, t in tables.items():
        src = f"tables/{name}.csv"
        for r in t.rows:
            rk = "/".join(slug(r[k]) for k in t.key)
            for c in t.cols:
                v = r.get(c[0], "")
                if v != "":
                    keys.add(f"{name}.{rk}.{c[0]}", v, src)
        if t.note:
            keys.add(f"{name}.note", t.note, src)


def derived(data: Data, tables) -> dict[str, str]:
    """Counts and figures that are not a table cell (FR-6)."""
    from paperc.analysis_c_tables import t4_population  # noqa: PLC0415
    from paperc.analyze import num  # noqa: PLC0415
    d: dict[str, str] = {}
    rows, used = data.rows, data.used()
    d["rows.total"] = len(rows)
    for reason, n in sorted(Counter(r.excluded for r in rows if r.excluded).items()):
        d[f"rows.excluded.{reason}"] = n
    d["rows.used"] = len(used)
    d["rows.off_list"] = sum(1 for r in used if not r.on_list)
    d["rows.off_list.ciphers"] = len({r.raw.get("cipher") for r in used if not r.on_list})
    d["rows.protection_not_stated"] = sum(1 for r in used if not r.prot_stated)
    d["rows.protected"] = sum(1 for r in used if r.prot != "unprotected")
    d["rows.no_platform"] = sum(1 for r in used if r.platform not in ("asic", "fpga"))
    d["rows.secondary"] = sum(r.secondary for r in used)
    d["rows.verified"] = sum(r.verified for r in used)
    d["rows.abstract_only"] = sum(1 for r in used if "abstract-only" in (r.raw.get("flags") or []))
    d["rows.schema_invalid"] = sum(1 for r in used if "schema-invalid" in (r.raw.get("flags") or []))
    un = Counter(v for r in used for v in r.unusable.values())
    for reason in ("quote-fail", "out-of-range"):
        d[f"values.unusable.{reason}"] = un.get(reason, 0)
    d["rows.with_unusable"] = sum(1 for r in used if r.unusable)
    comp = data.comparable()
    d["rows.comparable"] = len(comp)
    for plat in ("asic", "fpga"):
        for pt in ("block-cipher", "ascon"):
            sel = [r for r in comp if r.platform == plat and r.ptype == pt]
            d[f"rows.comparable.{plat}.{pt}"] = len(sel)
            d[f"rows.comparable.{plat}.{pt}.tpa"] = sum(1 for r in sel if r.tpa is not None)
            d[f"rows.comparable.{plat}.{pt}.bpc"] = sum(1 for r in sel if r.bpc is not None)
            d[f"rows.comparable.{plat}.{pt}.energy"] = sum(1 for r in sel if r.energy is not None)
    d["rows.comparable.arch_not_reported"] = sum(1 for r in comp if r.arch == "not reported")
    d["rows.comparable.energy"] = sum(1 for r in comp if r.energy is not None)
    d["papers.included"] = len(data.papers)
    d["papers.with_rows"] = len({r.paper_id for r in used})
    for acc, n in sorted(Counter(p.get("access") for p in data.papers.values()).items()):
        d[f"papers.access.{acc}"] = n
    t4 = tables["T4"].meta
    d["papers.t4"] = t4["papers"]
    d["rows.t4"] = t4["rows"]
    d["papers.t4.not_assessable"] = t4["not_assessable"]
    # N24 (PRD-09 S18): PRD-03's screening check (screen/agreement.json, written at C2)
    import json  # noqa: PLC0415
    ag = json.loads((data.base / "screen" / "agreement.json").read_text())
    d["screen.excludes_sampled"] = ag["excludes_sampled"]
    d["screen.excludes_flipped"] = ag["excludes_vijay_would_include"]
    d["screen.miss_pct"] = f"{100 * ag['miss_estimate']:.1f}"
    d["screen.miss_lo"] = f"{100 * ag['miss_estimate_95ci_wilson'][0]:.1f}"
    d["screen.miss_hi"] = f"{100 * ag['miss_estimate_95ci_wilson'][1]:.1f}"
    d["screen.ai_includes"] = ag["ai_includes"]
    d["screen.ai_includes_excluded"] = ag["ai_includes_vijay_excluded"]
    d["screen.maybes_include"] = ag["maybes_resolved_include"]
    d["screen.maybes_exclude"] = ag["maybes_resolved_exclude"]
    d["screen.maybes"] = ag["maybes_resolved_include"] + ag["maybes_resolved_exclude"]
    d["queries"] = len(tables["T0-queries"].rows)
    # PRD-09 S17: the second blind check's scores (audit/round2/scores.csv, `make human-score`)
    sp = data.base / "audit" / "round2" / "scores.csv"
    if sp.exists():
        import csv  # noqa: PLC0415
        for r in csv.DictReader(open(sp, newline="")):
            k = f"audit2.{r['sheet']}.{r['item']}.{r['measure']}"
            for col in ("k", "n", "pct", "lo", "hi", "kappa"):
                if r.get(col):
                    d[f"{k}.{col}"] = r[col]
    # N20 - N22 (PRD-09 S15)
    for t, m in (("T2", tables["T2-ps"].meta["mix"]), ("T3", tables["T3-ps"].meta["mix"])):
        d[f"{t}.main.cells"] = m["cells"]
        d[f"{t}.main.mix_params"] = m["mix_params"]
        d[f"{t}.main.mix_stage"] = m["mix_stage"]
    d["rows.asic.with_library"] = tables["T2-lib"].meta["rows"]
    for t in ("T2", "T3"):
        sm = tables[f"{t}-main-dedup"].meta["same"]
        d[f"{t}.same_result.groups"] = sm["groups"]
        d[f"{t}.same_result.extra_rows"] = sm["extra"]
        d[f"{t}.main_dedup.cells"] = len(tables[f"{t}-main-dedup"].rows)
    d["T2.main.cells_n"] = len(tables["T2-main"].rows)
    d["T3.main.cells_n"] = len(tables["T3-main"].rows)
    g = tables["T5-rank"].meta["groups"]
    d["rq4.groups"] = len(g)
    d["rq4.area_ratios"] = len(tables["T5"].rows)
    d["rq4.designs.passing"] = len({r["design"] for r in tables["T5b"].rows})
    d["rq4.designs.failing"] = len(tables["T5-failed"].rows)
    for x in g:
        d[f"rq4.{x['id']}.tau"] = f"{x['tau']:.2f}"
        d[f"rq4.{x['id']}.lo"] = f"{x['lo']:.2f}"
        d[f"rq4.{x['id']}.hi"] = f"{x['hi']:.2f}"
        d[f"rq4.{x['id']}.designs"] = x["designs"]
        d[f"rq4.{x['id']}.papers"] = len(x["papers"])
    for t in ("T2", "T3", "T7"):
        e = tables[f"{t}-sec-effect"].rows
        d[f"{t}.sec.groups"] = len(e)
        d[f"{t}.sec.groups_compared"] = sum(1 for r in e if int(r["compared"]) >= 2)
        d[f"{t}.sec.changed"] = sum(1 for r in e if r["changed"] == "yes")
        d[f"{t}.cells"] = len(tables[t].rows)
        d[f"{t}.cells.small"] = sum(1 for r in tables[t].rows if r["flags"] == "n<3")
        # review round 2, point 11: the cell counts of the tables the main text shows (no secondary rows)
        d[f"{t}.nosec.cells"] = len(tables[f"{t}-nosec"].rows)
        d[f"{t}.nosec.cells.small"] = sum(1 for r in tables[f"{t}-nosec"].rows if r["flags"] == "n<3")
    ee = tables["T6-summary"].meta["expected"]
    d["t6.cross_dropped_rows"] = getattr(data, "meta_cross_dropped", 0)
    d["t6.unchecked"] = ee["unchecked"]
    d["t6.checked"] = ee["checked"]
    # PRD-09 S23 (round 2, D5b): Vijay's screening of a random sample of the keyword-removed snowball records
    kp = data.base / "audit" / "round4" / "scores.csv"
    if kp.exists():
        import csv as _csv  # noqa: PLC0415
        for r_ in _csv.DictReader(kp.open(newline="")):
            if r_["sheet"] == "keyword":
                if r_["measure"] == "pool":
                    d["screen.kw.pool"] = r_["k"]
                    continue
                d[f"screen.kw.{r_['measure']}"] = r_["k"]
                d["screen.kw.n"] = r_["n"]
                if r_["measure"] == "include":
                    d["screen.kw.include_lo"], d["screen.kw.include_hi"] = r_["lo"], r_["hi"]
    # PRD-09 C4 review: round-2 lines that fell on rows re-extracted under PRD-04 A7 (not applied), by action,
    # and the re-reads of the new rows that apply instead (audit/round2/changes-a7.csv)
    from paperc import analyze as _an  # noqa: PLC0415
    import csv as _csv2  # noqa: PLC0415
    c2 = data.base / "audit" / "round2" / "changes.csv"
    if c2.exists():
        stale = set(_an.STALE_ROUND2)
        lines = [c for c in _csv2.DictReader(c2.open(newline="")) if c["sheet_line"] in stale]
        d["audit2.stale.n"] = len(lines)
        for act in ("rejected", "corrected", "confirmed"):
            d[f"audit2.stale.{act}"] = sum(1 for c in lines if c["action"] == act)
    ca = data.base / "audit" / "round2" / "changes-a7.csv"
    if ca.exists():
        d["audit2.a7.confirmed"] = sum(1 for c in _csv2.DictReader(ca.open(newline="")) if c["action"] == "confirmed")
    # N33 (round 2, D6): published comparison tables that mix groups (lower bounds)
    mx = tables["T8-mix"].rows
    d["mix.tables"] = len(mx)
    d["mix.mixes"] = sum(1 for r in mx if r["mixes"] == "yes")
    d["mix.mixes_or_no_group"] = sum(1 for r in mx if r["mixes"] == "yes" or int(r["no_group"]) > 0)
    d["mix.fpga"] = sum(1 for r in mx if r["platform"] == "fpga")
    d["mix.fpga_units"] = sum(1 for r in mx if r["platform"] == "fpga" and r["units"] and int(r["units"]) > 1)
    d["mix.papers"] = len({r["paper"] for r in mx})
    # N30 (round 2, D4b): the scoring tolerance and the papers behind the random part
    import yaml  # noqa: PLC0415
    tol = float(yaml.safe_load((data.base / "config" / "audit.yaml").read_text()).get("tolerance", 0.01))
    d["audit.tol_pct"] = f"{100 * tol:g}"
    for s_ in data.scores:
        if s_["metric"] == "exact_match_paper_bootstrap" and s_["part"] == "random" and s_["subset"] == "all":
            d["audit.random.papers"] = s_["n"]
            d["audit.random.boot_lo"] = f"{100 * float(s_['ci_lo']):.1f}"
            d["audit.random.boot_hi"] = f"{100 * float(s_['ci_hi']):.1f}"
    d["t6.expected_wrong"] = num(ee["expected_wrong"])
    d["t6.expected_wrong_pct"] = f"{100 * ee['rate']:.1f}"
    d["t6.expected_accuracy_pct"] = f"{100 * (1 - ee['rate']):.1f}"
    p = data.prisma
    d["prisma.identified.databases"] = p["databases"]["identified_total"]
    d["prisma.identified.other"] = p["other_methods"]["identified_total"]
    d["prisma.included_title_abstract"] = p["included_total"]
    d["prisma.included_final"] = p["full_text"]["included_final"]
    d["prisma.fulltext_excluded"] = p["full_text"]["excluded_total"]
    return {k: str(v) for k, v in d.items()}


def build(data: Data, tables) -> tuple[bytes, dict[str, dict[str, str]]]:
    keys = Keys()
    table_keys(keys, tables)
    for k, v in derived(data, tables).items():
        keys.add(f"num.{k}", v, "derived (paperc.macros.derived)")
    keys.add("num.checklist.name", data.checklist["name"], "config/checklist.yaml")
    lines = ["% macros.tex: generated by paperc.analyze (PRD-07 FR-6); do not edit.",
             f"% {len(keys.d)} keys",
             r"\providecommand{\resdef}[3]{\expandafter\gdef\csname res@#1\endcsname{#3}}",
             r"\providecommand{\res}[1]{\ifcsname res@#1\endcsname\csname res@#1\endcsname\else"
             r"\textbf{??#1??}\fi}"]
    for k, v in keys.d.items():
        lines.append(f"\\resdef{{{k}}}{{{v['raw']}}}{{{v['fmt']}}}% src: {v['src']}")
    return ("\n".join(lines) + "\n").encode(), keys.d


def body_cells(tex: str) -> list[str]:
    """The body cells of a generated table: rows between \\midrule and \\bottomrule (tabular), or
    after \\endfoot (longtable)."""
    lines = tex.splitlines()
    if "\\endfoot" in lines:
        start = lines.index("\\endfoot") + 1
        end = next(i for i, x in enumerate(lines) if x.startswith("\\end{longtable}"))
    else:
        start = lines.index("\\midrule") + 1
        end = lines.index("\\bottomrule")
    cells = []
    for x in lines[start:end]:
        x = x.rstrip()
        if x.endswith("\\\\"):
            x = x[:-2].rstrip()
        cells += [c.strip() for c in re.split(r"(?<!\\)&", x)]
    return cells


def check_tables(files: dict[str, bytes], values: dict[str, dict[str, str]]) -> list[str]:
    """AC-6: every non-empty body cell of every tables/*.tex is the text of a macro from the same
    table's CSV (the paper prints numbers only through macros)."""
    fmts: dict[str, set[str]] = {}
    for v in values.values():
        fmts.setdefault(v["src"], set()).add(v["fmt"])
    bad = []
    for name, b in sorted(files.items()):
        if not (name.startswith("tables/") and name.endswith(".tex")) or name == "tables/checklist.tex":
            continue
        src = name[:-4] + ".csv"
        for cell in body_cells(b.decode()):
            if cell and cell not in fmts.get(src, set()):
                bad.append(f"{name}: cell {cell!r} has no macro")
    return bad


def read_macros(path: Path) -> dict[str, dict[str, str]]:
    """key -> {raw, fmt, src}, for paperc.claims."""
    out = {}
    for line in path.read_text().splitlines():
        m = LINE_RE.match(line)
        if m:
            out[m["key"]] = {"raw": m["raw"], "fmt": m["fmt"], "src": m["src"]}
    return out


def claims(values: dict[str, dict[str, str]], spec: Path | None) -> bytes:
    """FR-6: evaluate paper/claims/spec.yaml when PRD-09 has written it; else an empty list."""
    if spec is None:
        return (b"# claims.yaml: generated by paperc.analyze (PRD-07 FR-6); do not edit.\n"
                b"# No claim spec yet (paper/claims/spec.yaml is PRD-09's).\n[]\n")
    from paperc import claims as C  # noqa: PLC0415
    try:
        sp = C.load_spec(spec)
    except C.SpecError as e:
        raise AnalyzeError(f"claims: {e}") from e
    # PRD-09 FR-6: contribution claims need the evidence entries (paper/refs/evidence.yaml, beside the
    # spec's claims/ folder), and Paper C's audit entries name results tables (audit mode "tables").
    ev = C.load_evidence(spec.parent.parent / "refs" / "evidence.yaml")
    return C.evaluate("paperc", values, sp, ev, audit_mode="tables")
