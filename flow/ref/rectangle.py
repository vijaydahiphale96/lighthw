"""RECTANGLE reference model (Zhang et al., ePrint 2014/084, section 2): 64-bit block,
80- or 128-bit key, 25 rounds. Written from the specification and checked against the
paper's Table 10 (flow/vectors/rectangle-128.json) before use (FR-5).

Hex convention: a state W = w63..w0 is row3 || row2 || row1 || row0 (16 bits each, Fig. 1);
a key V is row(n-1) || ... || row0 (Fig. 5 and the 128-bit 4 x 32 layout)."""

SBOX = [0x6, 0x5, 0xC, 0xA, 0x1, 0xE, 0x7, 0x9, 0xB, 0x0, 0x3, 0xD, 0x8, 0xF, 0x4, 0x2]
M16 = 0xFFFF


def _rc() -> list[int]:
    rc, out = 0x01, []
    for _ in range(25):
        out.append(rc)
        rc = ((rc << 1) & 0x1F) | (((rc >> 4) ^ (rc >> 2)) & 1)
    return out


RC = _rc()


def _rotl(x: int, r: int, n: int) -> int:
    r %= n
    return ((x << r) | (x >> (n - r))) & ((1 << n) - 1)


def _sub_columns(rows: list[int], ncols: int) -> list[int]:
    out = [0, 0, 0, 0]
    for j in range(ncols):
        col = sum(((rows[i] >> j) & 1) << i for i in range(4))
        s = SBOX[col]
        for i in range(4):
            out[i] |= ((s >> i) & 1) << j
    mask = (1 << ncols) - 1
    return [(rows[i] & ~mask) | out[i] for i in range(4)]


def round_keys(key: int, key_bits: int) -> list[int]:
    ks = []
    if key_bits == 80:
        r = [(key >> (16 * i)) & M16 for i in range(5)]
        for i in range(25):
            ks.append(r[3] << 48 | r[2] << 32 | r[1] << 16 | r[0])
            r[:4] = _sub_columns(r[:4], 4)
            r = [_rotl(r[0], 8, 16) ^ r[1], r[2], r[3], _rotl(r[3], 12, 16) ^ r[4], r[0]]
            r[0] ^= RC[i]
        ks.append(r[3] << 48 | r[2] << 32 | r[1] << 16 | r[0])
    elif key_bits == 128:
        m32 = 0xFFFFFFFF
        r = [(key >> (32 * i)) & m32 for i in range(4)]
        for i in range(25):
            ks.append(sum((r[j] & M16) << (16 * j) for j in range(4)))
            r = _sub_columns(r, 8)
            r = [_rotl(r[0], 8, 32) ^ r[1], r[2], _rotl(r[2], 16, 32) ^ r[3], r[0]]
            r[0] ^= RC[i]
        ks.append(sum((r[j] & M16) << (16 * j) for j in range(4)))
    else:
        raise ValueError(key_bits)
    return ks


def encrypt(key: int, pt: int, key_bits: int) -> int:
    ks = round_keys(key, key_bits)
    s = pt
    for i in range(25):
        s ^= ks[i]
        rows = _sub_columns([(s >> (16 * j)) & M16 for j in range(4)], 16)
        rows = [rows[0], _rotl(rows[1], 1, 16), _rotl(rows[2], 12, 16), _rotl(rows[3], 13, 16)]
        s = sum(rows[j] << (16 * j) for j in range(4))
    return s ^ ks[25]
