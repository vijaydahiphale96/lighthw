"""PRD-01 FR-6 (edit E4): the $30 spend-cap guard for every model-calling batch.

    python -m paperc.budget check --worst-case USD [--label NAME] [--log FILE]
    python -m paperc.budget status                 both budgets (PRD-03 edit P11), no model call

Before a batch starts, the guard reads the key's limit and spend so far from OpenRouter's
`/key` endpoint and refuses the batch if its worst-case cost would pass the remaining cap:

    remaining = min(CAP_USD, key limit, if any) - usage so far
    (and never more than OpenRouter's own `limit_remaining`, when it reports one)

A refused batch makes no model call. The key travels only in the Authorization header:
it is never logged, written to a record or printed (`redact` scrubs it from every message).
PRD-03 and PRD-04 call `check_batch` before each batch; `make test` runs it against the
mock server only (AC-6).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

from paperc.openrouter import ApiError, OpenRouter

# Decision 2 (README section 8): $30 for PRD-03 and PRD-04 together.
CAP_USD = 30.0


class CapError(RuntimeError):
    """The batch would pass the cap, or the cap can't be read. Nothing was called."""


@dataclass(frozen=True)
class Decision:
    label: str
    worst_case_usd: float
    cap_usd: float
    key_limit_usd: float | None
    usage_usd: float
    limit_remaining_usd: float | None
    remaining_usd: float
    allowed: bool
    checked_utc: str


def redact(text: str, key: str | None) -> str:
    if key:
        text = text.replace(key, "[REDACTED]")
    return text


def remaining_from(info: dict, cap: float = CAP_USD) -> tuple[float, float | None, float, float | None]:
    """(remaining, key limit, usage, limit_remaining) from a /key response's `data`."""
    usage = info.get("usage")
    if not isinstance(usage, (int, float)):
        raise CapError("/key gave no usage figure; refusing (the cap can't be checked)")
    limit = info.get("limit")
    limit = float(limit) if isinstance(limit, (int, float)) else None
    lr = info.get("limit_remaining")
    lr = float(lr) if isinstance(lr, (int, float)) else None
    ceiling = cap if limit is None else min(cap, limit)
    remaining = ceiling - float(usage)
    if lr is not None:
        remaining = min(remaining, lr)
    return remaining, limit, float(usage), lr


def check_batch(worst_case_usd: float, *, label: str = "batch", client: OpenRouter | None = None,
                cap: float = CAP_USD, log: Path | None = None) -> Decision:
    """Allow the batch only if its worst-case cost fits in what is left under the cap.

    Raises CapError (after logging the refusal) when it doesn't, or when /key can't be read.
    """
    if not (worst_case_usd >= 0):
        raise CapError(f"worst-case cost must be a number >= 0, got {worst_case_usd!r}")
    key = os.environ.get("OPENROUTER_API_KEY")
    client = client or OpenRouter(api_key=key)
    try:
        info = client.key_info()["data"]
    except (ApiError, KeyError, TypeError) as e:
        raise CapError(redact(f"can't read /key, refusing the batch: {e}", key)) from None
    remaining, limit, usage, lr = remaining_from(info, cap)
    d = Decision(label=label, worst_case_usd=round(worst_case_usd, 6), cap_usd=cap,
                 key_limit_usd=limit, usage_usd=usage, limit_remaining_usd=lr,
                 remaining_usd=round(remaining, 6), allowed=worst_case_usd <= remaining,
                 checked_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    if log is not None:
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a") as f:
            f.write(redact(json.dumps(asdict(d), sort_keys=True), key) + "\n")
    if not d.allowed:
        raise CapError(f"{label}: worst case ${worst_case_usd:.2f} passes the remaining "
                       f"${remaining:.2f} under the ${cap:.0f} cap (spent ${usage:.2f}); refused before any call")
    return d


# ----------------------------------------------------------------------------- PRD-03 FR-4 (edit P11)
#
# Two budgets (README section 8, decision 2 update): Claude calls go through Vijay's own Anthropic key
# in OpenRouter (BYOK) and bill his $150 Anthropic credit; OpenRouter charges about 5% of list price
# on them from its own credits, which count against the $30 cap with every non-Claude call.
#
# - Anthropic spend = the larger of the harness ledger (`budget/ledger.jsonl`, shared with PRD-04:
#   list price times the logged token counts, or the upstream cost OpenRouter reports, whichever is
#   larger per call) and `/key` `byok_usage`.
# - OpenRouter spend = `/key` `usage`, under the $30 cap as before.
# A batch is refused before any call if its worst case passes either remaining budget.

ANTHROPIC_CREDIT_USD = 150.0
# G2 (Vijay, in chat, Dec 15): the $67.15 own-key usage before Paper C (`byok_usage` in
# budget/baseline.json) came out of the $150 credit, so spend above the baseline may use only the rest.
PRE_PAPER_C_BYOK_USD = 67.1513485
ANTHROPIC_CAP_USD = round(ANTHROPIC_CREDIT_USD - PRE_PAPER_C_BYOK_USD, 6)  # $82.85 above the baseline
BYOK_FEE_RATE = 0.05
ROOT = Path(__file__).resolve().parents[2]
LEDGER = ROOT / "budget" / "ledger.jsonl"
# PRD-03 edit P12 (Vijay, in chat, Dec 13): the key was used before Paper C (lifetime usage $100.54,
# byok_usage $67.15 on Dec 13), so both budgets count only spend above the figures `/key` reported
# when the baseline was recorded (`python -m paperc.budget baseline`, once).
BASELINE = ROOT / "budget" / "baseline.json"


def load_baseline(path: Path = BASELINE) -> dict:
    if not path.exists():
        raise CapError(f"{path} missing: record the spend baseline first (`make budget-baseline`)")
    b = json.loads(path.read_text())
    for k in ("usage", "byok_usage"):
        if not isinstance(b.get(k), (int, float)):
            raise CapError(f"{path}: no numeric {k}")
    return b


@dataclass(frozen=True)
class Decision2:
    label: str
    worst_anthropic_usd: float
    worst_openrouter_usd: float
    anthropic_cap_usd: float
    anthropic_spent_ledger_usd: float
    anthropic_spent_key_byok_usd: float | None
    anthropic_remaining_usd: float
    openrouter_cap_usd: float
    openrouter_usage_usd: float
    openrouter_remaining_usd: float
    allowed: bool
    checked_utc: str


def ledger_spent(ledger: Path = LEDGER) -> float:
    """Anthropic spend recorded by the harness: per call, max(list-price cost, reported upstream cost)."""
    if not ledger.exists():
        return 0.0
    total = 0.0
    for line in ledger.read_text().splitlines():
        if line.strip():
            e = json.loads(line)
            total += max(float(e.get("list_cost_usd") or 0), float(e.get("upstream_inference_cost") or 0))
    return total


def ledger_append(entry: dict, ledger: Path = LEDGER) -> None:
    ledger.parent.mkdir(parents=True, exist_ok=True)
    with ledger.open("a") as f:
        f.write(json.dumps(entry, sort_keys=True) + "\n")


def check_two(worst_anthropic_usd: float, worst_openrouter_usd: float, *, label: str = "batch",
              client: OpenRouter | None = None, ledger: Path = LEDGER, log: Path | None = None,
              anthropic_cap: float = ANTHROPIC_CAP_USD, cap: float = CAP_USD,
              baseline: Path | None = None) -> Decision2:
    for v in (worst_anthropic_usd, worst_openrouter_usd):
        if not (v >= 0):
            raise CapError(f"worst-case cost must be a number >= 0, got {v!r}")
    key = os.environ.get("OPENROUTER_API_KEY")
    client = client or OpenRouter(api_key=key)
    try:
        info = client.key_info()["data"]
    except (ApiError, KeyError, TypeError) as e:
        raise CapError(redact(f"can't read /key, refusing the batch: {e}", key)) from None
    base = load_baseline(baseline or BASELINE)
    usage_raw = info.get("usage")
    if not isinstance(usage_raw, (int, float)):
        raise CapError("/key gave no usage figure; refusing (the cap can't be checked)")
    # Edit P12: spend above the baseline, under the $30 cap and the key's own limit.
    info_b = {**info, "usage": float(usage_raw) - float(base["usage"])}
    or_remaining, limit, usage, lr = remaining_from({**info_b, "limit": None, "limit_remaining": None}, cap)
    if isinstance(info.get("limit"), (int, float)):
        or_remaining = min(or_remaining, float(info["limit"]) - float(usage_raw))
    if isinstance(info.get("limit_remaining"), (int, float)):
        or_remaining = min(or_remaining, float(info["limit_remaining"]))
    byok = info.get("byok_usage")
    byok = float(byok) - float(base["byok_usage"]) if isinstance(byok, (int, float)) else None
    spent_ledger = ledger_spent(ledger)
    anth_remaining = anthropic_cap - max(spent_ledger, byok or 0.0)
    allowed = worst_anthropic_usd <= anth_remaining and worst_openrouter_usd <= or_remaining
    d = Decision2(label=label, worst_anthropic_usd=round(worst_anthropic_usd, 6),
                  worst_openrouter_usd=round(worst_openrouter_usd, 6), anthropic_cap_usd=anthropic_cap,
                  anthropic_spent_ledger_usd=round(spent_ledger, 6), anthropic_spent_key_byok_usd=byok,
                  anthropic_remaining_usd=round(anth_remaining, 6), openrouter_cap_usd=cap,
                  openrouter_usage_usd=usage, openrouter_remaining_usd=round(or_remaining, 6),
                  allowed=allowed, checked_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    if log is not None:
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a") as f:
            f.write(redact(json.dumps(asdict(d), sort_keys=True), key) + "\n")
    if not allowed:
        raise CapError(f"{label}: worst case ${worst_anthropic_usd:.2f} Anthropic / ${worst_openrouter_usd:.2f} "
                       f"OpenRouter passes the remaining ${anth_remaining:.2f} of the ${anthropic_cap:.2f} "
                       f"Anthropic credit left above the baseline or ${or_remaining:.2f} under the ${cap:.0f} OpenRouter cap; "
                       "refused before any call")
    return d


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="paperc.budget")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="refuse a batch whose worst case passes the cap")
    c.add_argument("--worst-case", type=float, required=True, help="worst-case batch cost in USD")
    c.add_argument("--label", default="batch")
    c.add_argument("--log", type=Path, default=None)
    bl = sub.add_parser("baseline", help="record /key's usage figures as the spend baseline (once)")
    bl.add_argument("--out", type=Path, default=BASELINE)
    st = sub.add_parser("status", help="both budgets now (no call is made)")
    st.add_argument("--ledger", type=Path, default=LEDGER)
    a = ap.parse_args(argv)
    key = os.environ.get("OPENROUTER_API_KEY")
    if a.cmd == "baseline":
        if a.out.exists():
            print(f"{a.out} exists; not overwritten", file=sys.stderr)
            return 2
        try:
            info = OpenRouter(api_key=key).key_info()["data"]
        except (ApiError, KeyError, TypeError) as e:
            print(redact(f"can't read /key: {e}", key), file=sys.stderr)
            return 3
        rec = {"recorded_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
               "decision": "PRD-03 edit P12 (Vijay, in chat, Dec 13): keep the key, count spend above this baseline",
               **{k: info.get(k) for k in ("usage", "byok_usage", "limit", "limit_remaining", "usage_monthly",
                                           "byok_usage_monthly", "usage_weekly", "byok_usage_weekly",
                                           "include_byok_in_limit")}}
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(json.dumps(rec, indent=1) + "\n")
        print(json.dumps(rec, indent=1))
        return 0
    if a.cmd == "status":
        try:
            d = check_two(0.0, 0.0, label="status", ledger=a.ledger)
        except CapError as e:
            print(redact(f"REFUSED: {e}", key), file=sys.stderr)
            return 3
        print(json.dumps(asdict(d), indent=1))
        return 0
    try:
        d = check_batch(a.worst_case, label=a.label, log=a.log)
    except CapError as e:
        print(redact(f"REFUSED: {e}", key), file=sys.stderr)
        return 3
    print(f"ALLOWED: {d.label}: worst case ${d.worst_case_usd:.2f} of ${d.remaining_usd:.2f} remaining "
          f"(cap ${d.cap_usd:.0f}, spent ${d.usage_usd:.2f})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
