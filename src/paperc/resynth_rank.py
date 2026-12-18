"""PRD-06 FR-9, FR-10: published versus re-synthesized numbers (Paper C only; not part of flow/).

Reads every `designs/<id>/design.yaml`, `resynth/<id>/report.json` and the verified rows in
`extract/rows-verified.jsonl` (published side, edit R4: only rows named in `published_row_ids`,
never typed by hand). Writes:

- `resynth/results.csv`: one line per design, target and published row that maps to that
  target (edit R13; one line with empty published fields when none does).
- `resynth/rank.json`: per primitive type and published area unit, Kendall tau with a 95%
  bootstrap interval (groups of at least 4 designs), area ratios, the flow-only ranking of every
  passing design, and the designs left out with their reasons.
- `resynth/rank-slope.svg`: slope chart of the rank changes.

Usage:  python -m paperc.resynth_rank
"""
from __future__ import annotations

import csv
import io
import json
import random
import statistics
from pathlib import Path

import yaml

from paperc import metrics

TARGETS = ("asic-nangate45", "ecp5-25f-ooc", "xc7-synth", "xc6s-synth")
COLUMNS = ["design_id", "primitive_type", "cipher", "variant", "architecture", "target", "pass", "status",
           "ge", "luts", "ffs", "fmax_mhz", "fmax_source", "latency_cycles", "throughput_mbps", "tput_per_area",
           "area_unit", "published_row_id", "published_value", "published_platform", "published_tput_per_area",
           "note"]
MIN_TAU = 4
BOOTSTRAP = 10000
BOOT_SEED = 20261216
SERIES7 = {"Artix-7", "Kintex-7", "Virtex-7", "Spartan-7"}
NEAREST_6LUT = {"Virtex-5", "Virtex-6", "UltraScale", "UltraScale+"}
# Not built: designs Vijay's papers describe but whose source was not supplied (FR-8, edit R9).
# Empty since Dec 17: the P6 paper's 16- and 32-bit PRIDE datapaths (Appendix A) have no source,
# and Vijay removed them from the experiment (in chat, Dec 17).
MISSING_OWN: list[dict] = []


# --------------------------------------------------------------------------- mapping

def published_unit(row: dict) -> str | None:
    """GE, LUT or slice: the unit a published row is ranked in (edit R4)."""
    if row.get("platform") == "asic":
        return "GE" if row.get("area_ge") else None
    if row.get("platform") == "fpga":
        if row.get("luts"):
            return "LUT"
        if row.get("slices"):
            return "slice"
    return None


def ratio_target(row: dict) -> tuple[str, str] | None:
    """FR-9 area ratios: the re-synthesis target a published row is compared with, and how."""
    unit = published_unit(row)
    if unit == "GE":
        return "asic-nangate45", "same"
    if unit != "LUT":
        return None
    fam = metrics.fpga_family(row.get("device_or_node"), row.get("device_family"))
    if fam == "Spartan-6":
        return "xc6s-synth", "same"
    if fam in SERIES7:
        return "xc7-synth", "same"
    if fam in NEAREST_6LUT:
        return "xc7-synth", "nearest"
    if fam == "ECP5":
        return "ecp5-25f-ooc", "same"     # edit R19: ECP5 LUT4 against the ECP5 target
    return None          # 4-input-LUT families and other non-Xilinx FPGAs: no LUT ratio


def rank_target(unit: str) -> str:
    return "asic-nangate45" if unit == "GE" else "ecp5-25f-ooc"


def targets_for(row: dict) -> list[str]:
    out = []
    unit = published_unit(row)
    if unit:
        out.append(rank_target(unit))
    rt = ratio_target(row)
    if rt and rt[0] not in out:
        out.append(rt[0])
    return out


def published_tpa(row: dict) -> float | None:
    """PRD-02 FR-10 throughput per area at fmax, in the unit of `published_unit`
    (Mbps per kGE for GE rows, per LUT or slice for FPGA rows)."""
    return metrics.tpa_fmax(row)


def published_area(row: dict) -> float | None:
    unit = published_unit(row)
    return {"GE": row.get("area_ge"), "LUT": row.get("luts"), "slice": row.get("slices")}.get(unit)


def platform_label(row: dict) -> str:
    if row.get("platform") == "asic":
        return f"asic {row.get('node_nm') or ''}nm {row.get('cell_library') or ''}".strip()
    fam = metrics.fpga_family(row.get("device_or_node"), row.get("device_family"))
    return f"fpga {row.get('device_or_node') or ''} ({fam})".strip()


# --------------------------------------------------------------------------- statistics

def kendall_tau(x: list[float], y: list[float]) -> float:
    from scipy.stats import kendalltau
    return float(kendalltau(x, y).statistic)


def bootstrap_ci(x: list[float], y: list[float], seed: int = BOOT_SEED, n: int = BOOTSTRAP) -> tuple[float, float]:
    """Percentile 95% interval of Kendall tau over designs resampled with replacement."""
    rng = random.Random(seed)
    k = len(x)
    taus = []
    for _ in range(n):
        idx = [rng.randrange(k) for _ in range(k)]
        xs, ys = [x[i] for i in idx], [y[i] for i in idx]
        if len(set(xs)) < 2 or len(set(ys)) < 2:
            continue
        taus.append(kendall_tau(xs, ys))
    taus.sort()
    if not taus:
        return float("nan"), float("nan")
    return taus[int(0.025 * (len(taus) - 1))], taus[int(0.975 * (len(taus) - 1))]


def ranks(values: dict[str, float]) -> dict[str, int]:
    """1 = best (highest throughput per area); ties by design id for determinism."""
    order = sorted(values, key=lambda d: (-values[d], d))
    return {d: i + 1 for i, d in enumerate(order)}


# --------------------------------------------------------------------------- build

def load(root: Path):
    designs = {}
    for y in sorted((root / "designs").glob("*/design.yaml")):
        d = yaml.safe_load(y.read_text())
        designs[d["id"]] = d
    reports = {}
    for i in designs:
        p = root / "resynth" / i / "report.json"
        if p.exists():
            reports[i] = json.loads(p.read_text())
    rows = {}
    rv = root / "extract" / "rows-verified.jsonl"
    if rv.exists():
        for line in rv.read_text().splitlines():
            if line.strip():
                r = json.loads(line)
                rows[r["row_id"]] = r
    return designs, reports, rows


def fmt(v):
    if v is None:
        return ""
    if isinstance(v, float):
        return f"{v:.6g}"
    return str(v)


def build(root: Path) -> dict:
    designs, reports, rows = load(root)
    lines: list[dict] = []
    left_out = list(MISSING_OWN)
    problems = []
    for did, d in sorted(designs.items()):
        rep = reports.get(did)
        if rep is None:
            left_out.append({"design_id": did, "reason": "not run (no resynth/<id>/report.json)"})
            continue
        if rep["status"] == "left-out":
            left_out.append({"design_id": did, "reason": rep["sim"]["reason"]})
            continue
        pub = []
        for rid in d.get("published_row_ids") or []:
            if rid not in rows:
                problems.append(f"{did}: published row {rid} not in rows-verified.jsonl")
                continue
            pub.append(rows[rid])
        sim = rep.get("sim", {})
        for tgt in TARGETS:
            r = rep.get("targets", {}).get(tgt, {})
            status = rep["status"] if rep["status"] != "ok" else r.get("status", "tool-error")
            base = {"design_id": did, "primitive_type": d.get("primitive_type"), "cipher": d.get("cipher"),
                    "variant": d.get("variant"), "architecture": d.get("architecture"), "target": tgt,
                    "pass": bool(sim.get("pass")), "status": status,
                    "ge": r.get("ge"), "luts": r.get("luts"), "ffs": r.get("ffs"), "fmax_mhz": r.get("fmax_mhz"),
                    "fmax_source": r.get("fmax_source", ""), "latency_cycles": r.get("latency_cycles"),
                    "throughput_mbps": r.get("throughput_mbps"), "tput_per_area": r.get("tput_per_area"),
                    "area_unit": r.get("area_unit", "kGE" if tgt == "asic-nangate45" else "LUT"),
                    "note": "; ".join(x for x in (rep.get("regwrap_note", ""), sim.get("note", ""), r.get("note", ""),
                                                  "" if sim.get("pass") else sim.get("reason", "")) if x)}
            mapped = [p for p in pub if tgt in targets_for(p)]
            if not mapped:
                lines.append({**base, "published_row_id": "", "published_value": None, "published_platform": "",
                              "published_tput_per_area": None})
            for p in mapped:
                lines.append({**base, "published_row_id": p["row_id"], "published_value": published_area(p),
                              "published_platform": platform_label(p), "published_tput_per_area": published_tpa(p)})

    # --- FR-9 ranking per primitive type and published unit
    rank = {"min_designs_for_tau": MIN_TAU, "bootstrap": {"n": BOOTSTRAP, "seed": BOOT_SEED, "interval": "percentile 95%"},
            "groups": [], "area_ratios": [], "flow_only": [], "left_out": left_out, "problems": problems,
            "failed": [{"design_id": i, "status": rep["status"], "reason": rep.get("sim", {}).get("reason", "")}
                       for i, rep in sorted(reports.items()) if rep["status"] in ("sim-fail", "tool-error")]}
    ok = {i: rep for i, rep in reports.items() if rep["status"] == "ok"}
    for ptype in ("block-cipher", "ascon"):
        for unit in ("GE", "LUT", "slice"):
            tgt = rank_target(unit)
            pubv, synv, papers = {}, {}, set()
            for did, rep in ok.items():
                d = designs[did]
                if d.get("primitive_type") != ptype:
                    continue
                vals = [published_tpa(rows[r]) for r in d.get("published_row_ids") or []
                        if r in rows and published_unit(rows[r]) == unit]
                vals = [v for v in vals if v is not None]
                syn = rep["targets"].get(tgt, {}).get("tput_per_area")
                if vals and syn is not None:
                    pubv[did] = statistics.median(vals)          # edit R13
                    synv[did] = syn
                    papers.update(rows[r]["paper_id"] for r in d.get("published_row_ids") or []
                                  if r in rows and published_unit(rows[r]) == unit)
            if not pubv:
                continue
            g = {"primitive_type": ptype, "published_unit": unit, "resynth_target": tgt, "designs": len(pubv),
                 "papers": sorted(papers), "published_rank": ranks(pubv), "resynth_rank": ranks(synv),
                 "published_tput_per_area": pubv, "resynth_tput_per_area": synv}
            if len(pubv) >= MIN_TAU:
                ids = sorted(pubv)
                x, y = [pubv[i] for i in ids], [synv[i] for i in ids]
                g["kendall_tau"] = kendall_tau(x, y)
                g["tau_ci95"] = list(bootstrap_ci(x, y))
            else:
                g["kendall_tau"] = None
                g["note"] = f"fewer than {MIN_TAU} designs: area ratios only"
            rank["groups"].append(g)
        # flow-only ranking of every passing design (section 7: few designs have a published side)
        for tgt in ("asic-nangate45", "ecp5-25f-ooc"):
            vals = {i: rep["targets"][tgt]["tput_per_area"] for i, rep in ok.items()
                    if designs[i].get("primitive_type") == ptype and rep["targets"].get(tgt, {}).get("tput_per_area")}
            if vals:
                rank["flow_only"].append({"primitive_type": ptype, "target": tgt, "rank": ranks(vals),
                                          "tput_per_area": vals})
    for did, rep in sorted(ok.items()):
        for rid in designs[did].get("published_row_ids") or []:
            if rid not in rows:
                continue
            p = rows[rid]
            rt = ratio_target(p)
            if not rt:
                continue
            tgt, how = rt
            r = rep["targets"].get(tgt, {})
            res = r.get("ge") if tgt == "asic-nangate45" else r.get("luts")   # LUTs: Xilinx or ECP5
            pa = published_area(p)
            if res and pa:
                rank["area_ratios"].append({"design_id": did, "row_id": rid, "target": tgt, "match": how,
                                            "published": pa, "resynth": res, "ratio": pa / res})
    return {"lines": lines, "rank": rank}


def write_csv(lines: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=COLUMNS, lineterminator="\n")
    w.writeheader()
    for ln in lines:
        w.writerow({k: fmt(ln.get(k)) for k in COLUMNS})
    return buf.getvalue()


def slope_svg(groups: list[dict]) -> str:
    """Minimal deterministic SVG: one panel per group, published rank left, re-synthesized right."""
    panels = [g for g in groups if g["designs"] >= 2]
    w, ph = 420, 40
    heights = [ph + 24 * max(g["designs"], 1) + 20 for g in panels] or [60]
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{sum(heights)}" font-family="sans-serif" font-size="11">']
    y0 = 0
    for g, h in zip(panels, heights):
        out.append(f'<text x="10" y="{y0 + 16}" font-weight="bold">{g["primitive_type"]}, published {g["published_unit"]} vs {g["resynth_target"]}</text>')
        out.append(f'<text x="120" y="{y0 + 32}">published</text><text x="280" y="{y0 + 32}">re-synthesized</text>')
        for did in sorted(g["published_rank"]):
            a, b = g["published_rank"][did], g["resynth_rank"][did]
            ya, yb = y0 + ph + 24 * (a - 1), y0 + ph + 24 * (b - 1)
            out.append(f'<line x1="150" y1="{ya}" x2="300" y2="{yb}" stroke="#555" stroke-width="1.5"/>')
            out.append(f'<text x="145" y="{ya + 4}" text-anchor="end">{did} ({a})</text>')
            out.append(f'<text x="305" y="{yb + 4}">({b})</text>')
        y0 += h
    if not panels:
        out.append('<text x="10" y="30">No group has two or more designs with a published side.</text>')
    out.append("</svg>")
    return "\n".join(out) + "\n"


def main(argv=None) -> int:
    root = Path.cwd()
    res = build(root)
    out = root / "resynth"
    out.mkdir(exist_ok=True)
    (out / "results.csv").write_text(write_csv(res["lines"]))
    (out / "rank.json").write_text(json.dumps(res["rank"], indent=1, sort_keys=True) + "\n")
    (out / "rank-slope.svg").write_text(slope_svg(res["rank"]["groups"]))
    n_ok = len({ln["design_id"] for ln in res["lines"] if ln["pass"]})
    print(f"results.csv: {len(res['lines'])} lines, {n_ok} designs pass simulation; "
          f"{len(res['rank']['groups'])} rank groups; {len(res['rank']['left_out'])} left out")
    for p in res["rank"]["problems"]:
        print("PROBLEM:", p)
    return 1 if res["rank"]["problems"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
