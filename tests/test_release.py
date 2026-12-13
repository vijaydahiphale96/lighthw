"""PRD-20: release tooling (FR-6, FR-9, FR-12, AC-3 compare)."""
from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import pytest

from paperc import release as R


def _tree(tmp: Path, files: dict[str, str | bytes]) -> Path:
    for rel, content in files.items():
        p = tmp / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content.encode() if isinstance(content, str) else content)
    return tmp


CLEAN = {
    "src/paperc/pilot.py": "RUN = 'pilot-1'  # code naming a pilot run is not data\n",
    "config/run-pilot-1.yaml": "run_id: pilot-1\n",
    "results/paper-2/tables/T1.csv": "row,n\n# run: paper-2\n",
    "runs/paper-2/RUNLOG.md": "make pilot-controls RUN_ID=paper-2 passed\n",
    "dataset/data/labels.jsonl": '{"sample_id": "paper-2/m/ascon/zero_shot/00"}\n',
}


def test_clean_tree_passes(tmp_path):
    assert R.purity(_tree(tmp_path, CLEAN), ["pilot-1"]) == []


@pytest.mark.parametrize("rel,content", [
    ("dataset/data/labels.jsonl", '{"sample_id": "pilot-1/m/ascon/zero_shot/00"}\n'),
    ("results/paper-2/summary.md", "borrowed from pilot-1\n"),
    ("runs/paper-2/budget.json", '{"note": "pilot-7b"}\n'),
])
def test_pilot_run_id_fails(tmp_path, rel, content):
    fails = R.purity(_tree(tmp_path, {**CLEAN, rel: content}))
    assert len(fails) == 1 and fails[0].startswith(rel) and "pilot run ID" in fails[0]


def test_named_pilot_id_without_digit(tmp_path):
    t = _tree(tmp_path, {**CLEAN, "dataset/x.jsonl": '{"run": "pilot-gpt4o"}\n'})
    assert R.purity(t) == []                       # the pattern alone needs a digit
    assert R.purity(t, ["pilot-gpt4o"])            # a known pilot folder name is caught


def test_pilot_id_inside_zip(tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("taint.jsonl", '{"sample_id": "pilot-1/x"}\n')
    fails = R.purity(_tree(tmp_path, {**CLEAN, "runs/paper-2/ci-artifacts/x86-taint.zip": buf.getvalue()}))
    assert len(fails) == 1 and "x86-taint.zip!taint.jsonl" in fails[0]


@pytest.mark.parametrize("rel", ["agent-log/2026-12-09.md", "gates/G4.md", ".identity.yaml",
                                 "docs/.reviewed-titles.txt", ".env", "sub/agent-log/x.md"])
def test_agent_and_private_files_fail(tmp_path, rel):
    fails = R.purity(_tree(tmp_path, {**CLEAN, rel: "x\n"}))
    assert len(fails) == 1 and "agent or private file" in fails[0]


@pytest.mark.parametrize("rel", ["runs/paper-1/generations.jsonl", "results/pilot-1/T1.csv",
                                 "runs/controls/labels.jsonl"])
def test_unreleased_run_folder_fails(tmp_path, rel):
    fails = R.purity(_tree(tmp_path, {**CLEAN, rel: "{}\n"}))
    assert len(fails) == 1 and "is not released" in fails[0]


def test_tool_names_are_not_run_ids(tmp_path):
    t = _tree(tmp_path, {**CLEAN, "results/paper-2/summary.md": "pilot-controls, pilot.py, copilot-1x\n"})
    assert R.purity(t) == []


def test_compare_ignores_only_claims(tmp_path):
    a = _tree(tmp_path / "a", {"tables/T1.csv": "1\n", "claims.yaml": "x\n"})
    b = _tree(tmp_path / "b", {"tables/T1.csv": "1\n", "claims.yaml": "y\n"})
    assert R.compare(a, b)["identical"]
    (b / "tables" / "T1.csv").write_text("2\n")
    r = R.compare(a, b)
    assert not r["identical"] and r["differs"] == ["tables/T1.csv"]
    (b / "tables" / "T1.csv").write_text("1\n")
    (b / "figures").mkdir()
    (b / "figures" / "F1.csv").write_text("extra\n")
    assert R.compare(a, b)["differs"] == ["figures/F1.csv"]


def test_policy_is_fail_closed(tmp_path):
    p = tmp_path / "release.yaml"
    p.write_text("run_id: paper-2\nraw_text: {default: hash, models: {m: publish}}\n")
    pol = R.load_policy(p)
    assert R._publish(pol, "m") and not R._publish(pol, "other")
    p.write_text("run_id: paper-2\nraw_text: {default: yes}\n")
    with pytest.raises(ValueError):
        R.load_policy(p)


def _mini_run(tmp: Path) -> Path:
    run = tmp / "runs" / "paper-9"
    prompt = "Implement Ascon."
    import hashlib
    sha = hashlib.sha256(prompt.encode()).hexdigest()
    raw = {"request": {"messages": [{"role": "user", "content": prompt}]},
           "response": {"choices": [{"message": {"content": "```c\nint x;\n```"}}]}}
    files = {
        "raw/a__ascon__zero_shot__00__r0.json": json.dumps(raw),
        "raw/b__ascon__zero_shot__00__r0.json": json.dumps(raw),
        "generations.jsonl": "".join(json.dumps({
            "sample_id": f"paper-9/{m}/ascon/zero_shot/00", "model_key": m, "algo": "ascon",
            "condition": "zero_shot", "round": 0, "status": "ok",
            "raw_response_path": f"raw/{m}__ascon__zero_shot__00__r0.json"}) + "\n" for m in "ab"),
        "samples/a/ascon/zero_shot/00/round0/impl.c": "int x;\n",
        "samples/b/ascon/zero_shot/00/round0/impl.c": "int x;\n",
        "prompts.lock.json": json.dumps({"cells": {"ascon/zero_shot": sha}}),
        "env.json": json.dumps({"run_id": "paper-9", "toolchain": {"gcc": "14"}}),
        **{f"{n}.jsonl": "" for n in R.RECORD_FILES},
    }
    for rel, c in files.items():
        p = run / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(c)
    return run


def test_dataset_hashes_unless_published(tmp_path):
    run = _mini_run(tmp_path)
    pol = {"default": "hash", "models": {"a": "publish"}, "run_id": "paper-9", "version": "v1.0"}
    # Paper C: Paper A's oracle manifest lives in tests/fixtures/papera-repo (PRD-01 edit E2).
    counts = R.export_dataset(run, tmp_path / "ds", None, pol,
                              repo=Path(__file__).parent / "fixtures" / "papera-repo")
    assert counts["generations"] == 2 and counts["samples"] == 2 and counts["prompts"] == 1
    gens = {r["model_key"]: r for r in map(json.loads, (tmp_path / "ds/data/generations.jsonl").open())}
    assert gens["a"]["response_text"].startswith("```c") and gens["a"]["response_released"]
    assert gens["b"]["response_text"] is None and gens["b"]["response_sha256"] == gens["a"]["response_sha256"]
    samples = {r["model_key"]: r for r in map(json.loads, (tmp_path / "ds/data/samples.jsonl").open())}
    assert samples["a"]["content"] == "int x;\n" and samples["b"]["content"] is None


def test_readme_markers_roundtrip(tmp_path):
    p = tmp_path / "README.md"
    p.write_text(f"intro\n{R.BEGIN}\nold\n{R.END}\nrest\n")
    assert not R.write_readme_table(p, "| new |", check=True)
    R.write_readme_table(p, "| new |")
    assert R.write_readme_table(p, "| new |", check=True)
    assert p.read_text() == f"intro\n{R.BEGIN}\n| new |\n{R.END}\nrest\n"


def test_deterministic_tar(tmp_path):
    src = _tree(tmp_path / "pkg", {"a.txt": "1\n", "sub/b.txt": "2\n"})
    s1 = R._det_tar(src, tmp_path / "one.tar.gz", "pkg")
    import os
    import time
    os.utime(src / "a.txt", (time.time() + 100, time.time() + 100))
    s2 = R._det_tar(src, tmp_path / "two.tar.gz", "pkg")
    assert s1 == s2
    (src / "a.txt").write_text("changed\n")
    assert R._det_tar(src, tmp_path / "three.tar.gz", "pkg") != s1


def test_archive_refuses_hash_only_models_unless_candidate(tmp_path):
    run = _mini_run(tmp_path)
    pol = {"default": "hash", "models": {"a": "publish"}, "run_id": "paper-9", "version": "v1.0"}
    with pytest.raises(SystemExit, match="hash-only.*: b"):
        R.build_archive(tmp_path, tmp_path / "out", "c0ffee", "sha256:x", pol, candidate=False)
