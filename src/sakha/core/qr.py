"""A QR code encoder: byte mode, error correction level M, versions 1 to 10. Pure, no I/O."""

from __future__ import annotations

from collections.abc import Sequence
from itertools import pairwise

Matrix = tuple[tuple[bool, ...], ...]

QUIET_ZONE = 4
_PAINT = "\x1b[30;47m"  # black on white, so the code reads the same on a dark or light terminal
_RESET = "\x1b[0m"
_HALVES = {
    (False, False): " ",
    (True, False): "\u2580",
    (False, True): "\u2584",
    (True, True): "\u2588",
}

# Per version at level M: error codewords per block, then (blocks, data codewords) per group.
_BLOCKS: dict[int, tuple[int, tuple[tuple[int, int], ...]]] = {
    1: (10, ((1, 16),)),
    2: (16, ((1, 28),)),
    3: (26, ((1, 44),)),
    4: (18, ((2, 32),)),
    5: (24, ((2, 43),)),
    6: (16, ((4, 27),)),
    7: (18, ((4, 31),)),
    8: (22, ((2, 38), (2, 39))),
    9: (22, ((3, 36), (2, 37))),
    10: (26, ((4, 43), (1, 44))),
}
_ALIGNMENT = {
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
_FORMAT_MASK = 0x5412
_FORMAT_GENERATOR = 0x537
_VERSION_GENERATOR = 0x1F25
_FINDER_LIKE = ((1, 0, 1, 1, 1, 0, 1, 0, 0, 0, 0), (0, 0, 0, 0, 1, 0, 1, 1, 1, 0, 1))


class QrError(Exception):
    """The data does not fit the largest supported code."""


def _tables() -> tuple[list[int], list[int]]:
    exp, log, value = [0] * 512, [0] * 256, 1
    for power in range(255):
        exp[power], log[value] = value, power
        value <<= 1
        if value & 0x100:
            value ^= 0x11D
    for power in range(255, 512):
        exp[power] = exp[power - 255]
    return exp, log


_EXP, _LOG = _tables()


def _multiply(a: int, b: int) -> int:
    return _EXP[_LOG[a] + _LOG[b]] if a and b else 0


def reed_solomon_remainder(data: Sequence[int], count: int) -> list[int]:
    """The `count` error correction codewords of `data` (the standard generator polynomial)."""
    generator = [1]
    for power in range(count):
        product = [0] * (len(generator) + 1)
        for i, a in enumerate(generator):
            product[i] ^= a
            product[i + 1] ^= _multiply(a, _EXP[power])
        generator = product
    remainder = [0] * count
    for byte in data:
        factor = byte ^ remainder[0]
        remainder = [*remainder[1:], 0]
        for i in range(count):
            remainder[i] ^= _multiply(generator[i + 1], factor)
    return remainder


def _bch(value: int, generator: int, bits: int) -> int:
    """`value` followed by `bits` check bits: the remainder after dividing by `generator`."""
    shifted = value << bits
    for shift in range(shifted.bit_length() - generator.bit_length(), -1, -1):
        if shifted >> (shift + generator.bit_length() - 1) & 1:
            shifted ^= generator << shift
    return value << bits | shifted


def format_bits(mask: int) -> int:
    """The 15 format information bits for level M and mask pattern `mask`."""
    return _bch(mask, _FORMAT_GENERATOR, 10) ^ _FORMAT_MASK


def version_bits(version: int) -> int:
    """The 18 version information bits of versions 7 and up."""
    return _bch(version, _VERSION_GENERATOR, 12)


def _data_words(version: int) -> int:
    return sum(n * d for n, d in _BLOCKS[version][1])


def _count_bits(version: int) -> int:
    return 16 if version >= 10 else 8


def capacity(version: int) -> int:
    """How many bytes version `version` holds."""
    return (_data_words(version) * 8 - 4 - _count_bits(version)) // 8


def _codewords(data: bytes, version: int) -> list[int]:
    ec_count, groups = _BLOCKS[version]
    total = _data_words(version)
    bits = f"0100{len(data):0{_count_bits(version)}b}" + "".join(f"{b:08b}" for b in data)
    bits += "0" * min(4, total * 8 - len(bits))
    bits += "0" * (-len(bits) % 8)
    words = [int(bits[i : i + 8], 2) for i in range(0, len(bits), 8)]
    words += [0xEC if pad % 2 == 0 else 0x11 for pad in range(total - len(words))]
    blocks: list[list[int]] = []
    start = 0
    for count, size in groups:
        for _ in range(count):
            blocks.append(words[start : start + size])
            start += size
    checks = [reed_solomon_remainder(block, ec_count) for block in blocks]
    longest = max(len(block) for block in blocks)
    result = [block[i] for i in range(longest) for block in blocks if i < len(block)]
    return result + [check[i] for i in range(ec_count) for check in checks]


class _Grid:
    """The modules and which of them are fixed patterns rather than data."""

    def __init__(self, version: int) -> None:
        self.size = version * 4 + 17
        self.dark = [[False] * self.size for _ in range(self.size)]
        self.fixed = [[False] * self.size for _ in range(self.size)]
        self._patterns(version)

    def put(self, x: int, y: int, dark: bool) -> None:
        self.dark[y][x] = dark
        self.fixed[y][x] = True

    def _patterns(self, version: int) -> None:
        size = self.size
        for i in range(8, size - 7):
            self.put(i, 6, i % 2 == 0)
            self.put(6, i, i % 2 == 0)
        for cx, cy in ((3, 3), (size - 4, 3), (3, size - 4)):
            for dy in range(-4, 5):
                for dx in range(-4, 5):
                    x, y = cx + dx, cy + dy
                    if 0 <= x < size and 0 <= y < size:
                        self.put(x, y, max(abs(dx), abs(dy)) not in (2, 4))
        centers = _ALIGNMENT[version]
        for cy in centers:
            for cx in centers:
                if (cx, cy) in ((6, 6), (6, centers[-1]), (centers[-1], 6)):
                    continue
                for dy in range(-2, 3):
                    for dx in range(-2, 3):
                        self.put(cx + dx, cy + dy, max(abs(dx), abs(dy)) != 1)
        self.format(0)
        if version >= 7:
            bits = version_bits(version)
            for i in range(18):
                dark = bits >> i & 1 == 1
                self.put(size - 11 + i % 3, i // 3, dark)
                self.put(i // 3, size - 11 + i % 3, dark)

    def format(self, mask: int) -> None:
        bits, size = format_bits(mask), self.size
        for i in range(15):
            dark = bits >> i & 1 == 1
            if i < 6:
                self.put(8, i, dark)
            elif i < 8:
                self.put(8, i + 1, dark)
            elif i == 8:
                self.put(7, 8, dark)
            else:
                self.put(14 - i, 8, dark)
            if i < 8:
                self.put(size - 1 - i, 8, dark)
            else:
                self.put(8, size - 15 + i, dark)
        self.put(8, size - 8, True)

    def place(self, words: list[int]) -> None:
        size, index, right = self.size, 0, self.size - 1
        while right >= 1:
            if right == 6:
                right = 5
            for step in range(size):
                for j in range(2):
                    x = right - j
                    y = size - 1 - step if (right + 1) & 2 == 0 else step
                    if not self.fixed[y][x] and index < len(words) * 8:
                        self.dark[y][x] = words[index >> 3] >> (7 - (index & 7)) & 1 == 1
                        index += 1
            right -= 2

    def masked(self, mask: int) -> list[list[bool]]:
        return [
            [
                self.dark[y][x] != (not self.fixed[y][x] and _mask_hit(mask, x, y))
                for x in range(self.size)
            ]
            for y in range(self.size)
        ]


def _mask_hit(mask: int, x: int, y: int) -> bool:
    return (
        (x + y) % 2 == 0,
        y % 2 == 0,
        x % 3 == 0,
        (x + y) % 3 == 0,
        (x // 3 + y // 2) % 2 == 0,
        x * y % 2 + x * y % 3 == 0,
        (x * y % 2 + x * y % 3) % 2 == 0,
        ((x + y) % 2 + x * y % 3) % 2 == 0,
    )[mask]


def _penalty(rows: list[list[bool]]) -> int:
    size = len(rows)
    columns = [[rows[y][x] for y in range(size)] for x in range(size)]
    score = 0
    for line in rows + columns:
        run = 1
        for a, b in pairwise(line):
            run = run + 1 if a == b else 1
            if run == 5:
                score += 3
            elif run > 5:
                score += 1
        cells = tuple(int(c) for c in line)
        score += 40 * sum(cells[i : i + 11] in _FINDER_LIKE for i in range(size - 10))
    for y in range(size - 1):
        for x in range(size - 1):
            if rows[y][x] == rows[y][x + 1] == rows[y + 1][x] == rows[y + 1][x + 1]:
                score += 3
    total = size * size
    dark = sum(sum(row) for row in rows)
    return score + 10 * (-(-abs(dark * 20 - total * 10) // total) - 1)


def encode(data: bytes) -> Matrix:
    """The module matrix (True is dark) of the smallest version that holds `data`."""
    version = next((v for v in _BLOCKS if len(data) <= capacity(v)), None)
    if version is None:
        raise QrError(f"too much data for a QR code: {len(data)} bytes, at most {capacity(10)}")
    grid = _Grid(version)
    grid.place(_codewords(data, version))
    best = min(range(8), key=lambda mask: _penalty(_with_format(grid, mask)))
    return tuple(tuple(row) for row in _with_format(grid, best))


def _with_format(grid: _Grid, mask: int) -> list[list[bool]]:
    grid.format(mask)
    return grid.masked(mask)


def render(matrix: Matrix) -> str:
    """The code as text, two rows of modules per line, black on white with a quiet zone."""
    size = len(matrix)

    def dark(x: int, y: int) -> bool:
        return 0 <= x < size and 0 <= y < size and matrix[y][x]

    span = range(-QUIET_ZONE, size + QUIET_ZONE)
    return "\n".join(
        _PAINT + "".join(_HALVES[dark(x, y), dark(x, y + 1)] for x in span) + _RESET
        for y in range(-QUIET_ZONE, size + QUIET_ZONE, 2)
    )
