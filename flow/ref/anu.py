"""ANU reference model (Bansod, Patil, Sutar, Pisharoty, "ANU: an ultra lightweight cipher
design for security in IoT", Security Comm. Networks 9:5238-5251, 2016, section 2): 64-bit
block, 128-bit key, 25-round Feistel network. Written from the specification and checked
against the paper's two test vectors (flow/vectors/anu-128.json) before use (FR-5).

Round i (i = 0..24), state PL || PR (PL the 32 most significant bits):
  Pt     = S(PL <<< 3) xor S(PL >>> 8) xor PR xor RK_i      (S on all 8 nibbles)
  PL'    = BP(Pt),  PR' = BP(PL)                            (bit j moves to BP[j], Table II)
Ciphertext PL_25 || PR_25. Key schedule (section 2.1): RK_i = KEY[31:0]; then KEY <<< 13,
S on KEY[3:0] and KEY[7:4], KEY[63:59] xor= i.

The paper leaves three points open: the direction of BP, whether the round counter starts
at 0 or 1, and whether RK_i is taken before or after the update. Of the 8 combinations,
only this one (the PRESENT-style reading) reproduces the two published vectors."""

S = [0x2, 0x9, 0x7, 0xE, 0x1, 0xC, 0xA, 0x0, 0x4, 0x3, 0x8, 0xD, 0xF, 0x6, 0x5, 0xB]
BP = [20, 16, 28, 24, 17, 21, 25, 29, 22, 18, 30, 26, 19, 23, 27, 31,
      11, 15, 3, 7, 14, 10, 6, 2, 9, 13, 1, 5, 12, 8, 4, 0]
M32 = 0xFFFFFFFF


def _rotl(x: int, r: int, n: int) -> int:
    return ((x << r) | (x >> (n - r))) & ((1 << n) - 1)


def _sub32(x: int) -> int:
    return sum(S[(x >> (4 * j)) & 0xF] << (4 * j) for j in range(8))


def _bp(x: int) -> int:
    return sum(((x >> j) & 1) << BP[j] for j in range(32))


def round_keys(key: int) -> list[int]:
    ks, k = [], key
    for i in range(25):
        ks.append(k & M32)
        k = _rotl(k, 13, 128)
        k = (k & ~0xFF) | (S[(k >> 4) & 0xF] << 4) | S[k & 0xF]
        k ^= (i & 0x1F) << 59
    return ks


def encrypt(key: int, pt: int, key_bits: int = 128) -> int:
    assert key_bits == 128
    ks = round_keys(key)
    left, right = pt >> 32, pt & M32
    for i in range(25):
        t = _sub32(_rotl(left, 3, 32)) ^ _sub32(_rotl(left, 24, 32)) ^ right ^ ks[i]
        left, right = _bp(t), _bp(left)
    return (left << 32) | right
