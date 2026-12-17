"""Simulation result checks and measured latency (PRD-06 FR-1.1, FR-1.4, edits R6 and R12)."""
from __future__ import annotations

import re


def parse_trace(text: str) -> tuple[dict[int, list[tuple[int, int, str]]], dict[int, int]]:
    traces: dict[int, list[tuple[int, int, str]]] = {}
    ends: dict[int, int] = {}
    for line in text.splitlines():
        m = re.match(r"T (\d+) (\d+) ([0-9a-fA-FxXzZ]+) ([01xXzZ])$", line.strip())
        if m:
            traces.setdefault(int(m.group(1)), []).append((int(m.group(2)), m.group(3).lower(), m.group(4).lower()))
            continue
        m = re.match(r"E (\d+) (\d+)$", line.strip())
        if m:
            ends[int(m.group(1))] = int(m.group(2))
    return traces, ends


def latency_of(trace: list[tuple[int, str, str]], end: int, expected: str, has_done: bool,
               load_edge: int, stable: int) -> tuple[int | None, str]:
    """Edges from the load edge to the first edge after which the output is right.

    With a done output: the first edge with done = 1, and the output must be right there.
    Without one (edit R12): the first edge after which the output equals the expected value
    and stays equal for `stable` more edges.
    """
    exp = expected.lower()
    if has_done:
        for c, ct, dn in trace:
            if c >= load_edge and dn == "1":
                return (c - load_edge, "") if ct == exp else (None, f"done at edge {c} with {ct}")
        return None, "done never rose"
    for i, (c, ct, _dn) in enumerate(trace):
        if ct == exp and c >= load_edge:
            nxt = trace[i + 1][0] if i + 1 < len(trace) else end + 1
            if nxt - c > stable and c + stable <= end:
                return c - load_edge, ""
    return None, "output never equal to the expected value for the required run"


def check_block(d: dict, vectors: list[dict], text: str, stable: int) -> dict:
    traces, ends = parse_trace(text)
    has_done = bool(d.get("has_done", False))
    load_edge = int(d.get("load_edge", 0))
    lats, fails = [], []
    for i, v in enumerate(vectors):
        if i not in traces or i not in ends:
            fails.append({"vector": i, "reason": "no trace"})
            continue
        lat, why = latency_of(traces[i], ends[i], v["ciphertext"], has_done, load_edge, stable)
        if lat is None:
            fails.append({"vector": i, "source": v.get("source"), "reason": why})
        else:
            lats.append(lat)
    res = {"vectors": len(vectors), "passed": len(vectors) - len(fails),
           "official": sum(1 for v in vectors if v.get("source") == "official"),
           "fails": fails[:5]}
    if fails:
        return {"pass": False, "reason": f"{len(fails)} of {len(vectors)} vectors fail", **res}
    if len(set(lats)) != 1:
        return {"pass": False, "reason": f"latency not constant: {sorted(set(lats))}", **res}
    lat = lats[0]
    exp = d.get("expected_latency")
    note = "" if exp is None or int(exp) == lat else f"measured latency {lat} differs from design.yaml expected_latency {exp}"
    return {"pass": True, "latency_cycles": lat, "latency_rule": "done" if has_done else f"stable-{stable}",
            "note": note, **res}


def check_ascon(d: dict, vectors: list[dict], text: str) -> dict:
    """Adapter prints "A <i> <ct||tag hex>" per KAT and "C <blocks> <cycles>" for the long
    messages (edit R6: steady-state cycles per rate block = (C32 - C16) / 16)."""
    got, cyc = {}, {}
    for line in text.splitlines():
        m = re.match(r"A (\d+) ([0-9a-fA-F]*)$", line.strip())
        if m:
            got[int(m.group(1))] = m.group(2).lower()
        m = re.match(r"C (\d+) (\d+)$", line.strip())
        if m:
            cyc[int(m.group(1))] = int(m.group(2))
    fails = [{"vector": i, "count": v.get("count")} for i, v in enumerate(vectors)
             if got.get(i) != v["ct"].lower()]
    res = {"vectors": len(vectors), "passed": len(vectors) - len(fails), "fails": fails[:5],
           "official": sum(1 for v in vectors if v.get("source") == "official")}
    if fails:
        return {"pass": False, "reason": f"{len(fails)} of {len(vectors)} KATs fail", **res}
    if 16 not in cyc or 32 not in cyc:
        return {"pass": False, "reason": "long-message cycle counts missing", **res}
    per = (cyc[32] - cyc[16]) / 16
    return {"pass": True, "cycles_16_blocks": cyc[16], "cycles_32_blocks": cyc[32],
            "cycles_per_rate_block": per, "latency_cycles": per, "note": "", **res}
