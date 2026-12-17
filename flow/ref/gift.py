"""GIFT-64-128 and GIFT-128-128 reference model (Banik et al., CHES 2017). Checked against the
designers' test vectors (github.com/giftcipher/gift) before use (FR-5)."""

GS = [0x1, 0xA, 0x4, 0xC, 0x6, 0xF, 0x3, 0x9, 0x2, 0xD, 0xB, 0x7, 0x5, 0x0, 0x8, 0xE]


def _perm(n: int, i: int) -> int:
    q = n // 4
    return 4 * (i // 16) + q * ((3 * ((i % 16) // 4) + (i % 4)) % 4) + (i % 4)


def encrypt(key: int, pt: int, key_bits: int = 128, block_bits: int = 64) -> int:
    n = block_bits
    rounds = 28 if n == 64 else 40
    k = [(key >> (16 * i)) & 0xFFFF for i in range(8)]       # k[0] is the least significant word
    s, c = pt, 0
    for _ in range(rounds):
        s = sum(GS[(s >> (4 * i)) & 0xF] << (4 * i) for i in range(n // 4))
        t = 0
        for i in range(n):
            t |= ((s >> i) & 1) << _perm(n, i)
        s = t
        c = ((c << 1) & 0x3F) | (((c >> 5) ^ (c >> 4) ^ 1) & 1)
        if n == 64:
            u, v = k[1], k[0]
            for i in range(16):
                s ^= ((u >> i) & 1) << (4 * i + 1)
                s ^= ((v >> i) & 1) << (4 * i)
        else:
            u, v = (k[5] << 16) | k[4], (k[1] << 16) | k[0]
            for i in range(32):
                s ^= ((u >> i) & 1) << (4 * i + 2)
                s ^= ((v >> i) & 1) << (4 * i + 1)
        s ^= 1 << (n - 1)
        for j, b in enumerate((3, 7, 11, 15, 19, 23)):
            s ^= ((c >> j) & 1) << b
        k1, k0 = k[1], k[0]
        k = k[2:] + [((k0 >> 12) | (k0 << 4)) & 0xFFFF, ((k1 >> 2) | (k1 << 14)) & 0xFFFF]
    return s


def encrypt64(key, pt, key_bits=128):
    return encrypt(key, pt, key_bits, 64)


def encrypt128(key, pt, key_bits=128):
    return encrypt(key, pt, key_bits, 128)
