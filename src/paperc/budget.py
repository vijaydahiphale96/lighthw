"""PRD-01 FR-6 (edit E4): the $30 spend-cap guard for every model-calling batch.

    python -m paperc.budget check --worst-case USD [--label NAME] [--log FILE]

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


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="paperc.budget")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="refuse a batch whose worst case passes the cap")
    c.add_argument("--worst-case", type=float, required=True, help="worst-case batch cost in USD")
    c.add_argument("--label", default="batch")
    c.add_argument("--log", type=Path, default=None)
    a = ap.parse_args(argv)
    key = os.environ.get("OPENROUTER_API_KEY")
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
