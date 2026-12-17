"""Edit R12 latency rule and the edit R6 Ascon cycle count, on hand-made traces."""
import sys
from pathlib import Path

FLOW = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FLOW))
import check as C  # noqa: E402


def test_stable_rule_takes_first_lasting_match():
    # output right at edge 5, wrong again at 7, right from 10 on (trace ends at 30)
    tr = [(0, "00", "0"), (5, "ab", "0"), (7, "01", "0"), (10, "ab", "0")]
    assert C.latency_of(tr, 30, "ab", False, load_edge=1, stable=8) == (9, "")


def test_stable_rule_needs_eight_more_edges():
    tr = [(0, "00", "0"), (25, "ab", "0")]
    assert C.latency_of(tr, 32, "ab", False, 1, 8)[0] is None      # only 7 edges left in the trace
    assert C.latency_of(tr, 33, "ab", False, 1, 8) == (24, "")


def test_done_rule_checks_output_at_done():
    tr = [(0, "00", "0"), (31, "ab", "1")]
    assert C.latency_of(tr, 80, "ab", True, 0, 8) == (31, "")
    assert C.latency_of([(0, "00", "0"), (31, "cd", "1")], 80, "ab", True, 0, 8)[0] is None


def test_block_check_flags_latency_mismatch():
    text = "\n".join(["T 0 0 00 0", "T 0 26 ab 0", "E 0 100", "T 1 0 00 0", "T 1 26 cd 0", "E 1 100"])
    d = {"has_done": False, "load_edge": 1, "expected_latency": 26}
    res = C.check_block(d, [{"ciphertext": "ab"}, {"ciphertext": "cd"}], text, 8)
    assert res["pass"] and res["latency_cycles"] == 25 and "differs" in res["note"]


def test_ascon_steady_state():
    text = "A 0 aa\nA 1 bb\nC 16 234\nC 32 426\n"
    res = C.check_ascon({}, [{"ct": "aa"}, {"ct": "bb"}], text)
    assert res["pass"] and res["cycles_per_rate_block"] == 12.0
