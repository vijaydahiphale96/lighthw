"""PRD-14 FR-6 – FR-8: evaluate the paper's claim spec against a run's macros.

    python -m paperc.claims --run <run_id> [--spec /paper/claims/spec.yaml]
        [--evidence /paper/refs/evidence.yaml] [--results-dir DIR]

Reads results/<run_id>/macros.tex (the values the paper prints) and writes
results/<run_id>/claims.yaml. `make analyze` calls evaluate() itself when the spec exists.
The `holds` condition is parsed by the small grammar below (edit E8), never eval'ed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

import yaml

from paperc.analyze import REPO

RQS = {"RQ1", "RQ2", "RQ3", "RQ4", "RQ5", "design", "validity", "contribution"}
KINDS = {"finding", "contribution", "descriptive", "limitation"}
FIELDS = {"id", "rq", "kind", "headline", "text", "keys", "holds", "test", "audit", "novelty_refs"}
ID_RE = re.compile(r"^C-[A-Za-z0-9]+-[0-9]{2,}$")
RES_RE = re.compile(r"\\res\{([^{}]*)\}")
RESCI_RE = re.compile(r"\\resci\{([^{}]*)\}")
# FR-8 / edit E9: whole words, with inflections; the PRD's list (higher/lower/than not added).
COMPARATIVE = re.compile(r"\b(more|fewer|better|worse|outperform\w*|reduc\w*|improv\w*|because)\b", re.I)
SIGNIFICANT = re.compile(r"\bsignifican\w*", re.I)
STATUS_ORDER = ("missing-key", "invalid", "broken", "pending-audit", "ok")


class SpecError(Exception):
    pass


# ---------------------------------------------------------------------------- holds grammar (edit E8)

TOKEN = re.compile(r"\s*(<=|>=|==|!=|<|>|\(|\)|[^\s()<>=!]+)")
NUMBER = re.compile(r"^-?\d+(\.\d+)?$")
CMP = {"<": lambda a, b: a < b, "<=": lambda a, b: a <= b, ">": lambda a, b: a > b,
       ">=": lambda a, b: a >= b, "==": lambda a, b: a == b, "!=": lambda a, b: a != b}


def tokenize(expr: str) -> list[str]:
    pos, out = 0, []
    expr = expr.rstrip()
    while pos < len(expr):
        m = TOKEN.match(expr, pos)
        if not m or m.end() == pos:
            raise SpecError(f"holds: can't read {expr[pos:]!r}")
        out.append(m.group(1))
        pos = m.end()
    return out


class Parser:
    """or := and ('or' and)* ; and := not ('and' not)* ; not := 'not' not | cmp ;
    cmp := sum (op sum)? ; sum := prod (('+'|'-') prod)* ; prod := atom (('*'|'/') atom)* ;
    atom := number | key | '(' or ')'. Returns a tree; keys are collected."""

    def __init__(self, expr: str) -> None:
        self.t = tokenize(expr)
        self.i = 0
        self.keys: list[str] = []
        self.tree = self.p_or()
        if self.i != len(self.t):
            raise SpecError(f"holds: unexpected {self.t[self.i]!r}")

    def peek(self) -> str | None:
        return self.t[self.i] if self.i < len(self.t) else None

    def take(self) -> str:
        if self.i >= len(self.t):
            raise SpecError("holds: expression ends early")
        self.i += 1
        return self.t[self.i - 1]

    def p_or(self):
        n = self.p_and()
        while self.peek() == "or":
            self.take()
            n = ("or", n, self.p_and())
        return n

    def p_and(self):
        n = self.p_not()
        while self.peek() == "and":
            self.take()
            n = ("and", n, self.p_not())
        return n

    def p_not(self):
        if self.peek() == "not":
            self.take()
            return ("not", self.p_not())
        return self.p_cmp()

    def p_cmp(self):
        n = self.p_sum()
        if self.peek() in CMP:
            op = self.take()
            n = ("cmp", op, n, self.p_sum())
        return n

    def p_sum(self):
        n = self.p_prod()
        while self.peek() in ("+", "-"):
            op = self.take()
            n = ("arith", op, n, self.p_prod())
        return n

    def p_prod(self):
        n = self.p_atom()
        while self.peek() in ("*", "/"):
            op = self.take()
            n = ("arith", op, n, self.p_atom())
        return n

    def p_atom(self):
        tok = self.take()
        if tok == "(":
            n = self.p_or()
            if self.take() != ")":
                raise SpecError("holds: missing )")
            return n
        if tok in ("and", "or", "not", ")", "+", "-", "*", "/", *CMP):
            raise SpecError(f"holds: unexpected {tok!r}")
        if NUMBER.match(tok):
            return ("num", float(tok))
        self.keys.append(tok)
        return ("key", tok)


def ev(node, val):
    kind = node[0]
    if kind == "num":
        return node[1]
    if kind == "key":
        return val(node[1])
    if kind == "not":
        return not ev(node[1], val)
    if kind == "and":
        return bool(ev(node[1], val)) and bool(ev(node[2], val))
    if kind == "or":
        return bool(ev(node[1], val)) or bool(ev(node[2], val))
    if kind == "cmp":
        return CMP[node[1]](ev(node[2], val), ev(node[3], val))
    a, b = ev(node[2], val), ev(node[3], val)
    return {"+": a + b, "-": a - b, "*": a * b, "/": a / b if b else float("nan")}[node[1]]


# ---------------------------------------------------------------------------- spec


def load_spec(path: Path) -> list[dict]:
    raw = yaml.safe_load(path.read_text()) if path.exists() else []
    raw = raw or []
    if not isinstance(raw, list):
        raise SpecError(f"{path}: the spec is a YAML list of claims")
    seen = set()
    for e in raw:
        if not isinstance(e, dict) or "id" not in e:
            raise SpecError(f"{path}: every entry needs an id")
        bad = set(e) - FIELDS
        if bad:
            raise SpecError(f"{e['id']}: unknown fields {sorted(bad)}")
        if e["id"] in seen:
            raise SpecError(f"{e['id']}: duplicate claim id")
        seen.add(e["id"])
    return raw


def spec_hash(entry: dict) -> str:
    return hashlib.sha256(json.dumps(entry, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def text_keys(text: str) -> list[str]:
    out = list(RES_RE.findall(text))
    for p in RESCI_RE.findall(text):
        out += [f"{p}.k", f"{p}.n", f"{p}.pct", f"{p}.ci"]
    return out


def to_plain(s: str) -> str:
    """LaTeX fragment -> what the PDF shows (for the ledger)."""
    for a, b in (("\\%", "%"), ("--", "–"), ("$<$", "<"), ("~", " "), ("\\_", "_"), ("\\&", "&")):
        s = s.replace(a, b)
    return re.sub(r"\s+", " ", s).strip()


def render_text(text: str, macros: dict) -> str:
    def res(m):
        k = m.group(1)
        return macros[k]["fmt"] if k in macros else f"??{k}??"

    def resci(m):
        p = m.group(1)
        f = {s: macros[f"{p}.{s}"]["fmt"] if f"{p}.{s}" in macros else f"??{p}.{s}??"
             for s in ("k", "n", "pct", "ci")}
        return f"{f['k']}/{f['n']} ({f['pct']}, 95\\% CI {f['ci']})"

    return to_plain(RES_RE.sub(res, RESCI_RE.sub(resci, text)))


def load_evidence(path: Path | None) -> list[dict] | None:
    if path is None or not path.exists():
        return None
    raw = yaml.safe_load(path.read_text()) or []
    return raw.get("entries", []) if isinstance(raw, dict) else raw


def num(macros: dict, key: str) -> float:
    raw = macros[key]["raw"]
    if raw == "":
        raise ValueError(f"{key} is not a number")
    return float(raw)


def evaluate_one(e: dict, macros: dict, pilot: bool, evidence: list[dict] | None,
                 audit_mode: str = "t9") -> dict:
    """audit_mode "t9" is Paper A's (T9 precision rows). "tables" is Paper C's (PRD-09 FR-6): each
    `audit` entry names the results table (or audit summary) the claim rests on, e.g. T4 or
    T6-summary; it must exist in the results, and a headline claim must name at least one."""
    problems: dict[str, list[str]] = {s: [] for s in STATUS_ORDER}
    text = str(e.get("text") or "")
    rq, kind, headline = e.get("rq"), e.get("kind"), bool(e.get("headline"))
    if rq not in RQS:
        problems["invalid"].append(f"rq {rq!r} is not one of {sorted(RQS)}")
    if kind not in KINDS:
        problems["invalid"].append(f"kind {kind!r} is not one of {sorted(KINDS)}")
    if not ID_RE.match(str(e["id"])):
        problems["invalid"].append(f"id {e['id']!r} is not C-<section>-<nn>")
    if not text:
        problems["invalid"].append("no text")
    prefixes = RESCI_RE.findall(text)
    in_text = text_keys(text)
    declared = [str(k) for k in e.get("keys") or []]
    for k in RES_RE.findall(text):
        if k not in declared:
            problems["invalid"].append(f"text uses {k} but keys doesn't list it")
    for p in prefixes:
        if p not in declared and not any(k.startswith(p + ".") for k in declared):
            problems["invalid"].append(f"text uses \\resci{{{p}}} but keys doesn't list it")
    for k in declared:
        if k not in in_text and k not in prefixes:
            problems["invalid"].append(f"keys lists {k} but the text doesn't use it")
    declared = [k for k in declared if k not in prefixes]

    tree = None
    holds_keys: list[str] = []
    if e.get("holds"):
        try:
            p = Parser(str(e["holds"]))
            tree, holds_keys = p.tree, p.keys
        except SpecError as x:
            problems["invalid"].append(str(x))
    test_key = str(e["test"]) if e.get("test") else None

    all_keys = list(dict.fromkeys(declared + in_text + holds_keys + ([test_key] if test_key else [])))
    missing = [k for k in all_keys if k not in macros]
    for k in missing:
        problems["missing-key"].append(f"{k} is not in the run")
    values = {k: {"value": to_plain(macros[k]["fmt"]), "source": macros[k]["src"]}
              for k in dict.fromkeys(declared + in_text) if k in macros}

    holds: bool | str = "n/a"
    if tree is not None and not any(k in missing for k in holds_keys):
        try:
            holds = bool(ev(tree, lambda k: num(macros, k)))
        except (ValueError, TypeError) as x:
            problems["invalid"].append(f"holds: {x}")
    if holds is False:
        problems["broken"].append(f"holds is false: {e['holds']}")

    test = None
    if test_key and test_key in macros:
        try:
            test = {"key": test_key, "value": num(macros, test_key)}
        except ValueError as x:
            problems["invalid"].append(f"test: {x}")

    bare = RESCI_RE.sub(" ", RES_RE.sub(" ", text))
    comp = COMPARATIVE.search(bare)
    if comp and not test_key and not e.get("holds"):
        problems["invalid"].append(f"comparative wording ({comp.group(0)!r}) needs a test or a holds condition")
    if SIGNIFICANT.search(bare):
        if not test_key or not test_key.endswith(".p_holm"):
            problems["invalid"].append("\"significant\" needs a Holm-corrected p-value (.p_holm) in test")
        elif test is not None and not test["value"] < 0.05:
            problems["invalid"].append(f"\"significant\" but Holm p = {test['value']:g} is not below 0.05")

    t9_present = any(k.startswith("T9.") for k in macros)
    audit = []
    checks = [str(c) for c in e.get("audit") or []]
    if audit_mode == "tables":
        for c in checks:
            found = any(k.startswith(c + ".") for k in macros)
            audit.append({"table": c, "found": found})
            if not found:
                problems["invalid"].append(f"audit table {c} is not in the results")
        checks_t9: list[str] = []
    else:
        checks_t9 = checks
    for c in checks_t9:
        if f"T9.{c}.precision.k" in macros:
            audit.append({"check": c, "precision": num(macros, f"T9.{c}.precision.pct")
                          if f"T9.{c}.precision.pct" in macros else None,
                          "lo": num(macros, f"T9.{c}.precision.lo") if f"T9.{c}.precision.lo" in macros else None,
                          "hi": num(macros, f"T9.{c}.precision.hi") if f"T9.{c}.precision.hi" in macros else None})
        else:
            audit.append({"check": c, "precision": None, "lo": None, "hi": None})
            if headline:
                if t9_present and not pilot:
                    problems["invalid"].append(f"audit check {c} has no T9 row")
                else:
                    problems["pending-audit"].append(f"audit check {c}: T9 not written yet (PRD-18)"
                                                     if not t9_present else f"audit check {c}: no T9 row (pilot run)")
    if headline and not checks:
        problems["invalid"].append("headline claim with no audit check")

    refs = [str(r) for r in e.get("novelty_refs") or []]
    if kind == "contribution":
        if not refs:
            problems["invalid"].append("contribution claim with no novelty reference")
        elif evidence is None:
            problems["invalid"].append("contribution claim, but refs/evidence.yaml is not available")
        else:
            uses = {r: {x.get("use") for x in evidence if x.get("key") == r} for r in refs}
            for r, u in uses.items():
                if not u:
                    problems["invalid"].append(f"novelty reference {r} has no evidence entry")
            if not any("differentiation" in u for u in uses.values()):
                problems["invalid"].append("no novelty reference has a differentiation evidence entry")

    status = next(s for s in STATUS_ORDER if s == "ok" or problems[s])
    reasons = [f"{s}: {r}" for s in STATUS_ORDER[:-1] for r in problems[s]]
    return {"id": e["id"], "rq": rq, "kind": kind, "headline": headline,
            "rendered": render_text(text, macros), "values": values, "holds": holds, "test": test,
            "audit": audit, "novelty_refs": refs, "status": status,
            "reason": "; ".join(reasons) if reasons else None, "pilot": pilot, "spec_sha256": spec_hash(e)}


def evaluate(run_name: str, macros: dict, spec: list[dict], evidence: list[dict] | None,
             mark: str = "", footer: str = "", audit_mode: str = "t9") -> bytes:
    pilot = run_name.startswith("pilot-")
    out = [evaluate_one(e, macros, pilot, evidence, audit_mode) for e in spec]
    head = (f"# claims.yaml: generated by paperc.claims (PRD-14 FR-7); do not edit.\n# {mark}run: {run_name}"
            f"{' · PILOT: never satisfies a claim for submission' if pilot else ''}\n")
    body = yaml.safe_dump(out, sort_keys=False, allow_unicode=True, width=1000) if out else "[]\n"
    return (head + body + (f"# {footer}\n" if footer else "")).encode()


def default_paths() -> tuple[Path, Path]:
    return Path("/paper/claims/spec.yaml"), Path("/paper/refs/evidence.yaml")


def main(argv: list[str] | None = None) -> int:
    from paperc.macros import read_macros  # noqa: PLC0415
    ap = argparse.ArgumentParser(prog="paperc.claims", description=__doc__.split("\n")[0])
    ap.add_argument("--run", required=True)
    sp, evp = default_paths()
    ap.add_argument("--spec", type=Path, default=sp)
    ap.add_argument("--evidence", type=Path, default=evp)
    ap.add_argument("--results-dir", type=Path, default=REPO / "results")
    a = ap.parse_args(argv)
    d = a.results_dir / a.run
    if not (d / "macros.tex").exists():
        print(f"claims: {d}/macros.tex not found; run make analyze first", file=sys.stderr)
        return 2
    try:
        spec = load_spec(a.spec)
    except SpecError as x:
        print(f"claims: {x}", file=sys.stderr)
        return 2
    data = evaluate(a.run, read_macros(d / "macros.tex"), spec, load_evidence(a.evidence))
    (d / "claims.yaml").write_bytes(data)
    n = yaml.safe_load(data) or []
    print(f"claims: {len(n)} claims -> {d / 'claims.yaml'}: "
          + ", ".join(f"{s} {sum(1 for c in n if c['status'] == s)}" for s in STATUS_ORDER))
    return 0


if __name__ == "__main__":
    sys.exit(main())
