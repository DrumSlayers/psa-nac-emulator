#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Climate end to end, without the car: the screen is touched, then we watch what reaches the CAN bus and what comes
back to the screen.

    touch -> Android Auto stack of the NAC -> phone -> libnacu50clim.so -> nacu50-climd -> SensorFramework
          -> CAN frame 0x364 -> simulated car -> frame 0x350 -> ... -> picture of the phone

Real: everything but the car (bsi.py), the GPU, the video decoder and the NAC's HMI. Pictures in run/chain/.
"""
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUN = HERE / "run" / "chain"
CLIMATE = RUN / "tmp/climate"
BENCH_OUT = RUN.parent / "chain-console.log"       # what bench.py prints; bench.py empties RUN itself
L_UP, L_VALUE, L_DOWN = (60, 257), (60, 348), (60, 436)
R_UP, R_DOWN, FAN_UP, FAN_DOWN = (1860, 257), (1860, 436), (60, 544), (60, 724)
DIRECTION, AC = (60, 826), (1860, 553)
ADB = shutil.which("adb") or os.path.join(os.environ.get("ANDROID_HOME", os.path.expanduser("~/Android/Sdk")), "platform-tools/adb")
SERIAL = os.environ.get("BENCH_SERIAL", "emulator-5580")
fails = []


def android_auto_ready(timeout=90):
    """Waits until Android Auto has shown its bar and its first screen: on a phone that has just started it takes up
    to 40 s after the session opens. Presses sent before that pile up, Android judges the application stuck and
    kills it (seen on 2026-12-25: "Possible ANR detected", then "session over")."""
    end = time.time() + timeout
    while time.time() < end:
        log = subprocess.run([ADB, "-s", SERIAL, "logcat", "-d", "-s", "GH.StartupMeasure:I"],
                             capture_output=True, text=True).stdout
        if "Facet Bar And Primary Region Car Activity Resumed" in log:
            return True
        time.sleep(1)
    return False        # already started before this session: this line is only written at the first start


def library():
    """The log of our library for this session: bench.py cuts it when it is big (its start is in .1)."""
    return "".join(f.read_text(errors="replace") for f in (RUN / "tmp/nacu50-aa.log.1", RUN / "tmp/nacu50-aa.log")
                   if f.exists())


def session_must_live():
    """Stops at once, with the reason, if the Android Auto session has ended on the way."""
    log = RUN / "tmp/nacu50-aa.log"
    if "session over" in library():
        sys.exit("the Android Auto session ended before the end of the trial (\"session over\" in "
                 f"{log}); reason on the phone's side: {RUN}/logcat.txt once the bench has stopped\n"
                 f"{len(fails)} failure(s) before that: " + ", ".join(fails))


class Car:
    """Second client of the daemon: the real state, independently of Android Auto."""

    def __init__(self):
        self.s = socket.socket(socket.AF_UNIX)
        self.s.connect(str(CLIMATE / "climate.sock"))
        self.s.setblocking(False)
        self.buf, self.state, self.states = b"", {}, []

    def poll(self):
        try:
            while data := self.s.recv(4096):
                self.buf += data
        except BlockingIOError:
            pass
        *lines, self.buf = self.buf.split(b"\n")
        for line in lines:
            if line.startswith(b"state "):
                self.state = dict(w.split("=") for w in line.decode().split()[1:])
                self.states.append((time.time(), self.state))
        return self.state


def bench(*words):
    with open(RUN / "ctl", "w") as f:
        f.write(" ".join(map(str, words)) + "\n")


def touch(at, times=1, gap=0.25):
    session_must_live()
    for _ in range(times):
        bench("tap", *at)
        time.sleep(gap)


def car_does(text):
    with open(CLIMATE / "control", "w") as f:
        f.write("".join(word + "\n" for word in text.split()))


def expect(what, car, timeout=8, **want):
    end = time.time() + timeout
    while time.time() < end:
        s = car.poll()
        if all(s.get(k) == v for k, v in want.items()):
            time.sleep(0.4)
            s = car.poll()
            if all(s.get(k) == v for k, v in want.items()):
                print(f"ok    {what}: " + " ".join(f"{k}={v}" for k, v in want.items()), flush=True)
                return True
        time.sleep(0.05)
    print(f"FAIL  {what}: expected {want}, got {car.poll()}", flush=True)
    fails.append(what)
    return False


def shot(name):
    """Returns once the picture is written: nothing must change in the car in the meantime."""
    (RUN / name).unlink(missing_ok=True)
    time.sleep(2.5)
    bench("shot", name)
    end, size = time.time() + 40, -1
    while time.time() < end:
        now = (RUN / name).stat().st_size if (RUN / name).exists() else -1
        if now > 0 and now == size:
            return
        size = now
        time.sleep(0.5)
    fails.append("picture " + name)


def main():
    RUN.mkdir(parents=True, exist_ok=True)
    log = open(BENCH_OUT, "w")
    p = subprocess.Popen([str(HERE / "bench.py"), "--climate", "--list", "06+02", "--label", "chain", "--interactive",
                          "--climd", str(HERE / "climd-chain.sh")], stdout=log, stderr=subprocess.STDOUT)
    try:
        end = time.time() + 150
        while time.time() < end and p.poll() is None:
            text = open(BENCH_OUT).read()
            if "commands: echo" in text and re.search(r"video", text, re.I) and (CLIMATE / "climate.sock").exists() \
                    and "opened channel" in library():
                break
            time.sleep(0.5)
        else:
            sys.exit("no session:\n" + open(BENCH_OUT).read()[-3000:])
        print("Android Auto:", "screen shown" if android_auto_ready() else "no first-start line within 90 s, "
              "carrying on", flush=True)
        time.sleep(6)
        car = Car()
        time.sleep(0.5)
        print("start:", car.poll(), flush=True)
        car_does("reset")
        time.sleep(1)
        car_does("temp_l=11 temp_r=11 fan=4 dir=3 ac=2")
        expect("starting settings on the car's side", car, temp_l="21.0", temp_r="21.0", fan="3", dir="1", ac="0",
               auto="0", avail="1")
        shot("0-start.png")

        touch(L_UP)
        expect("driver temperature +", car, temp_l="21.5", temp_r="21.0")
        touch(L_DOWN, 3)
        expect("driver temperature −, three quick presses", car, temp_l="20.0", timeout=12)
        touch(R_UP, 2)
        expect("passenger temperature +, two presses", car, temp_r="22.0", temp_l="20.0")
        touch(R_DOWN)
        expect("passenger temperature −", car, temp_r="21.5")
        touch(FAN_UP, 2)
        expect("fan +, two presses", car, fan="5")
        touch(FAN_DOWN)
        expect("fan −", car, fan="4")
        touch(AC)
        expect("A/C on", car, ac="1")
        touch(DIRECTION)
        expect("next direction: feet", car, dir="2")
        touch(DIRECTION)
        expect("next direction: face and feet", car, dir="3")
        shot("1-settings.png")

        touch(L_VALUE)
        expect("press on the temperature: Auto", car, auto="1", ac="1", fan="0")
        shot("2-auto.png")
        touch(FAN_UP)
        expect("fan + from Auto: back to manual", car, auto="0")
        touch(AC)
        expect("A/C off", car, ac="0")

        car_does("temp_l=0 temp_r=22 fan=9")
        expect("the car changes: LO, HI, fan 8", car, temp_l="lo", temp_r="hi", fan="8")
        shot("3-limits.png")
        touch(L_UP)
        expect("+ from LO", car, temp_l="14.0")
        touch(R_DOWN)
        expect("− from HI", car, temp_r="28.0")

        car_does("mute")
        touch(FAN_DOWN)
        time.sleep(4)
        expect("car silent: nothing changes", car, fan="8")
        shot("4-silent.png")
        car_does("unmute")
        touch(FAN_DOWN)
        expect("the car answers again", car, fan="7")

        car_does("off")
        expect("climate switched off by the car's key", car, avail="0")
        shot("5-off.png")
        touch(L_UP)
        expect("climate restarted by a press in Android Auto, settings as before", car, avail="1", fan="7")
        car_does("off")
        expect("climate switched off again", car, avail="0")
        car_does("off")
        expect("second press on the key: climate restarted", car, avail="1", fan="7")
        car_does("off")
        expect("climate switched off a third time", car, avail="0")
        car_does("fan=5 temp_l=11 temp_r=11")
        expect("climate running again", car, avail="1", fan="4", temp_l="21.0")
        shot("5b-on.png")
        car_does("defrost")
        time.sleep(1)
        print("      front defrost:", car.poll(), flush=True)
        shot("6-defrost.png")
        car_does("defrost")

        inner = subprocess.run(["pgrep", "-f", f"virtual-sf.sh {RUN}/tmp/climate.link"],
                               capture_output=True, text=True).stdout.split()
        os.kill(int(inner[0]), signal.SIGUSR1)
        expect("SensorFramework stopped: climate unavailable", car, avail="0")
        os.kill(int(inner[0]), signal.SIGUSR2)
        expect("SensorFramework started again: the climate comes back", car, avail="1", timeout=60)
        time.sleep(4)
        car_does("temp_l=11 temp_r=11 fan=4 ac=1 dir=3")
        expect("state known after the restart", car, temp_l="21.0", fan="3")
        touch(L_UP)
        expect("the buttons still work", car, temp_l="21.5")
        shot("7-end.png")
    finally:
        if p.poll() is None:
            bench("quit")
            try:
                p.wait(60)
            except subprocess.TimeoutExpired:
                p.terminate()
    # bench.py stops its daemon with SIGKILL: the programs that daemon had started are stopped here
    for name in ("climd.pid", "sf.pid", "bsi.pid"):
        try:
            os.kill(int((CLIMATE / name).read_text()), signal.SIGTERM)
        except (OSError, ValueError):
            pass
    print("bench: exit code", p.returncode, "| last line of the library:", (library().splitlines() or ["none"])[-1])
    service = "".join(f.read_text(errors="replace") for f in (RUN / "service.log.1", RUN / "service.log") if f.exists())
    if "BENCH CRASH" in service or p.returncode:
        fails.append("Android Auto service")
    held = [l for l in (CLIMATE / "bsi.log").read_text().splitlines() if re.search(r"364", l)]
    # a value that was left must not come back within a second unless it was asked for
    back = [(k, a[k], b[k]) for k in ("temp_l", "temp_r", "fan", "ac", "dir")
            for i, (t0, a) in enumerate(car.states) for j, (t1, b) in enumerate(car.states[i + 1:i + 4], i + 1)
            for t2, c in car.states[j + 1:j + 4] if a[k] == c[k] != b[k] and t2 - t0 < 0.7]
    print("states read:", len(car.states), "| values going back:", back or "none")
    if back:
        fails.append("stale state")
    print("0x364 frames seen:", len(held), "| the last one:", held[-1] if held else "none")
    print("\nALL GOOD" if not fails else f"\n{len(fails)} FAILURE(S): " + ", ".join(fails))
    return bool(fails)


sys.exit(main())
