"""Re-synthesis flow runner (PRD-06 FR-0 to FR-3).

Self-contained: Paper B copies `flow/` unchanged. Reads `designs/<id>/design.yaml`, runs
  1. simulation against the cipher's vectors (Icarus; VHDL first converted by Yosys + GHDL),
  2. asic-nangate45  (Yosys + ABC, Nangate45 Open Cell Library),
  3. ecp5-25f-ooc    (Yosys synth_ecp5 + nextpnr-ecp5 --out-of-context, seeds 1-5, median),
  4. xc7-synth, xc6s-synth (Yosys synth_xilinx, synthesis only),
and writes `report.json`. A design that fails simulation is not synthesized.

Usage:  python flow/resynth.py run designs/<id> --out resynth/<id>
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

FLOW = Path(__file__).resolve().parent
sys.path.insert(0, str(FLOW))

LIBERTY = os.environ.get("FLOW_LIBERTY", "/opt/paperc/lib/nangate45/NangateOpenCellLibrary_typical.lib")
NAND2 = "NAND2_X1"
TARGETS = ("asic-nangate45", "ecp5-25f-ooc", "xc7-synth", "xc6s-synth")
SEEDS = (1, 2, 3, 4, 5)
ECP5_FREQ_MHZ = 200          # pinned nextpnr timing target, the same for every design (FR-2); the
                             # achieved Fmax is reported whether or not the target is met
STABLE_CYCLES = 8            # edit R12
ABC_SCRIPT = "+strash;dch,-f;map,-B,0.9;topo;stime,-p"


class FlowError(Exception):
    pass


# --------------------------------------------------------------------------- helpers

def sh(cmd: list[str] | str, cwd: Path, log: Path | None = None, timeout: int = 3600) -> subprocess.CompletedProcess:
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout,
                       shell=isinstance(cmd, str))
    if log is not None:
        log.write_text(p.stdout + "\n--- stderr ---\n" + p.stderr)
    return p


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_design(ddir: Path) -> dict:
    d = yaml.safe_load((ddir / "design.yaml").read_text())
    d["_dir"] = ddir.resolve()
    for k in ("id", "kind", "cipher", "top", "sources", "language"):
        if k not in d:
            raise FlowError(f"design.yaml lacks {k}")
    return d


def liberty_areas(lib: str = LIBERTY) -> dict[str, float]:
    """Cell name -> area, read straight from the liberty file (independent of Yosys)."""
    areas, cell = {}, None
    for line in Path(lib).read_text(errors="replace").splitlines():
        m = re.match(r"\s*cell\s*\(\s*\"?([A-Za-z0-9_]+)\"?\s*\)", line)
        if m:
            cell = m.group(1)
            continue
        m = re.match(r"\s*area\s*:\s*([0-9.]+)", line)
        if m and cell and cell not in areas:
            areas[cell] = float(m.group(1))
    return areas


# --------------------------------------------------------------------------- front end

def prepare_sources(d: dict, work: Path) -> tuple[list[Path], str]:
    """Return the Verilog files the later steps read, and the Yosys read command.

    VHDL (FR-1.1, edit R8): Yosys + GHDL plugin elaborates the design and writes a Verilog
    netlist; that netlist is what Icarus simulates and every target synthesizes.
    """
    ddir = d["_dir"]
    srcs = [ddir / s for s in d["sources"]]
    for s in srcs:
        if not s.exists():
            raise FlowError(f"missing source {s}")
    lang = d["language"]
    if lang == "vhdl":
        std = d.get("vhdl_std", "08")
        files = " ".join(str(s) for s in srcs)
        net = work / "vhdl_netlist.v"
        script = (f"ghdl --std={std} -fsynopsys {files} -e {d['vhdl_top'] if 'vhdl_top' in d else d['top']}; "
                  f"hierarchy -top {d['top']}; proc; flatten; opt_clean; "
                  f"write_verilog -noattr {net}")
        p = sh(["yosys", "-m", "ghdl", "-q", "-l", str(work / "ghdl.log"), "-p", script], work)
        if p.returncode != 0 or not net.exists():
            raise FlowError("ghdl-conversion: " + (p.stderr or p.stdout)[-800:])
        return [net], f"read_verilog {net}"
    inc = " ".join(f"-I{ddir / i}" for i in d.get("include", []))
    chp = ""
    if d.get("parameters"):
        chp = "; chparam " + " ".join(f"-set {k} {v}" for k, v in d["parameters"].items()) + f" {d['top']}"
    sv = "-sv " if lang == "systemverilog" else ""
    defs = " ".join(f"-D{x}" for x in d.get("defines", []))
    read = f"read_verilog {sv}{defs} {inc} " + " ".join(str(s) for s in srcs) + chp
    if lang == "systemverilog" and d.get("sv_frontend") == "slang":
        # Opt-in per design (Dec 17, ascon-lascon): the slang plugin in the image elaborates
        # SystemVerilog that Yosys's own reader rejects; the netlist is then used as below.
        net = work / "sv_netlist.v"
        files = " ".join(str(s) for s in srcs)
        p = sh(["yosys", "-m", "slang", "-q", "-l", str(work / "sv.log"), "-p",
                f"read_slang {defs} --top {d['top']} {files}; hierarchy -top {d['top']}; proc; flatten; "
                f"bwmuxmap; opt_clean; write_verilog -noattr {net}"], work)
        if p.returncode != 0 or not net.exists():
            raise FlowError("sv-conversion (slang): " + (p.stderr or p.stdout)[-800:])
        return [net], f"read_verilog {net}"
    if lang == "systemverilog":
        # Like VHDL (FR-1.1): Icarus does not read every SystemVerilog construct, so Yosys
        # elaborates the design and writes a Verilog netlist that both simulation and synthesis use.
        net = work / "sv_netlist.v"
        p = sh(["yosys", "-q", "-l", str(work / "sv.log"), "-p",
                f"{read}; hierarchy -top {d['top']}; proc; flatten; opt_clean; write_verilog -noattr {net}"], work)
        if p.returncode != 0 or not net.exists():
            raise FlowError("sv-conversion: " + (p.stderr or p.stdout)[-800:])
        return [net], f"read_verilog {net}"
    return srcs, read


# --------------------------------------------------------------------------- simulation

FF_CELL = ("$_DFF_", "$_DFFE_", "$_SDFF_", "$_SDFFE_", "$_SDFFCE_", "$_ALDFF_", "$_ALDFFE_", "$_DFFSR_",
           "$_DFFSRE_", "$_DLATCH_", "$_SR_")


def sim_netlist(d: dict, read_cmd: str, work: Path) -> tuple[Path, int]:
    """Edit R17 (Dec 17): the netlist Icarus simulates, and the design's RTL register bits.

    Every design is simulated from a Yosys netlist of its RTL in which every register starts at 0
    (`setundef -zero -init`), as FPGA flip-flops do at power-up; undefined constants also become 0.
    Synthesis does not read this netlist. The RTL register bits (edit R16, flip-flops before any
    synthesis) are counted on the same netlist before the start values are set.
    """
    net, st = work / "sim_netlist.v", work / "rtl_stat.json"
    p = sh(["yosys", "-q", "-l", str(work / "simnet.log"), "-p",
            f"{read_cmd}; hierarchy -top {d['top']}; proc; flatten; opt_clean; "
            f"design -save pre; simplemap; tee -q -o {st} stat -json; design -load pre; "
            f"memory_collect; setundef -zero -init; write_verilog -noattr {net}"], work)
    if p.returncode != 0 or not net.exists():
        raise FlowError("sim-netlist: " + (p.stderr or p.stdout)[-800:])
    cells: dict[str, int] = {}
    for m in json.loads(st.read_text())["modules"].values():
        for k, v in m.get("num_cells_by_type", {}).items():
            cells[k] = cells.get(k, 0) + v
    return net, sum(v for k, v in cells.items() if k.startswith(FF_CELL))


def simulate(d: dict, vectors: list[dict], work: Path, hdl: list[Path]) -> dict:
    kind = d["kind"]
    ddir = d["_dir"]
    adapter = ddir / d.get("adapter", "tb_adapter.v")
    if kind == "block":
        from tbgen import block_vectors_hex, block_tb
        (work / "vectors.hex").write_text(block_vectors_hex(vectors, d))
        (work / "tb.v").write_text(block_tb(d, len(vectors)))
        tb = [work / "tb.v", adapter]
    elif kind == "ascon":
        from tbgen import ascon_vectors_hex
        (work / "vectors.hex").write_text(ascon_vectors_hex(vectors, d))
        tb = [adapter]
    else:
        raise FlowError(f"unknown kind {kind}")
    gen = "-g2012" if d["language"] == "systemverilog" or d.get("tb_sv") else "-g2012"
    incs = sum((["-I", str(ddir / i)] for i in d.get("include", [])), ["-I", str(ddir)])
    incs += [f"-D{x}" for x in d.get("defines", [])]
    p = sh(["iverilog", gen, "-o", "sim.vvp", "-s", "tb"] + incs + [str(x) for x in tb + hdl], work,
           work / "iverilog.log")
    if p.returncode != 0:
        return {"pass": False, "reason": "compile: " + (p.stderr or p.stdout)[-600:]}
    p = sh(["vvp", "-n", "sim.vvp"], work, work / "vvp.log", timeout=3600)
    if p.returncode != 0:
        return {"pass": False, "reason": "vvp: " + p.stderr[-600:]}
    if kind == "block":
        from check import check_block
        return check_block(d, vectors, p.stdout, STABLE_CYCLES)
    from check import check_ascon
    return check_ascon(d, vectors, p.stdout)


# --------------------------------------------------------------------------- targets

SEQ_CELLS = "$dff,$dffe,$sdff,$sdffe,$sdffce,$adff,$adffe,$aldff,$aldffe,$dffsr,$dffsre,$dlatch,$adlatch,$ff,$sr"


def needs_regwrap(d: dict, read_cmd: str, work: Path) -> bool:
    """FR-1.3: is there a path from an input to an output with no register on it?

    The input cone of every output is traced through combinational cells only (sequential
    cells stop the walk); any primary input reached is a combinational input-to-output path.
    """
    out = work / "comb_inputs.txt"
    p = sh(["yosys", "-q", "-p", f"{read_cmd}; hierarchy -top {d['top']}; prep -flatten -top {d['top']}; "
            f"tee -q -o {out} select -list o:* %ci*:-{SEQ_CELLS} i:* %i"], work)
    if p.returncode != 0:
        raise FlowError("regwrap check: " + (p.stderr or p.stdout)[-400:])
    clk = d.get("clock", "clk")
    hits = [l.strip() for l in out.read_text().splitlines() if l.strip()]
    hits = [h for h in hits if h.split("/")[-1] != clk and not h.endswith("/" + clk)]
    return bool(hits)


def synth_top(d: dict, read_cmd: str, work: Path) -> tuple[str, str, str]:
    """Return (read command, top module, note) for synthesis, adding regwrap.v if needed."""
    if d.get("regwrap") is False:
        return read_cmd, d["top"], ""
    if d.get("regwrap") or needs_regwrap(d, read_cmd, work):
        from tbgen import regwrap_instance
        wrap = work / "regwrap_top.v"
        wrap.write_text(regwrap_instance(d, read_cmd, work))
        return (read_cmd + f"; read_verilog {FLOW / 'shell' / 'regwrap.v'} {wrap}", "regwrap_top",
                "input-to-output path without a register: one input and one output register stage from flow/shell/regwrap.v (FR-1.3)")
    return read_cmd, d["top"], ""


# Edit R16 (Dec 17): in a design that has a read-only memory (an S-box table, for example), the
# ECP5 and Xilinx scripts turn every ROM into logic (memory_map -rom-only) just before the target's
# memory-mapping stage, whose memory_libmap ran out of memory on ROMs with many read ports. All
# stages before it run unchanged, and the generic ASIC flow already maps every memory to logic, so
# it is not touched. A design with no ROM gets exactly the scripts it had before R16.
def has_rom(read_cmd: str, top: str, work: Path) -> bool:
    """R16: does the design (after proc) have a memory with no write port?"""
    out = work / "roms.txt"
    p = sh(["yosys", "-q", "-p", f"{read_cmd}; hierarchy -top {top}; proc; memory_collect; "
            f"tee -q -o {out} select -list t:$mem_v2 r:WR_PORTS=0 %i"], work)
    if p.returncode != 0:
        raise FlowError("ROM check: " + (p.stderr or p.stdout)[-400:])
    return any(l.strip() for l in out.read_text().splitlines())


def _split(cmd: str, label: str, rom: bool, tail: str = "") -> str:
    """R16: the target's synthesis command, with ROMs mapped to logic just before `label`."""
    if not rom:
        return cmd + tail
    return f"{cmd} -run :{label}; memory_map -rom-only; {cmd} -run {label}:{tail}"


def run_asic(read_cmd: str, top: str, work: Path) -> dict:
    t = work / "asic"
    t.mkdir(exist_ok=True)
    script = (f"{read_cmd}; hierarchy -top {top}; synth -top {top} -flatten; "
              f"dfflibmap -liberty {LIBERTY}; abc -liberty {LIBERTY} -script {ABC_SCRIPT}; "
              f"opt_clean; tee -o stat.json stat -json -liberty {LIBERTY}; write_verilog -noattr netlist.v")
    p = sh(["yosys", "-l", "yosys.log", "-q", "-p", script], t)
    if p.returncode != 0:
        return {"status": "tool-error", "note": (p.stderr or p.stdout)[-400:]}
    st = json.loads((t / "stat.json").read_text())["design"]
    areas = liberty_areas()
    ge = st["area"] / areas[NAND2]
    cells = st["num_cells_by_type"]
    ffs = sum(n for c, n in cells.items() if re.match(r"(DFF|SDFF|DLH|DLL)", c))
    log = (t / "yosys.log").read_text()
    delays = [float(x) for x in re.findall(r"ABC: WireLoad.*?Delay =\s*([0-9.]+) ps", log)]
    depth_runs = re.findall(r"((?:ABC: Path\s+\d+ --.*\n)+)", log)
    depth = max((len(r.strip().splitlines()) - 1 for r in depth_runs), default=0)
    delay = max(delays) if delays else None
    fmax = round(1e6 / delay, 3) if delay else None
    return {"status": "ok", "ge": round(ge, 2), "area_um2": round(st["area"], 3), "ffs": ffs,
            "cells": dict(sorted(cells.items())), "abc_delay_ps": delay, "logic_depth": depth,
            "fmax_mhz": fmax, "fmax_source": "abc-estimate",
            "note": "fmax estimate = 1 / ABC combinational delay (no flop, wire or clock overheads)"}


def run_ecp5(read_cmd: str, top: str, work: Path, rom: bool = False) -> dict:
    t = work / "ecp5"
    t.mkdir(exist_ok=True)
    p = sh(["yosys", "-l", "yosys.log", "-q", "-p",
            f"{read_cmd}; hierarchy -top {top}; " + _split(f"synth_ecp5 -top {top}", "map_ram", rom, " -json synth.json") + "; "
            "tee -o stat.json stat -json"], t)
    if p.returncode != 0:
        return {"status": "tool-error", "note": (p.stderr or p.stdout)[-400:]}
    runs = []
    for seed in SEEDS:
        rep = t / f"report-{seed}.json"
        q = sh(["nextpnr-ecp5", "--25k", "--package", "CABGA256", "--out-of-context", "--json", "synth.json",
                "--seed", str(seed), "--threads", "1", "--freq", str(ECP5_FREQ_MHZ), "--timing-allow-fail",
                "--report", rep.name,
                "-q", "--log", f"nextpnr-{seed}.log"], t)
        if q.returncode != 0 or not rep.exists():
            text = q.stderr + q.stdout + ((t / f"nextpnr-{seed}.log").read_text() if (t / f"nextpnr-{seed}.log").exists() else "")
            if re.search(r"(only has|exceed|Unable to place|available.*?used|too many)", text, re.I) and re.search(r"TRELLIS_(COMB|FF|SLICE)|cells? of type", text):
                return {"status": "does-not-fit", "note": "does not fit the ECP5-25F (24k LUTs)"}
            return {"status": "tool-error", "note": text[-400:]}
        r = json.loads(rep.read_text())
        util = r["utilization"]
        fm = [v["achieved"] for v in r.get("fmax", {}).values()]
        runs.append({"seed": seed, "fmax": min(fm) if fm else None,
                     "luts": util.get("TRELLIS_COMB", {}).get("used", 0),
                     "ffs": util.get("TRELLIS_FF", {}).get("used", 0),
                     "ramw": util.get("TRELLIS_RAMW", {}).get("used", 0),
                     "dp16kd": util.get("DP16KD", {}).get("used", 0)})
    fmaxes = [x["fmax"] for x in runs if x["fmax"] is not None]
    luts = {x["luts"] for x in runs}
    ffs = {x["ffs"] for x in runs}
    return {"status": "ok", "luts": max(luts), "ffs": max(ffs),
            "fmax_mhz": round(statistics.median(fmaxes), 3) if fmaxes else None,
            "fmax_source": "nextpnr-median-5-seeds", "seeds": runs,
            "note": "" if len(luts) == 1 and len(ffs) == 1 else "LUT/FF count differs between seeds; max reported",
            "brams": runs[0]["dp16kd"]}


XIL_LUT = re.compile(r"^(LUT[1-6]|INV)$")   # INV is placed as a LUT1
XIL_FF = re.compile(r"^FD(RE|SE|CE|PE|R|S|C|P|E)?$")


def run_xilinx(read_cmd: str, top: str, work: Path, family: str, rom: bool = False) -> dict:
    t = work / family
    t.mkdir(exist_ok=True)
    p = sh(["yosys", "-l", "yosys.log", "-q", "-p",
            f"{read_cmd}; hierarchy -top {top}; " + _split(f"synth_xilinx -family {family} -top {top} -noiopad -noclkbuf -flatten", "map_memory", rom) + "; "
            "tee -o stat.json stat -json; write_verilog -noattr netlist.v"], t)
    if p.returncode != 0:
        return {"status": "tool-error", "note": (p.stderr or p.stdout)[-400:]}
    cells = json.loads((t / "stat.json").read_text())["design"]["num_cells_by_type"]
    luts = sum(n for c, n in cells.items() if XIL_LUT.match(c))
    lutram = sum(n for c, n in cells.items() if c.startswith(("RAM", "SRL")))
    ffs = sum(n for c, n in cells.items() if XIL_FF.match(c))
    return {"status": "ok", "luts": luts + lutram, "luts_logic": luts, "luts_memory": lutram, "ffs": ffs,
            "cells": dict(sorted(cells.items())), "fmax_mhz": None, "fmax_source": "",
            "brams": sum(n for c, n in cells.items() if c.startswith("RAMB"))}


# --------------------------------------------------------------------------- main

def derived(d: dict, sim: dict, tgt: str, r: dict) -> None:
    """FR-1.4: throughput from the measured latency and the target's Fmax."""
    r["latency_cycles"] = sim.get("latency_cycles")
    r["throughput_mbps"] = None
    r["tput_per_area"] = None
    r["area_unit"] = {"asic-nangate45": "kGE", "ecp5-25f-ooc": "LUT"}.get(tgt, "LUT")
    if r.get("status") != "ok" or not r.get("fmax_mhz"):
        return
    bits = d["block_bits"] if d["kind"] == "block" else d["rate_bits"]
    cyc = sim.get("latency_cycles") if d["kind"] == "block" else sim.get("cycles_per_rate_block")
    if not cyc:
        return
    r["throughput_mbps"] = round(bits * r["fmax_mhz"] / cyc, 3)
    if tgt == "asic-nangate45":
        r["tput_per_area"] = round(r["throughput_mbps"] / (r["ge"] / 1000.0), 4)
    elif tgt == "ecp5-25f-ooc" and r.get("luts"):
        r["tput_per_area"] = round(r["throughput_mbps"] / r["luts"], 5)


def run(ddir: Path, out: Path, targets=TARGETS, vectors_dir: Path | None = None) -> dict:
    from vectors import load_vectors
    d = load_design(ddir)
    out.mkdir(parents=True, exist_ok=True)
    report = {"id": d["id"], "design": {k: v for k, v in d.items() if not k.startswith("_")},
              "sources_sha256": {s: sha256(ddir / s) for s in d["sources"]}}
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
        work = Path(tmp)
        try:
            hdl, read_cmd = prepare_sources(d, work)
        except FlowError as e:
            report["sim"] = {"pass": False, "reason": str(e)}
            report["status"] = "tool-error"
            report["targets"] = {}
            _write(out, report)
            return report
        try:
            vecs = load_vectors(d, vectors_dir)
        except FileNotFoundError:
            report["sim"] = {"pass": False, "reason": f"no official vectors for {d['vectors']} (FR-4, edit R5)"}
            report["status"] = "left-out"
            report["targets"] = {}
            _write(out, report)
            return report
        try:
            simnet, rtl_ffs = sim_netlist(d, read_cmd, work)
        except FlowError as e:
            report["sim"] = {"pass": False, "reason": str(e)}
            report["status"] = "tool-error"
            report["targets"] = {}
            _write(out, report)
            return report
        report["rtl_register_bits"] = rtl_ffs  # edit R16 (k): flip-flops in the RTL, before synthesis
        sim = simulate(d, vecs, work, [simnet])
        sim["model"] = "Yosys netlist of the RTL, every register starting at 0 (edit R17)"
        report["sim"] = sim
        report["targets"] = {}
        if not sim.get("pass"):
            report["status"] = "sim-fail"
            _write(out, report)
            return report
        report["status"] = "ok"
        sread, stop, wnote = synth_top(d, read_cmd, work)
        report["synth_top"] = stop
        report["regwrap_note"] = wnote
        rom = has_rom(sread, stop, work)
        report["rom_to_logic"] = rom  # edit R16: ECP5 and Xilinx only
        if stop == "regwrap_top" and sim.get("latency_cycles") is not None and d["kind"] == "block":
            # The input and output register stages are one block apart: the core's measured
            # latency plus one cycle is what the synthesized circuit needs per block.
            sim["core_latency_cycles"] = sim["latency_cycles"]
            sim["latency_cycles"] = sim["latency_cycles"] + 1
        for tgt in targets:
            if tgt == "asic-nangate45":
                r = run_asic(sread, stop, work)
            elif tgt == "ecp5-25f-ooc":
                r = run_ecp5(sread, stop, work, rom)
            elif tgt == "xc7-synth":
                r = run_xilinx(sread, stop, work, "xc7", rom)
            else:
                r = run_xilinx(sread, stop, work, "xc6s", rom)
            derived(d, sim, tgt, r)
            report["targets"][tgt] = r
            logdir = out / "logs" / tgt
            logdir.mkdir(parents=True, exist_ok=True)
            sub = {"asic-nangate45": "asic", "ecp5-25f-ooc": "ecp5", "xc7-synth": "xc7", "xc6s-synth": "xc6s"}[tgt]
            for f in (work / sub).glob("*.log"):
                shutil.copy(f, logdir / f.name)
        for f in ("iverilog.log",):
            if (work / f).exists():
                shutil.copy(work / f, out / f)
    _write(out, report)
    return report


def _write(out: Path, report: dict) -> None:
    (out / "report.json").write_text(json.dumps(report, indent=1, sort_keys=True, default=str) + "\n")
    tc = Path("/opt/paperc/toolchain.json")
    if tc.exists():
        shutil.copy(tc, out / "toolchain.json")
    (out / "runmeta.json").write_text(json.dumps({"image_id": os.environ.get("PAPERC_IMAGE_ID", "")}) + "\n")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("design")
    r.add_argument("--out", required=True)
    r.add_argument("--targets", default=",".join(TARGETS))
    a = ap.parse_args(argv)
    Path(os.environ.get("TMPDIR", "/tmp")).mkdir(parents=True, exist_ok=True)
    rep = run(Path(a.design), Path(a.out), tuple(a.targets.split(",")))
    print(f"{rep['id']}: {rep['status']}  " + "  ".join(
        f"{t}={v.get('status')}" for t, v in rep.get("targets", {}).items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
