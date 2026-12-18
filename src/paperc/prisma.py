"""PRD-03 FR-8 and AC-4 (edit P9): PRISMA 2020 counts and flow diagram, in two columns.

    python -m paperc.prisma build      tool: search/prisma.json, and the AC-4 check
    python -m paperc.prisma figure     tool: search/prisma-flow.pdf and .png

Columns, as PRISMA 2020 has them:
- databases: OpenAlex, arXiv and IACR ePrint (records per database, before deduplication);
- other_methods: design papers (FR-3c) and snowballing (FR-7); PRD-04 adds secondary citations.
A candidate belongs to the databases column if any database search found it, else to other methods.
Per column: identified - duplicates - excluded by automation = screened
            = included + excluded + maybe still pending (0 after Vijay's check).
Before Vijay's check (C2) the decisions are the AI's and `maybe` is pending; after
`make included` they come from `screen/stage1.csv`.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DB = ("openalex", "arxiv", "eprint")


def column_of(c: dict) -> str:
    srcs = {s.split(":", 1)[0] for s in c["sources"].split(";") if s}
    return "databases" if srcs & set(DB) else "other_methods"


def build(search: Path, screen: Path) -> dict:
    cands = list(csv.DictReader((search / "candidates.csv").open()))
    ident = json.loads((search / "identified.json").read_text())["records_by_source"]
    snow = json.loads((search / "snowball.json").read_text()) if (search / "snowball.json").exists() else None
    stage1 = screen / "stage1.csv"
    final = stage1.exists()
    if final:
        dec = {r["cand_id"]: (r["final"], r["final_reason"]) for r in csv.DictReader(stage1.open())}
    else:
        dec = {r["cand_id"]: (r["decision"], r["reason_code"]) for r in csv.DictReader((screen / "decisions.csv").open())}
    out = {"date": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "stage": "title-abstract", "decisions": "final (Vijay's check applied)" if final else "AI only (before C2)",
           "databases": {}, "other_methods": {}, "full_text": None}
    for col in ("databases", "other_methods"):
        cs = [c for c in cands if column_of(c) == col]
        if col == "databases":
            idf = {k: ident.get(k, 0) for k in DB}
            auto = {}
        else:
            idf = {"design-paper": ident.get("design-paper", 0), "snowball": snow["identified"] if snow else 0}
            auto = dict(snow["automation_excluded"]) if snow else {}
        n_id = sum(idf.values())
        n_auto = sum(auto.values())
        screened = len(cs)
        decided = [dec.get(c["cand_id"]) for c in cs]
        undecided = sum(1 for d in decided if d is None)
        inc = sum(1 for d in decided if d and d[0] == "include")
        exc = Counter(d[1] for d in decided if d and d[0] == "exclude")
        maybe = Counter(d[1] for d in decided if d and d[0] == "maybe")
        out[col] = {"identified": idf, "identified_total": n_id,
                    "duplicates_removed": n_id - n_auto - screened,
                    "excluded_by_automation": auto, "screened": screened,
                    "excluded": dict(sorted(exc.items())), "excluded_total": sum(exc.values()),
                    "maybe_pending": dict(sorted(maybe.items())), "maybe_pending_total": sum(maybe.values()),
                    "undecided": undecided, "included": inc}
    out["included_total"] = out["databases"]["included"] + out["other_methods"]["included"]
    out["sought_for_full_text"] = out["included_total"]       # PRD-04 fills the full-text numbers
    return out


def check(p: dict) -> list[str]:
    """AC-4: every candidate decided with a reason; the counts add up in each column."""
    errs = []
    for col in ("databases", "other_methods"):
        c = p[col]
        if c["duplicates_removed"] < 0:
            errs.append(f"{col}: negative duplicates ({c['duplicates_removed']})")
        if c["identified_total"] - c["duplicates_removed"] - sum(c["excluded_by_automation"].values()) != c["screened"]:
            errs.append(f"{col}: identified - duplicates - automation != screened")
        if c["included"] + c["excluded_total"] + c["maybe_pending_total"] + c["undecided"] != c["screened"]:
            errs.append(f"{col}: included + excluded + maybe != screened")
        if c["undecided"]:
            errs.append(f"{col}: {c['undecided']} candidates have no decision")
        if "" in c["excluded"] or "" in c["maybe_pending"]:
            errs.append(f"{col}: a decision without a reason code")
        if p["decisions"].startswith("final") and c["maybe_pending_total"]:
            errs.append(f"{col}: {c['maybe_pending_total']} maybes not resolved by Vijay")
    return errs


def draw(p: dict, full_text: bool = False, print_width: float | None = None):
    """The flow diagram as a matplotlib figure. `full_text` (PRD-07 FR-3 F1, edit N8) adds the
    full-text stage below; without it the figure is exactly PRD-03's stage-1 diagram."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    # PRD-07 N23 (PRD-09 S16): `print_width` (inches) draws the figure at the width it is printed, so
    # its text prints at 7 pt; without it the figure is exactly PRD-03's (unchanged byte for byte).
    fs = 7.5 if print_width is None else 6.6
    if print_width is not None:
        fig, ax = plt.subplots(figsize=(print_width, print_width * (11 / 10) * 1.12))
    else:
        fig, ax = plt.subplots(figsize=(10, 7) if not full_text else (10, 11))
    ax.set_axis_off()
    # Stage 1 keeps PRD-03's layout; with the full-text stage it is squeezed into the top part.
    top, scale = (0.0, 1.0) if not full_text else (0.36, 0.64)

    def box(x, y, text, w=0.4, h=0.11, raw=False):
        if not raw:
            y, h = top + scale * y, scale * h
        ax.add_patch(plt.Rectangle((x, y), w, h, fill=False, lw=1))
        ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=fs, wrap=True)

    d, o = p["databases"], p["other_methods"]
    box(0.02, 0.85, "Records identified from databases\n" + ", ".join(f"{k}: {v}" for k, v in d["identified"].items())
        + f"\n(total {d['identified_total']})")
    box(0.55, 0.85, "Records identified from other methods\n" + ", ".join(f"{k}: {v}" for k, v in o["identified"].items())
        + f"\n(total {o['identified_total']})")
    box(0.02, 0.66, f"Duplicates removed: {d['duplicates_removed']}")
    box(0.55, 0.66, f"Duplicates removed: {o['duplicates_removed']}\nExcluded by automation tools: "
        f"{sum(o['excluded_by_automation'].values())}\n"
        + ", ".join(f"{k}: {v}" for k, v in o["excluded_by_automation"].items()))
    for x, c in ((0.02, d), (0.55, o)):
        box(x, 0.47, f"Records screened (title and abstract): {c['screened']}" if print_width is None
            else f"Records screened\n(title and abstract): {c['screened']}")
        ex = "\n".join(f"{k}: {v}" for k, v in c["excluded"].items())
        box(x, 0.22, f"Records excluded: {c['excluded_total']}\n{ex}"
            + (f"\nmaybe pending: {c['maybe_pending_total']}" if c["maybe_pending_total"] else ""), h=0.2)
        box(x, 0.03, f"Included after title and abstract: {c['included']}")
    if not full_text:
        ax.set_title(f"PRISMA 2020 flow, stage 1 ({p['decisions']})", fontsize=9)
        return fig
    ft = p["full_text"]
    nr = ft["not_retrieved_kept"]
    box(0.02, 0.27, f"Reports sought for retrieval: {ft['sought_for_retrieval']}", h=0.05, raw=True)
    box(0.55, 0.25, f"Reports not retrieved: {sum(nr.values())}\n(kept with abstract or secondary values)\n"
        + ", ".join(f"{k}: {v}" for k, v in nr.items()), h=0.09, raw=True)
    box(0.02, 0.17, f"Reports assessed for eligibility\n(full text): {ft['assessed_for_eligibility']}", h=0.05, raw=True)
    ex = "\n".join(f"{k}: {v}" for k, v in ft["excluded"].items())
    box(0.55, 0.08, f"Reports excluded: {ft['excluded_total']}\n{ex}", h=0.15, raw=True)
    box(0.02, 0.02, f"Studies included in the review: {ft['included_final']}"
        + (f"\n(added from secondary citations: {ft['added_secondary_citation']})"
           if ft.get("added_secondary_citation") else ""), h=0.07, raw=True)
    ax.set_title("PRISMA 2020 flow", fontsize=9)
    return fig


def draw_print(p: dict, width: float):
    """PRD-07 N23 (PRD-09 S16): the full-text flow (F1) laid out for print at `width` inches, so its text
    prints at 7 pt: one item per line, boxes as tall as their text. PRD-03's `draw` is unchanged."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fs, line = 7.0, 7.0 * 1.35 / 72          # font size (pt) and line height (inches)
    d, o, ft = p["databases"], p["other_methods"], p["full_text"]
    kv = lambda m: [f"{k}: {v}" for k, v in m.items()]  # noqa: E731
    rows = [
        (["Records identified from databases"] + kv(d["identified"]) + [f"total: {d['identified_total']}"],
         ["Records identified from other methods"] + kv(o["identified"]) + [f"total: {o['identified_total']}"]),
        ([f"Duplicates removed: {d['duplicates_removed']}"],
         [f"Duplicates removed: {o['duplicates_removed']}",
          f"Excluded by automation tools: {sum(o['excluded_by_automation'].values())}"]
         + kv(o["excluded_by_automation"])),
        ([f"Records screened (title, abstract): {d['screened']}"], [f"Records screened (title, abstract): {o['screened']}"]),
        ([f"Records excluded: {d['excluded_total']}"] + kv(d["excluded"]),
         [f"Records excluded: {o['excluded_total']}"] + kv(o["excluded"])),
        ([f"Included after title and abstract: {d['included']}"], [f"Included after title and abstract: {o['included']}"]),
        ([f"Reports sought for retrieval: {ft['sought_for_retrieval']}"],
         [f"Reports not retrieved: {sum(ft['not_retrieved_kept'].values())}", "(kept with abstract or secondary values)"]
         + kv(ft["not_retrieved_kept"])),
        ([f"Reports assessed for eligibility: {ft['assessed_for_eligibility']}"],
         [f"Reports excluded: {ft['excluded_total']}"] + kv(ft["excluded"])),
        ([f"Studies included in the review: {ft['included_final']}"]
         + ([f"(added from secondary citations: {ft['added_secondary_citation']})"]
            if ft.get("added_secondary_citation") else []), []),
    ]
    gap, pad = 0.12, 0.06
    heights = [max(len(a), len(b)) * line + 2 * pad for a, b in rows]
    total = sum(heights) + gap * (len(rows) - 1)
    fig = plt.figure(figsize=(width, total))
    ax = fig.add_axes((0, 0, 1, 1))
    ax.set_axis_off()
    ax.set_xlim(0, width)
    ax.set_ylim(0, total)
    w = width * 0.47
    y = total
    for (a, b), h in zip(rows, heights):
        y -= h
        for x, txt in ((0.0, a), (width - w, b)):
            if txt:
                ax.add_patch(plt.Rectangle((x + 0.01, y), w - 0.02, h, fill=False, lw=0.8))
                ax.text(x + w / 2, y + h / 2, "\n".join(txt), ha="center", va="center", fontsize=fs,
                        linespacing=1.2)
        y -= gap
    return fig


def figure(p: dict, out: Path) -> None:
    import matplotlib.pyplot as plt

    fig = draw(p)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out.with_suffix(".pdf"))
    fig.savefig(out.with_suffix(".png"), dpi=200)
    plt.close(fig)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="paperc.prisma")
    ap.add_argument("cmd", choices=["build", "figure"])
    ap.add_argument("--search", type=Path, default=ROOT / "search")
    ap.add_argument("--screen", type=Path, default=ROOT / "screen")
    a = ap.parse_args(argv)
    p = build(a.search, a.screen)
    errs = check(p)
    if a.cmd == "build":
        (a.search / "prisma.json").write_text(json.dumps(p, indent=1) + "\n")
        print(json.dumps({k: p[k] for k in ("databases", "other_methods", "included_total")}, indent=1))
        print("AC-4 " + ("PASS" if not errs else "FAIL: " + "; ".join(errs)))
        return 0 if not errs else 1
    figure(p, a.search / "prisma-flow")
    print("search/prisma-flow.pdf and .png written")
    return 0


if __name__ == "__main__":
    sys.exit(main())
