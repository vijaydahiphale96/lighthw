"""PRD-01 FR-7: `make check-env`, run inside the image in tool mode. Prints PASS/FAIL per check.

Checks: tool mode has no network; every tool in toolchain.json answers; a tiny Verilog module
simulates in Icarus and synthesizes in Yosys, nextpnr-ice40 and nextpnr-ecp5; a tiny VHDL
module converts to Verilog through the GHDL Yosys plugin and simulates in Icarus; the
Nangate45 liberty loads in Yosys and maps a design; latexmk builds both warm-up files
(iacrj, iacrcc) and both official templates, through BibTeX and through biber, offline (edit E7); node and
cffconvert run; pdftotext reads the PDF latexmk made; the Python packages import; the copied module tests pass; .env is git-ignored.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path("/work")
TOOLCHAIN = Path("/opt/paperc/toolchain.json")
WARM = Path("/opt/paperc/warm")
TEX = Path(os.environ.get("PAPERC_TEX", "/opt/paperc/tex"))
LIB = os.environ.get("PAPERC_LIB_NANGATE45", "/opt/paperc/lib/nangate45/NangateOpenCellLibrary_typical.lib")

COUNTER_V = """\
module counter(input clk, input rst, output reg [3:0] q);
  always @(posedge clk) if (rst) q <= 4'd0; else q <= q + 4'd1;
endmodule
"""
COUNTER_TB = """\
module tb;
  reg clk = 0, rst = 1; wire [3:0] q;
  counter dut(.clk(clk), .rst(rst), .q(q));
  always #1 clk = ~clk;
  initial begin
    #2 rst = 0;
    #20 $display("Q=%0d", q);
    $finish;
  end
endmodule
"""
XOR_VHD = """\
library ieee; use ieee.std_logic_1164.all;
entity xor4 is port (a, b : in std_logic_vector(3 downto 0); y : out std_logic_vector(3 downto 0)); end;
architecture rtl of xor4 is begin y <= a xor b; end;
"""
XOR_TB = """\
module tb;
  reg [3:0] a = 4'b1100, b = 4'b1010; wire [3:0] y;
  xor4 dut(.a(a), .b(b), .y(y));
  initial begin #1 $display("Y=%b", y); $finish; end
endmodule
"""

results: list[tuple[str, bool, str]] = []


def run(cmd: list[str] | str, cwd: Path, timeout: int = 600) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout,
                          shell=isinstance(cmd, str))


def record(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok, detail))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail else ""), flush=True)


def tail(p: subprocess.CompletedProcess, n: int = 3) -> str:
    lines = (p.stdout + p.stderr).strip().splitlines()
    return " | ".join(lines[-n:])


def check_no_network() -> None:
    try:
        socket.create_connection(("1.1.1.1", 443), timeout=3).close()
        record("tool mode has no network", False, "connected to 1.1.1.1:443")
    except OSError as e:
        record("tool mode has no network", True, type(e).__name__)


def check_tools() -> dict:
    tc = json.loads(TOOLCHAIN.read_text())
    missing = [k for k, v in tc["tools"].items() if not v]
    record("toolchain.json: every tool recorded", not missing, ", ".join(missing) or f"{len(tc['tools'])} tools")
    sys.path.insert(0, "/opt/paperc")
    from write_toolchain import TOOLS, first_line  # noqa: PLC0415 (same commands as the manifest)
    bad = [k for k, cmd in TOOLS.items() if first_line(cmd) != tc["tools"].get(k)]
    record("every tool answers as recorded", not bad, ", ".join(bad) or "versions match toolchain.json")
    return tc


def check_verilog(w: Path) -> None:
    (w / "counter.v").write_text(COUNTER_V)
    (w / "tb.v").write_text(COUNTER_TB)
    p = run(["iverilog", "-g2012", "-o", "sim", "tb.v", "counter.v"], w)
    s = run(["vvp", "-n", "sim"], w) if p.returncode == 0 else p
    record("Icarus simulates a Verilog counter", "Q=10" in s.stdout, s.stdout.strip() or tail(s))
    p = run(["yosys", "-q", "-p", "read_verilog counter.v; synth -top counter; stat"], w)
    record("Yosys synthesizes it", p.returncode == 0, tail(p, 1) if p.returncode else "synth ok")
    p = run(["yosys", "-q", "-p", "read_verilog counter.v; synth_ice40 -top counter -json ice40.json"], w)
    n = run(["nextpnr-ice40", "--hx1k", "--package", "tq144", "--json", "ice40.json",
             "--asc", "ice40.asc", "--seed", "1"], w) if p.returncode == 0 else p
    record("nextpnr-ice40 places and routes it", n.returncode == 0 and (w / "ice40.asc").exists(),
           _fmax(n) or tail(n))
    p = run(["yosys", "-q", "-p", "read_verilog counter.v; synth_ecp5 -top counter -json ecp5.json"], w)
    n = run(["nextpnr-ecp5", "--25k", "--package", "CABGA256", "--json", "ecp5.json",
             "--textcfg", "ecp5.config", "--seed", "1"], w) if p.returncode == 0 else p
    record("nextpnr-ecp5 places and routes it", n.returncode == 0 and (w / "ecp5.config").exists(),
           _fmax(n) or tail(n))


def _fmax(p: subprocess.CompletedProcess) -> str:
    m = re.findall(r"Max frequency for clock '[^']*': ([\d.]+ MHz)", p.stderr + p.stdout)
    return f"Fmax {m[-1]}" if m else ""


def check_vhdl(w: Path) -> None:
    (w / "xor4.vhd").write_text(XOR_VHD)
    (w / "tbx.v").write_text(XOR_TB)
    p = run(["yosys", "-q", "-m", "ghdl", "-p",
             "ghdl --std=08 xor4.vhd -e xor4; write_verilog -noattr xor4_conv.v"], w)
    ok = p.returncode == 0 and (w / "xor4_conv.v").exists()
    record("GHDL plugin converts VHDL to Verilog", ok, tail(p, 1) if not ok else "xor4_conv.v written")
    if ok:
        c = run(["iverilog", "-g2012", "-o", "simx", "tbx.v", "xor4_conv.v"], w)
        s = run(["vvp", "-n", "simx"], w) if c.returncode == 0 else c
        record("Icarus simulates the converted VHDL", "Y=0110" in s.stdout, s.stdout.strip() or tail(s))
    else:
        record("Icarus simulates the converted VHDL", False, "conversion failed")


def check_liberty(w: Path) -> None:
    p = run(["yosys", "-p",
             f"read_liberty -lib {LIB}; read_verilog counter.v; synth -top counter; "
             f"dfflibmap -liberty {LIB}; abc -liberty {LIB}; opt_clean; stat -liberty {LIB}"], w)
    m = re.findall(r"Chip area for (?:top )?module '\\?counter': ([\d.]+)", p.stdout)
    record("Nangate45 liberty loads and maps the counter", p.returncode == 0 and bool(m),
           f"{m[-1]} um^2" if m else tail(p))


def latexmk(d: Path, name: str) -> tuple[subprocess.CompletedProcess, Path]:
    p = run(["latexmk", "-pdf", "-interaction=nonstopmode", "-halt-on-error", name], d)
    return p, d / name.replace(".tex", ".pdf")


def tex_errors(d: Path, name: str, p: subprocess.CompletedProcess) -> str:
    log = d / name.replace(".tex", ".log")
    errs = [l for l in log.read_text(errors="replace").splitlines() if l.startswith("!")] if log.exists() else []
    return " | ".join(errs[:2]) or tail(p, 2)


def check_tex(w: Path) -> Path | None:
    """Edit E7: TeX Live, offline. Warm-up files, then each official template through biber."""
    pdf = None
    for name in ("latex-warm-iacrj.tex", "latex-warm-iacrcc.tex"):
        shutil.copy(WARM / name, w / name)
        p, out = latexmk(w, name)
        ok = p.returncode == 0 and out.exists()
        record(f"latexmk builds {name} offline", ok, "" if ok else tex_errors(w, name, p))
        pdf = pdf or (out if ok else None)
    # Each official template, both bibliography paths: as shipped (BibTeX, the classes'
    # default) and with the `biblatex` class option (biber), using standard biblatex usage:
    # \addbibresource in the preamble and \printbibliography in place of \bibliography.
    templates = (("iacrj", "iacrj-template.tex", "iacrj-doc",
                  "journal=tosc,version=preprint", "journal=tches,version=submission"),
                 ("iacrcc", "template.tex", "template", "\\documentclass{iacrcc}", None))
    for cls, name, bib, old, new in templates:
        for engine in ("bibtex", "biber"):
            d = w / f"tpl-{cls}-{engine}"
            shutil.copytree(TEX / cls, d)
            t = (d / name).read_text()
            if new:
                t = t.replace(old, new + (",biblatex" if engine == "biber" else ""))
            elif engine == "biber":
                t = t.replace(old, "\\documentclass[biblatex]{iacrcc}")
            if engine == "biber":
                t = t.replace("\\begin{document}", f"\\addbibresource{{{bib}.bib}}\n\\begin{{document}}", 1)
                t = t.replace(f"\\bibliography{{{bib}}}", "\\printbibliography")
            (d / name).write_text(t)
            p, out = latexmk(d, name)
            log = p.stdout + p.stderr
            ran = f"applying rule '{engine}" in log
            ok = p.returncode == 0 and out.exists() and (d / name.replace(".tex", ".bbl")).exists() and ran
            label = f"{cls} official template builds with {engine}" + (" (journal=tches, submission)" if new else "")
            record(label, ok, "" if ok else (tex_errors(d, name, p) if not ran or p.returncode else f"{engine} did not run"))
    return pdf


def check_pdftotext(w: Path, pdf: Path | None) -> None:
    if pdf is None:
        record("pdftotext reads a sample PDF", False, "no PDF from latexmk")
        return
    p = run(["pdftotext", "-layout", str(pdf), "-"], w)
    record("pdftotext reads a sample PDF", p.returncode == 0 and "Warm-up" in p.stdout, tail(p, 1) if p.returncode else "")


def check_misc(w: Path) -> None:
    p = run(["node", "-e", "console.log(JSON.stringify({ok: 1 + 1}))"], w)
    record("node runs", p.stdout.strip() == '{"ok":2}', p.stdout.strip() or tail(p))
    p = run(["cffconvert", "--version"], w)
    record("cffconvert runs", p.returncode == 0, p.stdout.strip() or tail(p))
    mods = ["httpx", "yaml", "pandas", "pyarrow", "scipy", "matplotlib", "pypdf", "jsonschema", "pytest", "datasets"]
    p = run([sys.executable, "-c", "import " + ", ".join(mods)], w)
    record("Python packages import", p.returncode == 0, tail(p, 1) if p.returncode else f"{len(mods)} packages")


def check_tests() -> None:
    p = run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"], REPO, timeout=1800)
    summary = (p.stdout.strip().splitlines() or ["no output"])[-1]
    record("copied module tests pass", p.returncode == 0, summary)


def check_env_ignored() -> None:
    p = run(["git", "check-ignore", "-q", ".env"], REPO)
    q = run(["git", "ls-files", "--error-unmatch", ".env"], REPO)
    record(".env is ignored by git", p.returncode == 0 and q.returncode != 0,
           "ignored, not tracked" if p.returncode == 0 else "not ignored")


def main() -> int:
    if os.environ.get("PAPERC_MODE") != "tool":
        print("check-env runs in tool mode only (make check-env)", file=sys.stderr)
        return 2
    check_no_network()
    check_tools()
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR", "/tmp")) as d:
        w = Path(d)
        check_verilog(w)
        check_vhdl(w)
        check_liberty(w)
        pdf = check_tex(w)
        check_pdftotext(w, pdf)
        check_misc(w)
    check_tests()
    check_env_ignored()
    failed = [n for n, ok, _ in results if not ok]
    print(f"\ncheck-env: {len(results) - len(failed)}/{len(results)} PASS" + (f"; FAIL: {', '.join(failed)}" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
