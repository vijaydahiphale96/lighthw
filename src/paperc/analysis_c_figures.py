"""PRD-07 FR-3: figures F1-F5 as PDF and PNG, byte-identical on rerun (AC-2).

Each figure also writes the numbers it plots as figures/F*.csv, so macros can carry them.
"""

from __future__ import annotations

import csv
import io
from collections import Counter, defaultdict

from paperc.analyze import ARCHS, NOT_REPORTED, PERIODS, TREND_PERIODS, Data, design_labels

PDF_META = {"CreationDate": None, "ModDate": None, "Producer": None, "Creator": None}
PNG_META = {"Software": None}
ARCH_COLOURS = {"round-based": "#1b6ca8", "unrolled": "#d1495b", "serialized": "#edae49", "bit-serial": "#00798c",
                "other": "#6a4c93", NOT_REPORTED: "#b0b0b0"}


def _plt():
    import matplotlib  # noqa: PLC0415
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt  # noqa: PLC0415
    # N23 (PRD-09 S16): TrueType fonts in the PDF (no Type 3), and figures drawn at print width (W,
    # the iacrj text width) so 7-8 pt text prints at 7-8 pt.
    matplotlib.rcParams.update({"svg.hashsalt": "paperc", "pdf.compression": 6, "font.size": 8,
                                "figure.dpi": 100, "path.simplify": False, "pdf.fonttype": 42,
                                "ps.fonttype": 42, "axes.titlesize": 8, "axes.labelsize": 8,
                                "xtick.labelsize": 7, "ytick.labelsize": 7, "legend.fontsize": 7})
    return plt


W = 5.3   # inches: the iacrj text width (388 pt); iacrcc's is no narrower than the figures need


def save(fig, name: str) -> dict[str, bytes]:
    out = {}
    for ext, meta, kw in (("pdf", PDF_META, {}), ("png", PNG_META, {"dpi": 200})):
        b = io.BytesIO()
        fig.savefig(b, format=ext, metadata=meta, **kw)
        out[f"figures/{name}.{ext}"] = b.getvalue()
    return out


def csv_bytes(header: list[str], rows: list[list]) -> bytes:
    b = io.StringIO()
    w = csv.writer(b, lineterminator="\n")
    w.writerow(header)
    w.writerows(rows)
    return b.getvalue().encode()


def f1(data: Data) -> dict[str, bytes]:
    """PRISMA 2020 flow from search/prisma.json, drawn by PRD-03's paperc.prisma with the full-text
    stage added (edit N8)."""
    from paperc import prisma  # noqa: PLC0415
    plt = _plt()
    fig = prisma.draw_print(data.prisma, W)
    out = save(fig, "F1")
    plt.close(fig)
    p = data.prisma
    ft = p.get("full_text", {})
    rows = [["databases_identified", p["databases"]["identified_total"]],
            ["other_identified", p["other_methods"]["identified_total"]],
            ["included_title_abstract", p["included_total"]],
            ["assessed_full_text", ft.get("assessed_for_eligibility", "")],
            ["excluded_full_text", ft.get("excluded_total", "")],
            ["included_final", ft.get("included_final", "")]]
    out["figures/F1.csv"] = csv_bytes(["count", "value"], rows)
    return out


def f2(data: Data) -> dict[str, bytes]:
    """Area against throughput, log-log, per platform group; colour = architecture (grey = not
    reported, edit N3); marker size = datapath width (hollow = not stated). FPGA: LUT rows only,
    throughput at fmax. ASIC: bits per cycle (throughput at fmax is rare, edit N2)."""
    plt = _plt()
    rows = [r for r in data.comparable() if r.prot == "unprotected"]
    panels = [("FPGA, block ciphers", "fpga", "block-cipher"), ("FPGA, Ascon", "fpga", "ascon"),
              ("ASIC, block ciphers", "asic", "block-cipher"), ("ASIC, Ascon", "asic", "ascon")]
    def points(plat, ptype):
        pts = []
        for r in rows:
            if r.platform != plat or r.ptype != ptype:
                continue
            if plat == "fpga":
                if r.area_unit != "LUT" or r.tput_fmax is None:
                    continue
                x, y = r.area, r.tput_fmax
            else:
                if r.area is None or r.bpc is None:
                    continue
                x, y = r.area, r.bpc * r.area
            pts.append((x, y, r))
        return pts

    # N23: panels with no row that has both values are left out (their n is in the CSV header row).
    panels = [(t, pl, pt, points(pl, pt)) for t, pl, pt in panels]
    empty = [t for t, _, _, pts in panels if not pts]
    panels = [p for p in panels if p[3]]
    ncol = 2
    nrow = (len(panels) + 1) // 2
    fig, axes = plt.subplots(nrow, ncol, figsize=(W, 2.45 * nrow + 0.6), squeeze=False)
    for ax in list(axes.flat)[len(panels):]:
        ax.set_axis_off()
    plotted = []
    for ax, (title, plat, ptype, pts) in zip(axes.flat, panels):
        for a in ARCHS + (NOT_REPORTED,):
            sel = [p for p in pts if p[2].arch == a]
            if not sel:
                continue
            sizes = [8 + 0.25 * (p[2].clean.get("datapath_bits") or 0) for p in sel]
            filled = [p for p, s in zip(sel, sizes) if p[2].clean.get("datapath_bits")]
            hollow = [p for p in sel if not p[2].clean.get("datapath_bits")]
            if filled:
                ax.scatter([p[0] for p in filled], [p[1] for p in filled],
                           s=[8 + 0.25 * p[2].clean["datapath_bits"] for p in filled], c=ARCH_COLOURS[a],
                           alpha=0.75, linewidths=0, label=a)
            if hollow:
                ax.scatter([p[0] for p in hollow], [p[1] for p in hollow], s=8, facecolors="none",
                           edgecolors=ARCH_COLOURS[a], linewidths=0.6, label=None if filled else a)
        for x, y, r in sorted(pts, key=lambda p: p[2].row_id):
            plotted.append([title, r.row_id, r.arch, r.clean.get("datapath_bits") or "", f"{x:.6g}", f"{y:.6g}"])
        ax.set_title(f"{title} ($n$={len(pts)})", fontsize=8)
        ax.set_xscale("log")
        ax.set_yscale("log")
        ax.set_xlabel("LUTs" if plat == "fpga" else "Area (kGE)")
        ax.set_ylabel("Throughput at fmax (Mbps)" if plat == "fpga" else "Bits per cycle")
        ax.grid(True, which="major", lw=0.3, alpha=0.5)
    from matplotlib.lines import Line2D  # noqa: PLC0415
    handles = [Line2D([], [], marker="o", ls="", color=ARCH_COLOURS[a], label=a) for a in ARCHS + (NOT_REPORTED,)]
    note = "filled: datapath width stated (size grows with it); hollow: not stated"
    if empty:
        note += "; no row has both values: " + ", ".join(empty)
    fig.legend(handles=handles, loc="lower center", ncol=3, fontsize=7, frameon=False, bbox_to_anchor=(0.5, 0.045))
    fig.text(0.5, 0.005, note, ha="center", fontsize=7)
    fig.tight_layout(rect=(0, 0.12, 1, 1))
    out = save(fig, "F2")
    plt.close(fig)
    out["figures/F2.csv"] = csv_bytes(["panel", "row_id", "architecture", "datapath_bits", "x", "y"], plotted)
    return out


def f3(data: Data, tables) -> dict[str, bytes]:
    """Reporting completeness over time: each measured draft checklist item's share of full-text
    papers per period (T4, edit N5), one small panel per item; before 2012 is left out."""
    plt = _plt()
    t4 = [r for r in tables["T4"].rows if not r["note"]]
    idx = [i for i, (lab, _, _) in enumerate(PERIODS) if lab in TREND_PERIODS]
    ncol = 4
    nrow = (len(t4) + ncol - 1) // ncol
    fig, axes = plt.subplots(nrow, ncol, figsize=(W, 1.6 * nrow + 0.35), sharex=True, sharey=True, squeeze=False)
    rows = []
    for ax, r in zip(axes.flat, t4):
        ys = [float(r[f"p{i}_pct"]) if r[f"p{i}_pct"] else float("nan") for i in idx]
        ax.plot(range(len(idx)), ys, marker="o", ms=3, lw=1, color="#1b6ca8")
        # N23: n per period in the title, so small denominators are visible
        ns = "/".join(str(r[f"p{i}_n"] or 0) for i in idx)
        import textwrap  # noqa: PLC0415
        t = textwrap.wrap(f"{r['item']}. {r['short']}", 24)
        t = "\n".join(t[:2]) + ("." if len(t) > 2 else "")
        ax.set_title(f"{t}\nn = {ns}", fontsize=7)
        ax.set_ylim(0, 100)
        ax.grid(True, lw=0.3, alpha=0.5)
        for i in idx:
            rows.append([r["item"], PERIODS[i][0], r[f"p{i}_k"], r[f"p{i}_n"], r[f"p{i}_pct"]])
    for ax in list(axes.flat)[len(t4):]:
        ax.set_axis_off()
    for ax in axes[-1]:
        ax.set_xticks(range(len(idx)), [PERIODS[i][0] for i in idx], fontsize=7, rotation=30)
    for ax in axes[:, 0]:
        ax.set_ylabel("% papers", fontsize=7)
    fig.tight_layout()
    out = save(fig, "F3")
    plt.close(fig)
    out["figures/F3.csv"] = csv_bytes(["item", "period", "k", "n", "pct"], rows)
    return out


def f4(data: Data) -> dict[str, bytes]:
    """Rank slope chart, published against re-synthesized, one panel per rank group (edit N1)."""
    plt = _plt()
    lab = design_labels(data)
    groups = data.rank.get("groups", [])
    n = max(len(groups), 1)
    fig, axes = plt.subplots(1, n, figsize=(min(W, 3.9 * n), 3.0), squeeze=False)
    rows = []
    for ax, g in zip(axes.flat, groups):
        k = len(g["published_rank"])
        for d in sorted(g["published_rank"]):
            a, b = g["published_rank"][d], g["resynth_rank"][d]
            ax.plot([0, 1], [a, b], marker="o", ms=3, lw=1)
            ax.text(-0.04, a, lab.get(d, d), ha="right", va="center", fontsize=7)
            ax.text(1.04, b, lab.get(d, d), ha="left", va="center", fontsize=7)
            rows.append([g["primitive_type"], g["published_unit"], g["resynth_target"], lab.get(d, d), a, b])
        ax.set_xlim(-0.9, 1.9)
        ax.set_ylim(k + 0.5, 0.5)
        ax.set_xticks([0, 1], ["published", g["resynth_target"]])
        ax.set_yticks(range(1, k + 1))
        ax.set_ylabel("Rank (1 = highest throughput per area)")
        ax.set_title(f"{g['primitive_type']}, {g['published_unit']}: $\\tau$ = {g['kendall_tau']:.2f} "
                     f"[{g['tau_ci95'][0]:.2f}, {g['tau_ci95'][1]:.2f}]", fontsize=8)
        for s in ("top", "right"):
            ax.spines[s].set_visible(False)
    if not groups:
        axes.flat[0].text(0.5, 0.5, "no rank group with at least 4 designs", ha="center", va="center")
        axes.flat[0].set_axis_off()
    fig.tight_layout()
    out = save(fig, "F4")
    plt.close(fig)
    out["figures/F4.csv"] = csv_bytes(["primitive_type", "unit", "target", "design", "published_rank",
                                       "resynth_rank"], rows)
    return out


def f5(data: Data) -> dict[str, bytes]:
    """Papers per year: (a) every included paper by primitive type; (b) papers with rows, by
    cipher (top 8 block ciphers, the rest pooled, Ascon apart)."""
    plt = _plt()
    years = sorted({int(p["year"]) for p in data.papers.values() if p.get("year")})
    ys = [y for y in years if y >= 2012]
    types = ["block-cipher", "ascon", "both", "unknown"]
    by_type = {t: Counter() for t in types}
    for p in data.papers.values():
        if p.get("year") and int(p["year"]) >= 2012:
            by_type[p.get("primitive_type") if p.get("primitive_type") in types else "unknown"][int(p["year"])] += 1
    used = data.used()
    paper_ciphers: dict[str, set[str]] = defaultdict(set)
    for r in used:
        if not r.secondary:
            paper_ciphers[r.paper_id].add("Ascon" if r.ptype == "ascon" else (r.cipher or "other"))
    total = Counter(c for cs in paper_ciphers.values() for c in cs if c not in ("Ascon", "other"))
    top = [c for c, _ in sorted(total.items(), key=lambda t: (-t[1], t[0]))[:8]]
    cats = top + ["other block ciphers", "Ascon"]
    by_c = {c: Counter() for c in cats}
    for pid, cs in paper_ciphers.items():
        y = data.papers[pid].get("year")
        if not y or int(y) < 2012:
            continue
        for c in cs:
            by_c[c if c in top or c == "Ascon" else "other block ciphers"][int(y)] += 1
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(W, 5.2), sharex=True)
    rows = []
    for ax, series, title in ((a1, by_type, "Included papers by primitive type"),
                              (a2, by_c, "Papers with rows, by cipher (a paper counts once per cipher)")):
        bottom = [0] * len(ys)
        for name, cnt in series.items():
            vals = [cnt.get(y, 0) for y in ys]
            ax.bar(ys, vals, bottom=bottom, label=name, width=0.8,
                   color="#d1495b" if name in ("ascon", "Ascon") else None)
            bottom = [b + v for b, v in zip(bottom, vals)]
            rows += [[title, name, y, v] for y, v in zip(ys, vals)]
        ax.set_title(title, fontsize=8)
        ax.set_ylabel("Papers")
        ax.legend(fontsize=7, ncol=2, frameon=False, loc="upper left")
    a2.set_xticks(ys, [str(y) for y in ys], rotation=90, fontsize=7)
    fig.tight_layout()
    out = save(fig, "F5")
    plt.close(fig)
    out["figures/F5.csv"] = csv_bytes(["panel", "series", "year", "papers"], rows)
    return out


def build_all(data: Data, tables) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    out.update(f1(data))
    out.update(f2(data))
    out.update(f3(data, tables))
    out.update(f4(data))
    out.update(f5(data))
    return out
