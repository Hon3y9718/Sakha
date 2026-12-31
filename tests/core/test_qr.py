"""Acceptance tests for the QR code encoder (docs/PLAN.md, WIZ 13)."""

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from agentos.core.qr import QrError, capacity, encode, format_bits, reed_solomon_remainder, render
from tests.support.qrdecode import FORMAT_M, decode, decode_text

BYTES = st.binary(max_size=213)


def test_wiz_13_error_codewords_match_the_published_worked_example() -> None:
    data = [32, 91, 11, 120, 209, 114, 220, 77, 67, 64, 236, 17, 236, 17, 236, 17]
    assert reed_solomon_remainder(data, 10) == [196, 35, 39, 119, 235, 215, 231, 226, 93, 23]


@pytest.mark.parametrize("mask", range(8))
def test_wiz_13_format_bits_match_the_specification_table(mask: int) -> None:
    assert f"{format_bits(mask):015b}" == FORMAT_M[mask]


def test_wiz_13_data_over_the_largest_version_is_refused_with_a_clear_error() -> None:
    assert capacity(10) == 213
    encode(bytes(213))
    with pytest.raises(QrError, match="too much data"):
        encode(bytes(214))


@settings(max_examples=60, deadline=None)
@given(BYTES)
def test_wiz_13_a_code_decodes_back_to_its_input(data: bytes) -> None:
    assert decode(encode(data)) == data


@pytest.mark.parametrize("size", [0, 14, 15, 26, 27, 42, 62, 84, 106, 122, 152, 180, 213])
def test_wiz_13_every_version_decodes_at_its_capacity_edges(size: int) -> None:
    data = bytes(range(256))[:size] if size <= 256 else b""
    assert decode(encode(data)) == data


def test_wiz_13_version_seven_and_up_carry_the_version_information() -> None:
    matrix = encode(bytes(range(110)))
    size = len(matrix)
    assert size == 45  # version 7
    bits = "".join(
        "1" if matrix[y][size - 11 + i % 3] else "0" for i in range(17, -1, -1) for y in [i // 3]
    )
    assert bits == "000111110010010100"


@settings(max_examples=30, deadline=None)
@given(BYTES)
def test_wiz_13_the_drawn_text_decodes_to_the_input(data: bytes) -> None:
    assert decode_text(render(encode(data))) == data


def test_wiz_13_the_drawing_has_a_quiet_zone_of_four_modules() -> None:
    matrix = encode(b"x")
    lines = render(matrix).split("\n")
    assert len(lines) == (len(matrix) + 8 + 1) // 2
