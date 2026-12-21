"""PRD-10: the release (dataset files, purity check, history check, archive, Hugging Face folder).

    python -m paperc.release dataset [--out data]            FR-3, edit L3: data/ from paperc.analyze.load
    python -m paperc.release purity <tree> [--fresh DIR]     FR-7, AC-1: excluded files, provenance, fresh outputs
    python -m paperc.release check [--repo .]                FR-7: purity of HEAD's tree against fresh outputs
    python -m paperc.release history [--repo .]              edit L2, AC-1b: every commit's tree, by path
    python -m paperc.release archive --out build/release     FR-8, edit L6: git archive of HEAD plus SHA-256
    python -m paperc.release citation                        FR-6, FR-8: CITATION.cff and .zenodo.json
    python -m paperc.release mirror --day D [--out release/anon]   FR-8d, edit L7: anonymized one-commit mirror
    python -m paperc.release hf --out build/release/hf       FR-8: Parquet tables and the card
    python -m paperc.release hf-check build/release/hf       AC-4: load_dataset on every table (offline)

Written for Paper C in place of Paper A's PRD-20 `release` (REUSED.md). Everything here reads and
writes files only: no network, no key, nothing is pushed or published (the public steps are Vijay's).
"""
from __future__ import annotations

import argparse
import csv
import fnmatch
import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

# ----------------------------------------------------------------------------- FR-2 exclusions

# Path patterns that are never released (FR-2, AGENTS section 4, PRD-03 P8, PRD-06 R19, PRD-07 note).
# Matched against the path relative to the tree root, and against every path component.
EXCLUDED_DIRS = ("pdfs/", "pages/", "extract/requests/", "search/raw/", "search/abstracts/",
                 "screen/requests/", "sources/pdf/", "sources/text/", "sources/abstracts/", "sources/raw/",
                 "refs/sources/", "refs/abstracts/", "agent-log/", "release/anon/", "build/")
EXCLUDED_FILES = ("screen/check-sheet.csv", "screen/secondary-check-sheet.csv", "audit/key.json",
                  "audit/round*/key.json", "audit/round4/keyword-sheet.csv")
EXCLUDED_NAMES = (".env", ".identity.yaml", ".reviewed-titles.txt")   # at any depth
# Generated PDFs that are released; any other PDF (a source copy, a stray paper) fails.
PDF_ALLOWED = ("results/*.pdf", "results/figures/*.pdf", "search/prisma-flow.pdf", "checklist/*.pdf",
               "docs/*.pdf", "docs/*/*.pdf")


def excluded(rel: str) -> str | None:
    """Why `rel` (a tree-relative path, '/' separated) may not be released, or None."""
    parts = rel.split("/")
    if any(p in EXCLUDED_NAMES for p in parts):
        return "private file (.env, .identity.yaml or .reviewed-titles.txt)"
    for d in EXCLUDED_DIRS:
        if rel.startswith(d) or ("/" + d) in ("/" + rel):
            return f"excluded folder {d} (FR-2)"
    for f in EXCLUDED_FILES:
        if fnmatch.fnmatch(rel, f):
            return f"excluded file {f} (FR-2)"
    if len(parts) >= 4 and parts[0] == "designs" and parts[1].startswith("dipper-") and parts[2] == "src" \
            and parts[-1] != "FETCHED.json":
        return "Dipper source without a licence: linked, never released (PRD-06 R19, PRD-07 note)"
    if rel.lower().endswith(".pdf") and not any(fnmatch.fnmatch(rel, g) for g in PDF_ALLOWED):
        return "PDF that is not a generated output (FR-2)"
    return None


def _members(path: Path, rel: str):
    """(name, bytes) for each member of a zip or tar file, so a planted file inside an archive is seen."""
    name = path.name.lower()
    try:
        if name.endswith(".zip"):
            with zipfile.ZipFile(path) as z:
                for m in z.namelist():
                    if not m.endswith("/"):
                        yield f"{rel}!{m}", m
        elif name.endswith((".tar", ".tar.gz", ".tgz")):
            with tarfile.open(path) as t:
                for m in t.getmembers():
                    if m.isfile():
                        yield f"{rel}!{m.name}", m.name
    except (zipfile.BadZipFile, tarfile.TarError) as e:
        yield f"{rel}!<unreadable archive: {e}>", None


def _strip_top(name: str) -> str:
    """An archive member path without its top folder ('lwc-1.0/extract/x' -> 'extract/x')."""
    name = name.lstrip("./")
    return name.split("/", 1)[1] if "/" in name else name


def path_failures(tree: Path) -> list[str]:
    fails = []
    for p in sorted(tree.rglob("*")):
        if ".git" in p.relative_to(tree).parts or not (p.is_file() or p.is_symlink()):
            continue
        rel = p.relative_to(tree).as_posix()
        why = excluded(rel)
        if why:
            fails.append(f"{rel}: {why}")
            continue
        for shown, member in _members(p, rel):
            if member is None:
                fails.append(shown)
                continue
            m = member.lstrip("./")
            # Members sit under the archive's top folder; a PDF is judged by its path below that folder.
            why = excluded(_strip_top(m)) or (None if m.lower().endswith(".pdf") else excluded(m))
            if why:
                fails.append(f"{shown}: {why}")
    return fails


# ----------------------------------------------------------------------------- provenance

def provenance_required(schema: dict) -> dict[str, dict]:
    """Field -> the `if` condition under which schema/row.json requires its provenance (PRD-02 FR-7)."""
    out = {}
    for a in schema.get("allOf", []):
        cond, then = a.get("if", {}), a.get("then", {})
        req = cond.get("required") or []
        need = ((then.get("properties") or {}).get("provenance") or {}).get("required") or []
        if len(req) == 1 and need == req:
            out[req[0]] = cond["properties"][req[0]]
    return out


def missing_provenance(rows: list[dict], schema: dict) -> list[tuple[str, str]]:
    """(row_id, field) for every value the schema says needs provenance and that has none."""
    import jsonschema  # noqa: PLC0415
    rules = {f: jsonschema.Draft202012Validator(c) for f, c in provenance_required(schema).items()}
    out = []
    for r in rows:
        prov = r.get("provenance") or {}
        for f, v in rules.items():
            if f in r and v.is_valid(r[f]) and not (prov.get(f) or {}):
                out.append((r["row_id"], f))
    return out


def compare_dirs(a: Path, b: Path) -> list[str]:
    """Files that differ between two trees (missing on either side, or different bytes)."""
    fa = {p.relative_to(a).as_posix() for p in a.rglob("*") if p.is_file()} if a.is_dir() else set()
    fb = {p.relative_to(b).as_posix() for p in b.rglob("*") if p.is_file()} if b.is_dir() else set()
    out = [f"{f}: only in {a}" for f in sorted(fa - fb)] + [f"{f}: only in {b}" for f in sorted(fb - fa)]
    out += [f"{f}: differs" for f in sorted(fa & fb) if (a / f).read_bytes() != (b / f).read_bytes()]
    return out


def purity(tree: Path, fresh: Path | None = None) -> list[str]:
    """FR-7: excluded files (also inside archives), values without provenance, and (with `fresh`, a
    folder holding a fresh `results/` from make analyze and a fresh `data/` from `release dataset`)
    any difference between the tree's outputs and the fresh ones. Empty list = PASS."""
    tree = Path(tree)
    fails = path_failures(tree)
    rows_p, schema_p = tree / "data/implementations.jsonl", tree / "schema/row.json"
    if rows_p.exists() and schema_p.exists():
        rows = [json.loads(x) for x in rows_p.read_text().splitlines() if x.strip()]
        miss = missing_provenance(rows, json.loads(schema_p.read_text()))
        for rid, f in miss:
            fails.append(f"data/implementations.jsonl: {rid}.{f}: value without provenance (FR-7)")
    elif (tree / "data").exists():
        fails.append("data/implementations.jsonl or schema/row.json missing")
    if fresh is not None:
        for sub in ("results", "data"):
            for d in compare_dirs(tree / sub, Path(fresh) / sub):
                fails.append(f"{sub}/{d} (fresh output)")
    return fails


# ----------------------------------------------------------------------------- edit L2 history

def history_failures(repo: Path) -> list[str]:
    """Every path in every commit's tree (all refs) against the FR-2 exclusions (AC-1b)."""
    git = ["git", "-C", str(repo)]
    commits = subprocess.run(git + ["rev-list", "--all"], capture_output=True, text=True, check=True).stdout.split()
    fails, seen = [], set()
    for c in commits:
        names = subprocess.run(git + ["ls-tree", "-r", "--name-only", "-z", c], capture_output=True,
                               check=True).stdout.decode().split("\0")
        for n in names:
            if n and n not in seen:
                seen.add(n)
                why = excluded(n)
                if why:
                    fails.append(f"{c[:10]}:{n}: {why}")
    return fails


# ----------------------------------------------------------------------------- FR-3 dataset

def _schema(base: Path) -> dict:
    return json.loads((base / "schema/row.json").read_text())


def _cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (list, tuple)):
        return ";".join(str(x) for x in v)
    if isinstance(v, dict):
        return json.dumps(v, sort_keys=True, ensure_ascii=False)
    return str(v)


def _csv(header: list[str], rows: list[dict]) -> bytes:
    b = io.StringIO()
    w = csv.writer(b, lineterminator="\n")
    w.writerow(header)
    for r in rows:
        w.writerow([_cell(r.get(h)) for h in header])
    return b.getvalue().encode()


NORM_COLS = ["used", "excluded_by", "comparable", "norm_primitive", "norm_cipher", "norm_label", "norm_variant",
             "norm_architecture", "norm_protection", "norm_group", "norm_group_protected", "norm_area",
             "norm_area_unit", "norm_tput_fmax_mbps", "norm_tpa_fmax", "norm_bpc_per_area",
             "norm_energy_pj_bit", "norm_year", "unusable_fields"]


def export_rows(data) -> tuple[list[dict], list[str], list[str]]:
    """(rows as flat dicts, CSV header, the nested JSONL rows as JSON lines) for every row."""
    from paperc import compare  # noqa: PLC0415
    schema = _schema(data.base)
    fields = [k for k in schema["properties"] if k != "provenance"]
    prov_fields = schema["properties"]["provenance"]["propertyNames"]["enum"]
    cmp_rows = compare.rows(data, {})
    cmp = {r["row_id"]: (i, r) for i, r in enumerate(cmp_rows)}
    flat, nested, sub = [], [], {}
    for r in sorted(data.rows, key=lambda x: x.row_id):
        raw = dict(r.raw)
        raw.setdefault("source", "extracted")
        nested.append(json.dumps(raw, sort_keys=True, ensure_ascii=False))
        out = {k: raw.get(k) for k in fields}
        for f, p in (raw.get("provenance") or {}).items():
            for k, v in p.items():
                sub.setdefault(f, set()).add(k)
                out[f"{f}__{k}"] = v
        g = r.group
        out.update({
            "used": r.excluded is None, "excluded_by": r.excluded, "comparable": r.comparable,
            "norm_primitive": r.ptype, "norm_cipher": r.cipher, "norm_label": r.label, "norm_variant": r.variant,
            "norm_architecture": r.arch, "norm_protection": r.prot, "norm_group": r.where,
            "norm_group_protected": g.protected if g else None, "norm_area": r.area, "norm_area_unit": r.area_unit,
            "norm_tput_fmax_mbps": r.tput_fmax, "norm_tpa_fmax": r.tpa, "norm_bpc_per_area": r.bpc,
            "norm_energy_pj_bit": r.energy, "norm_year": r.year,
            "unusable_fields": [f"{k}:{v}" for k, v in sorted(r.unusable.items())]})
        if r.row_id in cmp:
            i, c = cmp[r.row_id]
            out["cmp_order"] = i
            out.update({f"cmp_{k}": v for k, v in c.items() if k != "row_id"})
        flat.append(out)
    prov_cols = [f"{f}__{k}" for f in prov_fields if f in sub
                 for k in (["quote", "page"] + sorted(sub[f] - {"quote", "page"}))]
    cmp_cols = ["cmp_order"] + [f"cmp_{c[0]}" for c in compare.COLUMNS if c[0] != "row_id"]
    return flat, fields + prov_cols + NORM_COLS + cmp_cols, nested


PAPER_COLS = ["cand_id", "doi", "arxiv", "eprint", "openalex", "title", "year", "venue", "primitive_type",
              "design_paper", "source", "access", "bibtex_key", "rows", "used_rows"]


def export_papers(data) -> bytes:
    n, u = {}, {}
    for r in data.rows:
        n[r.paper_id] = n.get(r.paper_id, 0) + 1
        u[r.paper_id] = u.get(r.paper_id, 0) + (r.excluded is None)
    out = []
    for pid in sorted(data.papers):
        p = dict(data.papers[pid])
        p.update(bibtex_key=data.keys.get(pid, ""), rows=n.get(pid, 0), used_rows=u.get(pid, 0))
        out.append(p)
    return _csv(PAPER_COLS, out)


def _arrow_type(col: str, schema: dict):
    import pyarrow as pa  # noqa: PLC0415
    t = (schema["properties"].get(col) or {}).get("type")
    t = [x for x in (t if isinstance(t, list) else [t]) if x != "null"]
    if col.endswith("__page") or col in ("norm_year", "cmp_order"):
        return pa.int64()
    if col in ("used", "comparable", "norm_group_protected"):
        return pa.bool_()
    if col.startswith("norm_") and col not in ("norm_primitive", "norm_cipher", "norm_label", "norm_variant",
                                               "norm_architecture", "norm_protection", "norm_group", "norm_area_unit"):
        return pa.float64()
    if t == ["integer"]:
        return pa.int64()
    if t == ["number"]:
        return pa.float64()
    if t == ["boolean"]:
        return pa.bool_()
    return pa.string()


def _parquet(rows: list[dict], header: list[str], schema: dict) -> bytes:
    import pyarrow as pa  # noqa: PLC0415
    import pyarrow.parquet as pq  # noqa: PLC0415
    cols = {}
    for h in header:
        t = _arrow_type(h, schema)
        raw = [r.get(h) for r in rows]
        try:
            if t == pa.int64():
                if any(v is not None and (isinstance(v, bool) or int(v) != v) for v in raw):
                    raise ValueError
                vals = [None if v is None else int(v) for v in raw]
            elif t == pa.float64():
                vals = [None if v is None else float(v) for v in raw]
            elif t == pa.bool_():
                if any(v is not None and not isinstance(v, bool) for v in raw):
                    raise ValueError
                vals = raw
            else:
                raise ValueError
            cols[h] = pa.array(vals, type=t)
        except (ValueError, TypeError):
            # A schema-invalid value (PRD-07 N4: used and marked) keeps the column as text, unchanged.
            cols[h] = pa.array([None if v is None else _cell(v) for v in raw], type=pa.string())
    b = io.BytesIO()
    pq.write_table(pa.table(cols), b, compression="zstd")
    return b.getvalue()


def _resynth_parquet(text: str) -> bytes:
    import pyarrow as pa  # noqa: PLC0415
    import pyarrow.parquet as pq  # noqa: PLC0415
    rows = list(csv.DictReader(io.StringIO(text)))
    cols = {h: pa.array([r[h] if r[h] != "" else None for r in rows], type=pa.string()) for h in rows[0]}
    b = io.BytesIO()
    pq.write_table(pa.table(cols), b, compression="zstd")
    return b.getvalue()


def export_dataset(base: Path = REPO) -> dict[str, bytes]:
    """Every file of data/ (FR-3, FR-4): implementations.{csv,parquet,jsonl}, papers.{csv,parquet},
    resynth.{csv,parquet}, README.md (the data card)."""
    from paperc import analyze, datacard  # noqa: PLC0415
    data = analyze.load(base)
    schema = _schema(base)
    flat, header, nested = export_rows(data)
    papers = export_papers(data)
    resynth = (base / "resynth/results.csv").read_text()
    files = {
        "implementations.csv": _csv(header, flat),
        "implementations.jsonl": ("\n".join(nested) + "\n").encode(),
        "implementations.parquet": _parquet(flat, header, schema),
        "papers.csv": papers,
        "papers.parquet": _resynth_parquet(papers.decode()),
        "resynth.csv": resynth.encode(),
        "resynth.parquet": _resynth_parquet(resynth),
    }
    files["README.md"] = datacard.card(base, data, flat, hf=False).encode()
    return files


def write_files(out: Path, files: dict[str, bytes]) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for name, b in sorted(files.items()):
        p = out / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b)


# ----------------------------------------------------------------------------- FR-8 packages

def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def archive(repo: Path, out: Path, version: str, prefix: str = "lighthw") -> Path:
    """`git archive` of HEAD (only tracked files, so git-ignored copies never enter), with its SHA-256.
    Deterministic for one commit (git sets every mtime to the commit time)."""
    out.mkdir(parents=True, exist_ok=True)
    name = f"{prefix}-{version}"
    tgz = out / f"{name}.tar.gz"
    subprocess.run(["git", "-C", str(repo), "archive", "--format=tar.gz", f"--prefix={name}/", "-o", str(tgz),
                    "HEAD"], check=True)
    (out / f"{name}.tar.gz.sha256").write_text(f"{sha256(tgz)}  {tgz.name}\n")
    return tgz


HF_TABLES = ("implementations", "papers", "resynth")


def hf_folder(base: Path, out: Path) -> list[str]:
    """build/release/hf: data/<table>.parquet and README.md with the Hugging Face card header."""
    from paperc import analyze, datacard  # noqa: PLC0415
    data_dir = base / "data"
    out.mkdir(parents=True, exist_ok=True)
    (out / "data").mkdir(exist_ok=True)
    for t in HF_TABLES:
        (out / "data" / f"{t}.parquet").write_bytes((data_dir / f"{t}.parquet").read_bytes())
    data = analyze.load(base)
    flat, _, _ = export_rows(data)
    (out / "README.md").write_text(datacard.card(base, data, flat, hf=True))
    return sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())


def hf_check(folder: Path) -> list[str]:
    """AC-4: `load_dataset` on the local folder loads every table, offline, with the card's configs."""
    os.environ.setdefault("HF_DATASETS_OFFLINE", "1")
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    import datasets  # noqa: PLC0415
    import pyarrow.parquet as pq  # noqa: PLC0415
    out = []
    for t in HF_TABLES:
        ds = datasets.load_dataset(str(folder), t, split="train",
                                   cache_dir=os.environ.get("TMPDIR", "/tmp") + "/hf-cache")
        n = pq.read_metadata(folder / "data" / f"{t}.parquet").num_rows
        if ds.num_rows != n or ds.num_rows == 0:
            out.append(f"FAIL {t}: load_dataset gave {ds.num_rows} rows, the Parquet file has {n}")
        else:
            out.append(f"PASS {t}: {ds.num_rows} rows, {len(ds.column_names)} columns")
    return out


def fresh_check(repo: Path, spec: Path | None) -> list[str]:
    """FR-7 end to end: HEAD's tracked tree (git archive) into a scratch folder, a fresh `make analyze`
    and a fresh dataset export from that tree, then purity(tree, fresh). Nothing in the repo is written."""
    import tempfile  # noqa: PLC0415
    from paperc import analyze  # noqa: PLC0415
    tmp = Path(tempfile.mkdtemp(prefix="purity-", dir=os.environ.get("TMPDIR")))
    tree, fresh = tmp / "tree", tmp / "fresh"
    tree.mkdir()
    tar = subprocess.run(["git", "-C", str(repo), "archive", "HEAD"], capture_output=True, check=True).stdout
    with tarfile.open(fileobj=io.BytesIO(tar)) as tf:
        tf.extractall(tree, filter="data")
    if spec is None and (tree / "release/paper/claims/spec.yaml").exists():
        spec = tree / "release/paper/claims/spec.yaml"      # edit L12: the paper's spec, copied (make release-spec)
    analyze.write(fresh / "results", analyze.run(tree, fresh / "results", spec))
    write_files(fresh / "data", export_dataset(tree))
    return purity(tree, fresh)


# ----------------------------------------------------------------------------- FR-8d mirror

MIRROR_ENV = {"GIT_AUTHOR_NAME": "Anonymous", "GIT_AUTHOR_EMAIL": "anonymous@example.invalid",
              "GIT_COMMITTER_NAME": "Anonymous", "GIT_COMMITTER_EMAIL": "anonymous@example.invalid"}


def _name_sub(m) -> str:
    text = m.group(0)
    poss = text.endswith(("'s", "\u2019s"))
    core = text[:-2] if poss else text
    if core.islower():
        word = "author"                    # an identifier (stage1_decision_by: vijay, excludes_vijay_...)
    elif core.isupper():
        word = "AUTHOR"
    else:
        word = "the author"
    return word + ("'s" if poss else "")


def anonymize_text(text: str, ident, rules: dict, rel: str) -> str:
    """Identity terms first (names -> 'the author', others -> '[anonymized]'), then the rewrite table."""
    import re  # noqa: PLC0415
    allow_names = any(fnmatch.fnmatch(rel, g) for g in rules.get("names_allowed") or [])
    for cat, _term, pat in ident.terms:
        if cat == "names":
            if not allow_names:
                text = pat.sub(_name_sub, text)
        else:
            text = pat.sub("[anonymized]", text)
    for r in rules.get("rewrites") or []:
        text = re.sub(r["find"], r["repl"], text)
    return text


def anonymize_path(rel: str, rules: dict) -> str:
    import re  # noqa: PLC0415
    for r in rules.get("rewrites") or []:
        if r.get("path"):
            rel = re.sub(r["find"], r["repl"], rel)
    return rel


def mirror_residue(tree: Path, rules: dict) -> list[str]:
    import re  # noqa: PLC0415
    pats = [re.compile(f) for f in rules.get("forbidden") or []]
    out = []
    for p in sorted(tree.rglob("*")):
        rel = p.relative_to(tree).as_posix()
        if ".git" in p.relative_to(tree).parts or not p.is_file():
            continue
        for pat in pats:
            if pat.search(rel):
                out.append(f"{rel}: path matches {pat.pattern!r}")
        b = p.read_bytes()
        if b"\0" in b or any(fnmatch.fnmatch(rel, g) for g in rules.get("names_allowed") or []):
            continue
        t = b.decode("utf-8", errors="replace")
        for pat in pats:
            m = pat.search(t)
            if m:
                out.append(f"{rel}:{t.count(chr(10), 0, m.start()) + 1}: matches {pat.pattern!r}")
    return out


def mirror(repo: Path, out: Path, identity: Path, rules_path: Path, day: str) -> dict:
    """FR-8d: HEAD's tracked files, anonymized, as a one-commit git repo by "Anonymous" in `out`
    (which must be empty or missing; nothing is ever deleted). data/ is then rebuilt inside the mirror
    from the mirror's own files, so it agrees with them. Returns counts for the report."""
    import yaml  # noqa: PLC0415
    from paperc.anoncheck import Identity  # noqa: PLC0415
    out = Path(out)
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"mirror: {out} is not empty; move it away first (nothing is deleted)")
    rules = yaml.safe_load(rules_path.read_text())
    ident = Identity.load(identity)
    drop = set(rules.get("drop") or [])
    tar = subprocess.run(["git", "-C", str(repo), "archive", "HEAD"], capture_output=True, check=True).stdout
    n = {"files": 0, "dropped": 0, "renamed": 0, "rewritten": 0}
    with tarfile.open(fileobj=io.BytesIO(tar)) as tf:
        for m in tf.getmembers():
            if not m.isfile():
                continue
            if m.name in drop:
                n["dropped"] += 1
                continue
            data = tf.extractfile(m).read()
            rel = anonymize_path(m.name, rules)
            n["renamed"] += rel != m.name
            if b"\0" not in data:
                try:
                    text = data.decode("utf-8")
                except UnicodeDecodeError:
                    text = None
                if text is not None:
                    if m.name == "config/release.yaml":
                        cfg = yaml.safe_load(text)
                        for k in rules.get("release_yaml_blank") or []:
                            *path, last = k.split(".")       # dotted keys reach nested fields (paper.eprint)
                            d = cfg
                            for part in path:
                                d = d.setdefault(part, {})
                            d[last] = [] if isinstance(d.get(last), list) else None
                        text = "# Anonymized for review (PRD-10 FR-8d).\n" + yaml.safe_dump(cfg, sort_keys=False,
                                                                                               allow_unicode=True)
                    new = anonymize_text(text, ident, rules, m.name)
                    n["rewritten"] += new != text
                    data = new.encode("utf-8")
            p = out / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
            if m.mode & 0o111:
                p.chmod(0o755)
            n["files"] += 1
    if (out / "data").is_dir():
        write_files(out / "data", export_dataset(out))
    if (out / "docs/spec.json").exists():
        # The page spec carries the repo URL and authors from config/release.yaml (blanked above), so the
        # mirror rebuilds docs/ and checklist/ from its own files, as it does data/.
        from paperc import webpage  # noqa: PLC0415
        write_files(out, webpage.build(out))
    env = {**os.environ, **MIRROR_ENV, "GIT_AUTHOR_DATE": day, "GIT_COMMITTER_DATE": day}
    git = ["git", "-C", str(out), "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null"]
    subprocess.run(git + ["init", "-q", "--template=", "-b", "main"], check=True, env=env)
    subprocess.run(git + ["add", "-A"], check=True, env=env)
    subprocess.run(git + ["commit", "-q", "-m", "Review copy of the dataset, code and flow (anonymized for "
                          "double-blind review)"], check=True, env=env)
    return n


# ----------------------------------------------------------------------------- FR-6, FR-8 citation files

# Vijay, in chat, Dec 21 ("systematic review" kept from the first list). The paper has its own list.
KEYWORDS = ["lightweight cryptography", "lightweight block ciphers", "Ascon", "NIST SP 800-232", "PRESENT",
            "hardware implementation", "FPGA", "ASIC", "benchmark dataset", "hardware benchmarking",
            "reproducibility", "systematic review", "SoK", "LightHW", "LIGHTREP"]
PENDING_AUTHOR = "[author pending: Vijay gives the author block in chat (PRD-10 edit L9)]"


def _cff_authors(rel: dict) -> list[dict]:
    out = []
    for a in rel.get("authors") or []:
        e = {"family-names": a["family-names"], "given-names": a["given-names"]}
        if a.get("affiliation"):
            e["affiliation"] = a["affiliation"]
        if a.get("orcid"):
            e["orcid"] = "https://orcid.org/" + a["orcid"].split("orcid.org/")[-1]
        if a.get("email"):
            e["email"] = a["email"]
        out.append(e)
    return out or [{"name": PENDING_AUTHOR}]


def citation_files(base: Path = REPO) -> dict[str, bytes]:
    """CITATION.cff (the paper as preferred-citation, the dataset itself as the top level) and
    .zenodo.json (GitHub-Zenodo integration), both from config/release.yaml and config/dataset.yaml."""
    import yaml  # noqa: PLC0415
    rel = yaml.safe_load((base / "config/release.yaml").read_text())
    ds = yaml.safe_load((base / "config/dataset.yaml").read_text())
    authors = _cff_authors(rel)
    paper = {"type": "article", "title": rel["paper"]["title"], "authors": json.loads(json.dumps(authors)),
             "year": rel["paper"]["year"],
             "status": rel["paper"].get("status") or "preprint"}
    if rel["paper"].get("eprint"):
        paper["url"] = f"https://eprint.iacr.org/{rel['paper']['eprint']}"
        paper["journal"] = "IACR Cryptology ePrint Archive"
    cff = {"cff-version": "1.2.0",
           "message": ("If you use this dataset, its comparison tables or the comparison page, please cite the "
                       "paper below (preferred citation) and the source papers of the rows you use."),
           "type": "dataset", "title": ds["name"], "version": str(ds["version"]), "authors": authors,
           "license": [rel["licences"]["data"], rel["licences"]["code"]], "keywords": KEYWORDS}
    if ds.get("doi"):
        cff["doi"] = ds["doi"]
        cff["identifiers"] = [{"type": "doi", "value": ds["doi"], "description": "The dataset (this version)"}]
    if rel.get("repo_url"):
        cff["repository-code"] = rel["repo_url"]
    if rel.get("pages_url"):
        cff["url"] = rel["pages_url"]
    cff["preferred-citation"] = paper
    head = ("# PRD-10 FR-6: generated by `python -m paperc.release citation` from config/release.yaml and\n"
            "# config/dataset.yaml; edit those, not this file. Checked by `make cff-check` (cffconvert --validate).\n")
    creators = [{"name": f"{a['family-names']}, {a['given-names']}",
                 **({"affiliation": a["affiliation"]} if a.get("affiliation") else {}),
                 **({"orcid": a["orcid"].split("orcid.org/")[-1]} if a.get("orcid") else {})}
                for a in rel.get("authors") or []] or [{"name": PENDING_AUTHOR}]
    zen = {"upload_type": "dataset", "title": ds["name"], "version": str(ds["version"]), "creators": creators,
           "description": ("One row per published FPGA or ASIC implementation of a lightweight block cipher or an "
                           "Ascon variant, each value with a verbatim quote and page, normalized metrics, the "
                           "re-synthesis results, the code that built it and a comparison-table tool. Companion "
                           f"dataset of the paper \"{rel['paper']['title']}\"."),
           "license": rel["licences"]["data"].lower(), "keywords": KEYWORDS, "access_right": "open"}
    if rel["paper"].get("eprint"):
        zen["related_identifiers"] = [{"relation": "isSupplementTo", "scheme": "url",
                                       "identifier": f"https://eprint.iacr.org/{rel['paper']['eprint']}"}]
    return {"CITATION.cff": (head + yaml.safe_dump(cff, sort_keys=False, allow_unicode=True, width=110)).encode(),
            ".zenodo.json": (json.dumps(zen, indent=2, ensure_ascii=False) + "\n").encode()}


# ----------------------------------------------------------------------------- FR-9 outreach list

# Groups of library keys (paper/refs/must-cite.yaml); the people are read from the fetched BibTeX.
OUTREACH_PAPERS = [
    ("Closest reviews (share the dataset as a complement)", ["konstantopoulou2025review", "kaur2025survey",
                                                              "thakor2021lightweight", "elhajj2023analysis"]),
    ("Ascon designers and the NIST standard", ["dobraunig2021ascon", "turan2025asconbased"]),
    ("NIST LWC hardware API and benchmarking group (GMU)", ["kaps2019comprehensive", "mohajerani2023sca"]),
]
OUTREACH_CHANNELS = [  # each checked by a web lookup on Dec 18, 2026 (session log)
    ("NIST lwc-forum (unmoderated mailing list of NIST's Lightweight Cryptography project)",
     "https://csrc.nist.gov/projects/lightweight-cryptography/email-list"),
    ("ascon/ascon_collection (Ascon implementations and documents; suggest a link by issue or pull request)",
     "https://github.com/ascon/ascon_collection"),
    ("GitHub topic `lightweight-cryptography` (add the topic to the repository; no awesome list for lightweight "
     "cryptography was found)", "https://github.com/topics/lightweight-cryptography"),
]


def _bib_authors(bib: str, key: str) -> tuple[str, str]:
    import re  # noqa: PLC0415
    m = re.search(r"@\w+\{" + re.escape(key) + r",(.*?)\n\}", bib, re.S)
    if not m:
        return "", ""
    body = m.group(1)
    a = re.search(r"\bauthor\s*=\s*\{(.*?)\},\s*\n", body, re.S)
    t = re.search(r"\btitle\s*=\s*\{(.*?)\},\s*\n", body, re.S)
    clean = lambda x: re.sub(r"[{}]", "", re.sub(r"\s+", " ", x)).strip()  # noqa: E731
    names = [clean(n) for n in a.group(1).split(" and ")] if a else []
    return "; ".join(names), clean(t.group(1)) if t else ""


def outreach(base: Path, library: Path) -> str:
    """release/outreach.md: who gets the link and through which channel (FR-9). People come from the
    paper's fetched BibTeX and the designs' fetched metadata; results from resynth/results.csv.
    No e-mail address is collected: Vijay uses the contact the paper or repository itself gives."""
    import yaml  # noqa: PLC0415
    bib = library.read_text()
    out = ["# Outreach list (PRD-10 FR-9)", "",
           "Generated by `make outreach` from the paper's fetched BibTeX (`paper/refs/library.bib`), "
           "`designs/*/design.yaml` and `resynth/results.csv`. Vijay sends everything himself, after the "
           "release is public (C0, C5). The messages share the work and never ask anyone to cite it. "
           "No address is collected here: use the contact the paper or the repository gives.", ""]
    for title, keys in OUTREACH_PAPERS:
        out += [f"## {title}", "", "| Work (library key) | Authors (fetched metadata) | Channel |", "|---|---|---|"]
        for k in keys:
            who, t = _bib_authors(bib, k)
            out.append(f"| {t or '[not in library]'} (`{k}`) | {who or '(organization)'} | the corresponding "
                       "author's address printed in the paper |")
        out.append("")
    res = _csv_dicts(base / "resynth/results.csv")
    out += ["## Authors of the re-synthesized open designs (courtesy note with their design's result)", "",
            "| Design | Repository (pinned commit) | Licence | Result in our flow | Channel |", "|---|---|---|---|---|"]
    for p in sorted((base / "designs").glob("*/design.yaml")):
        d = yaml.safe_load(p.read_text()) or {}
        if d.get("own"):
            continue
        up = d.get("repo") or {}
        url = up.get("url") or ""
        commit = str(up.get("commit") or "")[:10]
        lines = []
        for r in res:
            if r["design_id"] != p.parent.name:
                continue
            if r["status"] != "ok":
                lines.append(f"{r['target']}: {r['status']}")
                continue
            area = f"{r['ge']} GE" if r["ge"] else f"{r['luts']} LUTs"
            lines.append(f"{r['target']}: {area}" + (f", {r['fmax_mhz']} MHz" if r["fmax_mhz"] else ""))
        out.append(f"| `{p.parent.name}` | {url} ({commit}) | {up.get('licence')} | {'; '.join(lines)} | "
                   "an issue or discussion on the repository |")
    out += ["", "## Lists and forums", ""]
    out += [f"- {name}: {url}" for name, url in OUTREACH_CHANNELS]
    out.append("")
    return "\n".join(out)


def _csv_dicts(p: Path) -> list[dict]:
    return list(csv.DictReader(io.StringIO(p.read_text()))) if p.exists() else []


# ----------------------------------------------------------------------------- CLI

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="paperc.release", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("dataset")
    s.add_argument("--base", type=Path, default=REPO)
    s.add_argument("--out", type=Path, default=None)
    s = sub.add_parser("purity")
    s.add_argument("tree", type=Path)
    s.add_argument("--fresh", type=Path, default=None)
    s = sub.add_parser("outreach")
    s.add_argument("--base", type=Path, default=REPO)
    s.add_argument("--library", type=Path, default=Path("/paper/refs/library.bib"))
    s = sub.add_parser("citation")
    s.add_argument("--base", type=Path, default=REPO)
    s = sub.add_parser("mirror")
    s.add_argument("--repo", type=Path, default=REPO)
    s.add_argument("--out", type=Path, default=REPO / "release/anon")
    s.add_argument("--identity", type=Path, default=REPO / ".identity.yaml")
    s.add_argument("--rules", type=Path, default=REPO / "config/mirror.yaml")
    s.add_argument("--day", required=True, help="commit date, e.g. 2026-12-19T00:00:00+0000")
    s = sub.add_parser("mirror-residue")
    s.add_argument("tree", type=Path)
    s.add_argument("--rules", type=Path, default=REPO / "config/mirror.yaml")
    s = sub.add_parser("check")
    s.add_argument("--repo", type=Path, default=REPO)
    s.add_argument("--spec", type=Path, default=None, help="default: <repo>/release/paper/claims/spec.yaml")
    s = sub.add_parser("history")
    s.add_argument("--repo", type=Path, default=REPO)
    s = sub.add_parser("archive")
    s.add_argument("--repo", type=Path, default=REPO)
    s.add_argument("--out", type=Path, default=REPO / "build/release")
    s = sub.add_parser("hf")
    s.add_argument("--base", type=Path, default=REPO)
    s.add_argument("--out", type=Path, default=REPO / "build/release/hf")
    s = sub.add_parser("hf-check")
    s.add_argument("folder", type=Path)
    a = ap.parse_args(argv)

    if a.cmd == "dataset":
        files = export_dataset(a.base)
        out = a.out or a.base / "data"
        write_files(out, files)
        print(f"release dataset: {len(files)} files -> {out}")
        return 0
    if a.cmd in ("purity", "history", "check"):
        if a.cmd == "check":
            fails = fresh_check(a.repo, a.spec)
        else:
            fails = purity(a.tree, a.fresh) if a.cmd == "purity" else history_failures(a.repo)
        for f in fails[:200]:
            print("FAIL " + f)
        if len(fails) > 200:
            print(f"... and {len(fails) - 200} more")
        print(f"{a.cmd}: {'PASS' if not fails else f'FAIL ({len(fails)})'}")
        return 1 if fails else 0
    if a.cmd == "outreach":
        (a.base / "release").mkdir(exist_ok=True)
        (a.base / "release/outreach.md").write_text(outreach(a.base, a.library))
        print("release outreach: release/outreach.md")
        return 0
    if a.cmd == "citation":
        files = citation_files(a.base)
        write_files(a.base, files)
        print(f"release citation: {', '.join(sorted(files))}")
        return 0
    if a.cmd == "mirror":
        n = mirror(a.repo, a.out, a.identity, a.rules, a.day)
        print(f"release mirror: {n['files']} files ({n['dropped']} dropped, {n['renamed']} renamed, "
              f"{n['rewritten']} rewritten) -> {a.out}, one commit by Anonymous")
        return 0
    if a.cmd == "mirror-residue":
        import yaml  # noqa: PLC0415
        fails = mirror_residue(a.tree, yaml.safe_load(a.rules.read_text()))
        for f in fails:
            print("FAIL " + f)
        print(f"mirror-residue: {'PASS' if not fails else f'FAIL ({len(fails)})'}")
        return 1 if fails else 0
    if a.cmd == "archive":
        import yaml  # noqa: PLC0415
        version = yaml.safe_load((a.repo / "config/dataset.yaml").read_text())["version"]
        name = yaml.safe_load((a.repo / "config/release.yaml").read_text()).get("repo_name") or "lighthw"
        tgz = archive(a.repo, a.out, version, name)
        print(f"release archive: {tgz} sha256 {sha256(tgz)}")
        return 0
    if a.cmd == "hf":
        files = hf_folder(a.base, a.out)
        print(f"release hf: {len(files)} files -> {a.out}")
        return 0
    if a.cmd == "hf-check":
        lines = hf_check(a.folder)
        print("\n".join(lines))
        return 1 if any(x.startswith("FAIL") for x in lines) else 0
    return 2


if __name__ == "__main__":
    from paperc.release import main as _main
    sys.exit(_main())
