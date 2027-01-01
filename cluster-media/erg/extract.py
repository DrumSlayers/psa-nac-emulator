#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""The ImageIO images of the car's persistence, out of the dump (read only), as the
kernel of the NAC exposes them in /proc/oip/ssw/shm_access/iio_XXXX.

usage: extract.py DUMP_DIR OUT_DIR

In the raw dumps an image starts with the word 0x55aa55aa; +6 image id, +8 size,
+0x30 write counter. NAND blocks of 256 KiB keep two pages for themselves (NBA), so
an image holds at most 0x3e000 bytes per block; the images wanted here fit in one.
A NAC without NAND has the images of mtd0 in the boot partition of its eMMC, mmcblk1boot0.
The copy with the highest counter wins."""
import os
import re
import struct
import sys

dump, out = sys.argv[1:]
best = {}
coding = "mtd0.part0000"
if not os.path.exists(f"{dump}/{coding}"):
    coding = "mmcblk1boot0.part0000"
for part in ("mmcblk1p1.part0000", coding):
    with open(f"{dump}/{part}", "rb") as f:
        data = f.read()
    for hit in re.finditer(b"\xaa\x55\xaa\x55", data):
        at = hit.start()
        if at % 0x1000:
            continue
        ident, size = struct.unpack_from("<HI", data, at + 6)
        counter, = struct.unpack_from("<I", data, at + 0x30)
        if 0x40 <= size <= 0x3e000 and (ident not in best or counter > best[ident][0]):
            best[ident] = counter, part, at, data[at:at + size]
os.makedirs(out, mode=0o700, exist_ok=True)
# vlow containers: the factory parser runs past the end of these blank images and
# crashes; without them the open fails cleanly
for ident in (0x61b, 0x61c):
    best.pop(ident, None)
for ident, (counter, part, at, image) in sorted(best.items()):
    with open(f"{out}/iio_{ident:04x}", "wb") as f:
        f.write(image)
    print(f"iio_{ident:04x}  {len(image):6d} bytes  {part}+{at:#x}  write {counter}")
