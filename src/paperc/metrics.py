"""PRD-02 FR-9 – FR-11 (edit E5): comparison groups, derived metrics and the outlier rule.

Each formula is written once, here, and tested on the row fixtures (AC-2). PRD-04 uses
`recompute_throughput` for its consistency check, PRD-05 `outliers` for its sample, PRD-07
everything else. `protocol/normalization.md` states the same rules in prose.

Units: frequencies in MHz, throughput in Mbps, power in µW, energy in pJ/bit, area in GE.
  Mbps = bits × MHz / cycles;   pJ/bit = µW / Mbps.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from statistics import median

# --- FR-9 comparison groups -------------------------------------------------------------

# ASIC process-node buckets as ranges (edit E5): (label, lowest nm in the bucket).
NODE_BUCKETS = [("≥130", 130.0), ("90", 80.0), ("65", 55.0), ("45/40", 32.0), ("≤28", 0.0)]


def node_bucket(node_nm: float | None) -> str | None:
    if node_nm is None:
        return None
    if node_nm <= 0:
        raise ValueError(f"node_nm must be positive, got {node_nm}")
    for label, low in NODE_BUCKETS:
        # ≤31 nm: anything below 32 (28, 22, 16 ...); boundaries are whole nanometres
        if node_nm >= low:
            return label
    raise AssertionError("unreachable")


# FPGA part-number prefixes -> family (edit E5). Checked in order; first match wins.
# Zynq-7000 is counted as its programmable-logic family: Z-7007S..Z-7020 Artix-7,
# Z-7030 and up Kintex-7 (Xilinx DS190, Zynq-7000 SoC overview).
FAMILY_PATTERNS: list[tuple[str, str]] = [
    (r"^xc7z0?(007s|010|012s|014s|015|020)", "Artix-7"),
    (r"^xc7z0?(030|035|045|100)", "Kintex-7"),
    (r"^xc7a", "Artix-7"),
    (r"^xc7k", "Kintex-7"),
    (r"^xc7v", "Virtex-7"),
    (r"^xc7s", "Spartan-7"),
    (r"^xc6slx", "Spartan-6"),
    (r"^xc6v", "Virtex-6"),
    (r"^xc5v", "Virtex-5"),
    (r"^xc4v", "Virtex-4"),
    (r"^xc2vp", "Virtex-II Pro"),
    (r"^xc2v", "Virtex-II"),
    (r"^xc3s\d+e", "Spartan-3E"),
    (r"^xc3s\d+a", "Spartan-3A"),
    (r"^xc3s", "Spartan-3"),
    (r"^xc(ku|vu)\d+p", "UltraScale+"),
    (r"^xc(zu|au)", "UltraScale+"),
    (r"^xc(ku|vu)", "UltraScale"),
    (r"^ice40|^ice5", "iCE40"),
    (r"^lfe5", "ECP5"),
    (r"^lcmxo2", "MachXO2"),
    (r"^lcmxo3", "MachXO3"),
    (r"^ep2c", "Cyclone II"),
    (r"^ep3c", "Cyclone III"),
    (r"^ep4c", "Cyclone IV"),
    (r"^5c", "Cyclone V"),
    (r"^ep4s", "Stratix IV"),
    (r"^5s", "Stratix V"),
    (r"^10m", "MAX 10"),
]

# Family names as papers write them -> canonical family.
FAMILY_NAMES = {
    "artix7": "Artix-7", "kintex7": "Kintex-7", "virtex7": "Virtex-7", "spartan7": "Spartan-7",
    "spartan6": "Spartan-6", "virtex6": "Virtex-6", "virtex5": "Virtex-5", "virtex4": "Virtex-4",
    "virtexiipro": "Virtex-II Pro", "virtexii": "Virtex-II", "spartan3e": "Spartan-3E", "spartan3a": "Spartan-3A",
    "spartan3": "Spartan-3", "ultrascale+": "UltraScale+", "ultrascaleplus": "UltraScale+", "ultrascale": "UltraScale",
    "ice40": "iCE40", "ecp5": "ECP5", "machxo2": "MachXO2", "machxo3": "MachXO3",
    "cycloneii": "Cyclone II", "cycloneiii": "Cyclone III", "cycloneiv": "Cyclone IV", "cyclonev": "Cyclone V",
    "stratixiv": "Stratix IV", "stratixv": "Stratix V", "max10": "MAX 10",
}
# Edit N12 (Dec 18), loose mode only: Zynq UltraScale+ counted as its fabric family, as the xczu
# part numbers already are.
LOOSE_NAMES = {**FAMILY_NAMES, "zynqultrascale+": "UltraScale+"}


def _part_family(text: str) -> str | None:
    """The family of the first token of `text` that matches the part-number table."""
    whole = re.sub(r"[\s_]", "", text.lower())
    for pat, fam in FAMILY_PATTERNS:
        if re.match(pat, whole):
            return fam
    # PRD-07 edit N12 (Dec 18): audit values put family and part in one field
    # ("Xilinx xc7a35tfgg484-2", "Cyclone II (EP2C20)"); try each token on its own.
    for tok in re.split(r"[\s(),;/]+", text.lower()):
        for pat, fam in FAMILY_PATTERNS:
            if tok and re.match(pat, tok):
                return fam
    return None


def _name_family(text: str) -> str | None:
    """A known family name, exactly or as the longest name the field starts with (edit N12)."""
    key = re.sub(r"[\s\-_]", "", text.lower())
    if key in LOOSE_NAMES:
        return LOOSE_NAMES[key]
    hits = [k for k in LOOSE_NAMES if key.startswith(k)]
    return LOOSE_NAMES[max(hits, key=len)] if hits else None


def fpga_family(device_or_node: str | None = None, device_family: str | None = None,
                loose: bool = False) -> str | None:
    """Family from the part number if it maps; else the paper's family name, canonicalized.

    A Zynq-7000 part maps to its fabric family even when the paper says "Zynq".

    Edit N12 (PRD-07, Dec 18), only with `loose=True` (PRD-07's analysis and `compare`): the
    part-number table is also tried on each token of either field, and a family name may be
    followed by more text ("Cyclone IV E", "Zynq UltraScale+ xczu9eg-ffvb1156-2"); an unknown
    name is still returned as written. The default keeps the frozen behaviour, so PRD-04's flags,
    PRD-05's scores and PRD-06's ratios rebuild byte for byte.
    """
    if not loose:
        if device_or_node:
            part = re.sub(r"[\s_]", "", device_or_node.lower())
            for pat, fam in FAMILY_PATTERNS:
                if re.match(pat, part):
                    return fam
        if device_family:
            key = re.sub(r"[\s\-_]", "", device_family.lower())
            return FAMILY_NAMES.get(key, device_family.strip())
        return None
    for text in (device_or_node, device_family):
        if text:
            fam = _part_family(text)
            if fam:
                return fam
    for text in (device_family, device_or_node):
        if text:
            fam = _name_family(text)
            if fam:
                return fam
    if device_family:
        return device_family.strip()
    return None


@dataclass(frozen=True)
class Group:
    primitive_type: str          # block-cipher | ascon (never ranked together)
    platform: str                # asic | fpga
    where: str                   # node bucket or FPGA family
    protected: bool              # protection not none (FR-3b: never compared with unprotected)
    area_unit: str               # kGE | LUT | ALUT | slice | LE | ALM


# Amendment A8 (PRD-09 review round 2, D10): Altera/Intel families built from adaptive logic modules
# report adaptive LUTs (ALUTs), not LUTs; their `luts` value is compared in the ALUT unit.
ALUT_FAMILY = re.compile(r"^(Stratix (II|III|IV|V)|Arria|Cyclone V)\b", re.I)


def alut_family(row: dict) -> bool:
    fam = fpga_family(row.get("device_or_node"), row.get("device_family"), loose=True)
    return bool(fam and ALUT_FAMILY.match(fam))


def area(row: dict) -> tuple[str, float] | None:
    """The area the group compares in: kGE for ASIC; LUTs (ALUTs on adaptive-LUT Altera families,
    amendment A8), else slices, LEs or ALMs for FPGA."""
    if row["platform"] == "asic":
        return ("kGE", row["area_ge"] / 1000) if row.get("area_ge") else None
    for unit, field in (("LUT", "luts"), ("slice", "slices"), ("LE", "les"), ("ALM", "alms")):
        if row.get(field):
            if unit == "LUT" and alut_family(row):
                unit = "ALUT"
            return unit, float(row[field])
    return None


def group(row: dict, loose: bool = False) -> Group | None:
    """`loose`: PRD-07's family rule (edit N12); the default is the frozen one (PRD-05 outliers)."""
    a = area(row)
    if a is None:
        return None
    if row["platform"] == "asic":
        where = node_bucket(row.get("node_nm"))
    else:
        where = fpga_family(row.get("device_or_node"), row.get("device_family"), loose=loose)
    if where is None:
        return None
    return Group(row["primitive_type"], row["platform"], where,
                 (row.get("protection") or "none") != "none", a[0])


# --- FR-10 derived metrics --------------------------------------------------------------

def throughput(bits: float, f_mhz: float, cycles: float) -> float:
    """Mbps = bits × MHz / cycles."""
    return bits * f_mhz / cycles


def recompute_throughput(row: dict) -> tuple[float, str] | None:
    """block_bits × f / latency_cycles, f = throughput_freq_mhz or else fmax_mhz.

    Returns (Mbps, 'throughput_freq_mhz' | 'fmax_mhz'), or None when a term is missing or the
    latency is not per block (Ascon: per rate block; a bare permutation has no block_bits).
    """
    if row.get("latency_basis") != "block" or not row.get("block_bits") or not row.get("latency_cycles"):
        return None
    for src in ("throughput_freq_mhz", "fmax_mhz"):
        if row.get(src):
            return throughput(row["block_bits"], row[src], row["latency_cycles"]), src
    return None


def reported_freq(row: dict) -> float | None:
    """The clock the reported throughput is at: throughput_freq_mhz, else fmax_mhz (FR-10)."""
    return row.get("throughput_freq_mhz") or row.get("fmax_mhz")


def throughput_at(row: dict, f_mhz: float) -> float | None:
    """Throughput scaled linearly to f_mhz: from the reported value if it has a clock, else recomputed."""
    if row.get("throughput_mbps") and reported_freq(row):
        return row["throughput_mbps"] * f_mhz / reported_freq(row)
    if row.get("latency_basis") == "block" and row.get("block_bits") and row.get("latency_cycles"):
        return throughput(row["block_bits"], f_mhz, row["latency_cycles"])
    return None


def throughput_at_fmax(row: dict) -> float | None:
    return throughput_at(row, row["fmax_mhz"]) if row.get("fmax_mhz") else None


def tpa_fmax(row: dict) -> float | None:
    """Main throughput per area: Mbps at fmax per area unit (per kGE, LUT, slice, LE or ALM)."""
    t, a = throughput_at_fmax(row), area(row)
    return t / a[1] if t is not None and a else None


def bits_per_cycle_per_area(row: dict) -> float | None:
    """Frequency-free: block_bits / latency_cycles / area (block latency only)."""
    a = area(row)
    if row.get("latency_basis") != "block" or not row.get("block_bits") or not row.get("latency_cycles") or not a:
        return None
    return row["block_bits"] / row["latency_cycles"] / a[1]


def energy_per_bit(row: dict) -> float | None:
    """pJ/bit = power_uw / throughput at power_freq_mhz (Mbps). Compare only within one power_type."""
    if not row.get("power_uw") or not row.get("power_freq_mhz"):
        return None
    t = throughput_at(row, row["power_freq_mhz"])
    return row["power_uw"] / t if t else None


def recompute_gap(row: dict) -> float | None:
    """|recomputed − reported| / reported, when both exist at the same clock."""
    rc = recompute_throughput(row)
    if rc is None or not row.get("throughput_mbps"):
        return None
    return abs(rc[0] - row["throughput_mbps"]) / row["throughput_mbps"]


# --- FR-11 outlier rule -------------------------------------------------------------------

IQR_K = 3.0           # more than 3 IQRs from the group median ...
LOG_SCALE = True      # ... of log10(main throughput per area) (edit E5)
MIN_GROUP = 8         # groups with fewer rows skip the IQR test (edit E5)
RECOMPUTE_TOL = 0.10  # recomputed vs reported throughput


def quartiles(xs: list[float]) -> tuple[float, float]:
    """Q1, Q3 by linear interpolation (numpy's default, 'type 7')."""
    s = sorted(xs)
    def q(p):
        h = (len(s) - 1) * p
        lo = math.floor(h)
        return s[lo] + (h - lo) * (s[min(lo + 1, len(s) - 1)] - s[lo])
    return q(0.25), q(0.75)


@dataclass
class OutlierReport:
    outliers: dict[str, list[str]]           # row_id -> reasons
    small_groups: dict[Group, int]           # groups that skipped the IQR test -> row count
    no_group: list[str]                      # rows with no group or no main TPA (IQR test not possible)


def outliers(rows: list[dict]) -> OutlierReport:
    out: dict[str, list[str]] = {}
    groups: dict[Group, list[tuple[str, float]]] = {}
    no_group: list[str] = []
    for r in rows:
        gap = recompute_gap(r)
        if gap is not None and gap > RECOMPUTE_TOL:
            out.setdefault(r["row_id"], []).append(f"recompute-gap {gap:.1%}")
        g, t = group(r), tpa_fmax(r)
        if g is None or t is None:
            no_group.append(r["row_id"])
            continue
        groups.setdefault(g, []).append((r["row_id"], math.log10(t) if LOG_SCALE else t))
    small: dict[Group, int] = {}
    for g, members in groups.items():
        if len(members) < MIN_GROUP:
            small[g] = len(members)
            continue
        vals = [v for _, v in members]
        q1, q3 = quartiles(vals)
        med, iqr = median(vals), q3 - q1
        for rid, v in members:
            if abs(v - med) > IQR_K * iqr:
                out.setdefault(rid, []).append("tpa-iqr")
    return OutlierReport(out, small, no_group)
