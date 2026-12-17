"""Test vectors (PRD-06 FR-4, FR-5, edit R5).

`flow/vectors/<name>.json` holds the official vectors with their pinned source (URL, SHA-256,
page). Before a reference model is used, it must reproduce every official vector (FR-5);
then it generates 100 more random vectors with a fixed seed. Vectors are never produced by
the reference model alone: a cipher with no official vectors has no file here and is left out.
"""
from __future__ import annotations

import importlib
import json
import random
from pathlib import Path

FLOW = Path(__file__).resolve().parent
RANDOM_VECTORS = 100
SEED = 20261216


class SelfCheckError(Exception):
    pass


def vector_file(name: str, vdir: Path | None = None) -> dict:
    return json.loads(((vdir or FLOW / "vectors") / f"{name}.json").read_text())


def ref_module(name: str):
    return importlib.import_module(f"ref.{name}")


def self_check(vf: dict) -> list[dict]:
    """FR-5: the reference model must match every official vector; returns the mismatches."""
    ref = ref_module(vf["ref"])
    bad = []
    if vf.get("kind", "block") == "block":
        for v in vf["vectors"]:
            got = getattr(ref, vf.get("ref_fn", "encrypt"))(int(v["key"], 16), int(v["plaintext"], 16), vf["key_bits"])
            if got != int(v["ciphertext"], 16):
                bad.append({**v, "got": f"{got:0{vf['block_bits'] // 4}x}"})
    else:
        for v in ref.load_kats(vf):
            got = ref.aead_encrypt_hex(vf["variant"], v["key"], v["nonce"], v["ad"], v["pt"])
            if got != v["ct"].lower():
                bad.append({"count": v["count"], "got": got})
    return bad


def load_vectors(d: dict, vdir: Path | None = None) -> list[dict]:
    vf = vector_file(d["vectors"], vdir)
    bad = self_check(vf)
    if bad:
        raise SelfCheckError(f"{vf['ref']} does not reproduce {len(bad)} official vectors of {d['vectors']}")
    ref = ref_module(vf["ref"])
    rng = random.Random(f"{SEED}-{d['vectors']}")
    if vf.get("kind", "block") == "block":
        kb, bb = vf["key_bits"], vf["block_bits"]
        enc = getattr(ref, vf.get("ref_fn", "encrypt"))
        out = [{"key": v["key"], "plaintext": v["plaintext"], "ciphertext": v["ciphertext"], "source": "official"}
               for v in vf["vectors"]]
        for _ in range(RANDOM_VECTORS):
            k, p = rng.getrandbits(kb), rng.getrandbits(bb)
            out.append({"key": f"{k:0{kb // 4}x}", "plaintext": f"{p:0{bb // 4}x}",
                        "ciphertext": f"{enc(k, p, kb):0{bb // 4}x}", "source": "random"})
        return out
    kats = [{**v, "source": "official"} for v in ref.load_kats(vf)]
    sel = d.get("kat_select")
    if sel:  # e.g. a design that supports only full-block messages
        kats = [v for v in kats if ref.kat_ok(v, sel)]
    out = kats
    for i in range(RANDOM_VECTORS):
        k = f"{rng.getrandbits(128):032x}"
        n = f"{rng.getrandbits(128):032x}"
        adl, ptl = rng.randrange(0, 33), rng.randrange(0, 33)
        if sel:
            adl, ptl = ref.adjust_lengths(adl, ptl, sel)
        ad = "".join(f"{rng.getrandbits(8):02x}" for _ in range(adl))
        pt = "".join(f"{rng.getrandbits(8):02x}" for _ in range(ptl))
        out.append({"count": f"r{i}", "key": k, "nonce": n, "ad": ad, "pt": pt,
                    "ct": ref.aead_encrypt_hex(vf["variant"], k, n, ad, pt), "source": "random"})
    return out + ref.long_vectors(vf["variant"], rng)
