"""A small QR code maker for the phone's install address, so it can be scanned instead of typed.

Byte mode, error correction level M, versions 1 to 6 (up to 106 characters), which is more than an
address like http://192.168.100.200:47820/app needs. Nothing to install: it only returns the grid.
"""
from __future__ import annotations

# version: (error correction codewords per block, data codewords per block, number of blocks), level M
_BLOCKS = {1: (10, 16, 1), 2: (16, 28, 1), 3: (26, 44, 1), 4: (18, 32, 2), 5: (24, 43, 2), 6: (16, 27, 4)}
_ALIGN = {1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30], 6: [6, 34]}

# Galois field GF(256) with the QR polynomial x^8 + x^4 + x^3 + x^2 + 1
_EXP, _LOG = [0] * 512, [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i], _LOG[_x] = _x, _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]


def _mul(a, b):
    return 0 if a == 0 or b == 0 else _EXP[_LOG[a] + _LOG[b]]


def _ec(data, n):
    """Reed-Solomon error correction codewords for one block."""
    gen = [1]
    for i in range(n):
        gen = [a ^ _mul(b, _EXP[i]) for a, b in zip(gen + [0], [0] + gen)]
    rem = list(data) + [0] * n
    for i in range(len(data)):
        c = rem[i]
        if c:
            for j in range(1, n + 1):
                rem[i + j] ^= _mul(gen[j], c)
    return rem[len(data):]


def _codewords(text: bytes, version):
    ecn, dn, blocks = _BLOCKS[version]
    bits = "0100" + format(len(text), "08b") + "".join(format(b, "08b") for b in text)
    cap = dn * blocks * 8
    bits += "0" * min(4, cap - len(bits))
    bits += "0" * (-len(bits) % 8)
    data = [int(bits[i:i + 8], 2) for i in range(0, len(bits), 8)]
    pad = [0xEC, 0x11]
    while len(data) < dn * blocks:
        data.append(pad[0])
        pad.reverse()
    groups = [data[i * dn:(i + 1) * dn] for i in range(blocks)]
    ecs = [_ec(g, ecn) for g in groups]
    return [g[i] for i in range(dn) for g in groups] + [e[i] for i in range(ecn) for e in ecs]


def _format_bits(mask):
    v = (0b00 << 3) | mask          # 00 = level M
    r = v << 10
    for i in range(14, 9, -1):
        if r >> i & 1:
            r ^= 0x537 << (i - 10)
    return ((v << 10) | r) ^ 0x5412


_MASKS = [lambda r, c: (r + c) % 2 == 0, lambda r, c: r % 2 == 0, lambda r, c: c % 3 == 0,
          lambda r, c: (r + c) % 3 == 0, lambda r, c: (r // 2 + c // 3) % 2 == 0,
          lambda r, c: r * c % 2 + r * c % 3 == 0, lambda r, c: (r * c % 2 + r * c % 3) % 2 == 0,
          lambda r, c: ((r + c) % 2 + r * c % 3) % 2 == 0]


def _base(version):
    n = 17 + 4 * version
    m = [[None] * n for _ in range(n)]

    def finder(r0, c0):
        for r in range(-1, 8):
            for c in range(-1, 8):
                if 0 <= r0 + r < n and 0 <= c0 + c < n:
                    edge = r in (0, 6) or c in (0, 6)
                    core = 2 <= r <= 4 and 2 <= c <= 4
                    m[r0 + r][c0 + c] = (0 <= r <= 6 and 0 <= c <= 6) and (edge or core)
    finder(0, 0), finder(0, n - 7), finder(n - 7, 0)
    for i in range(8, n - 8):
        m[6][i] = m[i][6] = i % 2 == 0
    pos = _ALIGN[version]
    for r in pos:
        for c in pos:
            if m[r][c] is None:
                for dr in range(-2, 3):
                    for dc in range(-2, 3):
                        m[r + dr][c + dc] = max(abs(dr), abs(dc)) != 1
    m[n - 8][8] = True                  # the dark module
    for i in range(9):                  # reserve the format areas
        for r, c in ((8, i), (i, 8)):
            if m[r][c] is None:
                m[r][c] = False
    for i in range(8):
        if m[8][n - 1 - i] is None:
            m[8][n - 1 - i] = False
        if m[n - 1 - i][8] is None:
            m[n - 1 - i][8] = False
    return m


def _place(base, words, mask):
    n = len(base)
    m = [row[:] for row in base]
    bits = [w >> (7 - i) & 1 for w in words for i in range(8)]
    k, up, c = 0, True, n - 1
    while c > 0:
        if c == 6:
            c -= 1
        for i in range(n):
            r = n - 1 - i if up else i
            for cc in (c, c - 1):
                if base[r][cc] is None:
                    bit = bits[k] if k < len(bits) else 0
                    k += 1
                    m[r][cc] = bool(bit) ^ _MASKS[mask](r, cc)
        up = not up
        c -= 2
    f = _format_bits(mask)
    for i in range(15):
        bit = bool(f >> i & 1)
        # first copy, around the top-left finder
        if i < 6:
            m[i][8] = bit
        elif i < 8:
            m[i + 1][8] = bit
        elif i == 8:
            m[8][7] = bit
        else:
            m[8][14 - i] = bit
        # second copy, split between the top-right and bottom-left finders
        if i < 8:
            m[8][n - 1 - i] = bit
        else:
            m[n - 15 + i][8] = bit
    return m


def _penalty(m):
    n, score = len(m), 0
    lines = m + [list(col) for col in zip(*m)]
    for line in lines:
        run = 1
        for i in range(1, n + 1):
            if i < n and line[i] == line[i - 1]:
                run += 1
            else:
                if run >= 5:
                    score += run - 2
                run = 1
        s = "".join("1" if x else "0" for x in line)
        score += 40 * (s.count("10111010000") + s.count("00001011101"))
    for r in range(n - 1):
        for c in range(n - 1):
            if m[r][c] == m[r + 1][c] == m[r][c + 1] == m[r + 1][c + 1]:
                score += 3
    dark = sum(map(sum, m))
    score += 10 * (abs(dark * 20 - n * n * 10) // (n * n))
    return score


def make(text: str):
    """The QR code for text as rows of True (dark) and False (light), without the quiet border.

    None if it doesn't fit in version 6."""
    data = text.encode("utf-8")
    version = next((v for v, (_, dn, b) in _BLOCKS.items() if len(data) <= dn * b - 2), None)
    if version is None:
        return None
    base = _base(version)
    words = _codewords(data, version)
    return min((_place(base, words, k) for k in range(8)), key=_penalty)
