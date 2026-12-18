"""PRD-11 FR-5, FR-7: figures F1–F5 as PDF, PNG and a CSV of the plotted values.

Byte-identical on rerun: Agg backend, fixed rcParams, no PDF/PNG creation metadata.
"""

from __future__ import annotations

import csv
import io
import re

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from paperc.analysis_tables import (  # noqa: E402
    ASCON_FLAGS, BOTH_FLAGS, FLAG_ABBR, MLKEM_FLAGS, OPTS, TARGETS, div_counts, flag_matrix, flag_n,
    labels_at, secret_builds)
from paperc.papera_analyze import ALGOS, LABELS, ZERO_SHOT, Ctx  # noqa: E402
from paperc.stats import wilson  # noqa: E402

RC = {"font.family": "DejaVu Sans", "font.size": 7, "axes.titlesize": 7, "axes.labelsize": 7,
      "xtick.labelsize": 6, "ytick.labelsize": 6, "legend.fontsize": 6, "svg.hashsalt": "paperc",
      "pdf.fonttype": 42, "path.simplify": False}
LABEL_COLORS = {"does-not-build": "#7f7f7f", "crashes": "#d62728", "self-inconsistent": "#ff7f0e",
                "correct-new": "#2ca02c", "outdated-version": "#1f77b4", "targets-old": "#9467bd",
                "wrong": "#8c564b"}
ALGO_NAME = {"ascon": "Ascon", "mlkem": "ML-KEM"}


def save(ctx: Ctx, fig, name: str, rows: list[list], header: list[str]) -> dict[str, bytes]:
    # Edit E15 (Dec 6, PRD-19 D3): the PDF is what the anonymous paper embeds, so it carries no footer
    # (harness commits could link the submission to the author's repository); the PNG and the CSV keep it.
    out = {}
    buf = io.BytesIO()
    fig.savefig(buf, format="pdf", metadata={"Creator": None, "Producer": None, "CreationDate": None})
    out[f"{name}.pdf"] = buf.getvalue()
    fig.text(0.01, 0.005, ctx.mark() + ctx.footer(), fontsize=4, color="#555555", ha="left", va="bottom")
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=200, metadata={"Software": None})
    out[f"{name}.png"] = buf.getvalue()
    plt.close(fig)
    s = io.StringIO()
    w = csv.writer(s, lineterminator="\n")
    w.writerow(header)
    w.writerows(rows)
    s.write(f"# {ctx.mark()}{name}\n# {ctx.footer()}\n")
    out[f"{name}.csv"] = s.getvalue().encode()
    return out


def title(ctx: Ctx, text: str) -> str:
    # Edit E15: no internal "F1:" ... "F5:" prefix; the paper numbers its figures in its own order.
    return ctx.mark() + re.sub(r"^F\d: ", "", text)


def f1(ctx: Ctx) -> dict[str, bytes]:
    names = [m.short for m in ctx.models]
    fig, axes = plt.subplots(1, 2, figsize=(7.0, 0.25 * len(names) + 1.2), sharey=True)
    rows = []
    for ax, algo in zip(axes, ALGOS, strict=True):
        left = [0.0] * len(names)
        for lab in LABELS:
            vals = []
            for m in ctx.models:
                recs = labels_at(ctx.present(m.key, algo, ZERO_SHOT), "r0")
                k = sum(1 for r in recs if r["label"] == lab)
                rows.append([m.key, algo, lab, k, len(recs)])
                vals.append(100 * k / len(recs) if recs else 0.0)
            ax.barh(range(len(names)), vals, left=left, color=LABEL_COLORS[lab], label=lab, height=0.75)
            left = [a + b for a, b in zip(left, vals, strict=True)]
        ax.set_title(ALGO_NAME[algo])
        ax.set_xlim(0, 100)
        ax.set_xlabel("% of samples")
        ax.set_yticks(range(len(names)), names)
        ax.invert_yaxis()
    axes[1].legend(loc="lower right", bbox_to_anchor=(1.0, 1.06), ncol=4, frameon=False)
    fig.suptitle(title(ctx, "F1: labels, zero-shot, round 0"), x=0.01, ha="left")
    fig.tight_layout(rect=(0, 0.02, 1, 0.97))
    return save(ctx, fig, "F1", rows, ["model", "algo", "label", "k", "n"])


def f2(ctx: Ctx) -> dict[str, bytes] | None:
    if not ctx.repaired:
        ctx.notes.append("F2 skipped: no repaired model (PRD-06)")
        return None
    rounds = range(6)
    n_m = len(ctx.repaired)
    fig, axes = plt.subplots(1, n_m, figsize=(1.8 * n_m + 0.6, 2.2), sharey=True, squeeze=False)
    rows = []
    for ax, key in zip(axes[0], ctx.repaired, strict=True):
        us = ctx.present(key)
        bottom = [0.0] * len(rounds)
        for lab in LABELS:
            vals = []
            for rnd in rounds:
                k = 0
                for u in us:
                    have = [r for r in u.labels if r <= rnd]
                    if u.labels[max(have)]["label"] == lab:  # last label carried forward
                        k += 1
                rows.append([key, rnd, lab, k, len(us)])
                vals.append(100 * k / len(us) if us else 0.0)
            ax.bar(list(rounds), vals, bottom=bottom, color=LABEL_COLORS[lab], label=lab, width=0.8)
            bottom = [a + b for a, b in zip(bottom, vals, strict=True)]
        ax.set_title(ctx.model(key).short)
        ax.set_xticks(list(rounds))
        ax.set_xlabel("repair round")
        ax.set_ylim(0, 100)
    axes[0][0].set_ylabel("% of samples")
    axes[0][-1].legend(loc="upper left", bbox_to_anchor=(1.02, 1.0), frameon=False)
    fig.suptitle(title(ctx, "F2: labels by repair round (last label carried forward)"), x=0.01, ha="left")
    fig.tight_layout(rect=(0, 0.03, 1, 0.95))
    return save(ctx, fig, "F2", rows, ["model", "round", "label", "k", "n"])


def f3(ctx: Ctx) -> dict[str, bytes]:
    flags = ASCON_FLAGS + MLKEM_FLAGS + BOTH_FLAGS
    mat, rows = [], []
    for key, n_by, ks in flag_matrix(ctx):
        line = []
        for f in flags:
            n = flag_n(f, n_by)
            rows.append([key, f, ks[f], n])
            line.append(100 * ks[f] / n if n else 0.0)
        mat.append(line)
    fig, ax = plt.subplots(figsize=(7.0, 0.25 * len(ctx.models) + 1.3))
    im = ax.imshow(mat, cmap="Reds", vmin=0, vmax=100, aspect="auto")
    for i, (_, n_by, ks) in enumerate(flag_matrix(ctx)):
        for j, f in enumerate(flags):
            ax.text(j, i, str(ks[f]), ha="center", va="center", fontsize=5,
                    color="white" if mat[i][j] > 60 else "black")
    ax.set_xticks(range(len(flags)), [FLAG_ABBR[f] for f in flags])
    ax.set_yticks(range(len(ctx.models)), [m.short for m in ctx.models])
    fig.colorbar(im, ax=ax, label="% of round-0 samples of the flag's algorithm")
    ax.set_title(title(ctx, "F3: breakage flags by model (count in cell)"), loc="left")
    fig.tight_layout(rect=(0, 0.02, 1, 1))
    return save(ctx, fig, "F3", rows, ["model", "flag", "k", "n"])


def f4(ctx: Ctx) -> dict[str, bytes] | None:
    if ctx.rq3["divcount"] is None:
        return None
    cn = [u for u in ctx.present() if u.labels[0]["label"] == "correct-new"]
    n = len(cn)
    data = [(div_counts(ctx, u, 0), secret_builds(ctx, u, 0)) for u in cn]
    builds = [(t, o) for t in TARGETS for o in OPTS]
    rows, share, sec, err = [], [], [], [[], []]
    for t, o in builds:
        k = sum(1 for d, _ in data if d and d.get((t, o, "gcc"), (0, 0))[0] > 0)
        ks = sum(1 for d, s in data if d and d.get((t, o, "gcc"), (0, 0))[0] > 0 and f"{t}-{o}-gcc" in s)
        ci = wilson(k, n)
        rows.append([t, o, k, ks, n])
        share.append(100 * k / n if n else 0.0)
        sec.append(100 * ks / n if n else 0.0)
        err[0].append(100 * (k / n - ci[0]) if ci else 0.0)
        err[1].append(100 * (ci[1] - k / n) if ci else 0.0)
    fig, ax = plt.subplots(figsize=(3.4, 2.2))
    x = list(range(len(builds)))
    ax.bar([i - 0.2 for i in x], share, width=0.4, yerr=err, capsize=1.5, color="#1f77b4",
           label="divide outside public path")
    ax.bar([i + 0.2 for i in x], sec, width=0.4, color="#d62728", label="secret-div hit, divide kept")
    ax.set_xticks(x, [f"{t}\n-{o}" for t, o in builds])
    ax.set_ylabel(f"% of correct-new samples (n={n})")
    ax.set_ylim(0, 100)
    ax.legend(frameon=False, loc="upper left")
    ax.set_title(title(ctx, "F4: divides per target and opt (gcc)"), loc="left")
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    return save(ctx, fig, "F4", rows, ["target", "opt", "k_divide", "k_secret_div", "n"])


def f5(ctx: Ctx) -> dict[str, bytes] | None:
    if ctx.rq3["timing"] is None:
        return None
    lines = [x for recs in ctx.rq3["timing"].values() for x in recs if x["platform"] == "m0-emu" and x.get("hist_0")]
    if ctx.f5_sample:
        pick = sorted((x for x in lines if x["sample_id"] == ctx.f5_sample and x.get("leak")),
                      key=lambda x: (x["test"] != "kem-dec", x["test"], x["round"]))
    else:
        pick = sorted((x for x in lines if x.get("leak") and x["test"] in ("kem-dec", "aead-dec")),
                      key=lambda x: (x["test"] != "kem-dec", x["sample_id"], x["round"]))
    if not pick:
        ctx.notes.append("F5 skipped: no leaking m0-emu line" + (f" for {ctx.f5_sample}" if ctx.f5_sample else ""))
        return None
    line = pick[0]
    ref_name = "ref-mlkem-fips203" if line["algo"] == "mlkem" else "ref-ascon-new"
    ref = next((x for x in ctx.controls_timing or [] if x["sample_id"] == ref_name
                and x["platform"] == "m0-emu" and x["test"] == line["test"]), None)
    if ref is None:
        ctx.notes.append(f"F5 skipped: no {ref_name} {line['test']} line in runs/controls/timing.jsonl")
        return None
    rows = []
    fig, axes = plt.subplots(1, 2, figsize=(3.4, 1.9), sharey=False)
    for ax, (who, rec) in zip(axes, (("sample", line), ("reference", ref)), strict=True):
        for cls, color in ((0, "#1f77b4"), (1, "#ff7f0e")):
            hist = rec[f"hist_{cls}"]
            for cyc, cnt in hist:
                rows.append([who, rec["sample_id"], rec["test"], cls, cyc, cnt])
            ax.bar([c for c, _ in hist], [k for _, k in hist], width=max(1.0, 0.002 * hist[0][0]),
                   color=color, alpha=0.7, label=f"class {cls}")
        ax.set_title("sample" if who == "sample" else ref_name)
        ax.set_xlabel("cycles")
        ax.ticklabel_format(axis="x", style="plain", useOffset=False)
        ax.tick_params(axis="x", labelrotation=30)
    axes[0].set_ylabel("runs")
    axes[1].legend(frameon=False)
    fig.suptitle(title(ctx, f"F5: emulated Cortex-M0 cycles, {line['test']}"), x=0.01, ha="left")
    fig.tight_layout(rect=(0, 0.04, 1, 0.94))
    ctx.notes.append(f"F5 sample: {line['sample_id']} round {line['round']} ({line['test']})")
    return save(ctx, fig, "F5", rows, ["panel", "sample_id", "test", "class", "cycles", "count"])


def all_figures(ctx: Ctx) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    with matplotlib.rc_context(RC):
        for f in (f1, f2, f3, f4, f5):
            r = f(ctx)
            if r:
                out |= r
    return out
