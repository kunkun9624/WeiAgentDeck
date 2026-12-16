"""Regression vectors independent of the QR encoder under test."""

from hashlib import sha256

import pytest

from agentdeck.qr import render


URL = "http://192.168.100.101:65535/#token=0123456789abcdefABCDEghijklmnopqrstuvwxyz_-"


@pytest.mark.parametrize(
    "text,expected",
    [
        (URL, "6ca71419fa671c6748747b173c9c4489d0aa6ddca0f4d298c8a37fea5ca1e39b"),
        ("x" * 84, "2c48155288b7fa80c534e4c78efd7b8e0a3a0f328d4fa17e7dfd48f3bd6beb87"),
    ],
)
def test_render_matches_independent_qr_matrices(text, expected):
    # Reference matrices generated offline with python-qrcode 8.3, byte mode,
    # V5-M, masks 2 and 0 respectively. Hash one byte per module (dark=1).
    lines = render(text, ansi=False).splitlines()
    assert len(lines) == 23
    rows = []
    for line in lines:
        assert len(line) == 45
        rows.append(bytes(ch in "▄ " for ch in line))
        rows.append(bytes(ch in "▀ " for ch in line))
    assert not any(b"".join(rows[:4] + rows[-5:]))
    assert all(not any(row[:4] + row[-4:]) for row in rows)
    symbol = b"".join(row[4:-4] for row in rows[4:-5])
    assert sha256(symbol).hexdigest() == expected


def test_color_resets_on_every_line():
    plain = render(URL, ansi=False).splitlines()
    assert render(URL).splitlines() == [f"\033[97;40m{row}\033[0m" for row in plain]


def test_excess_length_never_truncates_token_or_echoes_input():
    with pytest.raises(ValueError, match="84 bytes") as error:
        render(URL + "123456")
    assert URL not in str(error.value)


@pytest.mark.parametrize("length,side,expected", [
    (152, 49, "e595e6b75fe3d0596c11683d715160082616103a81859832cffbfa41f9a94631"),
    (362, 73, "b3154078cefc66558276b0438f18e7ac30b59f471d90b4dcab28317e59fae16d"),
])
def test_long_dns_link_matches_independent_matrices(length, side, expected):
    # python-qrcode 8.3, byte mode, v8-M mask 2 and v14-M mask 0.
    lines = render("x" * length, ansi=False, columns=side + 8).splitlines()
    assert len(lines) == (side + 9) // 2
    rows = []
    for line in lines:
        assert len(line) == side + 8
        rows.extend([bytes(ch in "▄ " for ch in line), bytes(ch in "▀ " for ch in line)])
    symbol = b"".join(row[4:-4] for row in rows[4:-5])
    assert sha256(symbol).hexdigest() == expected
    with pytest.raises(ValueError):
        render("x" * length, columns=side + 7)
