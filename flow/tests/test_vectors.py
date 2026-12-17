"""AC-1: every reference model matches its official vectors (FR-5), and a wrong vector is caught.
Also checks that each vector file names a pinned source (URL and SHA-256; edit R5)."""
import copy
import json
import sys
from pathlib import Path

import pytest

FLOW = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FLOW))
import vectors as V  # noqa: E402

FILES = sorted(p.stem for p in (FLOW / "vectors").glob("*.json"))


def test_there_are_vector_files():
    assert {"present-80", "gift-64", "gift-128", "simon-64-128", "speck-64-128", "ascon-aead128"} <= set(FILES)


@pytest.mark.parametrize("name", FILES)
def test_reference_matches_official_vectors(name):
    vf = V.vector_file(name)
    assert vf["sources"] and all(s.get("url") and len(s.get("sha256", "")) == 64 for s in vf["sources"])
    if vf.get("kind", "block") == "block":
        assert vf["vectors"], "no official vectors"
    assert V.self_check(vf) == []


@pytest.mark.parametrize("name", [n for n in FILES if V.vector_file(n).get("kind", "block") == "block"])
def test_wrong_vector_is_caught(name):
    vf = copy.deepcopy(V.vector_file(name))
    v = vf["vectors"][0]
    v["ciphertext"] = f"{int(v['ciphertext'], 16) ^ 1:0{len(v['ciphertext'])}x}"
    assert len(V.self_check(vf)) == 1


def test_random_vectors_are_fixed():
    d = {"vectors": "present-80"}
    a, b = V.load_vectors(d), V.load_vectors(d)
    assert a == b and len(a) == 4 + V.RANDOM_VECTORS
