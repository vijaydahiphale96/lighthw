"""PRD-04 amendment A9 (Dec 18, 2026; approved by Vijay in chat): a verbatim quote for values that the
extraction gave without one (PRD-10 AC-1 found 114 such values on 110 rows).

One call per source paper (for a secondary row, the paper it was quoted in), with prompts/prov-ask.md,
the extraction model and the same guards and logging as amendment A5 (`paperc.extract.Caller`: both
budgets checked per batch, Claude only through Vijay's own key with no fallback, a stop at the first call
that isn't, list-price cost in budget/ledger.jsonl).

    python -m paperc.provask estimate                tool: calls, values, tokens and worst/expected cost (no call)
    python -m paperc.provask run --label L           net with the key: the calls (PAID; Vijay's OK in chat first)
    python -m paperc.provask rows                    tool: extract/prov-ask.jsonl from the call log

rows.jsonl and rows-verified.jsonl don't change. `rows` writes one line per asked (row, field) with
`status` ok (the quote is on its page, or in the abstract), quote-fail, not-stated or no-answer;
paperc.analyze merges it at load (merge_prov): ok gives the value its provenance, anything else sets
the value to null and keeps the old one in `ai_value`.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

from paperc import extract as X
from paperc.lwcapi import check_quote

ROOT = X.ROOT
PROMPT = ROOT / "prompts" / "prov-ask.md"
CALLS = X.EX / "prov-ask-calls.jsonl"
OUT = X.EX / "prov-ask.jsonl"
KIND = "prov-ask"
MAX_TOKENS = 8000
ROW_KEYS = ("row_id", "cipher", "variant", "platform", "device_or_node", "table_or_figure", "page", "area_ge", "luts")


def targets(base: Path = ROOT) -> dict[str, list[tuple[dict, str]]]:
    """Source paper -> [(row, field)] for every value that needs provenance and has none, on the rows as
    paperc.analyze loads them before this amendment's own merge."""
    from paperc import analyze, release  # noqa: PLC0415
    data = analyze.load(base, a9=False)
    schema = json.loads((base / "schema/row.json").read_text())
    by = {r.row_id: r.raw for r in data.rows}
    out: dict[str, list[tuple[dict, str]]] = defaultdict(list)
    for rid, f in release.missing_provenance([r.raw for r in data.rows], schema):
        raw = by[rid]
        src = raw.get("quoted_in") if raw.get("provenance_type") == "secondary" else raw["paper_id"]
        out[src].append((raw, f))
    return dict(out)


def items(prompt=None) -> tuple[list, list, str]:
    system, user, psha = prompt or X.load_prompt(PROMPT)
    papers = {p["cand_id"]: p for p in X.read_csv(X.FINAL)}
    srcs, layer = X.sources_by_id(), X.text_layer()
    its, skipped = [], []
    for pid, vals in sorted(targets().items()):
        j = X.job(papers[pid], srcs.get(pid), layer)
        if j is None:
            skipped.append((pid, "no text and no abstract"))
            continue
        listing = "\n".join(json.dumps({"field": f, "value": r.get(f), **{k: r.get(k) for k in ROW_KEYS}},
                                       sort_keys=True) for r, f in vals)
        u = X.fill(user, {"paper_id": pid, "source_kind": j["source_kind"], "rows": listing, "text": j["text"]})
        its.append((pid, system, u, {"prompt_sha256": psha, "mode": j["mode"], "pages_sent": j["pages_sent"],
                                     "selection": j["selection"],
                                     "asked": [[r["row_id"], f, r.get(f)] for r, f in vals]}))
    return its, skipped, psha


def parse(content: str):
    obj, err = X.parse_json(content)
    if err:
        return None, err
    if not isinstance(obj, dict) or not isinstance(obj.get("values"), list):
        return None, "no values list"
    return obj, None


def estimate() -> dict:
    its, skipped, _ = items()
    p_in, p_out = X.prices(X.MODEL)
    chars = sum(len(s) + len(u) for _, s, u, _ in its)
    tok = chars / X.CHARS_PER_TOKEN
    return {"calls": len(its), "values": sum(len(m["asked"]) for *_, m in its),
            "values_by_text": dict(Counter(m["mode"] for *_, m in its for _ in m["asked"])),
            "skipped": dict(Counter(w for _, w in skipped)), "input_chars": chars,
            "input_tokens_conservative": round(tok),
            "expected_usd": round(tok * p_in + len(its) * 1500 * p_out, 2),
            "worst_usd": round(sum(X.worst_case(len(s) + len(u), p_in, p_out, MAX_TOKENS) for _, s, u, _ in its), 2),
            "price_per_mtok": {"input": p_in * 1e6, "output": p_out * 1e6}, "model": X.MODEL}


def build(calls: Path = CALLS) -> tuple[list[dict], dict]:
    """One line per asked (row, field) of the latest parsed call per paper (byte for byte on rerun)."""
    psha = X.load_prompt(PROMPT)[2]
    last = {}
    for e in X.read_jsonl(calls) if calls.exists() else []:
        if e.get("kind") == KIND and e.get("prompt_sha256") == psha and e.get("parsed") is not None:
            last[e["paper_id"]] = e
    out, stats = [], Counter()
    for pid, e in sorted(last.items()):
        answers = {}
        for a in e["parsed"]["values"]:
            key = (a.get("row_id"), a.get("field"))
            if key in answers:
                stats["duplicate-answer"] += 1
            answers.setdefault(key, a)
        asked = {(rid, f) for rid, f, _ in e["asked"]}
        stats["unknown-pair"] += sum(1 for k in answers if k not in asked)
        for rid, f, value in e["asked"]:
            a = answers.get((rid, f))
            line = {"row_id": rid, "field": f, "value": value, "paper_id": pid, "quote": None, "page": None,
                    "from": "abstract" if e.get("mode") == "abstract" else "text", "call": e.get("response_id")}
            if a is None:
                status = "no-answer"
            elif a.get("stated") is not True:
                status = "not-stated"
            else:
                line["quote"], line["page"] = a.get("quote"), a.get("page")
                status = "ok" if check_quote(pid, e.get("mode"), a.get("quote"), a.get("page")) else "quote-fail"
            line["status"] = status
            stats[status] += 1
            out.append(line)
    stats["papers_answered"] = len(last)
    return out, dict(stats)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="paperc.provask", description=__doc__.split("\n")[0])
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
        c = X.Caller(f"a9-{a.label}", client, model=X.MODEL,
                     provider={"order": [X.PROVIDER_TAG], "allow_fallbacks": False}, own_key=True, kind=KIND,
                     max_tokens=MAX_TOKENS, calls=CALLS, anthropic_cap=budget.ANTHROPIC_CAP_USD)
        s = c.run(its, parse)
        s["skipped"] = dict(Counter(w for _, w in skipped))
        (X.EX / f"run-prov-ask-{a.label}.json").write_text(json.dumps(s, indent=1) + "\n")
        print(json.dumps(s, indent=1))
        return 1 if s.get("stopped") else 0
    rows, stats = build()
    OUT.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
    print(json.dumps(stats, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    from paperc.provask import main as _main
    sys.exit(_main())
