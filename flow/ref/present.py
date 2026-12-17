"""PRESENT reference model (Bogdanov et al., CHES 2007): 64-bit block, 80- or 128-bit key
(the 128-bit key schedule is the paper's Appendix II). Checked against the official vectors
in flow/vectors/present-80.json before use (FR-5)."""

SBOX = [0xC, 0x5, 0x6, 0xB, 0x9, 0x0, 0xA, 0xD, 0x3, 0xE, 0xF, 0x8, 0x4, 0x7, 0x1, 0x2]
M64 = (1 << 64) - 1


def _sbox_layer(s: int) -> int:
    return sum(SBOX[(s >> (4 * i)) & 0xF] << (4 * i) for i in range(16))


def _p_layer(s: int) -> int:
    out = 0
    for i in range(64):
        j = 16 * i % 63 if i != 63 else 63
        out |= ((s >> i) & 1) << j
    return out


def round_keys(key: int, key_bits: int) -> list[int]:
    ks = []
    if key_bits == 80:
        k, m = key, (1 << 80) - 1
        for r in range(1, 33):
            ks.append(k >> 16)
            k = ((k << 61) | (k >> 19)) & m
            k = (SBOX[k >> 76] << 76) | (k & ((1 << 76) - 1))
            k ^= r << 15
    elif key_bits == 128:
        k, m = key, (1 << 128) - 1
        for r in range(1, 33):
            ks.append(k >> 64)
            k = ((k << 61) | (k >> 67)) & m
            k = (SBOX[k >> 124] << 124) | (SBOX[(k >> 120) & 0xF] << 120) | (k & ((1 << 120) - 1))
            k ^= r << 62
    else:
        raise ValueError(key_bits)
    return ks


def encrypt(key: int, pt: int, key_bits: int) -> int:
    ks = round_keys(key, key_bits)
    s = pt
    for r in range(31):
        s = _p_layer(_sbox_layer(s ^ ks[r]))
    return s ^ ks[31]
