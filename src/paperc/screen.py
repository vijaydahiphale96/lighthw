"""PRD-03 FR-4, FR-6, FR-9: AI title-and-abstract screening, Vijay's check sheet, the included list.

    python -m paperc.screen model-check                       net, no key: the pinned slug and its list price
    python -m paperc.screen pilot-sample                      tool: the 50 pilot candidates (edit P2: ~5 design papers)
    python -m paperc.screen run --ids FILE --label NAME       net with the key: screen these candidates
    python -m paperc.screen decisions                         tool: screen/decisions.csv from screen/calls.jsonl
    python -m paperc.screen sheet                             tool: screen/check-sheet.csv (git-ignored) for Vijay
    python -m paperc.screen import                            tool: Vijay's filled sheet -> screen/check-decisions.csv
    python -m paperc.screen included                          tool: screen/included.csv, stage1.csv, agreement.json

Screening (FR-4): `prompts/screen.md` (System part as the system message, User part filled in),
temperature 0, at most `MAX_TOKENS` output tokens, model `anthropic/claude-sonnet-5.5` pinned to the
Anthropic provider with no fallback (edit P11). After every call the run reads OpenRouter's
`/generation` record and stops at the first call that wasn't billed to Vijay's own key
(`is_byok` not true). Each batch of `BATCH` calls is checked against both budgets first
(`paperc.budget.check_two`). Every response is logged in `screen/calls.jsonl`; request bodies (they
hold abstracts) go to `screen/requests/` (git-ignored, edit P8). A candidate with no abstract is
`maybe` / `no-abstract` by rule, with no call (FR-3).

The check sheet (FR-6, edit P7) never shows the model's decision, and the assistant never fills,
suggests or previews a value in it (AGENTS section 4).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import random
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from paperc import budget
from paperc.openrouter import ApiError, OpenRouter

ROOT = Path(__file__).resolve().parents[2]
PROMPT = ROOT / "prompts" / "screen.md"
CANDS = ROOT / "search" / "candidates.csv"
ABSTRACTS = ROOT / "search" / "abstracts"
SCREEN = ROOT / "screen"
CALLS = SCREEN / "calls.jsonl"
REQUESTS = SCREEN / "requests"
MODEL_CHECK = SCREEN / "model-check.json"

MODEL = "anthropic/claude-sonnet-5.5"
PROVIDER_TAG = "anthropic"
MAX_TOKENS = 600          # amendment A1 (was 400 for the protocol-v1 pilot)
TEMPERATURE = 0
BATCH = 100
WORKERS = 4
TRIES = 3
SEED = 20261213
GEN_TRIES = 20          # /generation lookups before the run stops (~4 min at 15 s cap)
GEN_MAX_DELAY_S = 15
PILOT_N = 50
PILOT_DESIGNS = 5
SHEET_EXCLUDE_SHARE = 0.10
SHEET_EXCLUDE_MIN = 50

CODES = {
    "include": {"in-scope"},
    "exclude": {"out-of-scope-primitive", "software-only", "no-numbers", "no-implementation", "not-a-paper",
                "out-of-years", "not-english", "duplicate"},
    "maybe": {"no-abstract", "unclear"},
}


class StopRun(RuntimeError):
    """Stop the whole run: a call not billed to Vijay's own key, or a fatal API error."""


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256(b: bytes | str) -> str:
    return hashlib.sha256(b.encode() if isinstance(b, str) else b).hexdigest()


# ----------------------------------------------------------------------------- prompt

def load_prompt(path: Path = PROMPT) -> tuple[str, str, str]:
    """(system, user template, sha256 of the prompt file)."""
    text = path.read_text()
    m = re.search(r"^## System\s*\n(.*?)^## User\s*\n(.*)\Z", text, re.S | re.M)
    if not m:
        raise ValueError(f"{path}: no '## System' and '## User' parts")
    return m.group(1).strip(), m.group(2).strip(), sha256(text)


def source_label(c: dict) -> str:
    if c.get("design_paper"):
        return "design paper"
    return "snowballing" if c.get("sources", "").startswith("snowball") and "query" not in c.get("sources", "") \
        else "database search"


def user_message(template: str, c: dict, abstract: str) -> str:
    vals = {"{title}": c["title"], "{year}": str(c["year"]), "{venue}": c["venue"] or "unknown",
            "{abstract}": abstract, "{source}": source_label(c)}
    out = template
    for k, v in vals.items():
        out = out.replace(k, v)
    return out


def request_body(system: str, user: str, model: str = MODEL) -> dict:
    return {"model": model, "temperature": TEMPERATURE, "max_tokens": MAX_TOKENS, "stream": True,
            "provider": {"order": [PROVIDER_TAG], "allow_fallbacks": False},
            "usage": {"include": True},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}


def parse_reply(content: str) -> tuple[dict | None, str | None]:
    """The model's JSON answer, validated against the protocol's decisions and reason codes."""
    t = content.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    try:
        d = json.loads(t)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", t, re.S)
        if not m:
            return None, "no JSON object"
        try:
            d = json.loads(m.group(0))
        except json.JSONDecodeError as e:
            return None, f"bad JSON: {e}"
    if not isinstance(d, dict):
        return None, "not an object"
    dec, code, text = d.get("decision"), d.get("reason_code"), d.get("reason_text")
    if dec not in CODES:
        return None, f"unknown decision {dec!r}"
    ok = code in CODES[dec] or (dec == "exclude" and isinstance(code, str) and code.startswith("other:"))
    if not ok:
        return None, f"reason code {code!r} not allowed with {dec}"
    if not isinstance(text, str):
        return None, "reason_text missing"
    return {"decision": dec, "reason_code": code, "reason_text": " ".join(text.split())}, None


# ----------------------------------------------------------------------------- candidates

def load_cands(path: Path = CANDS) -> dict[str, dict]:
    return {r["cand_id"]: r for r in csv.DictReader(path.open())}


def abstract_of(cid: str, d: Path = ABSTRACTS) -> str:
    f = d / f"{cid}.txt"
    return f.read_text().strip() if f.exists() else ""


# ----------------------------------------------------------------------------- model check (net, no key)

def model_check(client: OpenRouter | None = None, model: str = MODEL, out: Path = MODEL_CHECK) -> int:
    client = client or OpenRouter()
    res = {"date": now(), "model": model, "provider_tag": PROVIDER_TAG}
    try:
        eps = client.endpoints(model)["data"]["endpoints"]
    except (ApiError, KeyError, TypeError) as e:
        res.update(ok=False, error=f"{type(e).__name__}: {e}")
        out.write_text(json.dumps(res, indent=1) + "\n")
        print(f"FAIL: {model}: {res['error']}")
        return 1
    ep = next((e for e in eps if e.get("tag") == PROVIDER_TAG
               or (e.get("provider_name") or "").lower() == PROVIDER_TAG), None)
    res["endpoints"] = [{k: e.get(k) for k in ("provider_name", "tag", "pricing", "context_length", "max_completion_tokens")}
                        for e in eps]
    if ep is None:
        res.update(ok=False, error="no Anthropic endpoint")
    else:
        pr = ep.get("pricing") or {}
        try:
            res.update(ok=True, provider_name=ep.get("provider_name"),
                       price_prompt=float(pr["prompt"]), price_completion=float(pr["completion"]))
        except (KeyError, TypeError, ValueError):
            res.update(ok=False, error=f"no usable list price: {pr}")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, indent=1) + "\n")
    print(("OK" if res["ok"] else "FAIL") + f": {model} " +
          (f"via {res.get('provider_name')}, ${res['price_prompt'] * 1e6:.2f}/M in, "
           f"${res['price_completion'] * 1e6:.2f}/M out" if res["ok"] else res["error"]))
    return 0 if res["ok"] else 1


def prices(path: Path = MODEL_CHECK, model: str = MODEL) -> tuple[float, float]:
    if not path.exists():
        raise StopRun(f"{path} missing: run `make screen-model-check` first")
    m = json.loads(path.read_text())
    if not m.get("ok") or m.get("model") != model:
        raise StopRun(f"{path}: model check failed or is for another model")
    return m["price_prompt"], m["price_completion"]


# ----------------------------------------------------------------------------- pilot sample (edit P2)

def pilot_sample(cands: dict[str, dict], n: int = PILOT_N, designs: int = PILOT_DESIGNS, seed: int = SEED,
                 abstracts: Path = ABSTRACTS) -> list[str]:
    rng = random.Random(seed)
    with_ab = sorted(c for c in cands if abstract_of(c, abstracts))
    dp = [c for c in with_ab if cands[c]["design_paper"]]
    pre = [c for c in dp if str(cands[c]["year"]).isdigit() and int(cands[c]["year"]) < 2012]
    pick = rng.sample(pre, min(designs, len(pre)))
    rest = [c for c in dp if c not in pick]
    pick += rng.sample(rest, min(designs - len(pick), len(rest)))
    others = [c for c in with_ab if c not in pick and not cands[c]["design_paper"]]
    pick += rng.sample(others, n - len(pick))
    return sorted(pick)


# ----------------------------------------------------------------------------- run (net, with the key)

def worst_case(msgs_bytes: int, p_in: float, p_out: float) -> float:
    """Upper bound for one call: at least 1 token per 2 bytes of prompt, plus every output token."""
    return (msgs_bytes / 2 + 50) * p_in + MAX_TOKENS * p_out


class Runner:
    def __init__(self, label: str, client: OpenRouter, *, calls: Path = CALLS, requests: Path = REQUESTS,
                 ledger: Path = budget.LEDGER, budget_log: Path | None = None, prompt: Path = PROMPT,
                 model_check_file: Path = MODEL_CHECK, model: str = MODEL, workers: int = WORKERS,
                 generation_wait: float = 1.0):
        self.label, self.client, self.calls, self.requests, self.ledger = label, client, calls, requests, ledger
        self.budget_log = budget_log or (ledger.parent / "checks.jsonl")
        self.system, self.template, self.prompt_sha = load_prompt(prompt)
        self.model, self.workers, self.generation_wait = model, workers, generation_wait
        self.p_in, self.p_out = prices(model_check_file, model)
        self.lock = threading.Lock()
        self.stop: str | None = None

    def _log(self, entry: dict) -> None:
        with self.lock:
            self.calls.parent.mkdir(parents=True, exist_ok=True)
            with self.calls.open("a") as f:
                f.write(json.dumps(entry, sort_keys=True) + "\n")

    def done_ids(self) -> set[str]:
        if not self.calls.exists():
            return set()
        out = set()
        for line in self.calls.read_text().splitlines():
            e = json.loads(line)
            if e.get("kind") == "rule" or (e.get("prompt_sha256") == self.prompt_sha and e.get("parsed")):
                out.add(e["cand_id"])
        return out

    def generation(self, gid: str) -> dict:
        # /generation can lag the reply by over a minute under load (full run, Dec 14: one record
        # missing after ~55 s, present later with is_byok true). Wait up to ~4 min; still fail closed.
        delay = self.generation_wait
        for _ in range(GEN_TRIES):
            try:
                return self.client.generation(gid)["data"]
            except ApiError as e:
                if e.status not in (404, None) and not e.retryable:
                    raise
            time.sleep(delay)
            delay = min(delay * 2, GEN_MAX_DELAY_S)
        raise StopRun(f"no /generation record for {gid}: can't confirm it used Vijay's own key")

    def one(self, c: dict, abstract: str) -> None:
        if self.stop:
            return
        user = user_message(self.template, c, abstract)
        body = request_body(self.system, user, self.model)
        raw = json.dumps(body, sort_keys=True)
        rsha = sha256(raw)
        self.requests.mkdir(parents=True, exist_ok=True)
        (self.requests / f"{c['cand_id']}-{rsha[:12]}.json").write_text(raw)
        entry = {"kind": "model", "cand_id": c["cand_id"], "label": self.label, "date": now(),
                 "model_requested": self.model, "provider_requested": PROVIDER_TAG,
                 "prompt_sha256": self.prompt_sha, "request_sha256": rsha, "temperature": TEMPERATURE,
                 "max_tokens": MAX_TOKENS}
        res, errors = None, []
        for attempt in range(TRIES):
            try:
                res = self.client.chat_stream(body, stall_timeout=120, total_timeout=300,
                                              should_stop=lambda: bool(self.stop))
                break
            except ApiError as e:
                errors.append(f"{e.status}: {str(e)[:200]}")
                if e.fatal or e.status == -1 or not e.retryable:
                    entry.update(error=errors)
                    self._log(entry)
                    if e.fatal:
                        self.stop = f"fatal API error {e.status} (key, credit or permission)"
                    return
                time.sleep(e.retry_after or 2 ** (attempt + 1))
        if res is None:
            entry.update(error=errors)
            self._log(entry)
            return
        r = res.response
        content = r["choices"][0]["message"]["content"]
        usage = r.get("usage") or {}
        entry.update(response_id=r.get("id"), model=r.get("model"), provider=r.get("provider"),
                     finish_reason=r["choices"][0]["finish_reason"], content=content, usage=usage,
                     latency_s=round(res.latency_s, 3), errors_before=errors)
        try:
            g = self.generation(r.get("id"))
        except (StopRun, ApiError) as e:
            entry["generation_error"] = str(e)
            self._log(entry)
            self.stop = str(e)
            return
        gen = {k: g.get(k) for k in ("is_byok", "provider_name", "total_cost", "upstream_inference_cost",
                                     "native_tokens_prompt", "native_tokens_completion", "model")}
        entry["generation"] = gen
        pt = gen.get("native_tokens_prompt") or usage.get("prompt_tokens") or 0
        ct = gen.get("native_tokens_completion") or usage.get("completion_tokens") or 0
        list_cost = pt * self.p_in + ct * self.p_out
        parsed, perr = parse_reply(content)
        entry.update(parsed=parsed, parse_error=perr)
        self._log(entry)
        with self.lock:
            budget.ledger_append({"date": entry["date"], "prd": "PRD-03", "label": self.label,
                                  "cand_id": c["cand_id"], "model": self.model, "generation_id": r.get("id"),
                                  "is_byok": gen.get("is_byok"), "prompt_tokens": pt, "completion_tokens": ct,
                                  "price_prompt": self.p_in, "price_completion": self.p_out,
                                  "list_cost_usd": round(list_cost, 8),
                                  "upstream_inference_cost": gen.get("upstream_inference_cost"),
                                  "openrouter_cost_usd": usage.get("cost", gen.get("total_cost"))}, self.ledger)
        if gen.get("is_byok") is not True:
            self.stop = (f"call {r.get('id')} for {c['cand_id']} was not billed to Vijay's own key "
                         f"(is_byok={gen.get('is_byok')!r}); run stopped (edit P11)")

    def run(self, ids: list[str], cands: dict[str, dict], abstracts: Path = ABSTRACTS) -> dict:
        done = self.done_ids()
        todo = [i for i in ids if i not in done]
        rule = [i for i in todo if not abstract_of(i, abstracts)]
        for cid in rule:         # FR-3: no abstract -> maybe / no-abstract, no call
            self._log({"kind": "rule", "cand_id": cid, "label": self.label, "date": now(),
                       "parsed": {"decision": "maybe", "reason_code": "no-abstract",
                                  "reason_text": "no abstract found in OpenAlex, arXiv, ePrint or Crossref"}})
        model_ids = [i for i in todo if i not in rule]
        checks = []
        for b in range(0, len(model_ids), BATCH):
            if self.stop:
                break
            chunk = model_ids[b:b + BATCH]
            per_call = [worst_case(len((self.system + user_message(self.template, cands[i], abstract_of(i, abstracts))).encode()),
                                   self.p_in, self.p_out) for i in chunk]
            worst_anth = sum(per_call)
            # OpenRouter: the ~5% fee on every call, plus full price for the calls in flight if one
            # turns out not to be on Vijay's key before the run stops.
            worst_or = budget.BYOK_FEE_RATE * worst_anth + sum(sorted(per_call)[-self.workers:])
            d = budget.check_two(worst_anth, worst_or, label=f"{self.label}-b{b // BATCH + 1:03d}",
                                 client=self.client, ledger=self.ledger, log=self.budget_log)
            checks.append({"batch": b // BATCH + 1, "n": len(chunk), "worst_anthropic": round(worst_anth, 4),
                           "worst_openrouter": round(worst_or, 4), "anthropic_remaining": d.anthropic_remaining_usd,
                           "openrouter_remaining": d.openrouter_remaining_usd})
            print(f"batch {b // BATCH + 1}: {len(chunk)} calls, worst ${worst_anth:.2f} Anthropic / "
                  f"${worst_or:.2f} OpenRouter; allowed", flush=True)
            with ThreadPoolExecutor(self.workers) as ex:
                list(ex.map(lambda i: self.one(cands[i], abstract_of(i, abstracts)), chunk))
        return {"label": self.label, "requested": len(ids), "already_done": len(ids) - len(todo),
                "rule_no_abstract": len(rule), "model_calls_planned": len(model_ids), "batches": checks,
                "stopped": self.stop}


# ----------------------------------------------------------------------------- decisions (tool)

def decisions(calls: Path = CALLS, prompt: Path = PROMPT) -> list[dict]:
    """The latest answer per candidate under the current prompt; rule decisions for no-abstract."""
    _, _, psha = load_prompt(prompt)
    latest: dict[str, dict] = {}
    if calls.exists():
        for line in calls.read_text().splitlines():
            e = json.loads(line)
            if e.get("kind") == "rule":
                latest[e["cand_id"]] = e
            elif e.get("prompt_sha256") == psha and ("parsed" in e or "parse_error" in e):
                latest[e["cand_id"]] = e
    out = []
    for cid in sorted(latest):
        e = latest[cid]
        p = e.get("parsed")
        if p:
            out.append({"cand_id": cid, **p, "decided_by": "rule" if e["kind"] == "rule" else "ai", "flag": "",
                        "prompt_sha256": e.get("prompt_sha256", ""), "call_id": e.get("response_id", "")})
        else:   # unparseable answer: a person checks every maybe (FR-6)
            out.append({"cand_id": cid, "decision": "maybe", "reason_code": "unclear",
                        "reason_text": f"model answer not parseable: {e.get('parse_error')}", "decided_by": "ai",
                        "flag": "parse-error", "prompt_sha256": e.get("prompt_sha256", ""),
                        "call_id": e.get("response_id", "")})
    return out


DEC_COLS = ["cand_id", "decision", "reason_code", "reason_text", "decided_by", "flag", "prompt_sha256", "call_id"]


def write_csv(path: Path, rows: list[dict], cols: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


# ----------------------------------------------------------------------------- check sheet (FR-6, edit P7)

SHEET_COLS = ["row", "cand_id", "title", "year", "venue", "link", "abstract", "my_decision", "my_reason"]


def link(c: dict) -> str:
    if c.get("doi"):
        return "https://doi.org/" + c["doi"]
    if c.get("arxiv"):
        return "https://arxiv.org/abs/" + c["arxiv"]
    if c.get("eprint"):
        return "https://eprint.iacr.org/" + c["eprint"]
    return f"https://openalex.org/{c['openalex']}" if c.get("openalex") else ""


def sheet(cands: dict[str, dict], decs: list[dict], seed: int = SEED, abstracts: Path = ABSTRACTS
          ) -> tuple[list[dict], dict]:
    missing = sorted(set(cands) - {d["cand_id"] for d in decs})
    if missing:
        raise ValueError(f"{len(missing)} candidates have no screening decision yet (e.g. {missing[:3]})")
    by = {k: sorted(d["cand_id"] for d in decs if d["decision"] == k) for k in CODES}
    rng = random.Random(seed)
    n_ex = len(by["exclude"])
    k = min(n_ex, max(SHEET_EXCLUDE_MIN, math.ceil(SHEET_EXCLUDE_SHARE * n_ex)))
    sampled = sorted(rng.sample(by["exclude"], k))
    ids = by["include"] + by["maybe"] + sampled
    rng.shuffle(ids)
    rows = [{"row": n, "cand_id": cid, "title": cands[cid]["title"], "year": cands[cid]["year"],
             "venue": cands[cid]["venue"], "link": link(cands[cid]), "abstract": abstract_of(cid, abstracts),
             "my_decision": "", "my_reason": ""} for n, cid in enumerate(ids, 1)]
    man = {"date": now(), "seed": seed, "rows": len(rows), "includes": len(by["include"]),
           "maybes": len(by["maybe"]), "excludes_total": n_ex, "excludes_sampled": k,
           "sampled_excludes": sampled, "sheet_order": ids,
           "instructions": "my_decision: include or exclude for every row (if unsure, include; the full-text "
                           "stage decides). my_reason: optional, a reason code or a few words."}
    return rows, man


def read_sheet(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def import_sheet(path: Path, manifest: dict) -> list[dict]:
    rows = read_sheet(path)
    ids = [r["cand_id"] for r in rows]
    if sorted(ids) != sorted(manifest["sheet_order"]):
        raise ValueError("the sheet's candidates don't match check-sheet-manifest.json (rows added or removed?)")
    bad = [r["row"] for r in rows if (r.get("my_decision") or "").strip().lower() not in ("include", "exclude")]
    if bad:
        raise ValueError(f"{len(bad)} rows have no valid my_decision (include or exclude): rows {bad[:20]}")
    return [{"cand_id": r["cand_id"], "my_decision": r["my_decision"].strip().lower(),
             "my_reason": " ".join((r.get("my_reason") or "").split())} for r in sorted(rows, key=lambda r: r["cand_id"])]


# ----------------------------------------------------------------------------- included list (FR-9)

INC_COLS = ["cand_id", "doi", "arxiv", "eprint", "openalex", "title", "year", "venue", "primitive_type",
            "stage1_decision_by", "sources", "design_paper"]
STAGE_COLS = ["cand_id", "ai_decision", "ai_reason_code", "my_decision", "my_reason", "final", "final_reason",
              "stage1_decision_by"]


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return ((c - h) / d, (c + h) / d)


def my_code(reason: str) -> str:
    """The exclusion code Vijay's free-text reason starts with ("software-only: MCU only" -> "software-only"),
    so PRISMA groups exclusions by code; the full text stays in stage1.csv's my_reason."""
    code = (reason or "").split(":", 1)[0].strip().lower()
    return code if code in CODES["exclude"] else "vijay-check"


def included(cands: dict[str, dict], decs: list[dict], mine: list[dict], manifest: dict) -> tuple[list, list, dict]:
    ai = {d["cand_id"]: d for d in decs}
    me = {m["cand_id"]: m for m in mine}
    stage, inc = [], []
    for cid in sorted(cands):
        a = ai[cid]
        m = me.get(cid)
        if a["decision"] == "maybe" and not m:
            raise ValueError(f"{cid} is a maybe with no decision by Vijay")
        if a["decision"] == "include" and not m:
            raise ValueError(f"{cid} is an AI include missing from the check sheet")
        final = m["my_decision"] if m else a["decision"]
        by = "ai" if (not m or (a["decision"] == m["my_decision"])) else "vijay"
        if a["decision"] == "maybe":
            by = "vijay"
        reason = a["reason_code"] if by == "ai" else my_code(m["my_reason"])
        if final == "include":
            reason = "in-scope"
        stage.append({"cand_id": cid, "ai_decision": a["decision"], "ai_reason_code": a["reason_code"],
                      "my_decision": m["my_decision"] if m else "", "my_reason": m["my_reason"] if m else "",
                      "final": final, "final_reason": reason, "stage1_decision_by": by})
        if final == "include":
            inc.append({**cands[cid], "stage1_decision_by": by})
    samp = manifest["sampled_excludes"]
    flips = [c for c in samp if me[c]["my_decision"] == "include"]
    lo, hi = wilson(len(flips), len(samp))
    inc_ai = [c for c, a in ai.items() if a["decision"] == "include"]
    agree = {"excludes_sampled": len(samp), "excludes_vijay_would_include": len(flips),
             "miss_estimate": round(len(flips) / len(samp), 4) if samp else None,
             "miss_estimate_95ci_wilson": [max(0.0, round(lo, 4)), min(1.0, round(hi, 4))],
             "ai_includes": len(inc_ai),
             "ai_includes_vijay_excluded": sum(1 for c in inc_ai if me[c]["my_decision"] == "exclude"),
             "maybes_resolved_include": sum(1 for c, a in ai.items() if a["decision"] == "maybe" and me[c]["my_decision"] == "include"),
             "maybes_resolved_exclude": sum(1 for c, a in ai.items() if a["decision"] == "maybe" and me[c]["my_decision"] == "exclude"),
             "included": len(inc)}
    return inc, stage, agree


# ----------------------------------------------------------------------------- CLI

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="paperc.screen")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("model-check")
    ps = sub.add_parser("pilot-sample")
    ps.add_argument("--out", type=Path, default=SCREEN / "pilot-ids.txt")
    r = sub.add_parser("run")
    r.add_argument("--ids", type=Path, required=True, help="file with one cand_id per line, or 'all'")
    r.add_argument("--label", required=True)
    r.add_argument("--summary", type=Path)
    sub.add_parser("decisions")
    sub.add_parser("sheet")
    sub.add_parser("import")
    sub.add_parser("included")
    a = ap.parse_args(argv)
    key = os.environ.get("OPENROUTER_API_KEY")

    if a.cmd == "model-check":
        return model_check()
    cands = load_cands()
    if a.cmd == "pilot-sample":
        ids = pilot_sample(cands)
        a.out.write_text("\n".join(ids) + "\n")
        print(f"{len(ids)} pilot candidates ({sum(1 for i in ids if cands[i]['design_paper'])} design papers) -> {a.out}")
        return 0
    if a.cmd == "run":
        ids = sorted(cands) if str(a.ids) == "all" else [x.strip() for x in a.ids.read_text().split() if x.strip()]
        unknown = [i for i in ids if i not in cands]
        if unknown:
            print(f"unknown cand_ids: {unknown[:5]}", file=sys.stderr)
            return 2
        try:
            runner = Runner(a.label, OpenRouter(api_key=key))
            summary = runner.run(ids, cands)
        except (budget.CapError, StopRun) as e:
            print(budget.redact(f"STOPPED: {e}", key), file=sys.stderr)
            return 3
        if a.summary:
            a.summary.write_text(json.dumps(summary, indent=1) + "\n")
        print(budget.redact(json.dumps(summary, indent=1), key))
        return 3 if summary["stopped"] else 0
    if a.cmd == "decisions":
        decs = decisions()
        write_csv(SCREEN / "decisions.csv", decs, DEC_COLS)
        n = {k: sum(1 for d in decs if d["decision"] == k) for k in CODES}
        print(f"{len(decs)} decisions of {len(cands)} candidates: {n}; "
              f"{sum(1 for d in decs if d['flag'] == 'parse-error')} unparseable")
        return 0
    if a.cmd == "sheet":
        out = SCREEN / "check-sheet.csv"
        if out.exists() and any((r.get("my_decision") or "").strip() for r in read_sheet(out)):
            print(f"{out} already has decisions filled in; not overwritten", file=sys.stderr)
            return 2
        decs = list(csv.DictReader((SCREEN / "decisions.csv").open()))
        rows, man = sheet(cands, decs)
        write_csv(out, rows, SHEET_COLS)
        (SCREEN / "check-sheet-manifest.json").write_text(json.dumps(man, indent=1) + "\n")
        print(f"{len(rows)} rows ({man['includes']} includes, {man['maybes']} maybes, "
              f"{man['excludes_sampled']} of {man['excludes_total']} excludes, shuffled) -> {out}")
        return 0
    if a.cmd == "import":
        man = json.loads((SCREEN / "check-sheet-manifest.json").read_text())
        try:
            mine = import_sheet(SCREEN / "check-sheet.csv", man)
        except ValueError as e:
            print(f"NOT IMPORTED: {e}", file=sys.stderr)
            return 2
        write_csv(SCREEN / "check-decisions.csv", mine, ["cand_id", "my_decision", "my_reason"])
        print(f"{len(mine)} decisions -> screen/check-decisions.csv")
        return 0
    if a.cmd == "included":
        decs = list(csv.DictReader((SCREEN / "decisions.csv").open()))
        mine = list(csv.DictReader((SCREEN / "check-decisions.csv").open()))
        man = json.loads((SCREEN / "check-sheet-manifest.json").read_text())
        inc, stage, agree = included(cands, decs, mine, man)
        write_csv(SCREEN / "included.csv", inc, INC_COLS)
        write_csv(SCREEN / "stage1.csv", stage, STAGE_COLS)
        (SCREEN / "agreement.json").write_text(json.dumps(agree, indent=1) + "\n")
        print(json.dumps(agree, indent=1))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
