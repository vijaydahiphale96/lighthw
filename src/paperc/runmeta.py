"""PRD-01 FR-3 (edit E3): copy the image's toolchain.json into a run's output folder and
record the image ID next to it (a build can't know its own digest, so it's added here).

    from paperc import runmeta; runmeta.write(out_dir)

Written fresh for Paper C (Paper A's runmeta depends on its sandbox module).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

TOOLCHAIN = Path(os.environ.get("PAPERC_TOOLCHAIN", "/opt/paperc/toolchain.json"))


def git_commit(repo: Path) -> str | None:
    try:
        out = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"],
                             capture_output=True, text=True, timeout=30)
    except FileNotFoundError:
        return None
    return out.stdout.strip() or None


def git_dirty(repo: Path) -> bool | None:
    try:
        out = subprocess.run(["git", "-C", str(repo), "status", "--porcelain"],
                             capture_output=True, text=True, timeout=30)
    except FileNotFoundError:
        return None
    return bool(out.stdout.strip()) if out.returncode == 0 else None


def write(out_dir: Path, repo: Path = Path("/work")) -> dict:
    """Copy toolchain.json into out_dir and write runmeta.json beside it."""
    out_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(TOOLCHAIN, out_dir / "toolchain.json")
    meta = {
        "image_id": os.environ.get("PAPERC_IMAGE_ID"),
        "mode": os.environ.get("PAPERC_MODE"),
        "harness_commit": git_commit(repo),
        "harness_dirty": git_dirty(repo),
        "started_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    (out_dir / "runmeta.json").write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n")
    return meta
