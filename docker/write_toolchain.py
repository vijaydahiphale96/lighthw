"""PRD-01 FR-3: print /opt/paperc/toolchain.json for the image being built.

Adapted from paper-a/harness/docker/write_toolchain.py. Deterministic on purpose: no
timestamps, build IDs or image digest (edit E3: a build can't know its own digest), so a
rebuild from the same pins gives a byte-identical file (AC-2). Runs record the image ID
next to their copy of this file at run time (paperc.runmeta).
"""

import json
import os
import subprocess
import sys
from importlib import metadata

# FR-2 tools. Every entry must answer, or check-env fails.
TOOLS = {
    "python": [sys.executable, "--version"],
    "pdftotext": ["pdftotext", "-v"],
    "pdflatex": ["pdflatex", "--version"],
    "latexmk": ["latexmk", "--version"],
    "biber": ["biber", "--version"],
    "node": ["node", "--version"],
    "iverilog": ["iverilog", "-V"],
    "vvp": ["vvp", "-V"],
    "verilator": ["verilator", "--version"],
    "yosys": ["yosys", "-V"],
    "yosys-abc": ["yosys-abc", "-h"],
    "nextpnr-ice40": ["nextpnr-ice40", "--version"],
    "nextpnr-ecp5": ["nextpnr-ecp5", "--version"],
    "ghdl": ["ghdl", "--version"],
    "cffconvert": ["cffconvert", "--version"],
    "make": ["make", "--version"],
    "git": ["git", "--version"],
    "curl": ["curl", "--version"],
}


def first_line(cmd: list[str]) -> str | None:
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except FileNotFoundError:
        return None
    for text in (out.stdout, out.stderr):
        for line in text.splitlines():
            if line.strip():
                return line.strip()
    return None


def ghdl_plugin() -> str | None:
    """The GHDL Yosys plugin loads and registers the `ghdl` command."""
    out = subprocess.run(["yosys", "-q", "-m", "ghdl", "-p", "help ghdl"],
                         capture_output=True, text=True, timeout=60)
    return "loaded" if out.returncode == 0 else None


def dpkg_versions() -> dict[str, str]:
    out = subprocess.run(
        ["dpkg-query", "-W", "-f", "${Package}:${Architecture}\t${Version}\n"],
        capture_output=True, text=True, check=True,
    ).stdout
    return dict(sorted(line.split("\t") for line in out.splitlines() if line))


def main() -> None:
    env = os.environ
    tools = {name: first_line(cmd) for name, cmd in TOOLS.items()}
    tools["yosys-ghdl-plugin"] = ghdl_plugin()
    manifest = {
        "schema": 1,
        "arch": env["TARGETARCH"],
        "base_image": env["BASE_IMAGE"],
        "apt_snapshot": open("/opt/paperc/apt-snapshot.txt").read().strip(),
        "pins": {
            "oss_cad_suite_release": env["OSSCAD_DATE"],
            "oss_cad_suite_sha256": env["OSSCAD_SHA256"],
            "node_release": env["NODE_VERSION"],
            "nangate45_commit": env["NANGATE_COMMIT"],
            "nangate45_lib_sha256": env["NANGATE_LIB_SHA256"],
            "iacrj_zip_sha256": env["IACRJ_SHA256"],
            "iacrcc_zip_sha256": env["IACRCC_SHA256"],
            "ghdl_release": env["GHDL_VERSION"],
            "ghdl_yosys_plugin_commit": env["GHDL_PLUGIN_COMMIT"],
        },
        "tools": tools,
        "python_packages": dict(sorted(
            (d.metadata["Name"].lower(), d.version) for d in metadata.distributions()
        )),
        "dpkg": dpkg_versions(),
    }
    json.dump(manifest, sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
