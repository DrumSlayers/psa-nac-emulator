# SPDX-License-Identifier: GPL-3.0-or-later
"""Frames of the pipe /tmp/AndroidAutoPipe, read by conn_AndroidAutoProjection.out on the NAC.

    AA AA | 80-byte header | content | checksum (1 byte)

Format checked by frame_trial.py, which passes these frames to the real code of the NAC.
Write each frame in a single write(): the pipe can have several writers.
"""
import struct

SYNC = b"\xaa\xaa"
MAX_CONTENT = 0x284C
ENVIRONMENT = 8
FUEL = 9

HEADER = struct.Struct("<8s8sII50s2xI")     # mark, version, function, length, sender, sequence number
assert HEADER.size == 80


def checksum(data):
    a = b = 0
    for x in data:
        a = (a + x) % 255
        b = (b + a) % 255
    return b


def frame(function, content, sequence, sender=b"nac508-bridge"):
    if len(content) > MAX_CONTENT:
        raise ValueError("content too long")
    body = HEADER.pack(b"aap", b"1.0", function, len(content), sender, sequence) + content
    return SYNC + body + bytes([checksum(body)])


def fuel(level_percent=None, range_km=None, low=None):
    """Fuel: level in %, range in km, reserve warning light; None = no data."""
    return struct.pack("<64x?3xi?3xi??2x", level_percent is not None, level_percent or 0,
                       range_km is not None, range_km or 0, low is not None, bool(low))


def environment(celsius=None, pressure_kpa=None):
    """Outside temperature and pressure; None = no data."""
    e3 = lambda v: 0 if v is None else round(v * 1000)
    return struct.pack("<64x?3xi?3xi", celsius is not None, e3(celsius), pressure_kpa is not None, e3(pressure_kpa))
