"""PRD-14 FR-9 – FR-12: the paper-side claim tools, run from the paper repo (code mounted read-only).

    python -m paperc.paperclaims --root /paper sync
    python -m paperc.paperclaims --root /paper lint   [--runid ID] [--mode draft|submit] [--models FILE]
    python -m paperc.paperclaims --root /paper ledger [--runid ID]
    python -m paperc.paperclaims --root /paper check  [--runid ID]

The claim spec (claims/spec.yaml) is the only place a claim's wording is edited; `sync` copies it
into the `\\claim{id}{...}` bodies in sections/ (edit E12). `lint` reads generated/<run>/claims.yaml.
The ledger keeps the author's decisions only while the row hash still matches (edit E13, as PRD-13 E12).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

import yaml

from paperc.claims import RES_RE, RESCI_RE, SpecError, load_spec

PILOT_MARK = "PILOT – not paper data"
RUNID_RE = re.compile(r"\\providecommand\{\\runid\}\{([^{}]+)\}")
INPUT_RE = re.compile(r"^[^%]*\\input\{sections/([^}]+)\}", re.M)
# Edit E11: commands whose arguments the digit scan skips (all their brace and bracket arguments).
EXEMPT_CMDS = ("res", "resci", "ref", "cref", "Cref", "autoref", "eqref", "pageref", "label", "cite", "citep",
               "citet", "nocite", "input", "include", "includegraphics", "gen", "IfFileExists", "begin", "end",
               "todo", "url", "href")
YEARS = r"\b(201[2-9]|202[0-7])\b"
COLS = ["order", "id", "section", "kind", "headline", "rq", "rendered", "numbers", "holds", "holds_result",
        "test", "audit", "novelty_refs", "status", "reason", "hash", "decision"]


class LintFail(Exception):
    pass


# ---------------------------------------------------------------------------- TeX scanning


def strip_comments(text: str) -> str:
    """Remove unescaped % comments, keeping line structure."""
    return "\n".join(re.sub(r"(?<!\\)%.*$", "", ln) for ln in text.split("\n"))


def match_brace(text: str, i: int) -> int:
    """text[i] == '{'; index just past the matching '}'."""
    depth = 0
    j = i
    while j < len(text):
        c = text[j]
        if c == "\\":
            j += 2
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1
    raise LintFail(f"unbalanced braces from offset {i}")


@dataclass
class ClaimUse:
    cid: str
    body: str
    start: int      # offset of "\claim"
    body_start: int  # offset just after the body's "{"
    end: int        # offset just after the body's "}"


CLAIM_RE = re.compile(r"\\claim\s*\{")


def find_claims(text: str) -> list[ClaimUse]:
    out = []
    for m in CLAIM_RE.finditer(text):
        a = m.end() - 1
        b = match_brace(text, a)
        cid = text[a + 1:b - 1].strip()
        k = b
        while k < len(text) and text[k] in " \t\n":
            k += 1
        if k >= len(text) or text[k] != "{":
            raise LintFail(f"\\claim{{{cid}}} has no text argument")
        e = match_brace(text, k)
        out.append(ClaimUse(cid, text[k + 1:e - 1], m.start(), k + 1, e))
    return out


def norm_ws(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def line_of(text: str, off: int) -> int:
    return text.count("\n", 0, off) + 1


def blank_exempt_args(text: str) -> str:
    """Replace the arguments of the exempt commands (and \\claim's ID) with spaces, keeping offsets."""
    chars = list(text)
    pat = re.compile(r"\\(" + "|".join(EXEMPT_CMDS) + r"|claim)\*?(?![A-Za-z])")
    for m in pat.finditer(text):
        j = m.end()
        first = True
        while True:
            k = j
            while k < len(text) and text[k] in " \t":
                k += 1
            if k < len(text) and text[k] == "[":
                e = text.find("]", k)
                if e < 0:
                    break
                for x in range(k, e + 1):
                    chars[x] = " " if chars[x] != "\n" else "\n"
                j = e + 1
                continue
            if k < len(text) and text[k] == "{":
                e = match_brace(text, k)
                for x in range(k, e):
                    chars[x] = " " if chars[x] != "\n" else "\n"
                j = e
                if m.group(1) == "claim":
                    break  # only the ID; the text is linted
                if m.group(1) in ("res", "resci", "ref", "label", "gen", "url", "begin", "end") and first:
                    break
                first = False
                continue
            break
    return "".join(chars)


def allow_patterns(root: Path, models: Path | None) -> list[re.Pattern]:
    pats = [YEARS]
    f = root / "checks" / "digits-allow.txt"
    if f.exists():
        for ln in f.read_text().splitlines():
            if ln.strip() and not ln.lstrip().startswith("#"):
                pats.append(ln.strip())
    if models is not None and models.exists():
        for e in (yaml.safe_load(models.read_text()) or {}).get("models") or []:
            names = {str(e.get("short") or ""), str(e.get("key") or ""), str(e.get("slug") or "").split("/")[-1]}
            pats += [re.escape(n) for n in sorted(names, key=len, reverse=True) if n and re.search(r"\d", n)]
    return [re.compile(p) for p in sorted(set(pats), key=len, reverse=True)]


def bare_digits(text: str, allow: list[re.Pattern]) -> list[tuple[int, str]]:
    """(line, snippet) of each digit left after exempt arguments and allowlisted names."""
    t = blank_exempt_args(strip_comments(text))
    chars = list(t)
    for p in allow:
        for m in p.finditer(t):
            for x in range(m.start(), m.end()):
                if chars[x] != "\n":
                    chars[x] = " "
    t2 = "".join(chars)
    out = []
    for m in re.finditer(r"\d+(?:[.,]\d+)*", t2):
        ln = line_of(t2, m.start())
        out.append((ln, t.split("\n")[ln - 1].strip()[:80]))
    return out


# ---------------------------------------------------------------------------- paper sources


def runid_of(root: Path, override: str | None) -> str:
    if override:
        return override
    m = RUNID_RE.search((root / "main.tex").read_text())
    if not m:
        raise LintFail("main.tex has no \\providecommand{\\runid}{...} line")
    return m.group(1)


def sources(root: Path) -> list[tuple[str, str, str]]:
    """(label, path, text) in paper order: the abstract (main.tex), then sections in \\input order."""
    main = (root / "main.tex").read_text()
    out = []
    a = re.search(r"\\begin\{abstract\}(.*?)\\end\{abstract\}", main, re.S)
    if a:
        pad = re.sub(r"[^\n]", " ", main[:a.start(1)])  # keep main.tex line numbers
        out.append(("abstract", "main.tex", pad + a.group(1)))
    seen = set()
    for name in INPUT_RE.findall(main):
        p = root / "sections" / (name if name.endswith(".tex") else name + ".tex")
        if p.exists():
            out.append((p.stem, f"sections/{p.name}", p.read_text()))
            seen.add(p.name)
    for p in sorted((root / "sections").glob("*.tex")):
        if p.name not in seen:
            out.append((p.stem, f"sections/{p.name}", p.read_text()))
    return out


def load_claims_yaml(root: Path, runid: str) -> list[dict] | None:
    p = root / "generated" / runid / "claims.yaml"
    if not p.exists():
        return None
    return yaml.safe_load(p.read_text()) or []


def spec_entries(root: Path) -> dict[str, dict]:
    try:
        return {e["id"]: e for e in load_spec(root / "claims" / "spec.yaml")}
    except SpecError as e:
        raise LintFail(f"claims/spec.yaml: {e}") from e


def used_claims(root: Path) -> list[tuple[str, str, ClaimUse]]:
    out = []
    for label, path, text in sources(root):
        for c in find_claims(strip_comments(text)):
            out.append((label, path, c))
    return out


# ---------------------------------------------------------------------------- FR-9 sync


def sync(root: Path) -> int:
    spec = spec_entries(root)
    placed, errors = set(), []
    for p in sorted((root / "sections").glob("*.tex")):
        text = p.read_text()
        uses = find_claims(text)
        new, last = [], 0
        for c in uses:
            if c.cid not in spec:
                errors.append(f"sections/{p.name}:{line_of(text, c.start)}: \\claim{{{c.cid}}} is not in the spec")
                continue
            placed.add(c.cid)
            new += [text[last:c.body_start], str(spec[c.cid]["text"]).strip()]
            last = c.end - 1
        new.append(text[last:])
        out = "".join(new)
        if out != text:
            p.write_text(out)
            print(f"claims-sync: updated sections/{p.name}")
    for e in errors:
        print(f"FAIL {e}")
    for cid in spec:
        if cid not in placed:
            print(f"NOTE {cid} is in the spec but not placed in sections/")
    return 1 if errors else 0


# ---------------------------------------------------------------------------- FR-10 lint


def lint(root: Path, runid: str | None, mode: str, models: Path | None) -> int:
    rid = runid_of(root, runid)
    spec = spec_entries(root)
    cy = load_claims_yaml(root, rid)
    by_id = {c["id"]: c for c in cy or []}
    allow = allow_patterns(root, models)
    fails, warns = [], []
    for label, path, raw in sources(root):
        text = strip_comments(raw)
        uses = find_claims(text)
        spans = [(c.start, c.end) for c in uses]
        for m in list(RES_RE.finditer(text)) + list(RESCI_RE.finditer(text)):
            if not any(a <= m.start() < b for a, b in spans):
                fails.append(f"{path}:{line_of(text, m.start())}: {m.group(0)} outside a \\claim")
        for c in uses:
            where = f"{path}:{line_of(text, c.start)}: {c.cid}"
            if c.cid not in spec:
                fails.append(f"{where}: claim ID not in claims/spec.yaml")
                continue
            if norm_ws(c.body) != norm_ws(str(spec[c.cid].get("text") or "")):
                fails.append(f"{where}: text differs from the spec (edit the spec, then make claims-sync)")
            if cy is None:
                fails.append(f"{where}: generated/{rid}/claims.yaml not found (make analyze, make sync-results)")
                continue
            ev = by_id.get(c.cid)
            if ev is None:
                fails.append(f"{where}: not evaluated in generated/{rid}/claims.yaml (rerun make analyze)")
                continue
            from paperc.claims import spec_hash  # noqa: PLC0415
            if ev.get("spec_sha256") != spec_hash(spec[c.cid]):
                fails.append(f"{where}: claims.yaml was evaluated on an older spec entry (rerun make analyze)")
            st = ev.get("status")
            if st == "ok":
                continue
            msg = f"{where}: status {st}: {ev.get('reason')}"
            if st == "pending-audit" and mode == "draft":
                warns.append(msg)  # edit E10
            else:
                fails.append(msg)
        for ln, snip in bare_digits(raw, allow):
            fails.append(f"{path}:{ln}: bare digit: {snip}")
    for w in warns:
        print(f"WARN {w}")
    for f in fails:
        print(f"FAIL {f}")
    print(f"numbers-lint ({mode}, run {rid}): {'FAIL' if fails else 'PASS'} "
          f"({len(fails)} failures, {len(warns)} warnings)")
    return 1 if fails else 0


# ---------------------------------------------------------------------------- FR-11 / FR-12 ledger


def row_hash(spec_entry: dict, ev: dict) -> str:
    keep = {k: ev.get(k) for k in ("rendered", "values", "holds", "test", "audit", "novelty_refs", "status",
                                   "pilot")}
    blob = json.dumps({"spec": spec_entry, "eval": keep}, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


def read_ledger(path: Path) -> dict[str, dict]:
    if not path.exists():
        return {}
    text = "".join(ln for ln in path.read_text().splitlines(keepends=True) if not ln.startswith("#"))
    return {r["id"]: r for r in csv.DictReader(io.StringIO(text))}


def ledger_rows(root: Path, rid: str) -> tuple[list[dict], bool]:
    spec = spec_entries(root)
    cy = load_claims_yaml(root, rid)
    if cy is None:
        raise LintFail(f"generated/{rid}/claims.yaml not found")
    by_id = {c["id"]: c for c in cy}
    order, section = {}, {}
    for i, (label, _path, c) in enumerate(used_claims(root)):
        order.setdefault(c.cid, i)
        section.setdefault(c.cid, label)
    pilot = any(c.get("pilot") for c in cy) or rid.startswith("pilot-")
    rows = []
    for cid, e in spec.items():
        ev = by_id.get(cid) or {"status": "missing-evaluation", "reason": "not in claims.yaml (rerun make analyze)"}
        test = ev.get("test")
        rows.append({
            "id": cid, "section": section.get(cid, "unused"), "kind": e.get("kind"),
            "headline": "yes" if e.get("headline") else "no", "rq": e.get("rq"),
            "rendered": ev.get("rendered", ""),
            "numbers": "; ".join(f"{k} = {v['value']} [{v['source']}]" for k, v in (ev.get("values") or {}).items()),
            "holds": e.get("holds") or "", "holds_result": str(ev.get("holds", "")).lower(),
            "test": f"{test['key']} = {test['value']:g}" if test else "",
            "audit": "; ".join(f"{a['check']}: " + (f"{a['precision']:.1f}% ({a['lo']:.1f}–{a['hi']:.1f}%)"
                                                   if a.get("precision") is not None else "no T9 row")
                               for a in ev.get("audit") or []),
            "novelty_refs": ", ".join(e.get("novelty_refs") or []),
            "status": ev.get("status"), "reason": ev.get("reason") or "",
            "hash": row_hash(e, ev),
            "_used": cid in order, "_order": order.get(cid, 10**6),
            "_first": e.get("kind") == "contribution" or bool(e.get("headline")),
        })
    rows.sort(key=lambda r: (not r["_used"], not r["_first"], r["_order"], r["id"]))
    for i, r in enumerate(rows, 1):
        r["order"] = str(i)
    return rows, pilot


def ledger(root: Path, runid: str | None) -> int:
    rid = runid_of(root, runid)
    rows, pilot = ledger_rows(root, rid)
    out_csv = root / "review" / "claims-ledger.csv"
    old = read_ledger(out_csv)
    reopened = []
    for r in rows:
        o = old.get(r["id"])
        if o and o.get("decision"):
            if o.get("hash") == r["hash"]:
                r["decision"] = o["decision"]
            else:
                reopened.append(r["id"])
                r["decision"] = ""
        else:
            r["decision"] = ""
    buf = io.StringIO()
    if pilot:
        buf.write(f"# {PILOT_MARK}: pilot results never satisfy a claim for submission (FR-8)\n")
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(COLS)
    for r in rows:
        w.writerow([r[c] for c in COLS])
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    out_csv.write_text(buf.getvalue())
    md = [f"# {PILOT_MARK + ' – ' if pilot else ''}Claims ledger (G5), run {rid}", "",
          "Fill `decision` in `claims-ledger.csv` (`approve`, `change: <what>`, `drop`). Any edit to a claim or "
          "its numbers after approval blanks that row (PRD-14 FR-12). Contributions and headline findings first.",
          ""]
    for r in rows:
        md += [f"## {r['order']}. {r['id']} ({r['section']}, {r['kind']}{', headline' if r['headline'] == 'yes' else ''})",
               "", f"> {r['rendered']}", "",
               f"- Numbers: {r['numbers'] or '–'}",
               f"- Condition: {r['holds'] or '–'} → {r['holds_result']}",
               f"- Test: {r['test'] or '–'}",
               f"- Audit (T9 precision): {r['audit'] or '–'}",
               f"- Novelty references: {r['novelty_refs'] or '–'}",
               f"- Status: {r['status']}{' – ' + r['reason'] if r['reason'] else ''}",
               f"- Hash: `{r['hash']}` · Decision: {r['decision'] or '(open)'}", ""]
    (root / "review" / "claims-ledger.md").write_text("\n".join(md))
    for cid in reopened:
        print(f"REOPENED {cid}: the claim or its numbers changed after the decision")
    print(f"claims-ledger: {len(rows)} rows -> review/claims-ledger.{{md,csv}}"
          f"{' (PILOT)' if pilot else ''}; {sum(1 for r in rows if r['decision'])} decided")
    return 0


def check(root: Path, runid: str | None) -> int:
    rid = runid_of(root, runid)
    rows, pilot = ledger_rows(root, rid)
    led = read_ledger(root / "review" / "claims-ledger.csv")
    fails = []
    if pilot:
        fails.append(f"run {rid} is pilot data: pilot results never satisfy a claim for submission")
    for r in rows:
        if not r["_used"]:
            continue
        o = led.get(r["id"])
        if o is None:
            fails.append(f"{r['id']}: no ledger row (make claims-ledger)")
        elif o.get("hash") != r["hash"]:
            fails.append(f"{r['id']}: changed since the ledger was written (row {o.get('order')} reopened)")
        elif (o.get("decision") or "").strip() != "approve":
            fails.append(f"{r['id']}: decision is {o.get('decision') or 'empty'!r}, not approve")
        if r["status"] != "ok":
            fails.append(f"{r['id']}: status {r['status']}")
    for f in fails:
        print(f"FAIL {f}")
    print(f"claims-check: {'FAIL' if fails else 'PASS'} ({sum(1 for r in rows if r['_used'])} claims in the paper)")
    return 1 if fails else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="paperc.paperclaims", description=__doc__.split("\n")[0])
    ap.add_argument("--root", type=Path, default=Path("/paper"))
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("sync")
    lp = sub.add_parser("lint")
    lp.add_argument("--runid")
    lp.add_argument("--mode", choices=("draft", "submit"), default="draft")
    lp.add_argument("--models", type=Path, default=Path("/harness/config/models.yaml"))
    for name in ("ledger", "check"):
        sub.add_parser(name).add_argument("--runid")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "sync":
            return sync(a.root)
        if a.cmd == "lint":
            return lint(a.root, a.runid, a.mode, a.models)
        if a.cmd == "ledger":
            return ledger(a.root, a.runid)
        return check(a.root, a.runid)
    except LintFail as e:
        print(f"FAIL {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
