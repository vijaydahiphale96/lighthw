"""PRIDE reference model (Albrecht et al., ePrint 2014/453, full version, section 5.4 and
Appendices H and I): 64-bit block, 128-bit key k = k0 || k1, FX construction with k2 = k0,
20 rounds (the last one without the linear layer). Checked against Appendix J
(flow/vectors/pride.json) before use (FR-5).

The state is kept in the bit-sliced form the paper's AVR code uses (registers s0..s7, where
s0 is the first, most significant byte of the 64-bit hex value). The linear layers L0..L3 and
the S-box layer are line-by-line translations of the AVR code in Appendix H, so the bit
permutations P and P^-1 never appear (section 5.4)."""

M8 = 0xFF


def _swap(x: int) -> int:
    return ((x << 4) | (x >> 4)) & M8


def _shift_pair(lo_l: int, hi_l: int, lo_r: int, hi_r: int):
    """`lsl lo_l; rol hi_l; lsr hi_r; ror lo_r` (AVR, carry chained within each pair)."""
    c = lo_l >> 7
    lo_l = (lo_l << 1) & M8
    hi_l = ((hi_l << 1) | c) & M8
    c = hi_r & 1
    hi_r >>= 1
    lo_r = (lo_r >> 1) | (c << 7)
    return lo_l, hi_l, hi_r, lo_r


def _l0(a: int, b: int):  # s0, s1
    t0, t1 = a, b
    a, b = _swap(a), _swap(b)
    a ^= b
    t0 ^= a
    b = t0
    a ^= t1
    return a, b


def _l12(lo: int, hi: int, swap_lo: bool):  # L1: (s2, s3) swap s3; L2: (s4, s5) swap s4
    if swap_lo:
        lo = _swap(lo)
    else:
        hi = _swap(hi)
    t0, t1, t2, t3 = lo, hi, lo, hi
    t0, t2, t1, t3 = _shift_pair(t0, t2, t3, t1)
    lo ^= t3
    t0 = lo
    lo ^= t2
    hi ^= t0
    return lo, hi


def _l3(a: int, b: int):  # s6, s7
    t0, t1 = a, b
    a, b = _swap(a), _swap(b)
    a ^= b
    t1 ^= a
    b = t1
    a ^= t0
    return a, b


def _linear(s: list[int]) -> list[int]:
    s = list(s)
    s[0], s[1] = _l0(s[0], s[1])
    s[2], s[3] = _l12(s[2], s[3], swap_lo=False)
    s[4], s[5] = _l12(s[4], s[5], swap_lo=True)
    s[6], s[7] = _l3(s[6], s[7])
    return s


def _sbox(s: list[int]) -> list[int]:
    out = list(s)
    for j in (0, 1):  # bytes s0,s2,s4,s6 and s1,s3,s5,s7 are a, b, c, d (Appendix I)
        a, b, c, d = s[j], s[2 + j], s[4 + j], s[6 + j]
        A = c ^ (a & b)
        B = d ^ (b & c)
        C = a ^ (A & B)
        D = b ^ (B & C)
        out[j], out[2 + j], out[4 + j], out[6 + j] = A, B, C, D
    return out


def _bytes(x: int) -> list[int]:
    return [(x >> (56 - 8 * i)) & M8 for i in range(8)]


def _int(b: list[int]) -> int:
    return sum(v << (56 - 8 * i) for i, v in enumerate(b))


def _subkey(k1: list[int], i: int) -> list[int]:
    k = list(k1)
    for byte, c in zip((1, 3, 5, 7), (193, 165, 81, 197)):
        k[byte] = (k[byte] + c * i) % 256
    return k


def encrypt(key: int, pt: int, key_bits: int = 128) -> int:
    assert key_bits == 128
    k0, k1 = _bytes(key >> 64), _bytes(key & ((1 << 64) - 1))
    s = [p ^ k for p, k in zip(_bytes(pt), k0)]
    for i in range(1, 21):
        s = [x ^ k for x, k in zip(s, _subkey(k1, i))]
        s = _sbox(s)
        if i < 20:
            s = _linear(s)
    return _int([x ^ k for x, k in zip(s, k0)])
