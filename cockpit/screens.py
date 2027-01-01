# SPDX-License-Identifier: GPL-3.0-or-later
"""The machines whose screen the cockpit shows, and their life cycle (without blocking the interface).

NacFactory : the factory HMI programs under qemu-arm (../hmi), ready in a few seconds.
NacSystem  : the whole NAC under qemu-system-arm (../system), slow and experimental, picture and touch over VNC.
AaBench    : only the NAC's Android Auto service under qemu-arm with the virtual phone (../android-auto).
These are separate machines (neither NAC runs Android Auto) that share the cockpit's car.
The bench's video (NAC screen, and cluster map meant for the CIROCCO by feature 06) is decoded in separate
threads.
"""
import mmap
import os
import re
import shutil
import signal
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QPainter
from PySide6.QtNetwork import QLocalSocket

HERE = Path(__file__).resolve().parent
EMU = HERE.parent
SYSTEM_DIR = EMU / "system"
HMI_DIR = EMU / "hmi"
BENCH_DIR = EMU / "android-auto"
MODS_ROOTFS = EMU / "data/rootfs-mods"
# the climate library and its daemon (feature 50_AA_Climate), if they are there
CLIMATE_LIB = Path(os.environ.get("NAC_FEATURES", EMU / "features")) / "50_AA_Climate/bin/libnacu50clim.so"
ADB = shutil.which("adb") or os.path.join(os.environ.get("ANDROID_HOME", os.path.expanduser("~/Android/Sdk")),
                                          "platform-tools/adb")
SERIAL = os.environ.get("BENCH_SERIAL", "emulator-5580")
WIDTH, HEIGHT = 1920, 720
MAP_CROP = (0, 80, 800, 396)          # part of the 800x480 picture feature 06 shows when its config names none
sys.path.insert(0, str(BENCH_DIR))


def processes():
    """[(pid, [arguments])] of every readable process."""
    out = []
    for p in Path("/proc").iterdir():
        if p.name.isdigit():
            try:
                out.append((int(p.name), (p / "cmdline").read_bytes().decode(errors="replace").split("\0")))
            except OSError:
                pass
    return out


def tail(path, lines=6):
    try:
        with open(path, "rb") as f:
            f.seek(max(0, os.fstat(f.fileno()).st_size - 4000))
            return "\n".join(f.read().decode(errors="replace").splitlines()[-lines:])
    except OSError:
        return ""


class Follower:
    """Follows a growing file, and reopens it when the path names another file or the file was truncated.

    Without this the deleted file of the previous session is read for ever. A file replaced by renaming is
    first read to the end: bench.py replaces a live.h264 grown too big this way, losing nothing of the stream.
    """

    def __init__(self, path, last=None):
        self.path, self.last, self.file = Path(path), last, None      # last: bytes taken back on opening

    def read(self):
        """(new bytes, True if another file has just been opened)."""
        try:
            stat = self.path.stat()
            if self.file is not None and os.fstat(self.file.fileno()).st_ino != stat.st_ino:
                rest = self.file.read()            # read after the stat: nothing more will arrive in the old one
                if rest:
                    return rest, False
                self.close()
            fresh = self.file is None or stat.st_size < self.file.tell()
            if fresh:
                self.close()
                self.file = open(self.path, "rb")
                if self.last and stat.st_size > self.last:
                    self.file.seek(stat.st_size - self.last)
            if self.last and stat.st_size - self.file.tell() > self.last:       # a view that was not looked at
                self.file.seek(stat.st_size - self.last)
            return self.file.read(), fresh
        except FileNotFoundError:
            self.close()
            return b"", False

    def close(self):
        if self.file:
            self.file.close()
            self.file = None


def inode(path):
    try:
        return os.stat(path).st_ino
    except FileNotFoundError:
        return None


def spawn(args, log, env=None):
    """In its own group, and told (SIGTERM) if the cockpit dies."""
    with open(log, "w") as out:
        return subprocess.Popen(["setpriv", "--pdeathsig", "TERM", "--", *map(str, args)], stdin=subprocess.DEVNULL,
                                stdout=out, stderr=subprocess.STDOUT, start_new_session=True,
                                env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", **(env or {})})


def kill_group(proc, wait):
    try:
        os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(wait)
    except ProcessLookupError:
        pass
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(proc.pid, signal.SIGKILL)      # what is left of the group
    except ProcessLookupError:
        pass
    proc.wait()


def sweep(run):
    """Ends what still names the run directory (programs gone into their own session)."""
    for pid, args in processes():
        if pid != os.getpid() and any(f"{run}/" in a for a in args):
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass


class Vnc(QObject):
    """Minimal RFB 3.8 client (raw picture, pointer) on a unix socket."""
    image = Signal(QImage)

    def __init__(self, path, parent=None):
        super().__init__(parent)
        self.path, self.buf, self.ready, self.picture = os.path.abspath(path), bytearray(), False, None
        self.inode, self.answered = inode(path), time.monotonic()
        # a still screen sends nothing: one pixel is asked again to know whether the source answers (the whole
        # picture, 5.5 MB every 2 s, served only that)
        QTimer(self, interval=2000, timeout=self._probe).start()
        self.sock = QLocalSocket(self)
        self.sock.readyRead.connect(self._read)
        self.sock.disconnected.connect(self._gone)
        self.parser = self._protocol()
        self.need = next(self.parser)
        self.sock.connectToServer(self.path)

    def connected(self):
        return self.sock.state() != QLocalSocket.UnconnectedState

    def close(self):
        self.sock.abort()

    def pointer(self, x, y, down):
        """x, y in pixels of the NAC screen, scaled to the size of the picture received (small while booting)."""
        if self.ready:
            x, y = x * self.picture.width() // WIDTH, y * self.picture.height() // HEIGHT
            self.sock.write(struct.pack(">BBHH", 5, down, x, y))

    def _gone(self):
        self.ready = False

    def _read(self):
        self.buf += bytes(self.sock.readAll())
        pos = 0
        while len(self.buf) - pos >= self.need:
            chunk = bytes(self.buf[pos:pos + self.need])
            pos += self.need
            try:
                self.need = self.parser.send(chunk)
            except (StopIteration, ValueError) as e:
                self.sock.abort()
                print(f"VNC : {e}")
                return
        del self.buf[:pos]

    def _request(self, incremental=True):
        if self.ready and self.picture is not None:
            self.sock.write(struct.pack(">BBHHHH", 3, incremental, 0, 0, self.picture.width(), self.picture.height()))

    def _probe(self):
        if self.ready:
            self.sock.write(struct.pack(">BBHHHH", 3, 0, 0, 0, 1, 1))

    def _protocol(self):
        version = yield 12
        if not version.startswith(b"RFB "):
            raise ValueError("not a VNC server")
        self.sock.write(b"RFB 003.008\n")
        count = (yield 1)[0]
        if 1 not in (yield count):
            raise ValueError("the VNC server asks for a password")
        self.sock.write(b"\x01")
        if (yield 4) != bytes(4):
            raise ValueError("VNC connection refused")
        self.sock.write(b"\x01")                     # shared
        init = yield 24
        width, height = struct.unpack(">HH", init[:4])
        if length := struct.unpack(">I", init[20:])[0]:
            yield length
        # 32-bit BGRX (QImage.Format_RGB32), then encodings: raw and desktop size change
        self.sock.write(struct.pack(">B3xBBBBHHHBBB3x", 0, 32, 24, 0, 1, 255, 255, 255, 16, 8, 0))
        self.sock.write(struct.pack(">BxHii", 2, 2, 0, -223))
        self.picture = QImage(width, height, QImage.Format_RGB32)
        self.picture.fill(0)
        self.ready = True
        self._request(False)
        while True:
            kind = (yield 1)[0]
            if kind == 0:
                rects = struct.unpack(">xH", (yield 3))[0]
                for _ in range(rects):
                    x, y, w, h, encoding = struct.unpack(">HHHHi", (yield 12))
                    if encoding == -223:
                        self.picture = QImage(w, h, QImage.Format_RGB32)
                        self.picture.fill(0)
                    elif encoding == 0 and w and h:
                        pixels = yield w * h * 4
                        painter = QPainter(self.picture)
                        painter.setCompositionMode(QPainter.CompositionMode_Source)
                        painter.drawImage(x, y, QImage(pixels, w, h, w * 4, QImage.Format_RGB32))
                        painter.end()
                    elif encoding != 0:
                        raise ValueError(f"VNC encoding {encoding} not asked for")
                self.answered = time.monotonic()
                self.image.emit(self.picture)
                QTimer.singleShot(40, self._request)     # 25 pictures a second at most
            elif kind == 1:
                count = struct.unpack(">xxxH", (yield 5))[0]
                yield count * 6
            elif kind == 3:
                if length := struct.unpack(">3xI", (yield 7))[0]:
                    yield length
            elif kind != 2:
                raise ValueError(f"unknown VNC message {kind}")


class Lines(QObject):
    """Writes lines into a unix socket that may not exist yet, or may be created again."""

    def __init__(self, path, parent=None):
        super().__init__(parent)
        self.path, self.inode = str(path), None
        self.sock = QLocalSocket(self)
        self.sock.readyRead.connect(self.sock.readAll)      # what the server publishes is not read here

    def ready(self):
        found = inode(self.path)
        if found != self.inode or self.sock.state() == QLocalSocket.UnconnectedState:
            self.sock.abort()
            self.inode = found
            if found:
                self.sock.connectToServer(os.path.abspath(self.path))
                self.sock.waitForConnected(100)
        return self.sock.state() == QLocalSocket.ConnectedState

    def send(self, line):
        self.sock.write(line.encode() + b"\n")

    def close(self):
        self.sock.abort()
        self.inode = None


class NacFactory(QObject):
    """The factory screens. States: stopped, starting (no application page yet), running, error."""
    image = Signal(QImage)
    changed = Signal()
    HEADER = struct.Struct("<4s5I")

    def __init__(self, bus, run, log, command=None, parent=None):
        super().__init__(parent)
        self.bus, self.run, self.log = bus, Path(run), Path(log)
        self.command = command or ["/usr/bin/python3", HMI_DIR / "factory.py", "--run-dir", self.run]
        self.proc, self.map, self.picture = None, None, None
        self.ctl = Lines(self.run / "screen/ctl", self)
        self.keysock = Lines(self.run / "keys.sock", self)
        self.state, self.message, self.started, self.seq, self.mapped = "stopped", "stopped", 0.0, None, None
        # as often as the compositor draws (FRAME_MS in ../hmi/src/screend.c); a picture is copied only when it is new
        self.timer = QTimer(self, interval=16, timeout=self.poll)

    def _set(self, state, message):
        if (state, message) != (self.state, self.message):
            self.state, self.message = state, message
            self.changed.emit()

    def running(self):
        return self.proc is not None and self.proc.poll() is None

    def start(self):
        if self.proc is not None:
            return
        for name in ("ready", "screen/frame", "screen/ctl", "keys.sock"):
            (self.run / name).unlink(missing_ok=True)          # nothing from the previous session
        self.log.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.proc = spawn(self.command, self.log,
                              {"NAC_BSI": str(HERE / "relay.py"), "COCKPIT_VUC": str(self.bus.socket_path)})
        except OSError as e:
            self._set("error", f"cannot start the factory screens: {e}")
            return
        self.started = time.monotonic()
        self.timer.start()
        self._set("starting", "starting")

    def elapsed(self):
        return int(time.monotonic() - self.started)

    def poll(self):
        code = self.proc.poll()
        if code is not None:
            why = tail(self.log, 4)
            self._release()
            self._set("error", f"the factory screens stopped (code {code}): {why or 'see Logs'}")
            return
        self._read_frame()
        if (self.run / "ready").exists():
            self._set("running", "ready")
        else:
            self._set("starting", f"starting, {self.elapsed()} s")

    def _read_frame(self):
        """screen/frame: header '<4s5I' then the BGRA picture; seq is odd while the compositor writes."""
        found = inode(self.run / "screen/frame")
        if found is None:
            return
        if self.map is None or self.mapped != found:
            try:
                with open(self.run / "screen/frame", "rb") as f:
                    new = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
            except (OSError, ValueError):                      # not sized yet
                return
            self.map, self.mapped, self.seq = new, found, None
        magic, width, height, seq, shown, _ = self.HEADER.unpack_from(self.map)
        if magic != b"NACF" or seq & 1 or seq == self.seq or not shown:
            return
        size = width * height * 4
        pixels = self.map[self.HEADER.size:self.HEADER.size + size]
        if len(pixels) != size or self.HEADER.unpack_from(self.map)[3] != seq:
            return                                             # rewritten during the copy: next time round
        self.seq = seq
        self.picture = QImage(pixels, width, height, width * 4, QImage.Format_RGB32).copy()
        self.image.emit(self.picture)

    def pointer(self, x, y, down):
        if self.proc and self.ctl.ready():
            self.ctl.send(f"{'move' if down and self.down else 'down' if down else 'up'}"
                          + (f" {x} {y}" if down else ""))
            self.down = bool(down)

    down = False

    def keys(self):
        """(function that sends a key line, or None; reason)."""
        if not self.running():
            return None, "the factory screens are not started"
        if self.state != "running" or not self.keysock.ready():
            return None, "the factory screens are starting"
        return self._key, ""

    # piano key codes (keys.py) -> names that keys.sock knows; this path is the one that was tried
    NAMES = ("climate", "nav", "car", "media", "apps", "config", "phone")

    def _key(self, line):
        """A piano key line "vuckey 0501ccvv" becomes "key NAME down|up"; the rest passes as is."""
        word, _, data = line.partition(" ")
        data = bytes.fromhex(data)
        if word == "vuckey" and data[:2] == b"\x05\x01" and data[2] < len(self.NAMES):
            # press; short, long, very long released. What leaves during the press, factory.py times itself
            way = {0x00: "down", 0x05: "up", 0x06: "up", 0x09: "up"}.get(data[3])
            if way:
                self.keysock.send(f"key {self.NAMES[data[2]]} {way}")
        else:
            self.keysock.send(line)

    def stale(self):
        return None                                            # the picture only changes when the page does

    def _release(self):
        self.timer.stop()
        self.ctl.close()
        self.keysock.close()
        self.map = self.picture = None
        if self.proc:
            kill_group(self.proc, 25)                          # factory.py stops its programs one by one
            self.proc = None
            sweep(self.run)

    def stop(self):
        self._release()
        self._set("stopped", "stopped")


class NacSystem(QObject):
    """States: stopped, starting (no picture yet), running, error."""
    image = Signal(QImage)
    changed = Signal()

    def __init__(self, bus, run, command=None, parent=None):
        super().__init__(parent)
        self.bus, self.run = bus, Path(run)
        self.command = command or [SYSTEM_DIR / "virtual-nac.sh", "--headless", "--run-dir", self.run]
        self.mods = False                         # the data/rootfs-mods system (nac_unchained), not the dump
        self.coding = None                        # NAME=HEX file of the Coding page, if it exists
        self.proc, self.vnc, self.keysock, self.picture = None, None, None, None
        self.state, self.message, self.started = "stopped", "stopped", 0.0
        self.vuckey = False                       # system/car.py passes keys on: read at start
        self.timer = QTimer(self, interval=250, timeout=self.poll)

    def _set(self, state, message):
        if (state, message) != (self.state, self.message):
            self.state, self.message = state, message
            self.changed.emit()

    def running(self):
        return self.proc is not None and self.proc.poll() is None

    def start(self):
        if self.running():
            return
        self.run.mkdir(parents=True, exist_ok=True)
        for name in ("vnc.sock", "can.sock", "ready", "serial.log", "car.log", "car.err"):
            (self.run / name).unlink(missing_ok=True)          # nothing from the previous session
        self.vuckey = b"vuckey" in (SYSTEM_DIR / "car.py").read_bytes()
        try:
            coding = self.coding and self.coding.exists() and self.coding.stat().st_size
            self.proc = spawn([*self.command, *(["--mods"] if self.mods else []),
                               *(["--coding", self.coding] if coding else [])], self.run / "nac.log",
                              {"NAC_BSI": str(HERE / "relay.py"), "COCKPIT_VUC": str(self.bus.socket_path)})
        except OSError as e:
            self._set("error", f"cannot start the NAC: {e}")
            return
        self.started = time.monotonic()
        self.timer.start()
        self._set("starting", "starting (6 to 9 minutes)")

    def poll(self):
        code = self.proc.poll()
        if code is not None:
            why = tail(self.run / "nac.log", 4) or tail(self.run / "car.err", 4)
            self._release()
            self._set("error", f"the whole system stopped (code {code}): {why or 'see Logs'}")
            return
        found = inode(self.run / "vnc.sock")
        if found and (self.vnc is None or not self.vnc.connected() or self.vnc.inode != found):
            if self.vnc:
                self.vnc.close()
                self.vnc.deleteLater()
            self.vnc = Vnc(self.run / "vnc.sock", self)
            self.vnc.image.connect(self._image)
        elapsed = int(time.monotonic() - self.started)
        if (self.run / "ready").exists():          # the HMI has drawn its panels and answers to touch
            self._set("running", "ready (applications may still show LOADING)")
        else:
            self._set("running" if self.picture is not None else "starting",
                      f"starting, {elapsed // 60} min {elapsed % 60:02d} s (6 to 9 minutes)")

    def _image(self, picture):
        self.picture = picture
        self.image.emit(picture)

    def keys(self):
        """(function that sends a key line, or None; reason)."""
        if not self.running():
            return None, "the whole system is not started"
        if not self.vuckey:
            return None, "system/car.py does not pass keys on (\"vuckey\" line)"
        if self.keysock is None:
            self.keysock = Lines(self.run / "can.sock", self)
        return (self.keysock.send, "") if self.keysock.ready() else (None, "the whole system is starting")

    def boot(self):
        """(estimated fraction, seconds elapsed, last console line) until RUN/ready; else None.

        The fraction is only the time elapsed over the usual 5 minutes.
        """
        if not self.running() or (self.run / "ready").exists():
            return None
        elapsed = time.monotonic() - self.started
        lines = [x.strip() for x in tail(self.run / "serial.log", 3).splitlines() if x.strip()]
        return min(.99, elapsed / 300), int(elapsed), lines[-1] if lines else ""

    def stale(self):
        """Seconds since the screen last answered, when it no longer does; else None."""
        if self.picture is None or self.vnc is None:
            return None
        age = time.monotonic() - self.vnc.answered
        return int(age) if age >= 6 else None

    def pointer(self, x, y, down):
        if self.vnc:
            self.vnc.pointer(x, y, down)

    def _release(self):
        self.timer.stop()
        if self.vnc:
            self.vnc.close()
            self.vnc.deleteLater()
        if self.keysock:
            self.keysock.close()
        self.vnc = self.picture = None
        if self.proc:
            kill_group(self.proc, 8)
            self.proc = None

    def stop(self):
        if self.proc:
            self._release()
        self._set("stopped", "stopped")


def h264():
    import av
    codec = av.CodecContext.create("h264", "r")
    codec.flags |= av.codec.context.Flags.low_delay
    codec.thread_count = 1                        # several threads would hold pictures back
    return codec


def decode(codec, unit):
    """Last picture (av.VideoFrame) of an access unit, or None."""
    import av
    frame = None
    try:
        for frame in codec.decode(av.Packet(unit)):
            pass
    except av.FFmpegError:
        pass
    return frame


def crop(frame, x, y, w, h):
    """Crop of a decoded picture, as a QImage that owns its bytes."""
    rgb = frame.reformat(format="rgb24")
    plane = rgb.planes[0]                         # lines are padded: line_size may exceed 3 x width
    return QImage(memoryview(plane), rgb.width, rgb.height, plane.line_size, QImage.Format_RGB888).copy(x, y, w, h)


def map_crop(rootfs):
    """The part of the phone's picture that feature 06, as installed in this system, shows on the full map: CROP_FULL
    of its config (nac_unchained 2.0) or SRC_FULL (1.6, and older configs that 2.0 keeps). Its other cut of 2.0, for
    the time of a route (CROP_FULL_ROUTE), is not followed."""
    try:
        config = (Path(rootfs) / "opt/nac-unchained/features/06-aa-cluster-map/config").read_text(errors="replace")
    except OSError:
        return MAP_CROP
    for name in ("CROP_FULL", "SRC_FULL"):
        lines = re.findall(rf"^{name}=(.*)$", config, re.M)
        if lines and (cut := re.match(r'"?(\d+),(\d+),(\d+),(\d+)\b', lines[-1])):
            return tuple(map(int, cut.groups()))
    return MAP_CROP


def phone_turns(text):
    """The link's command file for the cluster's navigation widget (/tmp/nacu06-turns of NAC UNCHAINED's feature
    06, written by libnacu06usb.so for its libnacu06nav.so) -> {word: value}; None for a file not written to its
    end. Words seen (firmware 44.07.33.32, feature 06 of nac_unchained 1.6): status (0 guidance, 1 widget off),
    calc, mapped, pict and dist (the plain instruction: pictogram, metres), dvis, dbar, dpict, ddist, dexit and
    dstreet (the detailed one; dvis 0 = shown, 1 = hidden), dest (metres), eta (hour minute), lanes."""
    lines = text.split("\n")
    if "send" not in lines:
        return None
    turns = {}
    for line in lines:
        word, _, rest = line.partition(" ")
        if word == "dstreet":
            turns[word] = rest
        elif word == "eta":
            numbers = rest.split()
            turns[word] = (int(numbers[0]), int(numbers[1])) if len(numbers) == 2 and rest != "none" else None
        elif word == "lanes":
            turns[word] = rest
        elif rest and rest.split()[0].lstrip("-").isdigit():
            turns[word] = int(rest.split()[0])
    return turns


class AaBench(QObject):
    """The virtual USB phone. States: absent, starting, connected, unplugging, error.

    `image`: NAC screen (1920x720). `map_image`: cluster picture, already cropped, or None. `turns`: the phone's
    manoeuvre as feature 06 hands it to the NAC's navigation (phone_turns), or None.
    """
    image = Signal(QImage)
    map_image = Signal(object)
    turns = Signal(object)
    changed = Signal()
    _screen = Signal()                            # from the decoding threads to the interface thread: see _offer
    _map = Signal()

    def __init__(self, bus, run=BENCH_DIR / "run/cockpit", command=None, preflight=None, parent=None):
        super().__init__(parent)
        self.bus, self.run = bus, Path(run)
        self.command = command or self._bench_command
        self.preflight = preflight or self._preflight
        self.log = HERE / "run" / "bench.log"
        self.proc, self.picture, self.map, self.climate, self.replug = None, None, None, CLIMATE_LIB.exists(), False
        self.state, self.message = "absent", "phone not plugged"
        self.timer = QTimer(self, interval=100, timeout=self.poll)
        self.deadline, self.produced = 0.0, 0.0
        self._turns_seen = None                   # (inode, time, size) of the turn file last read
        self.quit, self.threads = threading.Event(), []
        # a picture is 4 MB and the phone sends 30 a second: while the interface thread is busy (a stop waits up to
        # 25 s) only the latest one is kept, not a queue of them
        self._slot, self._latest, self._waiting = threading.Lock(), {}, set()
        self._screen.connect(lambda: self._take("screen", self._new_screen), Qt.QueuedConnection)
        self._map.connect(lambda: self._take("map", self._new_map), Qt.QueuedConnection)

    def _set(self, state, message):
        if (state, message) != (self.state, self.message):
            self.state, self.message = state, message
            self.changed.emit()

    def _bench_command(self, climate):
        extra = ["--climate", "--climd", HERE / "bench-chain.sh"] if climate else []
        return ["/usr/bin/python3", BENCH_DIR / "bench.py", "--list", "06+02", "--label", self.run.name,
                "--interactive", "--live", *extra]

    def _preflight(self):
        """Reason why it cannot be plugged, or None."""
        for pid, args in processes():
            if any(a == "bench.py" or a.endswith("/bench.py") for a in args[:3]):
                return (f"another Android Auto bench already runs (process {pid}): "
                        "there is only one virtual phone")
        try:
            out = subprocess.run([ADB, "-s", SERIAL, "get-state"], capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.TimeoutExpired) as e:
            return f"adb does not answer: {e}"
        if out.strip() != "device":
            return f"virtual phone absent ({SERIAL}): start the Android emulator (see docs/ANDROID-AUTO.md)"
        return None

    def running(self):
        return self.proc is not None and self.proc.poll() is None

    def plug(self, climate=None):
        if self.proc is not None:
            return
        if climate is not None:
            self.climate = climate
        if reason := self.preflight():
            self._set("error", reason)
            return
        self.log.parent.mkdir(parents=True, exist_ok=True)
        # bench.py only replaces its folder after starting: the old stream would be read in its place
        shutil.rmtree(self.run, ignore_errors=True)
        env = {"COCKPIT_VUC": str(self.bus.socket_path)}
        if MODS_ROOTFS.is_dir():                  # the system with nac_unchained (setup.sh --mods), unless chosen else
            env.update({k: str(MODS_ROOTFS) for k in ("NAC_ROOTFS", "ROOTFS") if k not in os.environ})
        try:
            self.proc = spawn(self.command(self.climate), self.log, env)
        except OSError as e:
            self._set("error", f"cannot start the bench: {e}")
            return
        self.quit = threading.Event()
        self.threads = [threading.Thread(target=f, args=(self.quit,), daemon=True)
                        for f in (self._read_screen, self._read_map)]
        for thread in self.threads:
            thread.start()
        self.timer.start()
        self._set("starting", "plugging: starting the bench (about 40 s)")

    # ------------------------------------------------------------------ decoding threads

    def _read_screen(self, quit):
        """live.h264 of the bench: [u32 length][access unit]; only the last picture is kept.

        The decoder stays the same when bench.py moves to a new file: the phone sends only one key frame per
        session, what follows decodes with the pictures it already holds."""
        live, codec, buf = Follower(self.run / "live.h264"), h264(), b""
        while not quit.wait(0.015):
            data, fresh = live.read()
            if fresh:
                buf = b""                         # a file starts with a whole unit
            buf += data
            last = None
            while len(buf) >= 4 and len(buf) >= 4 + (n := int.from_bytes(buf[:4], "little")):
                unit, buf = buf[4:4 + n], buf[4 + n:]
                last = decode(codec, unit) or last
            if last is not None:
                self._offer("screen", self._screen, crop(last, 0, max(0, (last.height - HEIGHT) // 2), WIDTH, HEIGHT))
        live.close()

    def _read_map(self, quit):
        """The video feature 06 means for the CIROCCO: listened to in place of its decoder (cluster_map.py)."""
        import cluster_map
        part = map_crop(os.environ.get("NAC_ROOTFS") or MODS_ROOTFS)
        tmp = self.run / "tmp"
        path, server = tmp / "nacu06-cluster.sock", None
        mine = None
        while not quit.is_set():
            if server is None or inode(path) != mine:
                if not tmp.is_dir():              # bench.py has not created its folder yet
                    quit.wait(0.2)
                    continue
                if server:
                    server.close()
                server = cluster_map.listen(str(tmp))
                server.settimeout(0.3)
                mine = inode(path)
            try:
                link = server.accept()[0]
            except TimeoutError:
                continue
            except OSError:
                server = None
                continue
            link.settimeout(0.3)
            codec = h264()
            while not quit.is_set():
                try:
                    unit = link.recv(1 << 21)
                except TimeoutError:
                    continue
                except OSError:
                    break
                if not unit:
                    break
                if (frame := decode(codec, unit)) is not None:
                    self._offer("map", self._map, crop(frame, *part))
            link.close()
            self._offer("map", self._map, None)
        if server:
            server.close()

    def _offer(self, key, signal, picture):
        """From a decoding thread: the picture replaces the one not yet taken; one signal per picture taken."""
        with self._slot:
            self._latest[key] = picture
            if key in self._waiting:
                return
            self._waiting.add(key)
        signal.emit()

    def _take(self, key, use):
        with self._slot:
            self._waiting.discard(key)
            picture = self._latest.pop(key, None)
        use(picture)

    def _new_screen(self, picture):
        if picture is None or self.proc is None or self.state == "unplugging":
            return
        self.picture, self.produced = picture, time.monotonic()
        self._set("connected", "Android Auto connected")
        self.image.emit(picture)

    def _new_map(self, picture):
        if self.proc is None and picture is not None:
            return
        self.map = picture
        self.map_image.emit(picture)

    # ------------------------------------------------------------------ life cycle

    def unplug(self):
        if self.proc is None or self.state == "unplugging":
            self.replug = False
            return
        self.deadline = time.monotonic() + 30
        try:
            fd = os.open(self.run / "ctl", os.O_WRONLY | os.O_NONBLOCK)
            try:
                os.write(fd, b"quit\n")
            finally:
                os.close(fd)
        except OSError:                           # the session is not there yet
            os.killpg(self.proc.pid, signal.SIGTERM)
        self._set("unplugging", "unplugging…")

    def relaunch(self):
        if self.proc is None:
            self.plug()
        else:
            self.unplug()
            self.replug = True

    def poll(self):
        code = self.proc.poll()
        if code is not None:
            asked = self.state == "unplugging"
            why = tail(self.log, 5)
            self._release()
            if asked:
                self._set("absent", "phone unplugged")
                if self.replug:
                    self.replug = False
                    self.plug()
            else:
                self._set("error", f"the bench stopped (code {code}): {why or 'see its log'}")
        elif self.state == "unplugging" and time.monotonic() > self.deadline:
            os.killpg(self.proc.pid, signal.SIGKILL)
        else:
            self._read_turns()

    def _read_turns(self):
        """On the NAC, libnacu06nav.so in the navigation program reads this file and puts the manoeuvre on the
        cluster's navigation widget; here there is no navigation program, the cockpit hands it to its cluster."""
        path = self.run / "tmp/nacu06-turns"
        try:
            st = path.stat()
            seen = (st.st_ino, st.st_mtime_ns, st.st_size)
            if seen == self._turns_seen:
                return
            turns = phone_turns(path.read_text(errors="replace"))
        except OSError:
            return
        if turns is not None:                     # else: being written, read at the next round
            self._turns_seen = seen
            self.turns.emit(turns)

    def stale(self):
        """Seconds without a picture from the phone (it sends them even on a still screen); else None."""
        if self.picture is None:
            return None
        age = time.monotonic() - self.produced
        return int(age) if age >= 4 else None

    def touch(self, x1, y1, x2, y2):
        """Tap or straight swipe, in pixels of the NAC screen (the bench does not follow a path)."""
        if self.state != "connected":
            return
        a, b = (x1, y1 + 180), (x2, y2 + 180)     # the NAC shows the middle 720 lines of the 1080
        with open(self.run / "tmp/bench-touch", "a") as f:
            f.write(f"tap {b[0]} {b[1]}\n" if a == b else f"swipe {a[0]} {a[1]} {b[0]} {b[1]}\n")

    def _release(self):
        self.timer.stop()
        self.quit.set()
        for thread in self.threads:
            thread.join(5)
        self.threads = []
        self.picture = None
        if self.map is not None:
            self.map = None
            self.map_image.emit(None)
        if self._turns_seen is not None:
            self._turns_seen = None
            self.turns.emit(None)
        if self.proc:
            kill_group(self.proc, 8)
            self.proc = None
        sweep(self.run)                           # virtual-sf.sh puts itself in its own session

    def stop(self):
        """Stop when the cockpit closes: waits for the end, cleanly first."""
        self.replug = False
        if self.proc is None:
            return
        self.unplug()
        try:
            self.proc.wait(20)
        except subprocess.TimeoutExpired:
            pass
        self._release()
        self._set("absent", "phone unplugged")
