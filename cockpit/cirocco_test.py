#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests of the simulated cluster, off screen. The NAC -> cluster frames are built here (no capture of 0x328
or of guidance exists); the car's frames come from signals.py; the bench captures (bsi.log) are replayed if
they are there. A PNG of each view in $CIROCCO_PNG (default /tmp/cirocco-test)."""
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtWidgets import QApplication

import cirocco
import signals

APP = QApplication.instance() or QApplication([])
PNG = Path(os.environ.get("CIROCCO_PNG") or Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / "nac-emu-cirocco-test")
BENCH_LOG = HERE.parent / "system/run/bsi.log"


def car(**changes):
    state = dict(signals.VEHICLE, speed=25, rpm=1100, gear="D2", parking_brake=False, odometer=23456.7, fuel=25,
                 coolant=88, lights={"side": True})
    state.update(changes)
    return state


def make(state=None, **kw):
    widget = cirocco.Cirocco(**kw)
    widget.resize(1920, 720)
    sent = []
    widget.emit_frame.connect(lambda i, d: sent.append((i, bytes(d))))
    for can_id, data in signals.vehicle_frames(state or car()).items():
        widget.on_frame("rx", can_id, data)
    widget.settle()
    return widget, sent


def android_auto(*fields):
    return bytes((0x4E, 0, 0, 0, 0, 0, 0)) + b"\0".join(f.encode() for f in fields)


def usb(*fields):
    return bytes((0x26, 0, 0, 1, 0, 12)) + b"\0".join(f.encode() for f in fields)


def guidance(widget):
    widget.on_frame("tx", 0x169, signals.frame(8, (1, 7, 1, 1), (1, 5, 6, 7), (4, 5, 14, 12), (6, 7, 13, 6),
                                                (7, 2, 5, 10), (8, 5, 6, 30)))
    # 0x229 type 1: byte 0 = type, guidance under way, distance code; byte 6 = pictogram; text at 7
    widget.on_frame("tx", 0x229, bytes((0x40 | 0x20 | 6, 0xF0, 0, 0, 0, 0, 5)) + "Example Street".encode())
    widget.on_frame("tx", 0x229, bytes((0x80 | 1,)) + "Example Street".encode())
    widget.on_frame("tx", 0x1E9, signals.frame(6, (1, 7, 8, 30), (2, 7, 8, 255), (3, 3, 1, 1)))


def fake_map():
    """800x480 test picture in place of the cluster framebuffer (our own drawing)."""
    image = QImage(800, 480, QImage.Format.Format_RGB32)
    image.fill(QColor(20, 34, 72))
    p = QPainter(image)
    p.setPen(QPen(QColor(60, 90, 160), 14))
    for x in range(40, 800, 130):
        p.drawLine(x, 0, x + 90, 480)
    for y in range(60, 480, 110):
        p.drawLine(0, y, 800, y - 40)
    p.setPen(QPen(QColor(60, 220, 255), 16, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(QPointF(400, 330), QPointF(400, 0))
    p.end()
    return image


class Car(unittest.TestCase):
    def test_instruments(self):
        w, _ = make()
        v = w.car
        self.assertEqual((v["speed"][0], v["rpm"][0]), (25, 1100))
        self.assertAlmostEqual(v["odometer"][0], 23456.7)
        self.assertEqual((v["fuel"][0], v["coolant"][0], v["ext_temp"][0]), (25, 88, 9.0))
        self.assertEqual(w._gear(), "D2")
        self.assertIn("0x0B6", v["speed"][1])

    def test_gears_and_lights(self):
        for gear, shown in (("P", "P"), ("R", "R"), ("N", "N"), ("D", "D"), ("D6", "D6")):
            self.assertEqual(make(car(gear=gear))[0]._gear(), shown)
        w, _ = make(car(lights={"low": True, "fog_rear": True}, turn_left=True, night=True, brightness=4))
        self.assertEqual([w.car[k][0] for k in ("low", "high", "fog_rear", "turn_left", "turn_right")],
                         [True, False, True, True, False])
        self.assertEqual((w.car["night"][0], w.car["brightness"][0]), (True, 4))

    def test_on_state_does_not_replace_the_frames(self):
        w, _ = make()
        w.on_state(car(speed=200, doors={"rear_left": True}))
        self.assertEqual(w.car["speed"][0], 25)
        self.assertEqual(w.sources()["door_rear_left"], (True, "simulated state (no frame)"))


class Media(unittest.TestCase):
    def fields(self, widget):
        return dict(widget.media()["fields"])

    def test_missing_fields_stay_missing(self):
        w, _ = make()
        w.on_frame("tx", 0x328, android_auto("", "Discovery", ""))
        self.assertEqual(self.fields(w), {"title": None, "album": "Discovery", "artist": None})
        self.assertEqual(w.media()["source"], "Android Auto")

    def test_latin1_and_order(self):
        w, _ = make()
        w.on_frame("tx", 0x328, bytes((0x26, 0, 0, 1, 0, 12)) + "Été\0Álbum\0Zoé".encode("latin-1") + bytes(20))
        self.assertEqual(self.fields(w), {"title": "Été", "album": "Álbum", "artist": "Zoé"})
        self.assertEqual(w.media()["source"], "USB")

    def test_stop_clears(self):
        w, _ = make()
        w.on_lvds(cirocco.LVDS_TITLE, b"Title")
        w.on_frame("tx", 0x328, usb("Title"))
        w.on_frame("tx", 0x328, b"\x30")
        self.assertIsNone(w.media())

    def test_lvds_first_and_acknowledged(self):
        w, sent = make()
        w.on_frame("tx", 0x328, android_auto("Android Auto"))
        w.on_lvds(cirocco.LVDS_APP, b"Spotify")
        w.on_lvds(cirocco.LVDS_ALBUM, b"Discovery")
        media = w.media()
        self.assertEqual((media["source"], media["via"]), ("Spotify", "LVDS"))
        self.assertEqual(media["fields"], [("title", None), ("album", "Discovery"), ("artist", None)])
        w.ack_lvds(7)                                                 # session number of the picture received
        acks = [d for i, d in sent if i == 0x31F]
        self.assertEqual([(signals.get(d, 1, 7, 3), signals.get(d, 2, 7, 8)) for d in acks], [(2, 7)])

    def test_android_auto_shows_the_cover_only_and_usb_everything(self):
        w, _ = make()
        cover = bytes((0, 0, 2, *bytes(9), 2, 0, 1, 0, 24, 0x20)) + bytes((0x10, 0x20, 0x30)) * 2
        w.on_frame("tx", 0x328, android_auto("Android Auto"))
        w.on_lvds(cirocco.LVDS_TITLE, b"Title")
        w.on_lvds(cirocco.LVDS_COVER, cover)
        w.set_lvds_source(0x14)
        self.assertEqual(w.media()["fields"], [])
        self.assertEqual(w.lvds_media["cover"].pixelColor(1, 0).getRgb()[:3], (0x30, 0x20, 0x10))
        w.on_lvds(cirocco.LVDS_COVER, b"")
        self.assertIsNone(w.media())                                  # no text and no header
        w.set_lvds_source(0x06)
        self.assertEqual((w.media()["source"], dict(w.media()["fields"])["title"]), ("USB", "Title"))

    def test_call(self):
        w, _ = make()
        w.on_frame("tx", 0x328, bytes((0x10, 0x05)) + b"Camille")     # 1 call, call no. 1
        self.assertEqual(w.call(), ["Camille"])
        w.on_frame("tx", 0x328, usb("x"))
        self.assertIsNone(w.call())


class IsoTp(unittest.TestCase):
    def segments(self, payload):
        yield bytes((0x10 | len(payload) >> 8, len(payload) & 255)) + payload[:6]
        for n, start in enumerate(range(6, len(payload), 7), 1):
            yield bytes((0x20 | n & 15,)) + payload[start:start + 7].ljust(7, b"\xff")

    def test_reassembly_and_flow_control(self):
        w, sent = make(transport="can")
        payload = android_auto("Harder Better Faster Stronger", "Discovery", "Daft Punk")
        frames = list(self.segments(payload))
        w.on_frame("tx", 0x328, frames[0])
        self.assertIn((0x2DC, b"\x30\x00\x00"), sent)
        for data in frames[1:-1]:
            w.on_frame("tx", 0x328, data)
        self.assertIsNone(w.media())
        w.on_frame("tx", 0x328, frames[-1])
        self.assertEqual(dict(w.media()["fields"])["artist"], "Daft Punk")

    def test_lost_frame(self):
        w, _ = make(transport="can")
        frames = list(self.segments(android_auto("A" * 20, "B" * 20)))
        for data in frames[:2] + frames[3:]:
            w.on_frame("tx", 0x328, data)
        self.assertIsNone(w.media())


class Guidance(unittest.TestCase):
    def test_distances(self):
        self.assertEqual([cirocco.maneuver_distance(c) for c in (6, 11, 17, 18, 19, 29, 30, 4095, 8191)],
                         [60, 150, 600, 800, 1000, 3000, 4000, 4069000, None])
        self.assertEqual([cirocco.destination_distance(c) for c in (6, 10000, 10010, 10018, 10026)],
                         [6000, 10, 150, 1200, None])

    def test_guidance(self):
        w, _ = make()
        guidance(w)
        self.assertEqual(w.guidance(), {"picto": 5, "distance": 60, "road": "Example Street"})
        self.assertEqual((w.nav["arrival"][0], w.nav["destination_distance"][0], w.nav["speed_limit"][0]),
                         ((10, 30), 12000, 30))
        w.on_frame("tx", 0x229, bytes((0x00,)))
        w.on_frame("tx", 0x169, bytes(8))
        self.assertIsNone(w.guidance())

    def test_phone_turns(self):
        """A manoeuvre of an Android Auto session, as feature 06 writes it for the NAC's navigation."""
        w, _ = make()
        far = {"status": 0, "calc": 1, "mapped": 0, "dvis": 1, "dbar": 0, "pict": 5, "dist": 1734, "dexit": 0,
               "dstreet": "Example Avenue", "dest": 7060, "eta": (17, 12)}
        w.set_phone_turns(far)
        self.assertEqual(w.guidance(), {"picto": 5, "distance": 1800, "road": "Example Avenue"})     # as a code says it
        self.assertEqual((w.nav["arrival"][0], w.nav["destination_distance"][0]), ((17, 12), 7000))
        w.set_phone_turns({**far, "dvis": 0, "dpict": 37, "ddist": 80})      # near: the detailed instruction
        self.assertEqual(w.guidance(), {"picto": 37, "distance": 80, "road": "Example Avenue"})
        w.set_phone_turns({"status": 1})                                     # the phone no longer guides
        self.assertIsNone(w.guidance())
        guidance(w)                                                          # the NAC's own guidance stays its own
        w.set_phone_turns(None)
        self.assertEqual(w.guidance()["road"], "Example Street")

    def test_lanes(self):
        w, _ = make()
        w.on_frame("tx", 0x229, bytes((0xC0, 0xC7, 0x60, 0, 0, 0, 0, 12 << 3 | 1)) + b"Exit 12".ljust(16, b"\0"))
        self.assertEqual(w.nav["lanes"][0][:3], [12, 7, 6])
        self.assertEqual((w.guidance()["distance"], w.guidance()["road"]), (200, "Exit 12"))


class Cluster(unittest.TestCase):
    def test_announced_settings(self):
        w, sent = make()
        for view, video in (("navigation", 1), ("personal", 3), ("minimal", 0)):
            w.view = view
            data = [d for i, d in sent if i == 0x2D7][-1]
            self.assertEqual(signals.get(data, 1, 3, 2), video)          # s774 LVDS_VIDEO_FORMAT
            self.assertEqual(signals.get(data, 2, 0, 1), 1)              # s784 full media
        self.assertIn("invented", {origin for *_, origin in w.emitted[0x2D7]})

    def test_ignition_off_nothing_is_sent(self):
        w, sent = make(car(ignition="off"))
        sent.clear()
        w._send_periodic()
        w.view = "navigation"
        self.assertEqual(sent, [])


class Images(unittest.TestCase):
    def grab(self, widget, name):
        widget.settle()
        image = widget.grab().toImage()
        PNG.mkdir(parents=True, exist_ok=True)
        self.assertTrue(image.save(str(PNG / f"{name}.png")))
        return image

    def test_views(self):
        w, _ = make(car(speed=0, rpm=0, gear="P", parking_brake=True, odometer=8, ignition="on"))
        w.on_frame("tx", 0x1E9, signals.frame(6, (1, 7, 8, 50), (3, 3, 1, 1)))
        self.grab(w, "dials-ignition")

        w, _ = make()
        if BENCH_LOG.exists():                                    # real frames sent by the NAC on the bench
            for line in BENCH_LOG.read_text().splitlines():
                parts = line.split()
                if len(parts) == 4 and parts[1] == "tx":
                    w.on_frame("tx", int(parts[2], 16), bytes.fromhex(parts[3]))
        w.on_frame("tx", 0x328, android_auto("", "Discovery", ""))
        self.grab(w, "dials-album-only")
        guidance(w)
        w.view = "navigation"
        self.grab(w, "navigation-no-map")
        w.set_map(fake_map())
        self.grab(w, "navigation")
        w.view = "personal"
        w.on_frame("tx", 0x328, android_auto("Harder, Better, Faster, Stronger", "Discovery", "Daft Punk"))
        self.grab(w, "personal")
        w.left_widget, w.right_widget = "trip_computer", "tachometer"
        self.grab(w, "personal-trip-computer")
        w.left_widget, w.right_widget = "temperatures", "media"
        self.grab(w, "personal-temperatures")
        w.view = "minimal"
        w.on_frame("tx", 0x328, bytes((0x10, 0x05)) + "Camille".encode())
        self.grab(w, "minimal-call")
        w.view = "dials"
        w.on_frame("tx", 0x328, android_auto("Android Auto"))
        self.grab(w, "dials-guidance")
        w.resize(640, 400)                                        # another size: black bands, nothing cropped
        small = self.grab(w, "dials-small")
        self.assertEqual(small.pixelColor(320, 5), QColor(0, 0, 0))

    def test_dials_view_shows_neither_guidance_nor_track(self):
        """The car's dials view has only the dials and the speed; the other views do change."""
        def picture(view, busy):
            w, _ = make(car(speed=50, rpm=2000))
            w.on_frame("tx", 0x1E9, signals.frame(6, (1, 7, 8, 30), (2, 7, 8, 255), (3, 3, 1, 1)))
            if busy:
                guidance(w)
                w.on_lvds(cirocco.LVDS_TITLE, b"Title")
                w.set_lvds_source(0x06)
            w.view = view
            w.settle()
            return w.grab().toImage()
        self.assertEqual(picture("dials", True), picture("dials", False))
        self.assertNotEqual(picture("minimal", True), picture("minimal", False))


if __name__ == "__main__":
    unittest.main()
