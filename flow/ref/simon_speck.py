"""SIMON and SPECK reference model (Beaulieu et al.; the designers' "SIMON and SPECK
Implementation Guide" 1.1). Block = (x, y) as one integer with x the upper word; key =
(k[m-1], ..., k[0]) with k[0] the least significant word. Checked against the guide's vectors."""

Z = ["11111010001001010110000111001101111101000100101011000011100110",
     "10001110111110010011000010110101000111011111001001100001011010",
     "10101111011100000011010010011000101000010001111110010110110011",
     "11011011101011000110010111100000010010001010011100110100001111",
     "11010001111001101011011000100000010111000011001010010011101111"]
SIMON = {(32, 64): (4, 32, 0), (48, 72): (3, 36, 0), (48, 96): (4, 36, 1), (64, 96): (3, 42, 2),
         (64, 128): (4, 44, 3), (96, 96): (2, 52, 2), (96, 144): (3, 54, 3), (128, 128): (2, 68, 2),
         (128, 192): (3, 69, 3), (128, 256): (4, 72, 4)}
SPECK = {(32, 64): 22, (48, 72): 22, (48, 96): 23, (64, 96): 26, (64, 128): 27, (96, 96): 28,
         (96, 144): 29, (128, 128): 32, (128, 192): 33, (128, 256): 34}


def _rol(x, r, n):
    return ((x << r) | (x >> (n - r))) & ((1 << n) - 1)


def _ror(x, r, n):
    return ((x >> r) | (x << (n - r))) & ((1 << n) - 1)


def _words(v, n, cnt):
    return [(v >> (n * i)) & ((1 << n) - 1) for i in range(cnt)]


def simon_encrypt(key: int, pt: int, key_bits: int, block_bits: int) -> int:
    n = block_bits // 2
    m, T, zi = SIMON[(block_bits, key_bits)]
    mask = (1 << n) - 1
    k = _words(key, n, m)
    for i in range(m, T):
        tmp = _ror(k[i - 1], 3, n)
        if m == 4:
            tmp ^= k[i - 3]
        tmp ^= _ror(tmp, 1, n)
        k.append((~k[i - m] & mask) ^ tmp ^ int(Z[zi][(i - m) % 62]) ^ 3)
    x, y = pt >> n, pt & mask
    for i in range(T):
        x, y = y ^ (_rol(x, 1, n) & _rol(x, 8, n)) ^ _rol(x, 2, n) ^ k[i], x
    return (x << n) | y


def speck_encrypt(key: int, pt: int, key_bits: int, block_bits: int) -> int:
    n = block_bits // 2
    m, T = key_bits // n, SPECK[(block_bits, key_bits)]
    a, b = (7, 2) if n == 16 else (8, 3)
    mask = (1 << n) - 1
    w = _words(key, n, m)
    k, l = [w[0]], w[1:]
    for i in range(T - 1):
        l.append(((k[i] + _ror(l[i], a, n)) & mask) ^ i)
        k.append(_rol(k[i], b, n) ^ l[i + m - 1])
    x, y = pt >> n, pt & mask
    for i in range(T):
        x = ((_ror(x, a, n) + y) & mask) ^ k[i]
        y = _rol(y, b, n) ^ x
    return (x << n) | y


def simon64_128(key, pt, key_bits=128):
    return simon_encrypt(key, pt, 128, 64)


def simon128_128(key, pt, key_bits=128):
    return simon_encrypt(key, pt, 128, 128)


def speck64_128(key, pt, key_bits=128):
    return speck_encrypt(key, pt, 128, 64)


def speck128_128(key, pt, key_bits=128):
    return speck_encrypt(key, pt, 128, 128)
