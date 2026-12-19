"""PRD-04 FR-2, FR-4 – FR-6b, FR-10 (edits F4 – F10): extraction, cross-check, rows, final list.

    python -m paperc.extract model-check                 net, no key: both pinned slugs, providers, list prices
    python -m paperc.extract pilot-sample                tool: the 10 pilot papers (edit F9)
    python -m paperc.extract estimate --ids FILE         tool: projected cost of extracting these papers
    python -m paperc.extract run --ids FILE --label L    net with the key: extraction calls (PAID)
    python -m paperc.extract cross --ids FILE --label L  net with the key: second-model calls (PAID)
    python -m paperc.extract resolve                     net, no key: match secondary rows' references (F5)
    python -m paperc.extract rows                        tool: extract/rows.jsonl and the rest, from the logs only

Extraction (FR-6): `prompts/extract.md`, temperature 0, `MODEL` pinned to the Anthropic provider with
no fallback (PRD-03 edit P11): after every call the run reads `/generation` and stops at the first
call not billed to Vijay's own key; every batch is checked against both budgets first; each call's
list-price cost goes into the shared `budget/ledger.jsonl`. Request bodies (they hold page text) go
to `extract/requests/` (git-ignored); `extract/calls.jsonl` names them by hash and keeps the reply.

Cross-check (FR-6b, edit F6): `prompts/crosscheck.md`, `CROSS_MODEL` pinned to one provider with no
fallback and `data_collection: deny`; paid from OpenRouter credit (the $30 cap; never the ledger).

`rows` (FR-10, AC-4) reads only committed logs (`extract/calls.jsonl`, `extract/resolve.jsonl`,
`screen/secondary-decisions.csv`) plus the git-ignored page texts and abstracts, so rerunning it
rebuilds `extract/rows.jsonl` byte for byte.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import random
import re
import sys
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from paperc import budget, checks, metrics, schema
from paperc.openrouter import ApiError, OpenRouter
from paperc.refs import norm, sim

ROOT = Path(__file__).resolve().parents[2]
PROMPT = ROOT / "prompts" / "extract.md"
CROSS_PROMPT = ROOT / "prompts" / "crosscheck.md"
INCLUDED = ROOT / "screen" / "included.csv"
FINAL = ROOT / "screen" / "included-final.csv"
FT_EXCL = ROOT / "screen" / "fulltext-exclusions.csv"
SEC_DECISIONS = ROOT / "screen" / "secondary-decisions.csv"
PRISMA = ROOT / "search" / "prisma.json"
SRC = ROOT / "sources"
SOURCES_CSV = SRC / "sources.csv"
TEXTINFO = SRC / "text-info.csv"
TEXT = SRC / "text"
ABSTRACTS = ROOT / "search" / "abstracts"
EX = ROOT / "extract"
CALLS = EX / "calls.jsonl"
REQUESTS = EX / "requests"
RESOLVE = EX / "resolve.jsonl"
MODEL_CHECK = EX / "model-check.json"
ROWS = EX / "rows.jsonl"

MODEL = "anthropic/claude-sonnet-5.5"        # Vijay, in chat, Dec 15 (amendment A3; FR-6 fallback; the pilot ran Opus 5.5)
PROVIDER_TAG = "anthropic"
CROSS_MODEL = "deepseek/deepseek-v4-pro-0813"  # edit F6: dated slug
CROSS_PROVIDER = "deepinfra/fp8"               # edit F6: one provider; confirmed at the pilot
TEMPERATURE = 0
MAX_TOKENS = 64000        # pilot (Dec 15): one reply was cut at 32,000; the endpoint allows 128,000
CROSS_MAX_TOKENS = 16000
MAX_PAGES = 60            # edit F9
MAX_INPUT_TOKENS = 150_000
CHARS_PER_TOKEN = 3.0     # conservative for layout text (worst case uses it)
BATCH = 20
WORKERS = 3
TRIES = 3
SEED = 20261214
PILOT_N = 10
DISAGREE = 0.01           # FR-6b: more than 1% apart

NUMERIC = sorted(checks.NUMERIC)
EXTRACTED = list(schema.EXTRACTED)
ID_FIELDS = ["cipher", "variant", "architecture", "platform", "device_or_node", "table_or_figure", "page"]


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256(s: bytes | str) -> str:
    return hashlib.sha256(s.encode() if isinstance(s, str) else s).hexdigest()


def read_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open() as f:
        return list(csv.DictReader(f))


def write_csv(path: Path, rows: list[dict], cols: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, lineterminator="\n", extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]


# ----------------------------------------------------------------------------- prompt and text

def load_prompt(path: Path) -> tuple[str, str, str]:
    text = path.read_text()
    m = re.search(r"^## System\s*\n(.*?)^## User\s*\n(.*)\Z", text, re.S | re.M)
    if not m:
        raise ValueError(f"{path}: no '## System' and '## User' parts")
    return m.group(1).strip(), m.group(2).strip(), sha256(text)


def fill(template: str, vals: dict) -> str:
    out = template
    for k, v in vals.items():
        out = out.replace("{" + k + "}", str(v))
    return out


def pages(pid: str, text_dir: Path = TEXT) -> dict[int, str]:
    d = text_dir / pid
    if not d.exists():
        return {}
    return {int(p.stem): p.read_text() for p in d.glob("*.txt") if p.stem.isdigit()}


RESULT_WORDS = re.compile(r"\b(table|GE|gate equivalents?|LUTs?|slices?|MHz|Mbps|Gbps|throughput|latency|"
                          r"area|power|energy|FPGA|ASIC)\b", re.I)


def select_pages(pg: dict[int, str]) -> tuple[list[int], str]:
    """Edit F9: every page up to MAX_PAGES / MAX_INPUT_TOKENS; else the first 2 plus the pages with
    tables or results, in page order, until the token budget is used."""
    order = sorted(pg)
    est = sum(len(squeeze(pg[i])) for i in order) / CHARS_PER_TOKEN
    if len(order) <= MAX_PAGES and est <= MAX_INPUT_TOKENS:
        return order, "all"
    keep, used = [], 0.0
    scored = order[:2] + [i for i in order[2:] if len(RESULT_WORDS.findall(pg[i])) >= 3]
    for i in scored:
        t = len(squeeze(pg[i])) / CHARS_PER_TOKEN
        if used + t > MAX_INPUT_TOKENS:
            break
        keep.append(i)
        used += t
    return sorted(set(keep)), f"first 2 + result pages ({len(keep)} of {len(order)})"


def squeeze(t: str) -> str:
    """Runs of 4+ spaces to 3 (columns stay apart; fewer tokens). Quotes are checked whitespace-normalized."""
    return re.sub(r" {4,}", "   ", t).rstrip()


def render(pg: dict[int, str], sel: list[int]) -> str:
    return "\n\n".join(f"=== Page {i} ===\n{squeeze(pg[i])}" for i in sel)


def abstract_of(pid: str, d: Path = ABSTRACTS) -> str:
    p = d / f"{pid}.txt"
    return p.read_text().strip() if p.exists() else ""


# ----------------------------------------------------------------------------- model check

def model_check(client: OpenRouter | None = None, out: Path = MODEL_CHECK) -> int:
    client = client or OpenRouter()
    res = {"date": now(), "models": {}}
    ok = True
    for slug, tag in ((MODEL, PROVIDER_TAG), (CROSS_MODEL, CROSS_PROVIDER)):
        r = {"provider_tag": tag}
        try:
            eps = client.endpoints(slug)["data"]["endpoints"]
            ep = next((e for e in eps if e.get("tag") == tag), None)
            r["endpoints"] = [{k: e.get(k) for k in ("provider_name", "tag", "pricing", "context_length",
                                                      "max_completion_tokens", "quantization")} for e in eps]
            if ep is None:
                r.update(ok=False, error=f"no endpoint with tag {tag}")
            else:
                pr = ep["pricing"]
                r.update(ok=True, provider_name=ep.get("provider_name"), price_prompt=float(pr["prompt"]),
                         price_completion=float(pr["completion"]), max_completion_tokens=ep.get("max_completion_tokens"))
        except (ApiError, KeyError, TypeError, ValueError) as e:
            r.update(ok=False, error=f"{type(e).__name__}: {e}")
        ok &= r["ok"]
        res["models"][slug] = r
        print(("OK" if r["ok"] else "FAIL") + f": {slug} " + (f"via {r['provider_name']}, ${r['price_prompt'] * 1e6:.3f}/M in, "
              f"${r['price_completion'] * 1e6:.3f}/M out" if r["ok"] else r["error"]))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, indent=1) + "\n")
    return 0 if ok else 1


def prices(slug: str, path: Path = MODEL_CHECK) -> tuple[float, float]:
    r = json.loads(path.read_text())["models"][slug]
    if not r.get("ok"):
        raise SystemExit(f"{path}: {slug} not usable ({r.get('error')}); run `make extract-model-check`")
    return r["price_prompt"], r["price_completion"]


# ----------------------------------------------------------------------------- work list

def sources_by_id() -> dict[str, dict]:
    return {s["paper_id"]: s for s in read_csv(SOURCES_CSV)}


def text_layer() -> dict[str, str]:
    return {r["paper_id"]: r["text_layer"] for r in read_csv(TEXTINFO)}


def job(p: dict, src: dict | None, layer: dict[str, str], text_dir: Path = TEXT) -> dict | None:
    """What to send for one paper: full text, abstract only (FR-2c), or nothing."""
    pid = p["cand_id"]
    if src and src["access"] == "open" and layer.get(pid) in ("yes", "partial"):
        pg = pages(pid, text_dir)
        sel, how = select_pages(pg)
        kind = "thesis" if src.get("version") == "thesis" else f"full text ({src.get('version')})"
        return {"paper_id": pid, "mode": "fulltext", "source_kind": kind, "text": render(pg, sel),
                "pages_sent": sel, "selection": how}
    ab = abstract_of(pid)
    if ab:
        why = "no-text-layer" if (src and src["access"] == "open") else "no free copy"
        return {"paper_id": pid, "mode": "abstract", "source_kind": f"abstract only ({why})",
                "text": f"=== Abstract ===\n{ab}", "pages_sent": [], "selection": why}
    return None


def worst_case(chars: int, p_in: float, p_out: float, max_out: int) -> float:
    return chars / CHARS_PER_TOKEN * p_in + max_out * p_out


# ----------------------------------------------------------------------------- parsing

def parse_json(content: str) -> tuple[dict | None, str | None]:
    s = (content or "").strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", s, re.S)
    if m:
        s = m.group(1).strip()
    if not s.startswith("{"):
        i = s.find("{")
        if i < 0:
            return None, "no JSON object"
        s = s[i:]
    try:
        obj, _ = json.JSONDecoder().raw_decode(s)
    except ValueError as e:
        return None, f"bad JSON: {e}"
    if not isinstance(obj, dict):
        return None, "not an object"
    return obj, None


def parse_extract(content: str) -> tuple[dict | None, str | None]:
    obj, err = parse_json(content)
    if err:
        return None, err
    if not isinstance(obj.get("rows"), list):
        return None, "no rows list"
    if any(not isinstance(r, dict) for r in obj["rows"]):
        return None, "a row is not an object"
    fd = obj.get("fulltext_decision")
    if fd is not None and (not isinstance(fd, dict) or fd.get("decision") not in ("include", "exclude")):
        return None, "bad fulltext_decision"
    return obj, None


def parse_cross(content: str) -> tuple[dict | None, str | None]:
    obj, err = parse_json(content)
    if err:
        return None, err
    if not isinstance(obj.get("rows"), dict):
        return None, "no rows object"
    return obj, None


# ----------------------------------------------------------------------------- calls

class StopRun(RuntimeError):
    pass


class Caller:
    """One model-calling run. `own_key=True` (Claude) enforces PRD-03 edit P11 and writes the ledger."""

    def __init__(self, label: str, client: OpenRouter, *, model: str, provider: dict, own_key: bool,
                 kind: str, max_tokens: int, calls: Path = CALLS, requests: Path = REQUESTS,
                 ledger: Path = budget.LEDGER, model_check_file: Path = MODEL_CHECK, workers: int = WORKERS,
                 generation_wait: float = 1.0, gen_tries: int = 20, gen_max_delay: float = 15,
                 anthropic_cap: float = budget.ANTHROPIC_CAP_USD):
        self.label, self.client, self.model, self.provider, self.own_key = label, client, model, provider, own_key
        self.kind, self.max_tokens, self.calls, self.requests, self.ledger = kind, max_tokens, calls, requests, ledger
        self.p_in, self.p_out = prices(model, model_check_file)
        self.workers, self.generation_wait = workers, generation_wait
        self.gen_tries, self.gen_max_delay = gen_tries, gen_max_delay
        self.budget_log = ledger.parent / "checks.jsonl"
        self.anthropic_cap = anthropic_cap
        self.lock = threading.Lock()
        self.stop: str | None = None

    def log(self, e: dict) -> None:
        with self.lock:
            self.calls.parent.mkdir(parents=True, exist_ok=True)
            with self.calls.open("a") as f:
                f.write(json.dumps(e, sort_keys=True) + "\n")

    def generation(self, gid: str) -> dict:
        delay = self.generation_wait
        for _ in range(self.gen_tries):
            try:
                return self.client.generation(gid)["data"]
            except ApiError as e:
                if e.status not in (404, None) and not e.retryable:
                    raise
            time.sleep(delay)
            delay = min(delay * 2, self.gen_max_delay)
        raise StopRun(f"no /generation record for {gid}: can't confirm the call's billing")

    def body(self, system: str, user: str) -> dict:
        return {"model": self.model, "temperature": TEMPERATURE, "max_tokens": self.max_tokens, "stream": True,
                "provider": self.provider, "usage": {"include": True},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}

    def one(self, pid: str, system: str, user: str, meta: dict, parse) -> None:
        if self.stop:
            return
        body = self.body(system, user)
        raw = json.dumps(body, sort_keys=True)
        rsha = sha256(raw)
        self.requests.mkdir(parents=True, exist_ok=True)
        (self.requests / f"{pid}-{self.kind}-{rsha[:12]}.json").write_text(raw)
        e = {"kind": self.kind, "paper_id": pid, "label": self.label, "date": now(), "model_requested": self.model,
             "provider_requested": self.provider, "request_sha256": rsha, "temperature": TEMPERATURE,
             "max_tokens": self.max_tokens, **meta}
        res, errors = None, []
        for attempt in range(TRIES):
            try:
                res = self.client.chat_stream(body, stall_timeout=300, total_timeout=1800,
                                              should_stop=lambda: bool(self.stop))
                break
            except ApiError as err:
                errors.append(f"{err.status}: {str(err)[:200]}")
                if err.fatal or err.status == -1 or not err.retryable:
                    e["error"] = errors
                    self.log(e)
                    if err.fatal:
                        self.stop = f"fatal API error {err.status} (key, credit or permission)"
                    return
                time.sleep(err.retry_after or 2 ** (attempt + 2))
        if res is None:
            e["error"] = errors
            self.log(e)
            return
        r = res.response
        content = r["choices"][0]["message"]["content"]
        usage = r.get("usage") or {}
        e.update(response_id=r.get("id"), model=r.get("model"), provider=r.get("provider"),
                 finish_reason=r["choices"][0]["finish_reason"], content=content, usage=usage,
                 latency_s=round(res.latency_s, 3), errors_before=errors)
        try:
            g = self.generation(r.get("id"))
        except (StopRun, ApiError) as err:
            e["generation_error"] = str(err)
            self.log(e)
            self.stop = str(err)
            return
        gen = {k: g.get(k) for k in ("is_byok", "provider_name", "total_cost", "upstream_inference_cost",
                                     "native_tokens_prompt", "native_tokens_completion", "model")}
        e["generation"] = gen
        pt = gen.get("native_tokens_prompt") or usage.get("prompt_tokens") or 0
        ct = gen.get("native_tokens_completion") or usage.get("completion_tokens") or 0
        e["list_cost_usd"] = round(pt * self.p_in + ct * self.p_out, 8)
        parsed, perr = parse(content)
        e.update(parsed=parsed, parse_error=perr)
        self.log(e)
        if self.own_key:
            with self.lock:
                budget.ledger_append({"date": e["date"], "prd": "PRD-04", "label": self.label, "cand_id": pid,
                                      "model": self.model, "generation_id": r.get("id"), "is_byok": gen.get("is_byok"),
                                      "prompt_tokens": pt, "completion_tokens": ct, "price_prompt": self.p_in,
                                      "price_completion": self.p_out, "list_cost_usd": e["list_cost_usd"],
                                      "upstream_inference_cost": gen.get("upstream_inference_cost"),
                                      "openrouter_cost_usd": usage.get("cost", gen.get("total_cost"))}, self.ledger)
            if gen.get("is_byok") is not True:
                self.stop = (f"call {r.get('id')} for {pid} was not billed to Vijay's own key "
                             f"(is_byok={gen.get('is_byok')!r}); run stopped (PRD-03 edit P11)")

    def run(self, items: list[tuple[str, str, str, dict]], parse) -> dict:
        """items: (paper_id, system, user, meta). Budget check per batch, before any call."""
        checks_ = []
        for b in range(0, len(items), BATCH):
            if self.stop:
                break
            chunk = items[b:b + BATCH]
            per = [worst_case(len(s) + len(u), self.p_in, self.p_out, self.max_tokens) for _, s, u, _ in chunk]
            if self.own_key:
                wa = sum(per)
                wo = budget.BYOK_FEE_RATE * wa + sum(sorted(per)[-self.workers:])
            else:
                wa, wo = 0.0, sum(per)
            d = budget.check_two(wa, wo, label=f"{self.label}-b{b // BATCH + 1:03d}", client=self.client,
                                 ledger=self.ledger, log=self.budget_log, anthropic_cap=self.anthropic_cap)
            checks_.append({"batch": b // BATCH + 1, "n": len(chunk), "worst_anthropic": round(wa, 4),
                            "worst_openrouter": round(wo, 4), "anthropic_remaining": d.anthropic_remaining_usd,
                            "openrouter_remaining": d.openrouter_remaining_usd})
            print(f"batch {b // BATCH + 1}: {len(chunk)} calls, worst ${wa:.2f} Anthropic / ${wo:.2f} OpenRouter; "
                  "allowed", flush=True)
            with ThreadPoolExecutor(self.workers) as ex:
                list(ex.map(lambda it: self.one(it[0], it[1], it[2], it[3], parse), chunk))
        return {"label": self.label, "kind": self.kind, "calls_planned": len(items), "batches": checks_,
                "stopped": self.stop}


def latest(calls: Path, kind: str, prompt_sha: str) -> dict[str, dict]:
    """The latest parsed call per paper under the current prompt."""
    out = {}
    for e in read_jsonl(calls):
        if e.get("kind") == kind and e.get("prompt_sha256") == prompt_sha and e.get("parsed") is not None:
            out[e["paper_id"]] = e
    return out


def extract_items(ids: list[str], papers: dict[str, dict], calls: Path = CALLS,
                  text_dir: Path = TEXT, redo: set[str] = frozenset(), label: str | None = None) -> tuple[list, list]:
    """`redo` (PRD-04 amendment A7): papers to extract again although done, because their stored copy
    was replaced; a paper whose latest call already carries `label` is not redone again."""
    system, template, psha = load_prompt(PROMPT)
    done = latest(calls, "extract", psha)
    srcs, layer = sources_by_id(), text_layer()
    items, skipped = [], []
    for pid in ids:
        j = job(papers[pid], srcs.get(pid), layer, text_dir)
        # Done unless a paper extracted from its abstract has since got full text (a later free copy)
        again = pid in redo and done.get(pid, {}).get("label") != label
        if pid in done and not again and not (j and j["mode"] == "fulltext" and done[pid].get("mode") == "abstract"):
            skipped.append((pid, "done"))
            continue
        if j is None:
            skipped.append((pid, "no text and no abstract"))
            continue
        p = papers[pid]
        user = fill(template, {"paper_id": pid, "title": p["title"], "year": p["year"], "venue": p["venue"] or "unknown",
                               "source_kind": j["source_kind"], "text": j["text"]})
        items.append((pid, system, user, {"prompt_sha256": psha, "mode": j["mode"], "pages_sent": j["pages_sent"],
                                          "selection": j["selection"]}))
    return items, skipped


def cross_items(ids: list[str], papers: dict[str, dict], calls: Path = CALLS, text_dir: Path = TEXT,
                redo: set[str] = frozenset(), label: str | None = None) -> list:
    system, template, csha = load_prompt(CROSS_PROMPT)
    _, _, psha = load_prompt(PROMPT)
    ext = latest(calls, "extract", psha)
    crossed = latest(calls, "cross", csha)
    done = {p for p, e in crossed.items() if not (p in redo and e.get("label") != label)}
    items = []
    for pid in ids:
        e = ext.get(pid)
        if pid in done or not e or e.get("mode") != "fulltext":
            continue
        rows = paper_rows(pid, e)
        if not rows:
            continue
        pg = pages(pid, text_dir)
        listing = "\n".join(json.dumps({"row_id": r["row_id"], "label": r.get("_label"),
                                         **{k: r.get(k) for k in ID_FIELDS}}, sort_keys=True)
                            for r in rows)
        user = fill(template, {"paper_id": pid, "title": papers[pid]["title"], "rows": listing,
                               "text": render(pg, e["pages_sent"])})
        items.append((pid, system, user, {"prompt_sha256": csha, "extract_response_id": e.get("response_id")}))
    return items


# ----------------------------------------------------------------------------- rows from a call

def paper_rows(pid: str, call: dict) -> list[dict]:
    """The rows of one extraction call, with IDs, nulls filled, before checks. Deterministic."""
    parsed = call.get("parsed") or {}
    fd = parsed.get("fulltext_decision")
    if call.get("mode") == "fulltext" and fd and fd.get("decision") == "exclude":
        return []
    out = []
    for i, raw in enumerate(parsed.get("rows") or [], 1):
        r = dict(raw)
        cites = r.pop("cites", None)
        label = r.pop("label", None)   # A3: identifies the row for the cross-check; not stored
        row = {k: None for k in EXTRACTED}
        row.update({"table_or_figure": None, "page": None, "provenance": {}, "provenance_type": "primary",
                    "secondary_of": None, "quoted_in": None})
        row.update(r)
        row["row_id"] = f"{pid}-r{i:02d}"
        row["paper_id"] = pid
        if call.get("mode") == "abstract":   # amendment A2: abstract quotes have no page
            if isinstance(row.get("provenance"), dict):
                row["provenance"] = {k: ({"quote": v.get("quote"), "page": None, "from": "abstract"}
                                         if isinstance(v, dict) else v) for k, v in row["provenance"].items()}
        row["_label"] = label
        if row.get("provenance_type") == "secondary":
            row["quoted_in"] = pid
            row["_cites"] = cites
        out.append(row)
    return out


def ref_key(cites) -> str | None:
    if not isinstance(cites, dict):
        return None
    ref = cites.get("reference") or {}
    q = ref.get("quote") if isinstance(ref, dict) else None
    return sha256(norm(q))[:16] if q else None


# ----------------------------------------------------------------------------- secondary (FR-2, F5)

DOI_RE = re.compile(r"10\.\d{4,9}/[^\s\"<>,;]+", re.I)


MATCHER = 4   # bump to redo cached matches (v2, Dec 15: best score, near-ties left unmatched, title search;
              # v3: line-break hyphens joined; v4: several candidate titles per reference)


def ref_titles(ref: str) -> list[str]:
    """Candidate titles inside a reference entry, most likely first: the quoted part; the text after a
    "(YYYY)"; then each '. '-separated segment after the first (the authors) that isn't a venue line.
    A line-break hyphen ("implemen- tation") is joined first."""
    ref = re.sub(r"(\w)-\s+([a-z])", r"\1\2", ref or "")
    out = []
    m = re.search(r"[\u201c\"](.{15,300}?)[,.]?[\u201d\"]", ref)
    if m:
        out.append(m.group(1).strip())
    body = re.sub(r"^\s*\[\d+\]\s*", "", ref)
    y = re.search(r"\((?:19|20)\d\d[a-z]?\)\s*(.+?)(?:\.\s|$)", body)
    if y:
        out.append(y.group(1).strip())
    segs = [s.strip() for s in re.split(r"\.\s+", body) if s.strip()]
    for s in segs[1:]:
        if len(s) >= 15 and not re.match(r"(?i)(in[:\s]|proc|vol|pp\.|pages|journal|ieee|acm|springer|lecture)", s):
            out.append(s)
    return list(dict.fromkeys(out))


def ref_title(ref: str) -> str | None:
    t = ref_titles(ref)
    return t[0] if t else None


def match_reference(ref: str, papers: list[dict]) -> tuple[str | None, str]:
    """Edit F5: DOI in the reference; else the included titles contained in the reference (the longest);
    else the best title at least 0.9 similar to the reference's own title. A near-tie between two
    included papers (within 0.03) is left unmatched as `ambiguous`."""
    m = DOI_RE.search(ref or "")
    if m:
        d = m.group(0).rstrip(".").lower()
        for p in papers:
            if p["doi"] and p["doi"].lower() == d:
                return p["cand_id"], "doi"
    r = checks.loose(ref).lower()
    inside = [p for p in papers if len(checks.loose(p["title"])) >= 20 and checks.loose(p["title"]).lower() in r]
    if inside:
        inside.sort(key=lambda p: -len(checks.loose(p["title"])))
        if len(inside) > 1 and len(checks.loose(inside[1]["title"])) == len(checks.loose(inside[0]["title"])):
            return None, "ambiguous"
        return inside[0]["cand_id"], "title in reference"
    rts = ref_titles(ref)
    if not rts:
        return None, "unmatched"
    best: dict[str, float] = {}
    for rt in rts:
        for p in papers:
            best[p["cand_id"]] = max(best.get(p["cand_id"], 0.0), sim(rt, p["title"]))
    scored = sorted(((v, k) for k, v in best.items()), reverse=True)
    if scored and scored[0][0] >= 0.9:
        if len(scored) > 1 and scored[0][0] - scored[1][0] < 0.03:
            return None, "ambiguous"
        return scored[0][1], "title similarity >= 0.9"
    return None, "unmatched"


def resolve_all(calls: Path, papers: list[dict], out: Path = RESOLVE, lookup=None) -> dict:
    """Net: every secondary row's reference matched once (cached by its hash in extract/resolve.jsonl).
    `lookup(ref) -> (openalex_id, doi, title, year) | None` is the OpenAlex search for unmatched ones."""
    _, _, psha = load_prompt(PROMPT)
    have = {e["ref_key"] for e in read_jsonl(out) if e.get("matcher") == MATCHER}
    n = Counter()
    for pid, call in sorted(latest(calls, "extract", psha).items()):
        for r in paper_rows(pid, call):
            if r.get("provenance_type") != "secondary":
                continue
            k = ref_key(r.get("_cites"))
            if not k or k in have:
                continue
            ref = r["_cites"]["reference"]["quote"]
            mid, how = match_reference(ref, papers)
            rec = {"ref_key": k, "reference": ref, "date": now(), "paper_id": mid, "how": how, "matcher": MATCHER}
            if mid is None and how != "ambiguous" and lookup is not None:
                hit = lookup(ref)
                if hit:
                    rec.update(openalex=hit[0], doi=hit[1], title=hit[2], year=hit[3], how="openalex search")
            with out.open("a") as f:
                f.write(json.dumps(rec, sort_keys=True) + "\n")
            have.add(k)
            n[rec["how"]] += 1
    return dict(n)


def openalex_lookup(ref: str):
    """The OpenAlex work whose title is at least 0.9 similar to the reference's own title (net mode,
    OPENALEX_API_KEY only)."""
    from paperc import net
    best = None
    for rt in ref_titles(ref)[:3]:
        q = re.sub(r"[^\w\s-]", " ", rt)[:250]
        r = net.get("https://api.openalex.org/works", params={"filter": f"title.search:{q}", "per-page": 5,
                                                              "select": "id,doi,title,publication_year"})
        for w in (r.json() if r else {}).get("results", []):
            s = sim(w.get("title") or "", rt)
            if s >= 0.9 and (best is None or s > best[0]):
                best = (s, w)
        if best:
            break
    if not best:
        return None
    w = best[1]
    return (w["id"].rsplit("/", 1)[-1], (w.get("doi") or "").replace("https://doi.org/", "") or None,
            w.get("title"), w.get("publication_year"))


def new_cand_id(rec: dict) -> str:
    key = f"doi:{rec['doi'].lower()}" if rec.get("doi") else f"oa:{rec['openalex']}"
    return "c" + hashlib.sha1(key.encode()).hexdigest()[:8]


# ----------------------------------------------------------------------------- cross-check (FR-6b)

def disagreements(row: dict, other: dict | None) -> list[dict]:
    """Edit F6: per numeric field, >1% apart or one null and the other not."""
    if other is None:
        return []
    if other.get("not_found"):
        return [{"field": "*", "first": "row", "second": "not found"}]
    out = []
    for f in NUMERIC:
        a, b = row.get(f), other.get(f)
        a = None if isinstance(a, bool) else a
        b = b if isinstance(b, (int, float)) and not isinstance(b, bool) else None
        if a is None and b is None:
            continue
        if a is None or b is None or abs(a - b) > DISAGREE * max(abs(a), abs(b)):
            out.append({"field": f, "first": a, "second": b})
    return out


# ----------------------------------------------------------------------------- duplicates (F10)

def completeness(r: dict) -> int:
    return sum(r.get(k) is not None for k in EXTRACTED)


def dup_key(r: dict):
    nums = tuple((f, r[f]) for f in NUMERIC if r.get(f) is not None)
    if not nums:
        return None
    where = (r.get("device_or_node") or "").lower().replace(" ", "")
    return (r.get("cipher") or "").lower(), r.get("variant"), r.get("platform"), where, nums


def mark_duplicates(rows: list[dict]) -> int:
    """Edit F10: same cipher, variant, platform, device or node and every filled number equal, in
    different papers: keep both; the more complete row lists the others' papers in `duplicates`, the
    others are flagged `duplicate`."""
    groups = defaultdict(list)
    for r in rows:
        k = dup_key(r)
        if k:
            groups[k].append(r)
    n = 0
    for g in groups.values():
        if len({r["paper_id"] for r in g} | {r.get("quoted_in") for r in g if r.get("quoted_in")}) < 2:
            continue
        g.sort(key=lambda r: (r["provenance_type"] != "primary", -completeness(r), r["row_id"]))
        keep = g[0]
        others = [r for r in g[1:] if (r.get("quoted_in") or r["paper_id"]) != (keep.get("quoted_in") or keep["paper_id"])]
        if not others:
            continue
        keep["duplicates"] = sorted({(r.get("quoted_in") or r["paper_id"]) for r in others})
        for r in others:
            r["_extra_flags"] = r.get("_extra_flags", []) + ["duplicate"]
            n += 1
    return n


# ----------------------------------------------------------------------------- build (tool)

def same_impl(sec: dict, prim: dict) -> bool:
    if (sec.get("cipher") or "").lower() != (prim.get("cipher") or "").lower():
        return False
    if sec.get("platform") != prim.get("platform") or sec.get("variant") != prim.get("variant"):
        return False
    a = (sec.get("device_or_node") or "").lower().replace(" ", "")
    b = (prim.get("device_or_node") or "").lower().replace(" ", "")
    if a and b and a != b:
        return False
    if sec.get("architecture") and prim.get("architecture") and sec["architecture"] != prim["architecture"]:
        return False
    return True


def agree(sec: dict, prim: dict) -> tuple[int, int]:
    """(fields compared, fields equal within 1%) over numeric fields both give."""
    n = k = 0
    for f in NUMERIC:
        a, b = sec.get(f), prim.get(f)
        if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
            n += 1
            k += abs(a - b) <= DISAGREE * max(abs(a), abs(b))
    return n, k


def build(papers: list[dict], calls: Path = CALLS, resolve: Path = RESOLVE, sec_decisions: Path = SEC_DECISIONS,
          srcs: dict[str, dict] | None = None, text_dir: Path = TEXT, abstracts: Path = ABSTRACTS) -> dict:
    """Everything `make extract-rows` writes, as data. Pure given its inputs (AC-4)."""
    _, _, psha = load_prompt(PROMPT)
    _, _, csha = load_prompt(CROSS_PROMPT)
    ext = latest(calls, "extract", psha)
    cross = latest(calls, "cross", csha)
    res = {e["ref_key"]: e for e in read_jsonl(resolve) if e.get("matcher") == MATCHER}
    secdec = {r["paper_id"]: r for r in read_csv(sec_decisions)}
    one_round = {k for k, r in secdec.items() if r.get("final") == "include"}   # F5: not chased further
    srcs = srcs if srcs is not None else sources_by_id()
    pids = {p["cand_id"] for p in papers}
    v = schema.validator()

    decisions, rows, pending, dropped, crossrecs = {}, [], [], Counter(), []
    for pid in sorted(ext):
        call = ext[pid]
        fd = (call.get("parsed") or {}).get("fulltext_decision")
        decisions[pid] = {"mode": call.get("mode"), **(fd or {})}
        prs = paper_rows(pid, call)
        other = ((cross.get(pid) or {}).get("parsed") or {}).get("rows") or {}
        for r in prs:
            flags = []
            if call.get("mode") == "abstract":
                flags.append("abstract-only")
            if r["provenance_type"] == "secondary" and pid in one_round:
                dropped["one round only (cited in a secondary-citation paper)"] += 1
                continue
            if r["provenance_type"] == "secondary":
                flags.append("secondary")
                ref = ((r.get("_cites") or {}).get("reference") or {}) if isinstance(r.get("_cites"), dict) else {}
                rp = ref.get("page") if isinstance(ref, dict) else None
                rt = checks.page_text(pid, rp, str(text_dir)) if isinstance(rp, int) else None
                if not (rt and checks.on_text(ref.get("quote") or "", rt)):
                    flags.append("quote-fail:reference:" + ("no-page-text" if not rt else "quote-not-in-text"))
                if ref_key(r.get("_cites")) is None:
                    dropped["no cited reference given"] += 1
                    continue
                rec = res.get(ref_key(r.get("_cites")))
                if rec is None:
                    pending.append({"row_id": r["row_id"], "why": "reference not resolved yet (make extract-resolve)"})
                    continue
                target = rec.get("paper_id")
                if target is None and rec.get("openalex"):
                    cid = new_cand_id(rec)
                    d = secdec.get(cid)
                    if d is None:
                        pending.append({"row_id": r["row_id"], "why": f"new paper {cid} not screened yet"})
                        continue
                    if d.get("final") != "include":
                        dropped["cited paper excluded at screening"] += 1
                        continue
                    target = cid
                if target is None:
                    dropped["reference unmatched"] += 1
                    continue
                if target == pid:
                    dropped["cites the paper itself"] += 1
                    continue
                r["secondary_of"] = target
                r["paper_id"] = target
            if call.get("mode") == "fulltext" and pid in cross:
                ds = disagreements(r, other.get(r["row_id"]))
                if ds:
                    flags.append("model-disagreement")
                    crossrecs.append({"row_id": r["row_id"], "disagreements": ds})
            r["_extra_flags"] = flags
            rows.append(r)

    # FR-2: a primary value replaces a secondary one; secondary rows stay only for originals with no free copy
    prim_by = defaultdict(list)
    for r in rows:
        if r["provenance_type"] == "primary":
            prim_by[r["paper_id"]].append(r)
    pairs, kept = [], []
    for r in rows:
        if r["provenance_type"] == "secondary":
            orig = r["secondary_of"]
            if (decisions.get(orig) or {}).get("decision") == "exclude":
                dropped["cited paper excluded at full text"] += 1
                continue
            has_copy = (srcs.get(orig) or {}).get("access") == "open" and orig in ext
            match = next((p for p in prim_by.get(orig, []) if same_impl(r, p)), None)
            if match:
                n, k = agree(r, match)
                pairs.append({"secondary_row": r["row_id"], "primary_row": match["row_id"], "fields": n, "agree": k})
            if has_copy:
                continue
        kept.append(r)
    ndup = mark_duplicates(kept)

    final_rows = []
    for r in kept:
        extra = r.pop("_extra_flags", [])
        r.pop("_cites", None)
        r.pop("_label", None)
        final_rows.append(checks.apply(r, extra, v, text_dir, abstracts))
    final_rows.sort(key=lambda r: r["row_id"])
    return {"rows": final_rows, "decisions": decisions, "pending": pending, "dropped": dict(dropped),
            "pairs": pairs, "cross": crossrecs, "duplicates": ndup, "secondary_targets":
            sorted({r["paper_id"] for r in final_rows if r["provenance_type"] == "secondary"} - pids)}


def dumps_rows(rows: list[dict]) -> str:
    return "".join(json.dumps(r, sort_keys=True, ensure_ascii=False) + "\n" for r in rows)


def final_list(papers: list[dict], decisions: dict, rows: list[dict], sec_new: list[dict]) -> tuple[list, list]:
    """FR-4 (edit F8): included-final.csv and the full-text exclusions."""
    types = defaultdict(set)
    for r in rows:
        types[r["paper_id"]].add(r["primitive_type"])
    excl, final = [], []
    for p in papers:
        d = decisions.get(p["cand_id"]) or {}
        if d.get("mode") == "fulltext" and d.get("decision") == "exclude":
            excl.append({"paper_id": p["cand_id"], "title": p["title"], "year": p["year"],
                         "reason_code": d.get("reason_code"), "reason_text": d.get("reason_text")})
            continue
        q = dict(p)
        q["source"] = "search" if "snowball" not in (p.get("sources") or "") else "snowball"
        if p.get("design_paper"):
            q["source"] = "design-paper"
        if q["primitive_type"] == "unknown" and types.get(p["cand_id"]):
            t = types[p["cand_id"]] - {None}
            q["primitive_type"] = "both" if len(t) > 1 else (next(iter(t)) if t else "unknown")
        final.append(q)
    for s in sec_new:
        final.append({**s, "source": "secondary-citation"})
    return final, excl


FINAL_COLS = ["cand_id", "doi", "arxiv", "eprint", "openalex", "title", "year", "venue", "primitive_type",
              "stage1_decision_by", "sources", "design_paper", "source", "access"]


def summary_md(b: dict, final: list, excl: list) -> str:
    rows = b["rows"]
    st = Counter(r["status"] for r in rows)
    fl = Counter(f.split(":")[0] if f.startswith("quote-fail:") else f for r in rows for f in r["flags"])
    ci = Counter((r["primitive_type"], (r.get("cipher") or "?")) for r in rows)
    lines = ["# Extraction summary (PRD-04 FR-10)", "",
             f"Generated by `make extract-rows` from `extract/calls.jsonl`. {len(rows)} rows from "
             f"{len({r.get('quoted_in') or r['paper_id'] for r in rows})} papers; {len(final)} papers in "
             f"`screen/included-final.csv`; {len(excl)} excluded at full text.", "",
             "## Rows per status", "", "| status | rows |", "|---|---:|"]
    lines += [f"| {k} | {v} |" for k, v in sorted(st.items())]
    lines += ["", "## Rows per flag", "", "| flag | rows |", "|---|---:|"]
    lines += [f"| {k} | {v} |" for k, v in sorted(fl.items())] or ["| (none) | 0 |"]
    lines += ["", "## Rows per cipher", "", "| type | cipher | rows |", "|---|---|---:|"]
    lines += [f"| {t} | {c} | {n} |" for (t, c), n in sorted(ci.items())]
    lines += ["", "## Secondary rows (FR-2)", "",
              f"- dropped: {sum(b['dropped'].values())} " + (f"({', '.join(f'{k}: {v}' for k, v in sorted(b['dropped'].items()))})" if b["dropped"] else ""),
              f"- pending (reference not resolved, or new paper not screened): {len(b['pending'])}",
              f"- secondary/primary pairs compared: {len(b['pairs'])}; fields agreeing within 1%: "
              f"{sum(p['agree'] for p in b['pairs'])} of {sum(p['fields'] for p in b['pairs'])}",
              f"- rows flagged `duplicate` (edit F10): {b['duplicates']}", "",
              "## Cross-check (FR-6b)", "",
              f"- rows with a `model-disagreement`: {len(b['cross'])}"]
    per = Counter(d["field"] for c in b["cross"] for d in c["disagreements"])
    lines += [f"  - {k}: {v}" for k, v in sorted(per.items())]
    return "\n".join(lines) + "\n"


def update_prisma(final: list, excl: list, srcs: dict[str, dict], path: Path = PRISMA) -> dict:
    """FR-4, edit F8: the full-text stage of the PRISMA counts."""
    p = json.loads(path.read_text())
    # the final list's own access (secondary-only is set there, after extraction), else the fetch result
    acc = Counter(x.get("access") or (srcs.get(x["cand_id"]) or {}).get("access", "none")
                  for x in final if x["source"] != "secondary-citation")
    retrieved = acc["open"] + sum(1 for x in excl)
    p["full_text"] = {
        "sought_for_retrieval": p.get("sought_for_full_text"),
        "not_retrieved_kept": {k: acc[k] for k in ("secondary-only", "abstract-only", "none")},
        "assessed_for_eligibility": retrieved,
        "excluded": dict(Counter(e["reason_code"] for e in excl)),
        "excluded_total": len(excl),
        "added_secondary_citation": sum(1 for x in final if x["source"] == "secondary-citation"),
        "included_final": len(final),
    }
    path.write_text(json.dumps(p, indent=1) + "\n")
    return p["full_text"]


# ----------------------------------------------------------------------------- pilot sample (F9)

COMPARISON = re.compile(r"\bcompar\w*\b", re.I)


def has_comparison_table(pid: str, text_dir: Path = TEXT) -> bool:
    return any(re.search(r"\bTable\b", t) and COMPARISON.search(t) for t in pages(pid, text_dir).values())


def pilot_sample(papers: list[dict], srcs: dict[str, dict], layer: dict[str, str], n: int = PILOT_N,
                 seed: int = SEED, text_dir: Path = TEXT) -> list[str]:
    full, seen = [], set()
    for p in sorted(papers, key=lambda p: p["cand_id"]):   # one paper per distinct PDF (a thesis can serve two)
        s = srcs.get(p["cand_id"]) or {}
        if s.get("access") == "open" and layer.get(p["cand_id"]) == "yes" and s.get("sha256") not in seen:
            seen.add(s.get("sha256"))
            full.append(p["cand_id"])
    rng = random.Random(seed)
    by = {p["cand_id"]: p for p in papers}
    ascon = [i for i in full if by[i]["primitive_type"] in ("ascon", "both")]
    comp = [i for i in full if has_comparison_table(i, text_dir)]
    pick = rng.sample(ascon, min(2, len(ascon)))
    pick += rng.sample([i for i in comp if i not in pick], min(2, len([i for i in comp if i not in pick])))
    rest = [i for i in full if i not in pick]
    pick += rng.sample(rest, min(n - len(pick), len(rest)))
    return sorted(pick)


# ----------------------------------------------------------------------------- CLI

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="paperc.extract")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("model-check")
    sub.add_parser("pilot-sample")
    es = sub.add_parser("estimate")
    es.add_argument("--ids", type=Path, required=True)
    es.add_argument("--redo", type=Path)
    es.add_argument("--label")
    for name in ("run", "cross"):
        r = sub.add_parser(name)
        r.add_argument("--ids", type=Path, required=True)
        r.add_argument("--label", required=True)
        r.add_argument("--redo", type=Path, help="A7: file of paper IDs to extract again (their copy was replaced)")
        r.add_argument("--anthropic-cap", type=float, default=budget.ANTHROPIC_CAP_USD,
                       help="a lower Anthropic cap (spend above the baseline) than the $150 credit; never higher")
    sub.add_parser("resolve")
    sub.add_parser("rows")
    a = ap.parse_args(argv)
    papers = {p["cand_id"]: p for p in read_csv(INCLUDED)}
    for r in read_csv(SEC_DECISIONS):   # F5: new papers from secondary citations, once included
        if r.get("final") == "include":
            papers.setdefault(r["cand_id"], r)

    def ids_of(f: Path) -> list[str]:
        txt = f.read_text().split()
        return sorted(papers) if txt == ["all"] else [i for i in txt if i in papers]

    if a.cmd == "model-check":
        return model_check()
    if a.cmd == "pilot-sample":
        ids = pilot_sample(list(papers.values()), sources_by_id(), text_layer())
        (EX / "pilot-ids.txt").parent.mkdir(parents=True, exist_ok=True)
        (EX / "pilot-ids.txt").write_text("\n".join(ids) + "\n")
        print(f"{len(ids)} pilot papers -> extract/pilot-ids.txt")
        return 0
    if a.cmd == "estimate":
        items, skipped = extract_items(ids_of(a.ids), papers, redo=set(ids_of(a.redo)) if a.redo else set(),
                                       label=a.label)
        p_in, p_out = prices(MODEL)
        c_in, c_out = prices(CROSS_MODEL)
        chars = [len(s) + len(u) for _, s, u, _ in items]
        tok = sum(chars) / CHARS_PER_TOKEN
        print(json.dumps({"papers": len(items), "skipped": dict(Counter(w for _, w in skipped)),
                          "input_tokens_est": round(tok), "input_usd_extract": round(tok * p_in, 2),
                          "worst_case_usd_extract": round(sum(worst_case(c, p_in, p_out, MAX_TOKENS) for c in chars), 2),
                          "input_usd_cross": round(tok * c_in, 2)}, indent=1))
        return 0
    if a.cmd in ("run", "cross"):
        client = OpenRouter(api_key=__import__("os").environ.get("OPENROUTER_API_KEY"))
        redo = set(ids_of(a.redo)) if a.redo else set()
        if a.cmd == "run":
            items, skipped = extract_items(ids_of(a.ids), papers, redo=redo, label=a.label)
            cap = min(a.anthropic_cap, budget.ANTHROPIC_CAP_USD)
            c = Caller(a.label, client, model=MODEL, provider={"order": [PROVIDER_TAG], "allow_fallbacks": False},
                       own_key=True, kind="extract", max_tokens=MAX_TOKENS, anthropic_cap=cap)
            s = c.run(items, parse_extract)
            s["skipped"] = dict(Counter(w for _, w in skipped))
        else:
            items = cross_items(ids_of(a.ids), papers, redo=redo, label=a.label)
            c = Caller(a.label, client, model=CROSS_MODEL,
                       provider={"order": [CROSS_PROVIDER], "allow_fallbacks": False, "data_collection": "deny"},
                       own_key=False, kind="cross", max_tokens=CROSS_MAX_TOKENS)
            s = c.run(items, parse_cross)
        (EX / f"run-{a.cmd}-{a.label}.json").write_text(json.dumps(s, indent=1) + "\n")
        print(json.dumps(s, indent=1))
        return 0 if not s["stopped"] else 3
    if a.cmd == "resolve":
        print(json.dumps(resolve_all(CALLS, list(papers.values()), lookup=openalex_lookup), indent=1))
        return 0
    if a.cmd == "rows":
        # The access of each paper comes from the fetch logs, never from the sources.csv this command
        # rewrites below, so a rebuild reads the same inputs every time (AC-4).
        from paperc import sources as S
        fetched = {s["paper_id"]: s for s in S.build_sources(list(papers.values()))}
        b = build(read_csv(INCLUDED), srcs=fetched)
        ROWS.write_text(dumps_rows(b["rows"]))
        sec_new = []   # FR-2/F5: new papers added through secondary citations (after screening and Vijay's sheet)
        for r in read_csv(SEC_DECISIONS):
            if r.get("final") == "include":
                sec_new.append({k: r.get(k, "") for k in FINAL_COLS})
        final, excl = final_list(read_csv(INCLUDED), b["decisions"], b["rows"], sec_new)
        write_csv(FT_EXCL, excl, ["paper_id", "title", "year", "reason_code", "reason_text"])
        srcs = fetched
        sec_only = {r["paper_id"] for r in b["rows"] if r["provenance_type"] == "secondary"}
        for q in final:
            s = srcs.get(q["cand_id"]) or {}
            q["access"] = s.get("access") or "none"
            if q["access"] in ("abstract-only", "none") and q["cand_id"] in sec_only:
                q["access"] = "secondary-only"
        write_csv(FINAL, final, FINAL_COLS)
        # FR-2/F8: sources.csv follows the final list (secondary-citation papers, secondary-only access)
        srows = S.build_sources(final, secondary=sec_only)
        S.write_csv(SOURCES_CSV, srows, S.SRC_COLS)
        with (EX / "crosscheck.jsonl").open("w") as f:
            for c in b["cross"]:
                f.write(json.dumps(c, sort_keys=True) + "\n")
        write_csv(EX / "secondary-pairs.csv", b["pairs"], ["secondary_row", "primary_row", "fields", "agree"])
        write_csv(EX / "pending.csv", b["pending"], ["row_id", "why"])
        (EX / "summary.md").write_text(summary_md(b, final, excl))
        ft = update_prisma(final, excl, srcs)
        print(json.dumps({"rows": len(b["rows"]), "status": dict(Counter(r["status"] for r in b["rows"])),
                          "included_final": len(final), "fulltext_excluded": len(excl),
                          "pending": len(b["pending"]), "prisma_full_text": ft}, indent=1))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
