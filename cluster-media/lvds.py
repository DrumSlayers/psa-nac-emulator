# SPDX-License-Identifier: GPL-3.0-or-later
"""What the cluster finds in one LVDS frame of ExportProtocol (44.07.33.32).

A frame is a BGRX picture: the data is in the B, G and R bytes, every 4th byte is padding.
Byte 4 is the session count the cluster acknowledges (CAN 0x31F). A media object is
tag, 00 00, 24-bit address (08....), u32 length, u16 CRC (not checked), data; length 0
means empty. Byte 25 of a media frame is the code of the source for the cluster: 0x14 Android Auto, 0x06 USB
(what AA_TRACK_TEXT of nac_unchained 1.6 sends instead), then the checksum of that object.
Read off frames captured from the factory program under qemu.
"""
import re

COVER, TITLE, ALBUM, ARTIST, APP = 0x04, 0x09, 0x10, 0x11, 0x12
_ENTRY = re.compile(rb"([\x04\x09\x10\x11\x12])\x00\x00\x08..\x00(...)..", re.S)     # a cover passes 64 KiB


AA_CODE, USB_CODE = 0x14, 0x06


def session(frame):
    return frame[4]


def source_code(frame):
    """The source's code for the cluster; only a frame that has media objects carries one."""
    return frame[25]


def objects(frame):
    """{tag: data} of the media objects in this frame (empty for another channel's frame)."""
    data = bytearray(frame)
    del data[3::4]
    out, at = {}, 0
    while found := _ENTRY.search(data, at):
        length = int.from_bytes(found[2], "big")
        out[found[1][0]] = bytes(data[found.end():found.end() + length])
        at = found.end() + length
    return out
