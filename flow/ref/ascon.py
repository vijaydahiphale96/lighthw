"""Ascon reference (PRD-06 FR-4): the designers' Python reference (pyascon, pinned by commit
in ref/pyascon.py) and the designers' known-answer tests (ascon-c, pinned by commit in
vectors/). Only Ascon-AEAD128 (NIST SP 800-232) is wired up so far."""
from __future__ import annotations

import re
from pathlib import Path

from ref import pyascon

FLOW = Path(__file__).resolve().parents[1]
RATE_BYTES = {"Ascon-AEAD128": 16}


def aead_encrypt_hex(variant: str, key: str, nonce: str, ad: str, pt: str) -> str:
    out = pyascon.ascon_encrypt(bytes.fromhex(key), bytes.fromhex(nonce), bytes.fromhex(ad),
                                bytes.fromhex(pt), variant=variant)
    return out.hex()


def load_kats(vf: dict) -> list[dict]:
    text = (FLOW / "vectors" / vf["kat_file"]).read_text()
    kats = []
    for block in re.split(r"\n\s*\n", text.strip()):
        f = dict(re.findall(r"^(\w+) = ?(.*)$", block, re.M))
        kats.append({"count": int(f["Count"]), "key": f["Key"].lower(), "nonce": f["Nonce"].lower(),
                     "pt": f["PT"].strip().lower(), "ad": f["AD"].strip().lower(), "ct": f["CT"].lower()})
    return kats


def long_vectors(variant: str, rng, blocks=(16, 32)) -> list[dict]:
    """Edit R6: messages of 16 and 32 rate blocks (no AD) for the steady-state cycle count."""
    out = []
    for b in blocks:
        k, n = f"{rng.getrandbits(128):032x}", f"{rng.getrandbits(128):032x}"
        pt = "".join(f"{rng.getrandbits(8):02x}" for _ in range(b * RATE_BYTES[variant]))
        out.append({"count": f"long{b}", "key": k, "nonce": n, "ad": "", "pt": pt, "long": b,
                    "ct": aead_encrypt_hex(variant, k, n, "", pt), "source": "random"})
    return out
