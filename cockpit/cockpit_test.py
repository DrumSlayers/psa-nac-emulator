#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests of the cockpit: frame coding, car and relay, plugging the virtual phone (fake bench).

    ../data/venv-ui/bin/python -B cockpit_test.py
"""
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ["QT_QPA_PLATFORM"] = "offscreen"
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import screens  # noqa: E402
import car_chooser  # noqa: E402
import consumption  # noqa: E402
import nac_music  # noqa: E402
import panels  # noqa: E402
import signals  # noqa: E402
from bus import Bus  # noqa: E402
import vuc  # noqa: E402  (../car, on the path since bus)

APP = QApplication.instance() or QApplication([])


def wait_until(test, timeout=10):
    end = time.monotonic() + timeout
    while not test():
        if time.monotonic() > end:
            return False
        APP.processEvents()
        time.sleep(0.005)
    return True


class Frames(unittest.TestCase):
    def values(self, frames, can_id):
        return {sid: value for sid, _, value, _ in signals.Table().decode("rx", can_id, frames[can_id])}

    def test_vehicle_state_survives_encoding(self):
        v = {**signals.VEHICLE, "speed": 87.0, "rpm": 2150, "gear": "D4", "fuel": 41, "coolant": -12, "odometer": 123456.7,
             "ext_temp": -7.5, "range_km": 612, "night": True, "brightness": 3, "parking_brake": False,
             "lights": {"low": True, "high": True}, "doors": {"trunk": True, "driver": False}, "reverse": False,
             "turn_left": True, "ignition": "start"}
        frames = signals.vehicle_frames(v)
        fast, slow, cluster = (self.values(frames, i) for i in (0x0B6, 0x0F6, 0x128))
        self.assertEqual((fast[368] / 100, fast[366] / 8), (87.0, 2150))
        self.assertEqual((slow[403] - 40, slow[404] / 10, slow[405] / 2 - 40, slow[410], slow[409]),
                         (-12, 123456.7, -7.5, 2, 0))
        self.assertEqual((cluster[432], cluster[433], cluster[431], cluster[437], cluster[436], cluster[439], cluster[444]),
                         (1, 1, 0, 1, 0, 3, 0))
        self.assertEqual(signals.get(frames[0x128], 2, 3, 3), 4)          # gear engaged in "D4"
        self.assertEqual(self.values(frames, 0x036), {**self.values(frames, 0x036), 473: 1, 475: 3})
        self.assertEqual(self.values(frames, 0x161)[487], 41)
        self.assertEqual(self.values(frames, 0x221)[755], 612)
        self.assertEqual((self.values(frames, 0x236)[821], self.values(frames, 0x236)[822]), (1, 0))

    def test_parking_aid_as_seen_in_the_car(self):
        for gear, speed, rear, front in (("P", 0, 5, 5), ("D1", 5, 5, 4), ("D4", 87, 5, 5), ("R", 0, 4, 4)):
            frames = signals.vehicle_frames({**signals.VEHICLE, "gear": gear, "speed": speed, "reverse": gear == "R"})
            self.assertEqual(self.values(frames, 0x0F6)[410], 1, gear)
            aid = self.values(frames, 0x0E1)
            self.assertEqual([aid[i] for i in range(375, 381)], [7] * 6, gear)        # no obstacle
            self.assertEqual((aid[386], aid[387]), (rear, front), gear)

    def test_rear_obstacle_as_recorded(self):
        def aid(**v):
            return self.values(signals.vehicle_frames({**signals.VEHICLE, **v}), 0x0E1)
        rest = {374: 0, 375: 7, 377: 7, 378: 7, 379: 7, 380: 7, 382: 0, 383: 0, 384: 0, 385: 0, 389: 0, 392: 6}
        # 23/12, 19:14:14 then 19:14:35.5 (obstacle at code 2, rate 20)
        self.assertEqual(aid(gear="R", reverse=True), {**rest, 376: 7, 381: 1, 386: 4, 387: 4, 388: 0, 390: 0, 391: 63})
        self.assertEqual(aid(gear="R", reverse=True, rear_obstacle=2),
                         {**rest, 376: 2, 381: 1, 386: 4, 387: 4, 388: 3, 390: 1, 391: 20})
        self.assertEqual(aid(rear_obstacle=2)[376], 7)      # in standby, the rear measures nothing

    def test_every_table_signal_reads_back(self):
        for (way, can_id), message in signals.load().items():
            for s in message.signals:
                if (s.byte - 1) * 8 + 7 - s.bit + s.length > 64:
                    continue
                buf = bytearray(8)
                value = (1 << s.length) - 2 if s.length > 1 else 1
                signals.put(buf, s.byte, s.bit, s.length, value)
                self.assertEqual(signals.get(bytes(buf), s.byte, s.bit, s.length), value, (way, hex(can_id), s))
                self.assertEqual(bin(int.from_bytes(buf)).count("1"), bin(value).count("1"), "spills onto a neighbour")


class Car(unittest.TestCase):
    """A fake CAN plugin (frames of /dev/vuc_can) behind relay.py, as in a NAC."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="cockpit-"))
        self.bus = Bus(self.dir)
        self.seen = []
        self.bus.frame.connect(lambda way, i, data: self.seen.append((way, i, data, self.bus.origin)))
        self.relay = subprocess.Popen(
            [sys.executable, "-B", HERE / "relay.py", "--socket", self.dir / "nac.sock", "--control", self.dir / "control"],
            env={**os.environ, "COCKPIT_VUC": str(self.bus.socket_path)})
        self.plugin = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self.assertTrue(wait_until(lambda: (self.dir / "nac.sock").exists() and (self.dir / "control").exists()))
        self.plugin.connect(str(self.dir / "nac.sock"))
        self.plugin.setblocking(False)
        self.got = {}
        self.plugin.send(bytes((0x42, 0x00, 0, 0, 0, 1)))

    def tearDown(self):
        self.plugin.close()
        self.relay.terminate()
        self.relay.wait(5)
        self.bus.close()
        shutil.rmtree(self.dir)

    def receive(self):
        try:
            while message := self.plugin.recv(512):
                if frame := vuc.received(message):
                    self.got[frame[0]] = frame[1]
        except BlockingIOError:
            pass
        return self.got

    def button(self, byte, bit, down):
        data = bytearray(8)
        data[byte] = bit if down else 0
        self.plugin.send(bytes((0x42, 0x01, 0x03, 0x64, 8)) + data)

    def test_frames_reach_the_nac_and_its_buttons_move_the_car(self):
        self.assertTrue(wait_until(lambda: {0x0B6, 0x0F6, 0x128, 0x350, 0x2AD} <= self.receive().keys()))
        self.bus.set_vehicle(speed=50)
        self.assertTrue(wait_until(lambda: signals.get(self.receive()[0x0B6], 3, 7, 16) == 5000))
        before = self.bus.vehicle["temp_l"]
        self.button(0, 0x80, True)                                # 253: driver temperature +
        self.button(0, 0x80, False)
        self.assertTrue(wait_until(lambda: self.bus.vehicle["temp_l"] == before + 1))
        self.assertTrue(wait_until(lambda: signals.get(self.receive()[0x350], 4, 4, 5) == before + 1))
        self.assertIn(("tx", 0x364, bytes((0x80,)) + bytes(7), "NAC"), self.seen)

    def test_a_frame_the_vuc_refuses_is_noted_and_goes_no_further(self):
        notes = []
        self.bus.note.connect(notes.append)
        self.plugin.send(bytes((0x42, 0x01, 0x02, 0x68, 8, 0x32, 0x10)) + bytes(6))
        self.button(0, 0x80, True)
        self.assertTrue(wait_until(lambda: any(i == 0x364 for _, i, _, _ in self.seen)))
        self.assertTrue(any("(0x268) not updatable by SOC" in n for n in notes), notes)
        self.assertFalse([s for s in self.seen if s[:2] == ("tx", 0x268)])

    def test_vuc_permissive_and_back_to_strict_from_the_control_fifo(self):
        def command(line, strict):
            with open(self.dir / "control", "w") as f:
                f.write(line + "\n")
            self.assertTrue(wait_until(lambda: self.bus.vehicle["strict"] is strict))

        def from_nac(can_id):
            self.seen.clear()
            self.plugin.send(bytes((0x42, 0x01)) + can_id.to_bytes(2, "big") + b"\x08" + bytes((0x32,)) * 8)
            self.button(0, 0, False)                              # 0x364, which passes in both modes
            self.assertTrue(wait_until(lambda: any(s[:2] == ("tx", 0x364) for s in self.seen)))
            return any(s[:2] == ("tx", can_id) for s in self.seen)

        notes, states = [], []
        self.bus.note.connect(notes.append)
        self.bus.state.connect(states.append)
        self.assertIs(self.bus.vehicle["strict"], True)
        self.assertTrue(wait_until(lambda: {0x260, 0x0B6} <= self.receive().keys()))
        self.assertFalse(from_nac(0x7A0))
        command("vuc=open", False)
        self.assertIs(states[-1]["strict"], False)
        for can_id in (0x268, 0x7A0):
            self.assertTrue(from_nac(can_id))
            self.bus.send_rx(can_id, bytes((can_id & 0xFF,)) * 8)
            self.assertTrue(wait_until(lambda: self.receive().get(can_id) == bytes((can_id & 0xFF,)) * 8))
        self.assertTrue(any(n.startswith("let through 4201026808") for n in notes), notes)
        self.got.pop(0x260)
        self.assertTrue(wait_until(lambda: 0x260 in self.receive()))        # unchanged, sent at each cycle

        command("vuc=strict", True)
        self.assertFalse(from_nac(0x268))
        wait_until(lambda: False, 0.1)
        self.receive()
        self.got.clear()
        self.bus.send_rx(0x7A0, bytes(8))
        wait_until(lambda: False, 1.2)                            # two periods of 0x260
        self.assertNotIn(0x7A0, self.receive())
        self.assertNotIn(0x260, self.got)

    def test_car_commands_from_the_control_fifo_and_injections(self):
        self.assertTrue(wait_until(lambda: 0x350 in self.receive()))
        with open(self.dir / "control", "w") as f:
            f.write("fan=7\n")
        self.assertTrue(wait_until(lambda: signals.get(self.receive()[0x350], 6, 3, 4) == 7))
        self.bus.hold(0x0B6, bytes.fromhex("1122334455667788"))
        self.bus.set_vehicle(speed=10)                           # the car does not take over again
        self.assertTrue(wait_until(lambda: self.receive()[0x0B6] == bytes.fromhex("1122334455667788")))
        self.assertEqual(self.seen[-1][3] if self.seen[-1][1] == 0x0B6 else "held injection", "held injection")
        self.bus.hold(0x0B6, None)
        self.assertTrue(wait_until(lambda: signals.get(self.receive()[0x0B6], 3, 7, 16) == 1000))

    def test_a_frame_goes_to_the_nac_when_it_changes(self):
        self.assertTrue(wait_until(lambda: {0x0E6, 0x260} <= self.receive().keys()))
        self.got.clear()
        self.assertTrue(wait_until(lambda: 0x0E6 in self.receive()))
        wait_until(lambda: False, 1.2)                            # two periods of 0x260
        self.assertNotIn(0x260, self.receive())
        self.bus.send_rx(0x260, bytes(8))                         # another device, then the car's own frame again
        self.assertTrue(wait_until(lambda: self.receive().get(0x260) == bytes(8)))
        self.assertTrue(wait_until(lambda: self.receive()[0x260] == bytes(self.bus.sim.vehicle.frames[0x260])))

    def test_silent_car_sends_nothing(self):
        self.assertTrue(wait_until(lambda: 0x0B6 in self.receive()))
        self.bus.set_silent(True)
        wait_until(lambda: False, 0.2)
        self.receive()
        self.got.clear()
        self.bus.set_vehicle(speed=130)
        wait_until(lambda: False, 0.8)
        self.assertEqual(self.receive(), {})
        self.assertTrue(wait_until(lambda: 0x0B6 in self.receive()))      # after 5 s, the VuC's default value
        self.assertEqual(self.got[0x0B6], bytes(8))
        self.assertNotIn(0x036, self.got)
        self.got.clear()
        self.bus.set_silent(False)
        self.assertTrue(wait_until(lambda: any(self.receive().get(0x0B6, b""))))


FAKE_BENCH = '''
import os, socket, struct, sys, time, av
run, video, crash = sys.argv[1], sys.argv[2], sys.argv[3] == "crash"
os.makedirs(run + "/tmp")
if crash:
    sys.exit("the fake bench falls over: no phone")
os.mkfifo(run + "/ctl")
units = [bytes(p) for p in av.open(video, format="h264").demux(video=0) if p.size]
out = open(run + "/live.h264", "wb", buffering=0)
ctl = os.open(run + "/ctl", os.O_RDONLY | os.O_NONBLOCK)
link = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
while True:
    try:
        link.connect(run + "/tmp/nacu06-cluster.sock")
        break
    except OSError:
        time.sleep(0.05)
n = 0
while b"quit" not in os.read(ctl, 100):
    unit = units[n % len(units)]
    out.write(len(unit).to_bytes(4, "little") + unit)
    link.send(unit)
    n += 1
    time.sleep(0.05)
'''


def video(path, size):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc=size={size}:rate=10", "-frames:v", "10",
                    "-c:v", "libx264", "-tune", "zerolatency", "-pix_fmt", "yuv420p", "-f", "h264", path], check=True)


class Phone(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp(prefix="cockpit-"))
        video(cls.dir / "v.h264", "800x480")
        (cls.dir / "bench.py.fake").write_text(FAKE_BENCH)
        cls.bus = Bus(cls.dir / "car")

    @classmethod
    def tearDownClass(cls):
        cls.bus.close()
        shutil.rmtree(cls.dir)

    def phone(self, mode="ok", refusal=None):
        run = self.dir / "bench"
        aa = screens.AaBench(self.bus, run, lambda climate: [sys.executable, self.dir / "bench.py.fake", run,
                                                        self.dir / "v.h264", mode], lambda: refusal)
        aa.log = self.dir / "bench.log"
        self.maps = []
        aa.map_image.connect(self.maps.append)
        self.addCleanup(aa.stop)
        return aa

    def test_only_the_latest_picture_waits_for_the_window(self):
        """Pictures offered by a decoding thread while the window is busy: one delivery, of the last one; then
        the next ones arrive again, and "no map" is delivered as such."""
        aa = self.phone()
        aa.proc, taken = object(), []                 # a session is on, as far as _new_screen can tell
        self.addCleanup(lambda: setattr(aa, "proc", None))
        aa.image.connect(taken.append)
        a, b, c = (QImage(4, 4, QImage.Format.Format_RGB32) for _ in range(3))
        for colour, picture in zip((1, 2, 3), (a, b, c)):
            picture.fill(colour)
        aa._offer("screen", aa._screen, a)
        wait_until(lambda: taken, 2)
        self.assertEqual(taken, [a])
        thread = threading.Thread(target=lambda: [aa._offer("screen", aa._screen, p) for p in (b, c)])
        thread.start()
        thread.join()                                 # the window was busy meanwhile
        wait_until(lambda: len(taken) > 1, 2)
        self.assertEqual(taken, [a, c])
        aa._offer("map", aa._map, a)
        aa._offer("map", aa._map, None)
        wait_until(lambda: self.maps, 2)
        self.assertEqual(self.maps, [None])
        aa._offer("map", aa._map, b)
        wait_until(lambda: len(self.maps) > 1, 2)
        self.assertEqual(self.maps, [None, b])

    def test_part_of_the_map_comes_from_the_installed_feature(self):
        config = self.dir / "nac/opt/nac-unchained/features/06-aa-cluster-map/config"
        self.assertEqual(screens.map_crop(self.dir / "nac"), screens.MAP_CROP)        # no feature 06
        config.parent.mkdir(parents=True)
        for text, part in (("SRC_FULL=0,62,800,354\n", (0, 62, 800, 354)),
                           ("#CROP_FULL=0,1,8,2\nSIZE_FULL=auto\n", screens.MAP_CROP),
                           ("CROP_FULL=auto\n", screens.MAP_CROP),
                           ("CROP_FULL=0,160,800,314   # 508\r\nCROP_FULL_ROUTE=0,148,800,314\r\n", (0, 160, 800, 314))):
            config.write_text(text)
            self.assertEqual(screens.map_crop(self.dir / "nac"), part, text)

    def test_turns_of_the_phone(self):
        """The turn file feature 06 writes in the service's /tmp: read when it changes, not while half written."""
        self.assertEqual(screens.phone_turns("seq 7\npid 2\nstatus 0\ncalc 1\nmapped 0\ndvis 1\ndbar 0\npict 5 1\n"
                                             "dist 1734 1\ndexit 0\ndstreet Example Avenue\ndest 7060\neta 17 12\nsend\n"),
                         {"seq": 7, "pid": 2, "status": 0, "calc": 1, "mapped": 0, "dvis": 1, "dbar": 0, "pict": 5,
                          "dist": 1734, "dexit": 0, "dstreet": "Example Avenue", "dest": 7060, "eta": (17, 12)})
        self.assertEqual(screens.phone_turns("seq 8\ndest none\neta none\nstatus 1\nsend\n"),
                         {"seq": 8, "eta": None, "status": 1})
        self.assertIsNone(screens.phone_turns("seq 9\nstatus 0\npict 5"))
        aa, got = self.phone(), []
        aa.turns.connect(got.append)
        (aa.run / "tmp").mkdir(parents=True, exist_ok=True)
        turns = aa.run / "tmp/nacu06-turns"
        turns.write_text("seq 9\nstatus 0\npict 5")
        aa._read_turns()
        self.assertEqual(got, [])
        turns.write_text("seq 9\nstatus 0\npict 6 1\ndist 300 1\nsend\n")
        aa._read_turns()
        aa._read_turns()
        self.assertEqual(got, [{"seq": 9, "status": 0, "pict": 6, "dist": 300}])
        aa._release()
        self.assertEqual(got[-1], None)

    def test_plug_shows_picture_and_map_then_unplug_clears_them(self):
        aa = self.phone()
        aa.run.mkdir(exist_ok=True)
        (aa.run / "live.h264").write_bytes(b"\xff" * 4096)      # the stream of a previous session
        aa.plug()
        self.assertEqual(aa.state, "starting")
        self.assertTrue(wait_until(lambda: aa.state == "connected" and aa.map is not None, 20), aa.message)
        self.assertEqual((aa.map.width(), aa.map.height()), (800, 396))     # cropped as feature 06 does
        aa.plug()                                                 # already plugged: nothing
        pid = aa.proc.pid
        aa.unplug()
        self.assertTrue(wait_until(lambda: aa.state == "absent", 20), aa.message)
        self.assertEqual((aa.picture, aa.map, self.maps[-1]), (None, None, None))
        self.assertFalse(Path(f"/proc/{pid}").exists())

    def test_relaunch_gives_a_new_session(self):
        aa = self.phone()
        aa.plug()
        self.assertTrue(wait_until(lambda: aa.state == "connected", 20), aa.message)
        first = aa.proc.pid
        aa.relaunch()
        self.assertTrue(wait_until(lambda: aa.state == "connected" and aa.proc and aa.proc.pid != first, 30),
                        aa.message)

    def test_bench_that_dies_is_reported_with_its_reason(self):
        aa = self.phone("crash")
        aa.plug()
        self.assertTrue(wait_until(lambda: aa.state == "error", 20))
        self.assertIn("no phone", aa.message)
        self.assertIsNone(aa.proc)

    def test_refused_plug_starts_nothing(self):
        aa = self.phone(refusal="another bench is running")
        aa.plug()
        self.assertEqual((aa.state, aa.message, aa.proc), ("error", "another bench is running", None))


class Recording(unittest.TestCase):
    def test_recorded_frames_replay_with_their_bytes_and_direction(self):
        from panels import BusPanel
        with tempfile.TemporaryDirectory() as d:
            bus = Bus(Path(d))
            seen = []
            panel = BusPanel(bus, signals.Table(), Path(d) / "rec")
            panel.set_recording(True)
            bus.from_nac(0x364, bytes(range(8)))
            bus.send_rx(0x21F, b"\x01\x02")
            panel.set_recording(False)
            bus.frame.connect(lambda way, i, data: bus.origin == "replay" and seen.append((way, i, data)))
            panel.replay(panel.record_path)
            self.assertTrue(wait_until(lambda: len(seen) >= 2 and not panel.replaying, 10))
            bus.close()
        for frame in (("tx", 0x364, bytes(range(8))), ("rx", 0x21F, b"\x01\x02")):
            self.assertIn(frame, seen)


FAKE_FACTORY = '''
import os, socket, struct, sys, time
run = sys.argv[1]
os.makedirs(run + "/screen", exist_ok=True)
servers = []
for name in ("screen/ctl", "keys.sock"):
    s = socket.socket(socket.AF_UNIX)
    s.bind(f"{run}/{name}")
    s.listen()
    servers.append(s)
with open(run + "/screen/frame", "wb") as f:
    f.write(struct.pack("<4s5I", b"NACF", 4, 2, 2, 1, 1) + bytes((1, 2, 3, 0)) * 8)
open(run + "/ready", "w").close()
links = [s.accept()[0] for s in servers]
with open(run + "/got", "ab", buffering=0) as out:
    while True:
        for link in links:
            link.settimeout(0.05)
            try:
                out.write(link.recv(4096))
            except TimeoutError:
                pass
'''


class Factory(unittest.TestCase):
    def test_picture_touch_and_keys(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "fake.py").write_text(FAKE_FACTORY)
            bus = Bus(d / "car")
            factory = screens.NacFactory(bus, d / "run", d / "factory.log", [sys.executable, d / "fake.py", d / "run"])
            (d / "run").mkdir()
            self.assertIsNone(factory.keys()[0])
            factory.start()
            self.assertTrue(wait_until(lambda: factory.state == "running" and factory.picture is not None),
                            factory.message)
            self.assertEqual((factory.picture.width(), factory.picture.height(), factory.picture.pixel(0, 0)),
                             (4, 2, 0xFF030201))
            self.assertTrue(wait_until(lambda: factory.keys()[0]))
            for down in (1, 1, 0):
                factory.pointer(10, 20, down)
                wait_until(lambda: False, 0.02)
            for line in ("vuckey 05010000", "vuckey 05010005", "vuckey 05010300", "vuckey 05010307",
                         "vuckey 05010308", "vuckey 05010309", "vuckey 05011d00"):
                factory.keys()[0](line)
            got = d / "run/got"
            wanted = (b"down 10 20\n", b"move 10 20\n", b"up\n", b"key climate down\nkey climate up\n",
                      b"key media down\nkey media up\n",
                      b"vuckey 05011d00\n")
            self.assertTrue(wait_until(lambda: got.exists() and all(x in got.read_bytes() for x in wanted)),
                            got.read_bytes())
            pid = factory.proc.pid
            factory.stop()
            self.assertEqual(factory.state, "stopped")
            self.assertFalse(Path(f"/proc/{pid}").exists())
            bus.close()


class CarChoice(unittest.TestCase):
    def test_the_lists_choose_the_car_and_restart_the_screens(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ):
            d = Path(d)
            bus = Bus(d / "car")
            restarted = []
            factory = SimpleNamespace(run=d / "run", bus=bus, stop=lambda: restarted.append("stop"),
                                      start=lambda: restarted.append("start"))
            chooser = car_chooser.CarChooser(factory)
            self.assertFalse(chooser.model.isEnabled())            # a model is a brand's
            chooser.brand.setCurrentIndex(chooser.brand.findData("peugeot"))
            chooser.model.setCurrentIndex(chooser.model.findData("e-208"))
            chooser.apply()
            self.assertEqual((car_chooser.models.kept(factory.run), os.environ["NAC_CAR"]),
                             ("peugeot/e-208", "peugeot/e-208"))
            self.assertEqual(bus.sim.vehicle.value("0x3E0.BATTERY_STATUS"), 70)
            self.assertTrue(wait_until(lambda: restarted == ["stop", "start"]), restarted)
            again = car_chooser.CarChooser(factory)                # the next cockpit shows what is kept
            again.show()
            self.assertEqual(again.spec(), "peugeot/e-208/electric")
            again.brand.setCurrentIndex(0)
            again.powertrain.setCurrentIndex(0)
            car_chooser.choose(factory, again.spec())
            self.assertEqual((car_chooser.models.kept(factory.run), os.environ["NAC_CAR"]), ("", "dump"))
            again.close()
            bus.close()


class Electric(unittest.TestCase):
    """The instruments of an electric car, values as recorded in a Corsa-e."""
    COMBUSTION_ROWS, ELECTRIC_ROWS = (panels.VehiclePanel.ROWS[d] for d in (signals.COMBUSTION, signals.ELECTRIC))

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.bus = Bus(Path(self.folder.name) / "car")
        self.panel = panels.VehiclePanel(self.bus)

    def tearDown(self):
        self.bus.close()
        self.panel.deleteLater()
        self.folder.cleanup()

    def sent(self, *sids):
        return tuple(self.bus.sim.vehicle.value(sid) for sid in sids)

    def shown(self):
        return {key for key in self.COMBUSTION_ROWS + self.ELECTRIC_ROWS
                if self.panel.form.isRowVisible(self.panel.rows[key])}

    def gears(self):
        combo = self.panel.combos["gear"]
        return tuple(combo.itemData(i) for i in range(combo.count()))

    def test_the_panel_follows_the_drivetrain_whoever_sets_it(self):
        self.assertEqual((self.shown(), self.gears()), (set(self.COMBUSTION_ROWS), tuple(signals.GEARS)))
        for electric, back in ((lambda: self.bus.choose_car("electric"), lambda: self.bus.choose_car("")),
                               (lambda: self.bus.set_vehicle(drivetrain="electric"),
                                lambda: self.bus.set_vehicle(drivetrain="combustion"))):
            self.bus.set_vehicle(gear="D4")
            electric()
            self.assertEqual((self.shown(), self.gears()), (set(self.ELECTRIC_ROWS), ("P", "R", "N", "D")))
            self.assertFalse(self.panel.mode_b.isHidden())
            self.assertEqual(self.bus.vehicle["gear"], "D")
            back()
            self.assertEqual((self.shown(), self.gears()), (set(self.COMBUSTION_ROWS), tuple(signals.GEARS)))
            self.assertTrue(self.panel.mode_b.isHidden())

    def test_the_speed_gives_the_rest(self):
        self.bus.choose_car("electric")
        # speed, rpm, direction, motor, instant consumption, menu of the stored speeds
        sids = (368, 366, 470, 819, 754, 542)
        self.assertEqual(self.sent(*sids), (0, 0xFFFF, 0, 0, 0xFFFF, 0))
        self.bus.set_vehicle(gear="D", speed=50)
        self.assertEqual(self.sent(*sids), (5000, 0xFFFF, 1, 1, 0, 1))
        self.bus.set_vehicle(speed=20, pedal=-60)
        self.assertEqual(self.sent(*sids), (2000, 0xFFFF, 1, 2, 0xFFFF, 1))
        self.bus.set_vehicle(gear="R", speed=5)
        self.assertEqual(self.sent(*sids), (500, 0xFFFF, 2, 2, 0xFFFF, 0))

    def test_the_power_follows_speed_and_pedal(self):
        power = lambda speed, pedal: signals.motor_power({"speed": speed, "pedal": pedal})
        self.assertEqual([power(speed, 0) for speed in (0, 90, 180, 260)], [0, 25, 100, 100])
        self.assertTrue(0 < power(120, -25) < power(120, 0) < power(120, 25))       # less, but still driving
        self.assertEqual([power(120, pedal) for pedal in (-100, 100)], [-50, 100])
        self.assertEqual([power(0, pedal) for pedal in (-100, 100)], [0, 0])
        for speed in range(0, 261, 20):
            curve = [power(speed, pedal) for pedal in range(-100, 101, 10)]
            self.assertEqual(curve, sorted(curve))

    def test_the_pedal_slider(self):
        self.bus.choose_car("electric")
        self.bus.set_vehicle(gear="D", speed=90)
        slider = self.panel.sliders["pedal"][0]
        sent = lambda: (*self.sent(819), signals.get(self.bus.sim.vehicle.frames[0x1E7], 4, 0, 9) / 2 - 50)
        self.assertEqual((slider.value(), sent(), self.panel.power.text()), (0, (1, 25), "25 kW"))
        slider.setValue(-100)
        self.assertEqual((sent(), self.panel.power.text()), ((2, -50), "-50 kW, recuperation"))
        slider.setValue(100)
        self.assertEqual((sent(), self.bus.vehicle["speed"]), ((1, 100), 90))

    def test_the_consumption_history(self):
        history = consumption.ConsumptionHistory()
        bars = lambda: [value for *_, value in history.fields()[0x39A][:6]]
        back = lambda: [value for *_, value in history.fields()[0x320][:6]]
        average = lambda: history.fields()[0x39A][6][3]
        before = bars(), back()
        history.drive(299, 60, 12)                                  # 20 kWh/100 km
        self.assertEqual(((bars(), back()), average()), (before, 200))
        history.drive(1, 60, 12)                                    # five minutes: a bar, the others move on
        self.assertEqual((bars(), back()), ([20, *before[0][:5]], [0, *before[1][:5]]))
        history.drive(200, 60, 18)
        history.drive(100, 60, -6)                                  # 20 drawn, 3 of it back: 17
        self.assertEqual((bars()[0], back()[0]), (17, 3))
        history.drive(300, 0, 0)
        self.assertEqual((bars()[0], back()[0]), (63, 0))           # stood still: no bar
        history.drive(300, 150, 100)
        self.assertEqual(bars()[0], 50)                             # the most the car can say
        history.length = 1                                          # its own bars: two of ten minutes
        self.assertEqual(bars()[2:], [value for value, _ in consumption.FIRST_BARS[1][:4]])

    def test_the_nac_chooses_the_length_of_the_bars(self):
        ask = lambda length: self.bus.from_nac(0x329, signals.frame(8, (4, 2, 2, length)))
        self.bus.choose_car("")
        before = bytes(self.bus.sim.vehicle.frames[0x320])
        ask(2)                                                      # a combustion car has no such history
        self.assertEqual(bytes(self.bus.sim.vehicle.frames[0x320]), before)
        self.bus.choose_car("corsa-e")
        for length in (0, 1, 2):
            ask(length)
            newest, recuperated = consumption.FIRST_BARS[length][0]
            self.assertEqual(self.sent(906, 898, 911), (length, newest, recuperated))

    def test_the_controls_of_the_panel(self):
        self.bus.choose_car("electric")
        self.assertFalse(self.panel.mode_b.isEnabled())             # in P
        self.panel.combos["gear"].setCurrentText("D")
        self.panel.mode_b.click()
        self.assertEqual(self.sent(439), (15,))
        self.panel.combos["gear"].setCurrentText("N")               # leaves mode B too
        self.assertEqual((self.sent(439), self.panel.mode_b.isChecked()), ((2,), False))
        for text, mode in (("Sport", 1), ("Eco", 3), ("Normal", 0)):
            self.panel.combos["drive_mode"].setCurrentText(text)
            self.assertEqual(self.sent(838), (mode,))
        self.panel.sliders["charge"][0].setValue(48)
        self.panel.sliders["ev_range_km"][0].setValue(63)
        # charge, range, selector of the modes, fuel, low fuel, coolant, oil
        self.assertEqual(self.sent(744, 346, 897, 487, 447, 403, 486), (48, 63, 5, 0, 0, 0x3C, 0x3C))

    def test_nothing_electric_stays_behind(self):
        self.bus.choose_car("")
        before = {can_id: bytes(data) for can_id, data in self.bus.sim.vehicle.frames.items()}
        self.bus.choose_car("electric")
        self.bus.set_vehicle(gear="D", mode_b=True, drive_mode="sport", speed=80, charge=12, pedal=40)
        self.bus.set_vehicle(gear="P", speed=0)
        self.bus.choose_car("")
        after = {can_id: bytes(data) for can_id, data in self.bus.sim.vehicle.frames.items()}
        after[0x276] = before[0x276]                                # the clock
        self.assertEqual(after, before)
        self.bus.choose_car("508-pse")                              # a hybrid keeps its battery and its engine
        self.assertEqual((self.sent(744), self.sent(366)), ((70,), (signals.VEHICLE["rpm"] * 8,)))


class Lvds(unittest.TestCase):
    def test_a_cover_over_64_kib_and_the_texts_after_it_are_read(self):
        def entry(tag, data):
            return bytes((tag, 0, 0, 8, 0x3d, 0xbe)) + len(data).to_bytes(4, "big") + b"\0\0" + data

        payload = bytes(30) + entry(nac_music.lvds.COVER, b"\x07" * 270018) + entry(nac_music.lvds.TITLE, b"T") \
            + entry(nac_music.lvds.ARTIST, b"")
        payload += bytes(-len(payload) % 3)
        frame = b"".join(payload[i:i + 3] + b"\0" for i in range(0, len(payload), 3))   # BGRX pixels
        found = nac_music.lvds.objects(frame)
        self.assertEqual((len(found[4]), found[9], found[0x11]), (270018, b"T", b""))


class Following(unittest.TestCase):
    def test_a_replaced_file_is_reopened(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "log"
            follower = screens.Follower(path)
            path.write_bytes(b"a long old log line\n")
            self.assertEqual(follower.read(), (b"a long old log line\n", True))
            path.unlink()
            self.assertEqual(follower.read(), (b"", False))
            path.write_bytes(b"new\n")
            self.assertEqual(follower.read(), (b"new\n", True))
            (Path(d) / "other").write_bytes(b"replaced by renaming, and longer\n")
            os.replace(Path(d) / "other", path)
            self.assertEqual(follower.read(), (b"replaced by renaming, and longer\n", True))
            follower.close()


if __name__ == "__main__":
    unittest.main()
