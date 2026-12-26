# SPDX-License-Identifier: GPL-3.0-or-later
"""Android Auto music to the cluster: the real ExportController in the car of the factory screens.

../cluster-media/in_the_car.py runs in the namespaces of that car (its SensorFramework, its bus, its /tmp)
with ExportProtocol and the calls of MediaApp; the simulated cluster receives the LVDS pictures here and
acknowledges each one. The track is typed by hand: nothing comes from the phone.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal

import screens

MUSIC_DIR = screens.EMU / "cluster-media"
sys.dont_write_bytecode = True
sys.path.insert(0, str(MUSIC_DIR))
import lvds  # noqa: E402

TAGS = (lvds.COVER, lvds.TITLE, lvds.ALBUM, lvds.ARTIST, lvds.APP)


class NacMusic(QObject):
    """States: stopped, starting, running, error."""
    changed = Signal()
    lvds_object = Signal(int, bytes)             # an LVDS object (empty: cleared)
    frame_received = Signal(int)                 # session number of a picture received, to acknowledge
    source = Signal(object)                      # source code received by the cluster, or None

    def __init__(self, factory, parent=None):
        super().__init__(parent)
        self.factory = factory
        self.fix, self.track, self.proc, self.run = False, None, None, None
        self.state, self.message = "stopped", "ExportController starts with the first track"
        self.number, self.objects, self._rest, self._covers = None, {}, b"", 0
        self.timer = QTimer(self, interval=50, timeout=self.poll)

    def _set(self, state, message):
        self.state, self.message = state, message
        self.changed.emit()

    def set_feature(self, fix):
        """nac_unchained 1.6 (feature 10) or stock programs: they restart, then MediaApp says the track again."""
        if fix == self.fix:
            return
        self.fix = fix
        if self.proc:
            self._clear()
            self._send(f"feature {int(fix)}")
            self._send_track()
            self._set("starting", "ExportProtocol and ExportController restarting")

    def play(self, title, artist, album, cover=""):
        if cover and not Path(cover).is_file():
            self._set(self.state, f"cover not found: {cover}")
            return
        self.track = title, artist, album, cover
        if self.proc:
            self._send_track()
            self._set(self.state, self.message if self.state == "starting" else "track sent")
        else:
            self.start()

    def _send(self, line):
        try:
            self.proc.stdin.write(line.encode() + b"\n")
            self.proc.stdin.flush()
        except OSError:                          # poll() will say why it stopped
            pass

    def _send_track(self):
        if not self.track:
            return
        *texts, cover = self.track
        title, artist, album = (" ".join(t.split()) for t in texts)
        if cover:                                # the car has its own /tmp: a copy in RUN
            self._covers += 1                    # a path already sent would not be read again
            for old in self.run.glob("cover-*"):     # the copy of the track before: the car has read it
                old.unlink(missing_ok=True)
            copy = self.run / f"cover-{self._covers}{Path(cover).suffix}"
            try:
                shutil.copyfile(cover, copy)
            except OSError as e:
                self._set("error", f"cover unreadable: {e}")
                return
            cover = str(copy)
        self._send("\t".join(("track", title, album, artist, cover)))

    def start(self):
        if self.proc:
            return
        if self.factory.state != "running":
            self._set("error", "the factory screens must be running: ExportController is put in their car")
            return
        if not all((MUSIC_DIR / "build" / name).exists() for name in ("coding_shim.so", "fb2_shim.so", "mediaapp")):
            self._set("error", "run \"make -C ../cluster-media\" first")
            return
        try:
            car = (self.factory.run / "car/sf.pid").read_text().strip()
            self.run = self.factory.run / "music"
            shutil.rmtree(self.run, ignore_errors=True)
            (self.run / "log").mkdir(parents=True)
            enter = ["nsenter", "--preserve-credentials", "--user"]
            with open(self.run / "log/car.log", "wb") as log:
                self.proc = subprocess.Popen(
                    ["setpriv", "--pdeathsig", "TERM", "--", *enter, "--ipc", "-t", str(self.factory.proc.pid),
                     *enter, "--mount", "-t", car, "/usr/bin/python3", str(MUSIC_DIR / "in_the_car.py"),
                     str(self.run), str(self.factory.run / "car/sysbus")],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, start_new_session=True,
                    env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        except OSError as e:
            self._set("error", f"cannot start ExportController: {e}")
            return
        os.set_blocking(self.proc.stdout.fileno(), False)
        self._rest = b""
        self._send(f"feature {int(self.fix)}")
        self._send_track()
        self.timer.start()
        self._set("starting", "ExportProtocol and ExportController starting")

    def poll(self):
        if self.factory.state != "running":
            self.stop()
            return
        *lines, self._rest = (self._rest + (self.proc.stdout.read() or b"")).split(b"\n")
        for line in lines:
            word, _, value = line.decode(errors="replace").partition(" ")
            if word == "ready":
                self._set("running", "ExportController running")
        self._frames()
        code = self.proc.poll()
        if code is not None:
            why = screens.tail(self.run / "log/car.log", 4)
            self._release()
            self._set("error", f"ExportController stopped (code {code}): {why or 'see its logs'}")

    def _frames(self):
        try:
            names = sorted(n for n in os.listdir(self.run / "fb2") if n.isdigit())
        except FileNotFoundError:
            return
        for name in names:
            path = self.run / "fb2" / name
            data = path.read_bytes()
            path.unlink()
            objects = lvds.objects(data)
            if objects and lvds.source_code(data) != self.number:
                self.number = lvds.source_code(data)
                self.source.emit(self.number)
                self.changed.emit()
            for tag, value in objects.items():
                self.lvds_object.emit(tag, value)
            self.frame_received.emit(lvds.session(data))
            if objects and objects != self.objects:
                self.objects = objects
                self.changed.emit()

    def _clear(self):
        self.number, self.objects = None, {}
        self.source.emit(None)
        for tag in TAGS:
            self.lvds_object.emit(tag, b"")

    def _release(self):
        self.timer.stop()
        if self.proc:
            screens.kill_group(self.proc, 8)
            self.proc.stdin.close()
            self.proc.stdout.close()
            self.proc = None
        self._clear()

    def stop(self):
        if self.proc:
            self._release()
            self._set("stopped", "ExportController stopped")
