#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Every request of nacu50-climd's protocol against the factory SensorFramework
and CAN plugin, with bsi.py playing the car. One stack (virtual-sf.sh) per run,
plus one for the SIGTERM test, which ends it."""
import glob
import json
import os
import signal
import socket
import subprocess
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOTFS = os.environ.get("ROOTFS", os.path.realpath(os.path.join(HERE, "../data/rootfs")))
# the daemon under test is not part of this repository: the 50_AA_Climate feature of $NAC_FEATURES
CLIMD = os.environ.get("CLIMD", os.path.join(os.environ.get("NAC_FEATURES", os.path.join(HERE, "../features")),
                                             "50_AA_Climate/bin/nacu50-climd"))
BANNER = f"""
REAL       : SensorFramework and libCanPlugIn.so of the NAC ({ROOTFS}),
             nacu50-climd (ARM build), both under qemu-arm-static, D-Bus.
SIMULATED  : the VuC and the car body computer (bsi.py, through vuc_shim.so):
             CAN values, button reactions and their 120 ms delay are a model.
NOT PROVEN : that the 508 reacts this way; the VuC's real framing beyond what the
             plugin reads and writes; CAN bus timing.
"""
BASELINE = "state temp_l=21.0 temp_r=21.0 fan=0 auto=1 ac=1 dir=0 acmax=0 avail=1 tmin=13.5 tmax=28.5"
# protocol dir mask (face 1, feet 2, windscreen 4) -> raw value of signals 651/652
DIR_RAW = {1: 3, 2: 2, 3: 5, 4: 4, 5: 7, 6: 6, 7: 8}
BUTTON_MASK_364 = bytes((0xFF, 0xFC, 0x40, 0, 0x01, 0, 0, 0))


def wait_for(condition, what, timeout=15.0, step=0.02):
    deadline = time.monotonic() + timeout
    while True:
        value = condition()
        if value:
            return value
        if time.monotonic() > deadline:
            raise AssertionError("timed out: " + what)
        time.sleep(step)


def setUpModule():
    if not os.path.exists(CLIMD):
        raise unittest.SkipTest(f"no climate daemon to test: {CLIMD}")


class Stack:
    """One virtual-sf.sh and the files of its run directory."""

    def __init__(self):
        self.directory = tempfile.TemporaryDirectory(prefix="bsi-trial-")
        self.run = self.directory.name
        self.socket = os.path.join(self.run, "socket")
        self.output = open(os.path.join(self.run, "stack.out"), "w")
        self.process = subprocess.Popen(
            [os.path.join(HERE, "virtual-sf.sh"), self.socket, "--run-dir", self.run],
            stdin=subprocess.DEVNULL, stdout=self.output, stderr=subprocess.STDOUT, start_new_session=True)
        wait_for(lambda: self.alive() and os.path.exists(self.socket), "the daemon's socket", 60)

    def alive(self):
        if self.process.poll() is not None:
            raise AssertionError("virtual-sf.sh ended: " + self.read("stack.out")[-2000:] + self.read("sf.log")[-2000:])
        return True

    def read(self, name):
        try:
            with open(os.path.join(self.run, name), errors="replace") as f:
                return f.read()
        except FileNotFoundError:
            return ""

    def bsi_log(self, mark=0):
        """[(time, text)] of the virtual BSI from line `mark` on."""
        lines = self.read("bsi.log").split("\n")[:-1]
        return [(float(t), text) for t, _, text in (line.partition(" ") for line in lines[mark:])]

    def mark(self):
        return self.read("bsi.log").count("\n")

    def car(self, command):
        with open(os.path.join(self.run, "control"), "w") as f:
            f.write(command + "\n")

    def show(self):
        mark = self.mark()
        self.car("show")
        line = wait_for(lambda: next((t for _, t in self.bsi_log(mark) if t.startswith("show ")), None), "show")
        return json.loads(line[5:])

    def presses(self):
        return {int(k): v for k, v in self.show()["presses"].items()}

    def pid(self, name):
        return int(self.read(name + ".pid"))

    def transmitting(self):
        """SensorFramework's SensorDataTx thread runs: setSignals reaches CAN."""
        for comm in glob.glob(f"/proc/{self.pid('sf')}/task/*/comm"):
            with open(comm) as f:
                if f.read() == "SensorDataTx\n":
                    return True
        return False

    def buttons_down(self):
        """Button bits still set in the last 0x364 the BSI received."""
        frames = [t.split()[2] for _, t in self.bsi_log() if t.startswith("tx 0x364 ")]
        return bytes(a & b for a, b in zip(bytes.fromhex(frames[-1]), BUTTON_MASK_364)) if frames else bytes(8)

    def wait_released(self):
        # the daemon answers as soon as the state confirms, up to 150 ms before it releases
        wait_for(lambda: self.buttons_down() == bytes(8), "a button was left pressed on CAN", 2.0)

    def stop(self):
        if self.process.poll() is None:
            self.process.terminate()
        status = self.process.wait(20)
        self.output.close()
        self.directory.cleanup()
        return status


class Client:
    def __init__(self, path):
        self.socket = socket.socket(socket.AF_UNIX)
        self.socket.connect(path)
        self.buffer = b""
        self.state = None            # last state line
        self.replies = []

    def pump(self, timeout):
        self.socket.settimeout(timeout)
        try:
            data = self.socket.recv(4096)
        except TimeoutError:
            return
        if not data:
            raise AssertionError("the daemon closed the connection")
        self.buffer += data
        *lines, self.buffer = self.buffer.split(b"\n")
        for line in lines:
            text = line.decode()
            if text.startswith("state "):
                self.state = text
            else:
                self.replies.append(text)

    def fields(self):
        return dict(part.split("=") for part in self.state.split()[1:]) if self.state else {}

    def wait_state(self, timeout=10.0, **expected):
        expected = {k: str(v) for k, v in expected.items()}
        deadline = time.monotonic() + timeout
        while not expected.items() <= self.fields().items():
            if time.monotonic() > deadline:
                raise AssertionError(f"wanted {expected}, state is {self.state}")
            self.pump(0.05)

    def send(self, request):
        self.socket.sendall(request.encode() + b"\n")

    def reply(self, request, timeout=40.0):
        deadline = time.monotonic() + timeout
        while True:
            for i, line in enumerate(self.replies):
                if line == "ok " + request or line.startswith(f"err {request} "):
                    return self.replies.pop(i)
            if time.monotonic() > deadline:
                raise AssertionError("no answer to " + request)
            self.pump(0.05)

    def ask(self, request):
        self.send(request)
        return self.reply(request)

    def close(self):
        self.socket.close()


class Virtual(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stack = Stack()

    @classmethod
    def tearDownClass(cls):
        status = cls.stack.stop()
        if status != 0:
            raise AssertionError(f"virtual-sf.sh exit status {status}")

    def setUp(self):
        self.client = Client(self.stack.socket)
        self.reset()

    def tearDown(self):
        self.stack.wait_released()
        self.client.close()

    def reset(self):
        self.stack.car("reset")
        deadline = time.monotonic() + 15
        while self.client.state != BASELINE:
            self.assertLess(time.monotonic(), deadline, self.client.state)
            self.client.pump(0.05)

    def ok(self, request, **state):
        self.assertEqual(self.client.ask(request), "ok " + request, self.client.state)
        self.client.wait_state(**state)

    def test_factory_binaries_are_the_ones_running(self):
        with open(f"/proc/{self.stack.pid('sf')}/maps") as f:
            maps = f.read()
        for name in ("usr/bin/SensorFramework", "usr/lib/libCanPlugIn.so"):
            self.assertIn(os.path.join(ROOTFS, name), maps)
        self.assertIn(os.path.join(HERE, "vuc_shim.so"), maps)
        log = [t for _, t in self.stack.bsi_log()]
        self.assertIn("plugin ready", log)
        self.assertIn("catalogue 0 acknowledged", log)

    def test_temperatures(self):
        for side, key, up, down in (("temp_l", "temp_l", 253, 254), ("temp_r", "temp_r", 255, 256)):
            self.reset()
            # (asked, shown, code on the car): steps of 0.5 and 1 degC, a value between two codes, both ends
            code, presses = 11, {up: 0, down: 0}
            for asked, shown, expected in (("22.0", "22.0", 13), ("24.0", "24.0", 17), ("24.5", "25.0", 18),
                                           ("18.5", "18.5", 6), ("17.5", "17.0", 4), ("14.5", "14.0", 1),
                                           ("13.5", "lo", 0), ("28.5", "hi", 22), ("21.0", "21.0", 11)):
                self.ok(f"set {side} {asked}", **{key: shown})
                self.assertEqual(self.stack.show()[key], expected, asked)
                presses[up if expected > code else down] += abs(expected - code)
                code = expected
            self.assertEqual(self.stack.presses(), presses)
        for request in ("set temp_l 29.0", "set temp_r 13.0"):
            self.assertEqual(self.client.ask(request), f"err {request} range")

    def test_fan_levels(self):
        for level in (1, 2, 3, 4, 5, 6, 7, 8, 5, 2, 7, 1, 8):
            self.ok(f"set fan {level}", fan=level, auto=0)
            self.assertEqual(self.stack.show()["fan"], level + 1)
        for level in (1, 8):
            self.reset()
            self.ok(f"set fan {level}", fan=level, auto=0)

    def test_fan_taps_from_automatic(self):
        self.ok("set fan +", fan=3, auto=0)          # the model blows at level 2 in automatic
        self.ok("set fan +", fan=4)
        self.ok("set fan -", fan=3)
        self.reset()
        self.ok("set fan -", fan=1, auto=0)
        for _ in range(3):
            self.client.send("set fan +")
        for _ in range(3):
            self.assertEqual(self.client.reply("set fan +"), "ok set fan +")
        self.client.wait_state(fan=4)
        self.assertEqual(self.stack.presses(), {258: 1, 257: 3})

    def test_every_direction(self):
        for mask in range(1, 8):                    # from automatic
            self.reset()
            self.ok(f"set dir {mask}", dir=mask)
            car = self.stack.show()
            self.assertEqual((car["dir_l"], car["dir_r"]), (DIR_RAW[mask],) * 2)
        for mask in (1, 2, 4, 3, 5, 6, 7, 2, 5, 1, 6, 4, 7, 1):     # outlets added and removed
            self.ok(f"set dir {mask}", dir=mask)
            self.assertEqual(self.stack.show()["dir_l"], DIR_RAW[mask])

    def test_ac(self):
        self.ok("set ac 0", ac=0, auto=1)
        self.assertEqual(self.stack.show()["ac"], 2)
        self.ok("set ac 0", ac=0)
        self.ok("set ac 1", ac=1)
        self.assertEqual(self.stack.presses(), {265: 2})

    def test_auto(self):
        self.ok("set auto 0", auto=0, fan=3)         # by the fan: the Auto key does not leave automatic
        self.ok("set ac 0", ac=0)
        self.ok("set auto 1", auto=1, ac=1, fan=0, dir=0)
        self.ok("set auto 1", auto=1)
        self.assertEqual(self.stack.presses(), {257: 1, 266: 1, 265: 1})
        self.ok("set dir 5", auto=0, dir=5)
        self.ok("set auto 1", auto=1, dir=0)

    def test_off_any_press_switches_back_on_as_before(self):
        for command in ("fan=4", "temp_l=13", "temp_r=9"):
            self.stack.car(command)
        before = dict(avail=1, fan=3, auto=0, temp_l="22.0", temp_r="20.0", ac=1)
        self.client.wait_state(**before)
        for n, request in enumerate(("set temp_l 24.0", "set temp_r 19.0", "set fan +", "set fan -", "set fan 6",
                                     "set ac 0", "set auto 1", "set dir 3"), 1):
            self.stack.car("off")
            self.client.wait_state(avail=0, fan=0)
            self.ok(request, **before)
            self.assertEqual(sum(self.stack.presses().values()), n, request)
            self.stack.wait_released()
        for _ in range(2):           # the OFF key itself, twice
            self.stack.car("off")
            self.client.wait_state(avail=0)
            self.stack.car("off")
            self.client.wait_state(**before)
        self.ok("set fan 4", fan=4)

    def test_changes_made_on_the_car(self):
        for command, expected in (
                ("temp_l=17", dict(temp_l="24.0")), ("temp_r=0", dict(temp_r="lo")),
                ("centre=5", dict(temp_l="26.0", tmin="15.5", tmax="30.5")), ("centre=3", dict(temp_l="24.0")),
                ("temp_r=22", dict(temp_r="hi")), ("fan=6", dict(fan=5, auto=0)), ("dir=8", dict(dir=7)),
                ("ac=2", dict(ac=0)), ("auto", dict(auto=1, ac=1, fan=0, dir=0)),
                ("defrost", dict(fan=7, dir=0, auto=0, ac=1)), ("defrost", dict(auto=1, fan=0)),
                ("acmax", dict(acmax=1, temp_l="lo", temp_r="lo", ac=1)),
                ("acmax", dict(acmax=0, temp_l="24.0", temp_r="hi"))):
            self.stack.car(command)
            self.client.wait_state(**expected)

    def test_muted_car_times_out_after_one_impulse(self):
        for request, button in (("set temp_l 23.0", 253), ("set fan 6", 257), ("set ac 0", 265),
                                ("set auto 0", 257), ("set dir 7", 260)):
            self.reset()
            self.stack.car("mute")
            start, mark = time.monotonic(), self.stack.mark()
            self.assertEqual(self.client.ask(request), f"err {request} timeout")
            self.assertTrue(1.4 < time.monotonic() - start < 2.5, time.monotonic() - start)
            time.sleep(0.5)
            events = [t for _, t in self.stack.bsi_log(mark) if t.split()[0] in ("press", "release")]
            self.assertEqual(events, [f"press {button} ignored (muted)", f"release {button}"], request)
            self.assertEqual(self.client.state, BASELINE)

    def test_zz_framework_restart(self):
        self.stack.car("temp_l=13")
        self.stack.car("fan=5")
        self.client.wait_state(temp_l="22.0", fan=4)
        self.stack.process.send_signal(signal.SIGUSR1)
        self.client.wait_state(avail=0)
        for request in ("set ac 0", "set temp_l 20.0"):
            self.assertEqual(self.client.ask(request), f"err {request} unavailable")
        mark = self.stack.mark()
        time.sleep(1.0)
        self.stack.process.send_signal(signal.SIGUSR2)
        # the daemon backs off, reconnects, and reads what the car still is
        self.client.wait_state(timeout=40, avail=1, temp_l="22.0", fan=4)
        self.assertIn("plugin ready", [t for _, t in self.stack.bsi_log(mark)])
        # SensorFramework decodes CAN about 3 s before it can send: see README.md
        wait_for(self.stack.transmitting, "the transmit thread of the new SensorFramework")
        self.ok("set temp_l 20.0", temp_l="20.0")
        self.ok("set fan 2", fan=2)


class Termination(unittest.TestCase):
    def test_sigterm_during_a_press_releases_the_button(self):
        for who in ("daemon", "whole stack", "Ctrl-C"):
            with self.subTest(who):
                stack = Stack()
                try:
                    client = Client(stack.socket)
                    client.wait_state(avail=1)
                    stack.car("mute")
                    stack.show()
                    mark = stack.mark()
                    client.send("set temp_l 23.0")
                    pressed = wait_for(
                        lambda: next((t for t, text in stack.bsi_log(mark) if text.startswith("press 253")), None),
                        "the press", step=0.002)
                    if who == "daemon":
                        os.kill(stack.pid("climd"), signal.SIGTERM)
                    elif who == "Ctrl-C":   # what a terminal sends to the whole process group
                        os.killpg(stack.process.pid, signal.SIGINT)
                    else:
                        stack.process.terminate()
                    self.assertEqual(stack.process.wait(20), 0, stack.read("stack.out"))
                    released = [t for t, text in stack.bsi_log(mark) if text == "release 253"]
                    self.assertEqual(len(released), 1, stack.read("bsi.log")[-1500:])
                    # sooner than the daemon's own 150 ms release: it was the shutdown that did it
                    self.assertLess(released[0] - pressed, 0.14)
                    self.assertEqual(stack.buttons_down(), bytes(8))
                    self.assertFalse(os.path.lexists(stack.socket), "the socket link was left behind")
                    client.close()
                finally:
                    stack.stop()


if __name__ == "__main__":
    print(BANNER, flush=True)
    result = unittest.main(verbosity=2, exit=False).result
    print(BANNER)
    raise SystemExit(0 if result.wasSuccessful() else 1)
