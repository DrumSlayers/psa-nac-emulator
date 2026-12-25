#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""What leaves toward the cluster for an Android Auto track, today and with the fix.

Real: SensorFramework + libCanPlugIn, ExportController, ExportProtocol and the
export client library MediaApp uses (44.07.33.32, qemu), plus the preload of the
fix. Played: the car's CAN side, the cluster's LVDS acknowledgements,
NodeStateManager, the vehicle coding, MediaApp's calls,
AndroidAutoApp's text, the audio manager's shared memory.

usage: test.py [today|fix|carplay]   (default: all three, about three minutes)
carplay: the fix on an ExportController with the CarPlay cluster patch of nac_unchained.
"""
import os
import re
import struct
import subprocess
import sys
import time
import zlib

from nac import AUDIO_AA, AUDIO_RADIO, CAR_CODING, HERE, ROOTFS, SRC_RADIO, Stack, enter_sandbox, frame

FIX = os.environ.get("NAC_FEATURES", HERE + "/../features") + "/52_AA_Cluster_Music/bin/libnacu52music.so"
APPNAME = "Spotify"
ART = "/tmp/androidauto/media"


def png(path):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    rows = (b"\0" + b"\x20\x60\xc0" * 64) * 64
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 64, 64, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def radio_message():
    """A radio export: the status objects ExportController needs for its radio frame
    (0x49: 105.7 MHz)."""
    tags = (0x15, 0x16, 0x19, 0x20, 0x21, 0x22, 0x23, 0x24, 0x34, 0x35, 0x49, 0x06, 0x05)
    values = {0x15: b"/x", 0x16: b"FIP", 0x34: b"FIP", 0x35: b"\0\0", 0x49: b"\x69\x04"}
    return frame(SRC_RADIO, [(t, values.get(t, b"\0")) for t in tags])


def utf8_cut(text, limit):
    return text.encode()[:limit].decode("utf-8", "ignore")


class Car(Stack):
    def __init__(self, fix):
        super().__init__(preload=FIX if fix else None, coding=CAR_CODING)
        self.fix = fix
        self.tracks = 0

    def __enter__(self):
        super().__enter__()
        os.makedirs(ART, exist_ok=True)
        self.mediaapp = self.pipe("mediaapp", ["qemu-arm-static", "-L", ROOTFS,
                                               "-cpu", "cortex-a9", HERE + "/build/mediaapp"])
        time.sleep(1.5)
        self.cluster(3)
        return self

    def pipe(self, name, argv):
        out = open(f"/tmp/{name}.out", "ab")
        p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=out, stderr=out, text=True,
                             env=dict(os.environ, LC_ALL="C.UTF-8"))
        self.procs.append((name, p))
        return p

    @staticmethod
    def line(process, text):
        process.stdin.write(text + "\n")
        process.stdin.flush()

    def aal(self):
        subprocess.run(["/usr/bin/python3", HERE + "/tools/aal_text.py"], check=True, timeout=10)

    def play(self, title, album, artist, cover=True):
        """One new track: MediaApp's export of it."""
        self.tracks += 1
        art = f"{ART}/AAP_IMG_{self.tracks}.png" if cover else ""
        if cover:
            png(art)
        self.line(self.mediaapp, "\t".join((APPNAME, title, album, artist, art)))
        self.cluster(3)
        return art

    def can_text(self):
        """(origin, lines) of the last audio text frame on the CAN bus."""
        frames = self.can()
        if not frames:
            return None, []
        f = frames[-1]
        origin = f[0] >> 4
        text = f[6:] if origin == 2 else f[7:]
        return origin, [part.decode("utf-8", "replace") for part in text.rstrip(b"\0").split(b"\0")]

    def lvds_source(self):
        found = re.findall(r"Source change: current:\s+(\d+)", self.log("ep"))
        return int(found[-1]) if found else None

    def media(self):
        """Objects in the buffer of the LVDS media channel: every 4th byte is padding."""
        snapshots = [l for l in self.log("fb2").split("\n") if l.startswith("fb2 holds channel 0 ")]
        if not snapshots:
            return b""
        data = bytes.fromhex(snapshots[-1].split()[-1])
        return bytes(b for i, b in enumerate(data) if (0xaf000 + i) % 4 != 3)


def run(fix):
    failures = []

    def check(what, ok):
        print(f"    [{'ok' if ok else 'FAIL'}] {what}")
        if not ok:
            failures.append(what)

    def report(label):
        origin, lines = car.can_text()
        frames = car.can()
        print(f"  {label}\n    CAN 0x328  origin {origin}  {lines}")
        print(f"    raw        {frames[-1].hex() if frames else '-'}")
        print(f"    LVDS source shown {car.lvds_source()}")
        return origin, lines

    def on_lvds(*texts):
        data = car.media()
        return [t.encode() in data for t in texts]

    def can_unchanged():
        check("CAN: only AndroidAutoApp's own text (the coding exports on LVDS alone)",
              car.can_text() == (4, ["Android Auto"]))

    def cluster_shows(title, album, artist):
        """What the fix must deliver."""
        can_unchanged()
        check("LVDS announces source 3", car.lvds_source() == 3)
        texts = [utf8_cut(t, 50) for t in (title, album, artist) if t]
        check("title, album, artist in the LVDS media buffer (50 bytes each)", all(on_lvds(*texts)))

    print(f"######## {'WITH THE FIX' if fix else 'TODAY (factory)'}")
    with Car(fix) as car:
        car.aal()
        car.cluster(1)

        one = ("Les Écorchés", "Des visages des figures", "Noir Désir")
        art = car.play(*one)
        report("track with accents and cover")
        if fix:
            cluster_shows(*one)
            check("cover converted by ExportProtocol", re.search(r"Convert picture from path: +" + art, car.log("ep")))
        else:
            can_unchanged()
            check("LVDS has title, album, artist under source 10",
                  all(on_lvds(*one)) and car.lvds_source() == 10)

        two = ("Come Together", "Abbey Road", "The Beatles")
        car.play(*two)
        report("track change")
        if fix:
            cluster_shows(*two)
            check("previous title gone from LVDS", not on_lvds(one[0])[0])
        else:
            can_unchanged()

        long = ("Very long title: " + "é" * 90, "Intégrale des enregistrements studio 1968-1970",
                "Orchestre Philharmonique de Radio France")
        car.play(*long)
        report("long title (197 bytes), long album and artist")
        if fix:
            # the factory export client drops a text over 123 bytes, as for iPod and USB
            check("over-long title dropped, the previous one stays", on_lvds(two[0]) == [True])
            check("new album and artist", all(on_lvds(*long[1:])))
        else:
            print(f"    LVDS: new album {on_lvds(long[1])[0]}, new title {on_lvds(utf8_cut(long[0], 40))[0]}, "
                  f"previous title {on_lvds(two[0])[0]}")
            check("title over 123 bytes dropped by the export client", not on_lvds(utf8_cut(long[0], 40))[0])

        three = ("Podcast 12", "Les Pieds sur terre", "")
        car.play(*three, cover=False)
        report("missing artist, no cover")
        if fix:
            cluster_shows(*three)
            check("previous artist gone from LVDS", not on_lvds(long[2])[0])

        before = car.can_text(), car.media()
        car.cluster(2)                                     # paused: MediaApp exports nothing
        report("pause")
        check("nothing changes", (car.can_text(), car.media()) == before)

        car.audio.set(AUDIO_RADIO)
        car.send(radio_message(), 0.2)
        car.cluster(3)
        report("switch to the radio")
        check("LVDS leaves Android Auto", car.lvds_source() == 0)

        car.audio.set(AUDIO_AA)
        car.send(radio_message(), 0.2)                     # stands for the audio manager's notification
        car.aal()                                          # "Android Auto" written over the text
        car.cluster(5)
        report("back to Android Auto")
        if fix:
            cluster_shows(*three)                          # nothing was sent again by MediaApp
        else:
            check("LVDS back to source 10", car.lvds_source() == 10)

    return failures


if __name__ == "__main__":
    modes = sys.argv[1:] or ["today", "fix", "carplay"]
    if len(modes) > 1:
        # one sandbox per mode: a fresh /tmp and fresh shared memory
        sys.exit(max(subprocess.call([sys.executable, os.path.abspath(__file__), m]) for m in modes))
    enter_sandbox()
    if modes[0] == "carplay":
        with open(ROOTFS + "/usr/bin/ExportController", "rb") as f:
            program = bytearray(f.read())
        assert program[0x18be8:0x18bec] == bytes.fromhex("0950a0e3")   # mov r5, #9
        program[0x18be8] = 3
        with open("/tmp/ExportController", "wb") as f:
            f.write(program)
        os.chmod("/tmp/ExportController", 0o755)
        os.environ["NAC_EC"] = "/tmp/ExportController"
    failed = run(modes[0] != "today")
    print(f"{len(failed)} failure(s)")
    sys.exit(1 if failed else 0)
