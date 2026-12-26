#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Live demonstration: the NAC's screen during Android Auto, the simulated car and its CAN frames.

    ../data/venv-ui/bin/python demo.py                starts it all and opens the window; closing it stops it all
    ../data/venv-ui/bin/python demo.py --photo F.png  no window: plays a few presses and saves a picture

It needs the 50_AA_Climate feature in $NAC_FEATURES (it is not part of this repository) and the virtual phone.

The picture comes from the virtual phone through the NAC's real Android Auto stack; a click goes back through it as a
touch on the NAC's screen. The bottom of the window is our simulation, not a Peugeot interface.
"""
import argparse
import os
import re
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUN = HERE / "run" / "demo"
CLIMATE = RUN / "tmp/climate"
TOP = 180                                   # the NAC shows the middle 720 lines of the 1080

ap = argparse.ArgumentParser()
ap.add_argument("--photo")
opts = ap.parse_args()
if opts.photo:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"

import av  # noqa: E402
from PySide6.QtCore import QPoint, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen  # noqa: E402
from PySide6.QtWidgets import (QApplication, QGridLayout, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,  # noqa: E402
                               QVBoxLayout, QWidget)

BUTTONS = {253: "driver temperature +", 254: "driver temperature −", 255: "passenger temperature +",
           256: "passenger temperature −", 257: "fan +", 258: "fan −", 259: "air to the feet",
           260: "air to the face", 261: "air to the windscreen", 262: "recirculation", 265: "A/C", 266: "Auto",
           270: "A/C MAX", 278: "off"}
STYLE = """
QWidget { background: #15181d; color: #dfe3ea; font-size: 13px; }
QPushButton { background: #262b34; border: 1px solid #3a414d; border-radius: 6px; padding: 7px 10px; }
QPushButton:hover { background: #323946; } QPushButton:pressed { background: #45506180; }
QPlainTextEdit { background: #0c0e11; border: 1px solid #2a2f38; font-family: monospace; font-size: 12px; color: #9fd8a4; }
QLabel#title { color: #8b95a5; font-size: 12px; } QLabel#value { font-size: 26px; }
"""


class Screen(QWidget):
    """The NAC's screen: 1920 x 720."""

    def __init__(self):
        super().__init__()
        self.setMinimumSize(960, 360)
        self.image, self.text, self.press, self.mark = None, "Starting the virtual NAC…", None, None
        self.codec, self.file = None, None

    def poll(self):
        path = RUN / "live.h264"
        if self.file is None:
            if not path.exists():
                return
            self.file, self.buf = open(path, "rb"), b""
            self.codec = av.CodecContext.create("h264", "r")
            self.codec.flags |= av.codec.context.Flags.low_delay
            self.codec.thread_count = 1             # several threads would hold pictures back
        try:                                        # bench.py replaces the file once it is too big
            moved = os.stat(path).st_ino != os.fstat(self.file.fileno()).st_ino
        except FileNotFoundError:
            moved = False
        data = self.file.read()                     # read after the stat: the end of the old one first
        if moved and not data:
            self.file.close()                       # the decoder stays: what follows is decoded with its pictures
            self.file = open(path, "rb")
            data = self.file.read()
        self.buf += data
        frame = None
        while len(self.buf) >= 4 and len(self.buf) >= 4 + (n := int.from_bytes(self.buf[:4], "little")):
            unit, self.buf = self.buf[4:4 + n], self.buf[4 + n:]
            try:
                for frame in self.codec.decode(av.Packet(unit)):
                    pass
            except av.FFmpegError:
                pass
        if frame is not None:
            a = frame.to_ndarray(format="rgb24")
            self.image = QImage(a.data, a.shape[1], a.shape[0], a.strides[0], QImage.Format_RGB888).copy(0, TOP, 1920, 720)
            self.update()

    def area(self):
        w = min(self.width(), self.height() * 1920 // 720)
        h = w * 720 // 1920
        return (self.width() - w) // 2, (self.height() - h) // 2, w, h

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        x, y, w, h = self.area()
        p.fillRect(x, y, w, h, QColor("black"))
        if self.image:
            p.drawImage(self.area_rect(), self.image)
        else:
            p.setPen(QColor("#8b95a5"))
            p.setFont(QFont("", 15))
            p.drawText(self.area_rect(), Qt.AlignCenter, self.text)
        if self.mark and time.time() - self.mark[1] < 0.35:
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(QPen(QColor(90, 170, 255, 220), 3))
            p.drawEllipse(self.mark[0], 18, 18)
            QTimer.singleShot(380, self.update)

    def area_rect(self):
        from PySide6.QtCore import QRect
        return QRect(*self.area())

    def to_nac(self, pos):
        x, y, w, h = self.area()
        return (min(1919, max(0, (pos.x() - x) * 1920 // w)), min(719, max(0, (pos.y() - y) * 720 // h)) + TOP)

    def mousePressEvent(self, e):
        self.press = e.position().toPoint()

    def mouseReleaseEvent(self, e):
        if self.press is None or not self.image:
            return
        end = e.position().toPoint()
        a, b = self.to_nac(self.press), self.to_nac(end)
        moved = (end - self.press).manhattanLength() > 12
        with open(RUN / "tmp/bench-touch", "a") as f:
            f.write(f"swipe {a[0]} {a[1]} {b[0]} {b[1]}\n" if moved else f"tap {b[0]} {b[1]}\n")
        self.mark, self.press = (end, time.time()), None
        self.update()


class Demo(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Virtual NAC: Android Auto and the climate of the 508 (simulated car)")
        self.setStyleSheet(STYLE)
        self.car, self.car_buf, self.log, self.done = None, b"", None, False
        self.screen = Screen()
        self.values = {}
        root = QVBoxLayout(self)
        root.addWidget(self.title("The NAC's screen during Android Auto, drawn by its real programs. Click = touch."))
        root.addWidget(self.screen, 1)
        low = QHBoxLayout()
        root.addLayout(low)
        left = QVBoxLayout()
        low.addLayout(left, 3)
        left.addWidget(self.title("Simulated car: its state, read by the daemon on the NAC's real bus"))
        grid = QGridLayout()
        left.addLayout(grid)
        for i, (key, name) in enumerate((("temp_l", "Driver"), ("temp_r", "Passenger"), ("fan", "Fan"),
                                         ("dir", "Air"), ("ac", "A/C"), ("auto", "Auto"))):
            grid.addWidget(self.title(name), 0, i)
            self.values[key] = QLabel("–", objectName="value")
            grid.addWidget(self.values[key], 1, i)
        left.addWidget(self.title("Act in the car, as with its own keys"))
        keys = QHBoxLayout()
        left.addLayout(keys)
        for name, what in (("Temperature −", "temp-"), ("Temperature +", "temp+"), ("Fan −", "fan-"), ("Fan +", "fan+"),
                           ("Auto", "auto"), ("Front defrost", "defrost"), ("A/C MAX", "acmax"),
                           ("Climate off", "off")):
            b = QPushButton(name)
            b.clicked.connect(lambda _=False, w=what: self.key(w))
            keys.addWidget(b)
        left.addStretch(1)
        right = QVBoxLayout()
        low.addLayout(right, 2)
        right.addWidget(self.title("Climate CAN frames between the NAC and the simulated car"))
        self.frames = QPlainTextEdit(readOnly=True, maximumBlockCount=400)
        self.frames.setFixedHeight(170)
        right.addWidget(self.frames)
        self.resize(1360, 760)
        # leftovers of the previous session: the window would follow them and the picture would stay frozen
        for old in (RUN / "live.h264", CLIMATE / "bsi.log", CLIMATE / "climate.sock"):
            old.unlink(missing_ok=True)
        (HERE / "run").mkdir(exist_ok=True)
        self.bench = subprocess.Popen(
            [str(HERE / "bench.py"), "--climate", "--list", "06+02", "--label", "demo", "--interactive", "--live",
             "--climd", str(HERE / "climd-chain.sh")],
            stdout=open(HERE / "run" / "demo-console.log", "w"), stderr=subprocess.STDOUT, start_new_session=True)
        self.started = time.time()
        self.timer = QTimer(self, interval=33, timeout=self.poll)
        self.timer.start()

    @staticmethod
    def title(text):
        return QLabel(text, objectName="title")

    def key(self, what):
        s = self.state if self.car else None
        if not s:
            return
        words = []
        if what.startswith("temp"):
            step = 1 if what == "temp+" else -1
            words = [f"{k}={min(22, max(0, self.code(s[k]) + step))}" for k in ("temp_l", "temp_r")]
        elif what.startswith("fan"):
            level = int(s["fan"]) or 3
            words = [f"fan={min(8, max(1, level + (1 if what == 'fan+' else -1))) + 1}"]
        else:
            words = [what]
        with open(CLIMATE / "control", "w") as f:
            f.write("".join(w + "\n" for w in words))

    @staticmethod
    def code(t):
        """Displayed temperature -> code of the car (centre 21 °C)."""
        offsets = [-75, -70, -60, -50, -40, -30, -25, -20, -15, -10, -5, 0, 5, 10, 15, 20, 25, 30, 40, 50, 60, 70, 75]
        if t in ("lo", "hi"):
            return 0 if t == "lo" else 22
        return offsets.index(round(float(t) * 10) - 210)

    def poll(self):
        self.screen.poll()
        if self.bench.poll() is not None and not self.done:
            self.screen.image, self.screen.text = None, "The virtual NAC has stopped: see run/demo-console.log"
            self.screen.update()
            return
        if self.car is None and (CLIMATE / "climate.sock").exists() and (CLIMATE / "climate.sock").stat().st_mtime > self.started:
            try:
                self.car = socket.socket(socket.AF_UNIX)
                self.car.connect(str(CLIMATE / "climate.sock"))
                self.car.setblocking(False)
                self.state = {}
            except OSError:
                self.car = None
        if self.car:
            try:
                while data := self.car.recv(4096):
                    self.car_buf += data
            except BlockingIOError:
                pass
            except OSError:
                self.car = None
            *lines, self.car_buf = self.car_buf.split(b"\n")
            for line in lines:
                if line.startswith(b"state "):
                    self.state = dict(w.split("=") for w in line.decode().split()[1:])
                    self.show_state()
        if self.log is None and (CLIMATE / "bsi.log").exists() and (CLIMATE / "bsi.log").stat().st_mtime > self.started:
            self.log = open(CLIMATE / "bsi.log")
        if self.log:
            for line in self.log.read().splitlines():
                t, _, what = line.partition(" ")
                clock = time.strftime("%H:%M:%S")
                if m := re.match(r"tx 0x364 (\w+)", what):
                    self.frame = m[1]
                elif m := re.match(r"(press|release) (\d+)", what):
                    action = "press   " if m[1] == "press" else "release "
                    self.frames.appendPlainText(f"{clock}  NAC → car  364  {self.frame}  "
                                                f"{action}{BUTTONS.get(int(m[2]), m[2])}")
                elif what.startswith("command"):
                    self.frames.appendPlainText(f"{clock}  key of the car: {what[8:]}")

    def show_state(self):
        s = self.state
        on = s["avail"] == "1"
        degrees = lambda t: t.upper() if t in ("lo", "hi") else t + "°"
        d = int(s["dir"])
        where = " + ".join(n for b, n in ((1, "face"), (2, "feet"), (4, "windscreen")) if d & b) or "auto"
        text = {"temp_l": degrees(s["temp_l"]), "temp_r": degrees(s["temp_r"]), "dir": where,
                "fan": "off" if not on else "auto" if s["fan"] == "0" else s["fan"],
                "ac": "yes" if s["ac"] == "1" else "no", "auto": "yes" if s["auto"] == "1" else "no"}
        for k, v in text.items():
            self.values[k].setText(v)

    def closeEvent(self, e):
        self.done = True
        self.timer.stop()
        self.hide()
        if self.bench.poll() is None:
            try:
                fd = os.open(RUN / "ctl", os.O_WRONLY | os.O_NONBLOCK)
                os.write(fd, b"quit\n")
                os.close(fd)
                self.bench.wait(60)
            except (OSError, subprocess.TimeoutExpired):
                os.killpg(self.bench.pid, signal.SIGTERM)
        for name in ("climd.pid", "sf.pid", "bsi.pid"):
            try:
                os.kill(int((CLIMATE / name).read_text()), signal.SIGTERM)
            except (OSError, ValueError):
                pass
        e.accept()


app = QApplication(sys.argv[:1])
signal.signal(signal.SIGINT, lambda *_: win.close())
signal.signal(signal.SIGTERM, lambda *_: win.close())
win = Demo()
win.show()
if opts.photo:
    def click(x, y):
        s = win.screen
        x0, y0, w, h = s.area()
        s.press = QPoint(x0 + x * w // 1920, y0 + (y - TOP) * h // 720)

        class E:
            def position(self):
                from PySide6.QtCore import QPointF
                return QPointF(s.press)
        s.mouseReleaseEvent(E())

    def wait_picture():
        if win.screen.image is None or not win.car or not getattr(win, "state", None):
            if time.time() - win.started > 120:
                win.close()
                app.exit(1)
            else:
                QTimer.singleShot(500, wait_picture)
            return
        steps = [(9000, lambda: click(60, 257)), (2500, lambda: click(1860, 553)), (2500, lambda: click(60, 544)),
                 (2500, lambda: win.key("temp+")), (4000, lambda: win.grab().save(opts.photo)), (300, win.close)]
        at = 0
        for delay, what in steps:
            at += delay
            QTimer.singleShot(at, what)
    wait_picture()
sys.exit(app.exec())
