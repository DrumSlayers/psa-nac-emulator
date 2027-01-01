#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Which frames of the NAC reach the car and which of the car reach the NAC (vuc.py, bsi.py), without a NAC.

    python3 -B vuc_test.py
"""
import os
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest

import vuc
from bsi import Bsi, Car
from replay import Replay
from vehicle import Vehicle

HERE = os.path.dirname(os.path.abspath(__file__))


def message(kind, can_id, data):
    return bytes((0x42, kind)) + can_id.to_bytes(2, "big") + bytes((len(data),)) + data


class Gate(unittest.TestCase):
    def refused(self, sent, text):
        with self.assertRaises(vuc.Refused) as caught:
            vuc.frame(sent)
        self.assertIn(text, str(caught.exception))

    def test_only_the_frames_of_the_vucs_table_are_sent(self):
        accepted = set()
        for can_id in range(0x800):
            try:
                self.assertEqual(vuc.frame(message(1, can_id, bytes(range(8)))), (can_id, bytes(range(8))))
                accepted.add(can_id)
            except vuc.Refused as why:
                self.assertEqual(str(why), f"[RTR] CAN TxUUDT (0x{can_id:x}) not updatable by SOC")
        self.assertEqual(accepted, vuc.FRAMES)
        self.assertEqual(len(accepted), 28)
        self.assertFalse(accepted & {0x268, 0x3F1, 0x4A4, 0x524, 0x5E4})

    def test_long_messages_have_their_own_kind_and_identifiers(self):
        for can_id in (0x0A9, 0x229, 0x328):
            self.assertEqual(vuc.frame(message(2, can_id, bytes(246))), (can_id, bytes(246)))
            self.refused(message(1, can_id, bytes(8)), "not updatable by SOC")
        self.refused(message(2, 0x364, bytes(8)), "(0x364) from SOC - Size 8 - CAN Id ERROR")

    def test_lengths(self):
        self.refused(message(1, 0x364, bytes(9)), "length too long (0x9)")
        self.refused(message(2, 0x328, bytes(247)), "length too long (0xf7)")
        self.refused(message(1, 0x364, bytes(8))[:-1], "bad length (0x8)")
        self.refused(message(1, 0x364, bytes(8)) + b"\0", "bad length (0x8)")
        self.assertEqual(vuc.frame(message(1, 0x1A5, b"\x12")), (0x1A5, b"\x12" + bytes(7)))

    def test_what_is_not_a_frame(self):
        self.refused(message(3, 0x364, bytes(8)), "TxUUDT timestamped from SOC : not implemented")
        self.refused(message(4, 0x328, bytes(8)), "TxUSDT timestamped from SOC : not implemented")
        for other in (b"", b"\x42", b"\x42\x01\x03", b"\x42\x0d", b"\x42\x00\0\0\0\1", b"\x41\x01\x03\x64\x00"):
            self.refused(other, "not a CAN frame")


class ToTheNac(unittest.TestCase):
    def setUp(self):
        self.way = vuc.Receiver()

    def test_a_frame_goes_once_then_when_it_changes(self):
        self.assertEqual(self.way.message(0x260, bytes(8)), b"\x02\x01\x02\x60\x08" + bytes(8))
        self.assertIsNone(self.way.message(0x260, bytes(8)))
        self.assertIsNotNone(self.way.message(0x260, b"\1" + bytes(7)))
        self.assertIsNotNone(self.way.message(0x260, bytes(8)))
        self.way.forget(0x260)                      # not delivered
        self.assertIsNotNone(self.way.message(0x260, bytes(8)))

    def test_some_frames_go_each_time(self):
        for can_id in vuc.RECEIVED:
            self.way.message(can_id, bytes(8))
        self.assertEqual({i for i in vuc.RECEIVED if self.way.message(i, bytes(8))}, vuc.ALWAYS)

    def test_the_real_length_and_the_time(self):
        self.assertEqual(self.way.message(0x161, bytes(range(8))), b"\x02\x01\x01\x61\x07" + bytes(range(7)))
        self.assertIsNone(self.way.message(0x161, bytes(range(7)) + b"\xff"))      # the NAC never sees that byte
        timed = self.way.message(0x0B6, bytes(range(8)))
        self.assertEqual((timed[:2], timed[6:]), (b"\x02\x03", b"\x00\xb6\x08" + bytes(range(8))))
        self.assertEqual(vuc.received(timed), (0x0B6, bytes(range(8))))

    def test_other_frames(self):
        self.assertIsNone(self.way.message(0x364, bytes(8)))
        for _ in range(2):
            self.assertEqual(vuc.received(self.way.message(0x305, bytes(39))), (0x305, bytes(39)))
        for other in (b"", b"\x02", b"\x02\x0e\x00", b"\x02\x01\x03", b"\x42\x01\x03\x50\x00"):
            self.assertIsNone(vuc.received(other))

    def lose(self, start, end, ready=True):
        """{identifier: message} given between these times, looked for every 50 ms."""
        out = {}
        for i in range(round((end - start) * 20) + 1):
            for can_id, given in self.way.defaults(ready, start + i / 20):
                self.assertNotIn(can_id, out)
                out[can_id] = given
        return out

    def test_a_default_value_once_after_five_seconds(self):
        self.way.message(0x260, b"\xff" * 8, now=0)
        self.assertEqual(self.lose(0, 5), {})
        self.assertEqual(self.lose(5.05, 20), {0x260: b"\x02\x81\x02\x60\x08" + bytes(8)})
        self.assertIsNone(self.way.message(0x260, bytes(8), now=20))        # the car is back with what the NAC has
        self.assertEqual(self.lose(20, 30), {0x260: b"\x02\x01\x02\x60\x08" + bytes(8)})      # nothing changed: 01
        self.assertIsNotNone(self.way.message(0x260, b"\xff" * 8, now=30))

    def test_the_default_values(self):
        for can_id in vuc.RECEIVED:
            self.way.message(can_id, b"\xff" * 3 + b"\xff\xf9" + b"\xff" * 3, now=0)     # 0x036: normal state
        given = self.lose(0, 6)
        self.assertEqual(set(given), set(vuc.RECEIVED) - vuc.UNWATCHED)
        self.assertEqual({i for i, m in given.items() if m[1] & 0x7F == 3}, vuc.TIMED)
        self.assertEqual({i for i, m in given.items() if not m[1] & 0x80}, {0x120})
        values = {i: vuc.received(m)[1] for i, m in given.items()}
        self.assertTrue(all(len(v) == vuc.RECEIVED[i] for i, v in values.items()))
        self.assertEqual({i: v.hex() for i, v in values.items() if any(v)}, {
            0x0E0: "000007ff0007ff", 0x0E6: "007fff7ff9000000", 0x217: "00000000000000ff", 0x236: "0f000000001f0000",
            0x2AD: "0400000000000000", 0x2E0: "000007ff0007ff", 0x350: "0300001f190f0f00",
            0x3D0: "001f1f000000"})

    def test_a_frame_lost_before_the_nac_is_ready(self):
        for can_id in (0x260, 0x162):
            self.way.message(can_id, b"\xff" * 8, ready=False, now=0)
        self.assertEqual(self.lose(0, 20, ready=False), {})
        self.assertEqual(self.lose(20, 30), {0x162: b"\x02\x01\x01\x62\x07" + bytes(7)})

    def test_no_default_value_out_of_the_normal_state_of_the_network(self):
        self.way.message(0x260, b"\xff" * 8, now=0)
        self.way.message(0x036, bytes((0, 0, 0, 0, 2, 0, 0, 0)), now=0)
        self.assertEqual(self.lose(0, 20), {})
        self.way.message(0x036, bytes((0, 0, 0, 0, 1, 0, 0, 0)), now=20)
        self.assertEqual(self.lose(20, 25), {})
        self.assertEqual(set(self.lose(25, 26)), {0x260})

    def test_a_pause_of_the_emulator_is_not_a_silence_of_the_car(self):
        self.way.message(0x260, bytes(8), now=0)
        self.assertEqual(self.lose(0, 1), {})
        self.assertEqual(self.lose(60, 63), {})
        self.assertEqual(set(self.lose(63, 66)), {0x260})

    def test_the_vuc_passes_on_every_frame_of_the_car(self):
        car = Vehicle()
        self.assertEqual(set(vuc.RECEIVED), set(car.names))
        self.assertEqual(sum(map(len, vuc.LENGTHS.values())), len(vuc.RECEIVED))
        for can_id, byte, bit, length, _ in car.signals.values():
            self.assertLessEqual((byte - 1) * 8 + 7 - bit + length, 8 * vuc.RECEIVED[can_id], hex(can_id))


class Plugin:
    """The socket of a CAN plugin that has written one message."""

    def __init__(self, sent):
        self.sent = sent

    def recv(self, _):
        return self.sent


class BodyComputer(unittest.TestCase):
    def setUp(self):
        self.bsi = Bsi.__new__(Bsi)                 # no socket: only what receive() uses
        self.bsi.vehicle, self.bsi.car, self.bsi.buttons = Vehicle(), Car(), bytes(8)
        self.bsi.presses, self.bsi.timers, self.bsi.sequence = {}, [], 0
        self.bsi.muted, self.bsi.delay, self.lines = False, 0, []
        self.bsi.vuc, self.bsi.ready, self.bsi.replay = vuc.Receiver(), False, None
        self.bsi.strict, self.bsi.watchers = True, set()
        self.got, self.listening = [], True
        self.bsi.send = self.send
        self.bsi.log = self.lines.append

    def send(self, message):
        if self.listening:
            self.got.append(message)
        return self.listening

    def frames(self, now):
        """{identifier: data} of what the NAC gets at that time."""
        self.got.clear()
        self.bsi.flush_vehicle(now)
        self.bsi.flush_defaults(now)
        return dict(map(vuc.received, self.got))

    def test_the_nac_gets_everything_at_its_start_then_the_changes(self):
        self.assertEqual(self.frames(100), {})      # not ready
        self.bsi.receive(Plugin(b"\x42\0\0\0\0\1"))
        self.assertEqual(self.got, [b"\x02\x0e\0"])
        self.assertEqual(set(self.frames(200)), set(vuc.RECEIVED))
        self.assertEqual(set(self.frames(300)) - {0x276}, vuc.ALWAYS)               # 0x276: the clock, may have moved
        self.bsi.vehicle.set("0x260.DISTANCE_UNIT", 1 - self.bsi.vehicle.value("0x260.DISTANCE_UNIT"))
        self.assertIn(0x260, self.frames(400))
        self.bsi.receive(Plugin(b"\x42\0\0\0\0\1"))                                 # "ready" again: not a new start
        self.assertEqual(set(self.frames(500)) - {0x276}, vuc.ALWAYS)

    def test_a_frame_that_was_not_delivered_goes_at_the_next_cycle(self):
        self.bsi.ready, self.listening = True, False
        self.assertEqual(self.frames(100), {})
        self.listening = True
        self.assertEqual(set(self.frames(200)), set(vuc.RECEIVED))

    def test_a_frame_the_car_stops_sending(self):
        self.bsi.ready = True
        own = self.frames(100)[0x260]
        self.bsi.command("stop=260,2E7")
        got = {}
        for i in range(1, 60):
            got.update(self.frames(100 + i / 10))
            if i != 51:                             # 5.1 s, rounded
                self.assertEqual(0x260 in got, i > 51, i)
        self.assertEqual(got[0x260], bytes(8))
        self.assertNotIn(0x2E7, got)
        self.assertEqual(self.lines[1:], ["default values for 0x260"])
        self.bsi.command("resume=all")
        self.assertEqual(self.frames(106)[0x260], own)
        self.bsi.command("stop=364")
        self.assertEqual(self.lines[-1], "bad command stop=364")

    def test_a_silent_car(self):
        self.bsi.ready = True
        self.frames(100)
        self.bsi.command("stop=all")
        self.assertEqual(self.bsi.vehicle.next_due(), float("inf"))
        got = {}
        for i in range(1, 60):
            got.update(self.frames(100 + i / 10))
        self.assertEqual(set(got), set(vuc.RECEIVED) - vuc.UNWATCHED)

    def test_a_default_value_that_was_not_delivered_goes_later(self):
        self.bsi.ready = True
        self.frames(100)
        self.bsi.command("stop=260")
        self.listening = False
        for i in range(1, 60):
            self.frames(100 + i / 10)
        self.listening = True
        self.frames(106)
        self.assertIn(b"\x02\x81\x02\x60\x08" + bytes(8), self.got)

    def test_a_frame_of_another_device_then_the_cars_own(self):
        self.bsi.ready = True
        own = self.frames(100)[0x260]
        self.got.clear()
        self.bsi.command("can=260:" + "00" * 8)
        self.assertEqual(list(map(vuc.received, self.got)), [(0x260, bytes(8))])
        self.assertEqual(self.frames(200)[0x260], own)
        for bad in ("can=260", "can=800:00", "can=260:0", "can=-1:00"):
            self.bsi.command(bad)
            self.assertEqual(self.lines[-1], "bad command " + bad)

    def test_a_frame_the_vuc_sends_reaches_the_car(self):
        self.bsi.receive(Plugin(message(1, 0x364, b"\x80" + bytes(7))))
        self.assertEqual(self.lines[0], "tx 0x364 8000000000000000")
        self.assertEqual(self.bsi.presses, {253: 1})
        self.assertIn(0x364, self.bsi.vehicle.seen)

    def test_a_refused_frame_is_logged_and_does_not_reach_the_car(self):
        for kind, can_id in ((1, 0x268), (2, 0x364)):
            self.bsi.receive(Plugin(message(kind, can_id, b"\x80" + bytes(7))))
        self.assertEqual(self.lines, [
            "refused 4201026808" + "80" + "00" * 7 + " [RTR] CAN TxUUDT (0x268) not updatable by SOC",
            "refused 4202036408" + "80" + "00" * 7 + " [RTR] CAN TxUSDT (0x364) from SOC - Size 8 - CAN Id ERROR"])
        self.assertEqual((self.bsi.presses, self.bsi.vehicle.seen), ({}, {}))

    def test_permissive_then_strict_again(self):
        self.bsi.ready = True
        self.frames(100)
        self.bsi.command("vuc=open")
        self.assertEqual(set(self.frames(200)), set(vuc.RECEIVED))                  # unchanged ones too
        for can_id, data in ((0x268, b"\1" * 8), (0x7A0, b"\2" * 3), (0x161, b"\3" * 8)):
            self.got.clear()
            self.bsi.command(f"can={can_id:x}:{data.hex()}")
            self.assertEqual(list(map(vuc.received, self.got)), [(can_id, data)])   # whole, any identifier
        self.lines.clear()
        self.bsi.receive(Plugin(message(1, 0x268, b"\x32" * 8)))
        self.bsi.receive(Plugin(message(2, 0x7A0, bytes(20))))
        self.assertEqual({i: self.bsi.vehicle.seen[i] for i in (0x268, 0x7A0)}, {0x268: b"\x32" * 8, 0x7A0: bytes(20)})
        self.assertEqual([line.split()[:2] for line in self.lines],
                         [["let", "through"], ["tx", "0x268"], ["let", "through"], ["tx", "0x7a0"]])
        self.assertIn("(a real car refuses it) [RTR] CAN TxUUDT (0x268)", self.lines[0])
        for bad in (message(1, 0x268, bytes(9)), message(1, 0x800, bytes(8)), message(3, 0x268, bytes(8))):
            self.bsi.receive(Plugin(bad))
            self.assertTrue(self.lines[-1].startswith("refused "), self.lines[-1])

        self.bsi.command("stop=260")
        for i in range(1, 100):
            self.assertNotIn(0x260, self.frames(200 + i / 10))                      # no default value
        self.bsi.command("resume=260")
        self.frames(210)
        self.bsi.command("vuc=strict")
        self.assertEqual(set(self.frames(215)) - {0x276}, vuc.ALWAYS)               # nothing again, no default value
        self.assertEqual(set(self.frames(220)) - {0x276}, vuc.ALWAYS)
        self.bsi.receive(Plugin(message(1, 0x268, bytes(8))))
        self.assertTrue(self.lines[-1].startswith("refused "))
        self.bsi.command("vuc=on")
        self.assertEqual((self.lines[-1], self.bsi.strict), ("bad command vuc=on", True))

    def test_a_frame_that_comes_during_a_replay_keeps_its_value(self):
        self.bsi.ready = True
        with tempfile.NamedTemporaryFile("w", suffix=".tsv") as trip:
            trip.write("10:00:00.000\t368\t1000\n10:00:04.000\t573\t1\n10:00:06.000\t368\t2000\n")      # 573: in 0x260
            trip.flush()
            self.bsi.replay = Replay(trip.name)
        self.bsi.replay.start(1000)
        got = []
        for i in range(400):                                    # 20 s
            self.got.clear()
            self.bsi.flush_replay(1000 + i / 20)
            self.bsi.flush_defaults(1000 + i / 20)
            got += [vuc.received(m)[1] for m in self.got if vuc.received(m)[0] == 0x260]
        self.assertEqual(len(got), 1)
        self.assertTrue(any(got[0]))
        self.bsi.vehicle.stop(0x260)                            # asked for: that one does stop
        self.got.clear()
        for i in range(400, 520):
            self.bsi.flush_replay(1000 + i / 20)
            self.bsi.flush_defaults(1000 + i / 20)
        self.assertEqual([vuc.received(m) for m in self.got if vuc.received(m)[0] == 0x260], [(0x260, bytes(8))])

    def test_a_short_frame_before_a_whole_one(self):
        self.bsi.receive(Plugin(message(1, 0x21B, b"\x01")))
        self.bsi.receive(Plugin(message(1, 0x21B, bytes(8))))
        self.assertEqual(len(self.lines), 2)


class WholeSystem(unittest.TestCase):
    """system/car.py and its bsi.py, with this test in place of the virtual machine."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="vuc-")
        self.addCleanup(folder.cleanup)
        self.run_dir = folder.name
        link = socket.socket(socket.AF_UNIX)
        self.addCleanup(link.close)
        link.bind(f"{self.run_dir}/vuc-link.sock")
        link.listen()
        link.settimeout(10)
        here = os.path.dirname(os.path.abspath(__file__))
        env = {k: v for k, v in os.environ.items() if k != "NAC_BSI"}
        car = subprocess.Popen([sys.executable, "-B", f"{here}/../system/car.py", self.run_dir], env=env)
        self.guest = link.accept()[0]
        self.addCleanup(self.guest.close)
        self.addCleanup(car.wait, 10)                   # first: car.py is stopped before its link is closed
        self.addCleanup(car.terminate)
        client = socket.socket(socket.AF_UNIX)
        self.addCleanup(client.close)
        end = time.monotonic() + 10
        while True:                                     # car.py makes can.sock after its link
            try:
                client.connect(f"{self.run_dir}/can.sock")
                break
            except (FileNotFoundError, ConnectionRefusedError):
                self.assertLess(time.monotonic(), end)
                time.sleep(0.01)
        client.settimeout(0.05)
        self.client, self.text, self.lines = client, b"", []

    def write(self, data):
        """The head unit writes to /dev/vuc_can."""
        self.guest.sendall(struct.pack("<BBH", 0, 0, len(data)) + data)

    def wait_line(self, start):
        end = time.monotonic() + 10
        while not any(line.startswith(start) for line in self.lines):
            self.assertLess(time.monotonic(), end, (start, self.lines[-20:]))
            try:
                *lines, self.text = (self.text + self.client.recv(65536)).split(b"\n")
                self.lines += [x.decode() for x in lines]
            except TimeoutError:
                pass

    def command(self, line):
        with open(f"{self.run_dir}/control", "w") as f:
            f.write(line + "\n")
        end = time.monotonic() + 10
        while True:
            with open(f"{self.run_dir}/bsi.log") as f:
                if f"command {line}\n" in f.read():
                    return
            self.assertLess(time.monotonic(), end, line)
            time.sleep(0.01)

    def both_ways(self, n):
        """Frames 0x268 and 0x7A0 from each side, then one that passes in every mode."""
        self.lines.clear()
        for can_id in (0x268, 0x7A0):
            self.write(message(1, can_id, bytes((n,)) * 8))
            self.command(f"can={can_id:x}:" + f"{n:02x}" * 8)
        self.write(message(1, 0x364, bytes((0, n)) + bytes(6)))
        self.wait_line(f"tx 364 00{n:02x}" + "00" * 6)
        self.command(f"can=305:{n:02x}")
        self.wait_line(f"rx 305 {n:02x}")
        return {line for line in self.lines if line.split()[2] == f"{n:02x}" * 8}      # not the car's own 0x268

    def test_can_sock_follows_the_mode(self):
        self.write(b"\x42\0\0\0\0\1")
        self.wait_line("rx ")                          # the virtual car has the head unit
        strict = {"rx 268 " + "01" * 8}                 # 0x268: a frame the NAC receives
        self.assertEqual(self.both_ways(1), strict)
        self.command("vuc=open")
        self.assertEqual(self.both_ways(2), {f"{way} {i} " + "02" * 8 for way in ("tx", "rx") for i in ("268", "7a0")})
        self.command("vuc=strict")
        self.assertEqual(self.both_ways(3), {"rx 268 " + "03" * 8})

    def key(self):
        """Next message on /dev/vuc_key."""
        self.guest.settimeout(3)                        # less than the 5 s of the very long press
        head, data = self.guest.recv(4, socket.MSG_WAITALL), self.guest.recv(4, socket.MSG_WAITALL)
        self.assertEqual(head, bytes((2, 0, 4, 0)))
        return data.hex()

    def test_a_press_by_guest_py_and_one_over_two_connections(self):
        subprocess.run([sys.executable, "-B", f"{HERE}/../system/guest.py", "-d", self.run_dir, "key", "car"], check=True)
        self.assertEqual([self.key() for _ in range(3)], ["05010200", "05010205", "05010209"])
        for way in ("down", "up"):
            with socket.socket(socket.AF_UNIX) as s:
                s.connect(f"{self.run_dir}/can.sock")
                s.sendall(f"key media {way}\n".encode())
            if way == "down":
                self.assertEqual(self.key(), "05010300")
        self.assertEqual([self.key() for _ in range(2)], ["05010305", "05010309"])
        with open(f"{self.run_dir}/car.log") as f:
            self.assertIn("key tx 05010309", f.read())

    def test_a_long_press_by_guest_py_among_many_frames(self):
        press = subprocess.Popen([sys.executable, "-B", f"{HERE}/../system/guest.py", "-d", self.run_dir, "key", "car", "1.5"])
        self.addCleanup(press.wait, 10)
        self.assertEqual(self.key(), "05010200")
        for i in range(3000):                           # one line each on can.sock, far more than a socket holds
            self.write(message(1, 0x364, i.to_bytes(8, "big")))
            if not i % 100:
                self.lines.clear()
                self.wait_line("tx ")                   # this client reads
        self.assertEqual([self.key() for _ in range(2)], ["05010206", "05010209"])

    def test_guest_py_lets_go_of_the_key_when_interrupted(self):
        press = subprocess.Popen([sys.executable, "-B", f"{HERE}/../system/guest.py", "-d", self.run_dir, "key", "car", "60"],
                                 stderr=subprocess.DEVNULL)
        self.assertEqual(self.key(), "05010200")
        press.send_signal(signal.SIGINT)
        self.assertEqual([self.key() for _ in range(2)], ["05010205", "05010209"])
        press.wait(10)


class Keys(unittest.TestCase):
    """A key that is down: what still has to leave for it, in system/car.py and hmi/factory.py."""

    def setUp(self):
        for folder in ("system", "hmi"):
            sys.path.insert(0, f"{HERE}/../{folder}")
            self.addCleanup(sys.path.remove, f"{HERE}/../{folder}")
        import car
        import factory
        self.held, self.pending, self.sent = {}, [], []
        screens = factory.Factory("/nowhere")
        screens.send = lambda channel, data: self.sent.append(data.hex())

        def line(text, client):
            self.sent += [m.hex() for _, m in car.key_messages(text.encode().split(), self.held, self.pending, client)]

        def leave(client):
            self.sent += [m.hex() for _, m in car.let_go(client, self.held, self.pending)]
        self.places = (("system", line, leave, self.held, self.pending),
                       ("hmi", screens.key_line, screens.let_go, screens.held, screens.pending))

    def check(self, steps, sent):
        for place, line, leave, held, pending in self.places:
            with self.subTest(place):
                self.sent.clear()
                for step in steps:
                    if step == "leave":
                        leave(self)
                        self.assertEqual(pending, [])
                    elif step == "5 s":
                        pending.pop(0)
                    else:
                        line(step, self)
                self.assertEqual((self.sent, held, pending), (sent, {}, []))

    def test_short_press(self):
        self.check(["key car down", "key car up"], ["05010200", "05010205", "05010209"])

    def test_the_up_of_another_connection_ends_the_press(self):
        self.check(["key car down", "leave", "key car up"], ["05010200", "05010205", "05010209"])

    def test_a_client_that_leaves_during_a_very_long_press_ends_it(self):
        self.check(["key car down", "5 s", "leave"], ["05010200", "05010209"])

    def test_a_release_in_raw_bytes_ends_the_press(self):
        self.check(["key car down", "vuckey 05010209"], ["05010200", "05010209"])

    def test_hmi_ctl_presses_a_key(self):
        import factory
        with tempfile.TemporaryDirectory() as run:
            screens = factory.Factory(run)
            screens.send = lambda channel, data: self.sent.append(data.hex())
            screens.listen(f"{run}/keys.sock", socket.SOCK_STREAM, "keys")
            client = subprocess.Popen([sys.executable, "-B", f"{HERE}/../hmi/src/nac.py", "-d", run, "key", "climate"])
            end = time.monotonic() + 10
            while len(self.sent) < 3 and time.monotonic() < end:
                screens.serve(0.05)
            self.assertEqual(client.wait(10), 0)
            for key in list(screens.sel.get_map().values()):
                key.fileobj.close()
            screens.sel.close()
        self.assertEqual(self.sent, ["05010000", "05010005", "05010009"])


@unittest.skipUnless(shutil.which("cc"), "no C compiler")
class GuestDaemon(unittest.TestCase):
    """system/src/vucd.c built for the PC, this test at the other end of its link."""

    def test_a_late_program_gets_every_message_in_order(self):
        folder = tempfile.TemporaryDirectory(prefix="vucd-")
        self.addCleanup(folder.cleanup)
        here, run = os.path.dirname(os.path.abspath(__file__)), folder.name
        subprocess.run(["cc", "-O1", "-Wall", "-Werror", "-Wno-format-truncation", "-o", f"{run}/vucd",
                        f"{here}/../system/src/vucd.c"], check=True)
        link = socket.socket(socket.AF_UNIX)
        self.addCleanup(link.close)
        link.bind(f"{run}/link")
        link.listen()
        link.settimeout(10)
        daemon = subprocess.Popen([f"{run}/vucd", f"{run}/vuc", f"{run}/link"])
        self.addCleanup(daemon.wait, 10)
        self.addCleanup(daemon.terminate)
        host = link.accept()[0]
        self.addCleanup(host.close)
        host.settimeout(10)

        def program(name, device):
            s = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
            self.addCleanup(s.close)
            s.settimeout(10)
            s.connect(f"{run}/vuc/{name}")
            self.assertEqual(host.recv(4, socket.MSG_WAITALL), bytes((device, 1, 0, 0)))
            return s

        can, sys_ = program("can", 0), program("sys", 1)
        count = 5000                                    # far more than a socket holds
        for i in range(count):
            data = message(1, 0x350, i.to_bytes(8, "big"))
            host.sendall(struct.pack("<BBH", 0, 0, len(data)) + data)
        host.sendall(struct.pack("<BBH", 1, 0, 3) + b"abc")
        self.assertEqual(sys_.recv(100), b"abc")        # the other programs do not wait for the late one
        self.assertEqual([int.from_bytes(can.recv(100)[5:], "big") for _ in range(count)], list(range(count)))
        can.send(b"still there")
        self.assertEqual(host.recv(15, socket.MSG_WAITALL), struct.pack("<BBH", 0, 0, 11) + b"still there")


if __name__ == "__main__":
    unittest.main()
