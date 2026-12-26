"""A QR code reader for tests, written from the specification; shares nothing with the encoder."""

import re
from collections.abc import Callable

# (error codewords per block, [(blocks, data codewords per block), ...]) at level M.
BLOCKS = {
    1: (10, [(1, 16)]),
    2: (16, [(1, 28)]),
    3: (26, [(1, 44)]),
    4: (18, [(2, 32)]),
    5: (24, [(2, 43)]),
    6: (16, [(4, 27)]),
    7: (18, [(4, 31)]),
    8: (22, [(2, 38), (2, 39)]),
    9: (22, [(3, 36), (2, 37)]),
    10: (26, [(4, 43), (1, 44)]),
}
CENTERS = {
    1: [],
    2: [6, 18],
    3: [6, 22],
    4: [6, 26],
    5: [6, 30],
    6: [6, 34],
    7: [6, 22, 38],
    8: [6, 24, 42],
    9: [6, 26, 46],
    10: [6, 28, 50],
}
FORMAT_M = [
    "101010000010010",
    "101000100100101",
    "101111001111100",
    "101101101001011",
    "100010111111001",
    "100000011001110",
    "100111110010111",
    "100101010100000",
]
MASKS: list[Callable[[int, int], bool]] = [
    lambda x, y: (x + y) % 2 == 0,
    lambda x, y: y % 2 == 0,
    lambda x, y: x % 3 == 0,
    lambda x, y: (x + y) % 3 == 0,
    lambda x, y: (x // 3 + y // 2) % 2 == 0,
    lambda x, y: (x * y) % 2 + (x * y) % 3 == 0,
    lambda x, y: ((x * y) % 2 + (x * y) % 3) % 2 == 0,
    lambda x, y: ((x + y) % 2 + (x * y) % 3) % 2 == 0,
]


def gf_multiply(a: int, b: int) -> int:
    product = 0
    while b:
        if b & 1:
            product ^= a
        a <<= 1
        if a & 0x100:
            a ^= 0x11D
        b >>= 1
    return product


def gf_power(n: int) -> int:
    value = 1
    for _ in range(n):
        value = gf_multiply(value, 2)
    return value


def syndromes_are_zero(codewords: list[int], checks: int) -> bool:
    for power in range(checks):
        point, total = gf_power(power), 0
        for word in codewords:
            total = gf_multiply(total, point) ^ word
        if total:
            return False
    return True


def function_modules(version: int) -> set[tuple[int, int]]:
    size = version * 4 + 17
    found: set[tuple[int, int]] = set()
    for i in range(size):
        found |= {(i, 6), (6, i)}
    for ox, oy in ((0, 0), (size - 8, 0), (0, size - 8)):
        found |= {(ox + x, oy + y) for x in range(8) for y in range(8)}
    # format areas around the finders, and the dark module
    found |= {(8, y) for y in range(9)} | {(x, 8) for x in range(9)}
    found |= {(size - 1 - i, 8) for i in range(8)} | {(8, size - 1 - i) for i in range(8)}
    if version >= 7:
        found |= {(x, y) for x in range(size - 11, size - 8) for y in range(6)}
        found |= {(x, y) for y in range(size - 11, size - 8) for x in range(6)}
    for cx in CENTERS[version]:
        for cy in CENTERS[version]:
            if (cx, cy) not in {(6, 6), (6, CENTERS[version][-1]), (CENTERS[version][-1], 6)}:
                found |= {(cx + dx, cy + dy) for dx in range(-2, 3) for dy in range(-2, 3)}
    return found


def read_format(matrix: tuple[tuple[bool, ...], ...]) -> tuple[str, str]:
    """The two copies of the 15 format bits, most significant first."""
    size = len(matrix)
    near = (
        [(8, i) for i in range(6)] + [(8, 7), (8, 8), (7, 8)] + [(14 - i, 8) for i in range(9, 15)]
    )
    far = [(size - 1 - i, 8) for i in range(8)] + [(8, size - 15 + i) for i in range(8, 15)]

    def bits(places: list[tuple[int, int]]) -> str:
        return "".join("1" if matrix[y][x] else "0" for x, y in reversed(places))

    return bits(near), bits(far)


def decode(matrix: tuple[tuple[bool, ...], ...]) -> bytes:
    """The bytes in a version 1 to 10 level M byte mode code; asserts the structure on the way."""
    size = len(matrix)
    version = (size - 17) // 4
    assert size == version * 4 + 17
    assert version in BLOCKS
    for x, y in ((0, 0), (size - 7, 0), (0, size - 7)):
        for dy in range(7):
            for dx in range(7):
                ring = max(abs(dx - 3), abs(dy - 3))
                assert matrix[y + dy][x + dx] == (ring != 2)
    for i in range(8, size - 8):
        assert matrix[6][i] == matrix[i][6] == (i % 2 == 0)
    first, second = read_format(matrix)
    assert first == second
    assert first in FORMAT_M
    mask = FORMAT_M.index(first)
    fixed = function_modules(version)
    bits: list[int] = []
    right = size - 1
    while right >= 1:
        if right == 6:
            right = 5
        for step in range(size):
            for j in range(2):
                x = right - j
                y = size - 1 - step if (right + 1) & 2 == 0 else step
                if (x, y) not in fixed:
                    bits.append(matrix[y][x] != MASKS[mask](x, y))
        right -= 2
    checks, groups = BLOCKS[version]
    sizes = [d for n, d in groups for _ in range(n)]
    words = [
        int("".join(str(int(b)) for b in bits[i : i + 8]), 2) for i in range(0, len(bits) - 7, 8)
    ]
    words = words[: sum(sizes) + checks * len(sizes)]
    blocks: list[list[int]] = [[] for _ in sizes]
    cursor = 0
    for i in range(max(sizes)):
        for index, length in enumerate(sizes):
            if i < length:
                blocks[index].append(words[cursor])
                cursor += 1
    for _ in range(checks):
        for block in blocks:
            block.append(words[cursor])
            cursor += 1
    assert all(syndromes_are_zero(block, checks) for block in blocks)
    data = [w for block, length in zip(blocks, sizes, strict=True) for w in block[:length]]
    text = "".join(f"{w:08b}" for w in data)
    assert text[:4] == "0100"
    width = 16 if version >= 10 else 8
    count = int(text[4 : 4 + width], 2)
    body = text[4 + width : 4 + width + 8 * count]
    return bytes(int(body[i : i + 8], 2) for i in range(0, len(body), 8))


def decode_text(text: str) -> bytes:
    """Reads a code drawn by `render`: black on white, two module rows per text line."""
    lines = [re.sub(r"\x1b\[[0-9;]*m", "", line) for line in text.split("\n")]
    quiet = 4
    rows: list[list[bool]] = []
    for line in lines:
        top = [c in "\u2580\u2588" for c in line]
        bottom = [c in "\u2584\u2588" for c in line]
        rows += [top, bottom]
    rows = [row[quiet : len(row) - quiet] for row in rows[quiet : len(rows) - quiet]]
    size = len(rows[0])
    return decode(tuple(tuple(row) for row in rows[:size]))
