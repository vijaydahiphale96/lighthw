"""PRD-04 amendment A5 (Dec 18, 2026; option C chosen by Vijay in chat): `lwc_api_compliant` for Ascon rows.

PRD-04's extraction prompt asked for the field, but the model left it out in every row, so PRD-07's T7
API share and checklist item 14 were "not measured". A5 asks only this question, once per paper, about
the paper's own (primary) Ascon rows, with the same model, guards and logging as PRD-04's `run`
(`paperc.extract.Caller`: both budgets checked per batch, Claude only through Vijay's own key with no
fallback, a stop at the first call that isn't, list-price cost in `budget/ledger.jsonl`).

    python -m paperc.lwcapi estimate                 tool: papers, rows, tokens and worst/expected cost (no call)
    python -m paperc.lwcapi run --label L            net with the key: the calls (PAID; Vijay's OK in chat first)
    python -m paperc.lwcapi rows                     tool: extract/lwc-api.jsonl and lwc-api-check.csv, from the log

Nothing in rows.jsonl or rows-verified.jsonl changes. `rows` rebuilds extract/lwc-api.jsonl from
extract/lwc-api-calls.jsonl only (byte for byte on rerun): one line per answered row with the value,
its quote and page, and `status` ok | quote-fail. A value whose quote isn't on its page (or in the
abstract) is quote-fail and never used. extract/lwc-api-check.csv lists every ok true/false value
for Vijay's confirmation (`confirm` = yes | no); PRD-07 merges ok values he didn't mark `no`.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from collections import Counter
from pathlib import Path

from paperc import checks
from paperc import extract as X

ROOT = X.ROOT
PROMPT = ROOT / "prompts" / "lwc-api.md"
CALLS = X.EX / "lwc-api-calls.jsonl"
OUT = X.EX / "lwc-api.jsonl"
CHECK = X.EX / "lwc-api-check.csv"
KIND = "lwc-api"
MAX_TOKENS = 8000
EXCLUDE = ("duplicate", "audit-rejected")
ROW_KEYS = ("row_id", "variant", "function", "architecture", "platform", "device_or_node", "luts", "area_ge",
            "table_or_figure", "page")


def target_rows(rows_path: Path = X.EX / "rows-verified.jsonl") -> dict[str, list[dict]]:
    """Primary Ascon rows, not duplicate or audit-rejected, grouped by paper."""
    out: dict[str, list[dict]] = {}
    for r in X.read_jsonl(rows_path):
        flags = {f.split(":")[0] for f in r.get("flags") or []}
        if r.get("primitive_type") != "ascon" or r.get("provenance_type") != "primary" or flags & set(EXCLUDE):
            continue
        out.setdefault(r["paper_id"], []).append(r)
    return out


def items(prompt=None) -> tuple[list, list, str]:
    system, user, psha = prompt or X.load_prompt(PROMPT)
    papers = {p["cand_id"]: p for p in X.read_csv(X.FINAL)}
    srcs, layer = X.sources_by_id(), X.text_layer()
    its, skipped = [], []
    for pid, rs in sorted(target_rows().items()):
        j = X.job(papers[pid], srcs.get(pid), layer)
        if j is None:
            skipped.append((pid, "no text and no abstract"))
            continue
        listing = "\n".join(json.dumps({k: r.get(k) for k in ROW_KEYS}, sort_keys=True) for r in rs)
        u = X.fill(user, {"paper_id": pid, "source_kind": j["source_kind"], "rows": listing, "text": j["text"]})
        its.append((pid, system, u, {"prompt_sha256": psha, "mode": j["mode"], "pages_sent": j["pages_sent"],
                                     "selection": j["selection"], "row_ids": [r["row_id"] for r in rs]}))
    return its, skipped, psha


def parse(content: str):
    obj, err = X.parse_json(content)
    if err:
        return None, err
    if not isinstance(obj, dict) or not isinstance(obj.get("rows"), list):
        return None, "no rows list"
    return obj, None


def estimate() -> dict:
    its, skipped, _ = items()
    p_in, p_out = X.prices(X.MODEL)
    chars = sum(len(s) + len(u) for _, s, u, _ in its)
    tok = chars / X.CHARS_PER_TOKEN
    rows = sum(len(m["row_ids"]) for *_, m in its)
    return {"papers": len(its), "fulltext": sum(1 for *_, m in its if m["mode"] == "fulltext"),
            "abstract": sum(1 for *_, m in its if m["mode"] == "abstract"), "rows": rows,
            "skipped": dict(Counter(w for _, w in skipped)), "input_chars": chars,
            "input_tokens_conservative": round(tok),
            "expected_usd": round(tok * p_in + len(its) * 1500 * p_out, 2),
            "worst_usd": round(sum(X.worst_case(len(s) + len(u), p_in, p_out, MAX_TOKENS) for _, s, u, _ in its), 2),
            "price_per_mtok": {"input": p_in * 1e6, "output": p_out * 1e6}, "model": X.MODEL}


def check_quote(pid: str, mode: str, quote: str | None, page) -> bool:
    if not quote:
        return False
    if mode == "abstract" or page is None:
        ab = checks.abstract_text(pid)
        return bool(ab) and checks.on_text(quote, (ab,))
    try:
        t = checks.page_text(pid, int(page))
    except (TypeError, ValueError):
        return False
    return bool(t) and checks.on_text(quote, t)


def build(calls: Path = CALLS) -> tuple[list[dict], dict]:
    psha = X.load_prompt(PROMPT)[2]
    last = {}
    for e in X.read_jsonl(calls):
        if e.get("kind") == KIND and e.get("prompt_sha256") == psha and e.get("parsed") is not None:
            last[e["paper_id"]] = e
    out, stats = [], Counter()
    for pid, e in sorted(last.items()):
        allowed = set(e.get("row_ids") or [])
        for a in e["parsed"]["rows"]:
            rid = a.get("row_id")
            if rid not in allowed:
                stats["unknown-row-id"] += 1
                continue
            v = a.get("lwc_api_compliant")
            if v is None:
                stats["null"] += 1
                continue
            if not isinstance(v, bool):
                stats["bad-value"] += 1
                continue
            ok = check_quote(pid, e.get("mode"), a.get("quote"), a.get("page"))
            stats["ok" if ok else "quote-fail"] += 1
            out.append({"row_id": rid, "paper_id": pid, "lwc_api_compliant": v, "quote": a.get("quote"),
                        "page": a.get("page"), "from": "abstract" if e.get("mode") == "abstract" else "text",
                        "status": "ok" if ok else "quote-fail", "call": e.get("response_id")})
    stats["papers_answered"] = len(last)
    return out, dict(stats)


def write_check(rows: list[dict], path: Path = CHECK) -> None:
    """Vijay's confirmation list: every ok value with its quote; keeps an existing `confirm` answer."""
    old = {r["row_id"]: r.get("confirm", "") for r in X.read_csv(path)} if path.exists() else {}
    cols = ["row_id", "paper_id", "lwc_api_compliant", "page", "quote", "confirm"]
    X.write_csv(path, [{**{k: r[k] for k in cols[:-1]}, "confirm": old.get(r["row_id"], "")}
                       for r in rows if r["status"] == "ok"], cols)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="paperc.lwcapi", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("estimate")
    r = sub.add_parser("run")
    r.add_argument("--label", required=True)
    sub.add_parser("rows")
    a = ap.parse_args(argv)
    if a.cmd == "estimate":
        print(json.dumps(estimate(), indent=1))
        return 0
    if a.cmd == "run":
        from paperc import budget  # noqa: PLC0415
        from paperc.openrouter import OpenRouter  # noqa: PLC0415
        its, skipped, _ = items()
        client = OpenRouter(api_key=os.environ.get("OPENROUTER_API_KEY"))
        c = X.Caller(f"a5-{a.label}", client, model=X.MODEL,
                     provider={"order": [X.PROVIDER_TAG], "allow_fallbacks": False}, own_key=True, kind=KIND,
                     max_tokens=MAX_TOKENS, calls=CALLS, anthropic_cap=budget.ANTHROPIC_CAP_USD)
        s = c.run(its, parse)
        s["skipped"] = dict(Counter(w for _, w in skipped))
        (X.EX / f"run-lwc-api-{a.label}.json").write_text(json.dumps(s, indent=1) + "\n")
        print(json.dumps(s, indent=1))
        return 1 if s.get("stopped") else 0
    rows, stats = build()
    OUT.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
    write_check(rows)
    print(json.dumps(stats, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    from paperc.lwcapi import main as _main
    sys.exit(_main())
