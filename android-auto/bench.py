#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""PC bench: the factory Android Auto service of the NAC (ARM, qemu-arm) against the real
Android Auto app of an emulator. See README.md."""
import argparse, collections, os, pathlib, re, shutil, signal, socket, struct, subprocess, sys, threading, time

import dbus

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "sensors"))
sys.path.insert(0, str(HERE.parent / "car"))
import frame                                       # frames of the sensor pipe
import models                                      # which car: --car

DATA = HERE.parent / "data"
# the system with nac_unchained when setup.sh --mods made it: its feature 02 is the transport to the phone
ROOT = pathlib.Path(os.environ.get("NAC_ROOTFS") or (DATA / "rootfs-mods" if (DATA / "rootfs-mods").is_dir() else DATA / "rootfs"))
ADB = shutil.which("adb") or os.path.join(os.environ.get("ANDROID_HOME", os.path.expanduser("~/Android/Sdk")), "platform-tools/adb")
SERIAL = os.environ.get("BENCH_SERIAL", "emulator-5580")
CLIMDIR = pathlib.Path(os.environ.get("NAC_FEATURES", HERE.parent / "features")) / "50_AA_Climate"
F02 = "/opt/nac-unchained/features/02-wireless-aa/libnacu02wl.so"
F06 = "/opt/nac-unchained/features/06-aa-cluster-map/libnacu06usb.so"
LISTS = {"02": [F02], "06+02": [F06, F02]}
SERVICE = "/usr/bin/conn_AndroidAutoProjection.out"
QEMU = "/run/conn_AndroidAutoProjection.out"   # qemu under the service's name, so that comm is the NAC's
BUSNAME = "com.contiautomotive.AAPService"
CFLAGS = ["clang", "--target=armv7-linux-gnueabihf", "-mfloat-abi=hard", "-march=armv7-a", "-O1", "-fPIC",
          "-shared", "-nostdlib", "-fuse-ld=lld", "-Wall", "-Wno-incompatible-library-redeclaration"]
T0 = time.time()
LOG = None                                    # run/<label>/bench.log: what the console shows
FFMPEG = shutil.which("ffmpeg")
# what a file of a session may reach before it is cut: the cockpit's sessions last hours
KEEP = int(float(os.environ.get("BENCH_KEEP_MB", 32)) * 2**20)
FEATURE_LOGS = ("nacu50-aa.log", "nacu06-usb.log", "nacu02-wl.log")        # in tmp/: their libraries open them at each line


def say(msg):
    line = f"[{time.time() - T0:7.2f}] {msg}"
    print(line, flush=True)
    if LOG:
        print(line, file=LOG, flush=True)


def build():
    out = HERE / "build"
    out.mkdir(exist_ok=True)
    for name, libs in (("service", ["lib/libc.so.6", "lib/libdl.so.2", "lib/libpthread.so.0"]),
                       ("tap", ["lib/libc.so.6", "lib/libdl.so.2", "lib/libpthread.so.0"])):
        src, so = HERE / "stubs" / f"{name}.c", out / f"libbench-{name}.so"
        if not so.exists() or so.stat().st_mtime < src.stat().st_mtime:
            subprocess.run(CFLAGS + [str(src), "-o", str(so)] + [str(ROOT / l) for l in libs], check=True)


def adb(*args, **kw):
    return subprocess.run([ADB, "-s", SERIAL, *args], capture_output=True, text=True, timeout=60, **kw).stdout


def ui_tap(text, attribute="text"):
    """Taps the element of the phone's screen whose text is `text`; False if there is none."""
    adb("shell", "uiautomator", "dump", "/sdcard/ui.xml")
    m = re.search(r'%s="%s"[^>]*bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"' % (attribute, re.escape(text)),
                  adb("shell", "cat", "/sdcard/ui.xml"))
    if not m:
        return False
    x1, y1, x2, y2 = map(int, m.groups())
    adb("shell", "input", "tap", str((x1 + x2) // 2), str((y1 + y2) // 2))
    return True


def head_unit_server(restart=True):
    """The phone's "head unit server" (port 5277). A server whose connection was dropped without a word
    stays deaf, so it is stopped first (--keep-server: not)."""
    listening = ":5277" in adb("shell", "ss", "-ltn")
    if restart or not listening:
        if restart:
            adb("shell", "am", "force-stop", "com.google.android.projection.gearhead")
            time.sleep(1)
        adb("shell", "am", "start", "-n",
            "com.google.android.projection.gearhead/.companion.settings.DefaultSettingsActivity")
        for _ in range(10):         # a busy phone (a route under way) ignores a tap on a screen it has just drawn
            time.sleep(2)
            ui_tap("More options", "content-desc")          # overflow menu of the settings screen
            time.sleep(2)
            if ui_tap("Start head unit server"):
                break
        for _ in range(10):
            if ":5277" in adb("shell", "ss", "-ltn"):
                break
            time.sleep(1)
        if ":5277" not in adb("shell", "ss", "-ltn"):
            sys.exit("the phone's head unit server does not listen on 5277 (developer mode on? see README)")
    adb("forward", "tcp:5277", "tcp:5277")
    say("phone: head unit server listens, adb forward tcp:5277")


def phone_consent():
    """A head unit the phone does not know yet: accept what it asks, once."""
    for text in ("Continue", "I agree", "Accept", "Allow all the time", "While using the app", "Allow", "Got it"):
        if ui_tap(text):
            say(f"phone: tapped '{text}'")
            return True
    return False


class Tail:
    """A file its writer opens for each record (O_APPEND). Once it is read, move() takes it away and the writer
    starts a new one; the old one is still read to its end first, so nothing is lost."""

    def __init__(self, path):
        self.path, self.file, self.moved = path, None, False

    def read(self):
        if self.file is None:
            try:
                self.file = open(self.path, "rb")
            except FileNotFoundError:
                return b""
        if self.moved and self.path.exists():       # the writer is on a new file: nothing more comes to this one
            data = self.file.read()
            self.close()
            return data
        return self.file.read()

    def size(self):
        return self.file.tell() if self.file and not self.moved else 0

    def move(self, to=None):
        if to:
            os.replace(self.path, to)
        else:
            os.unlink(self.path)
        self.moved = True

    def cut(self, to):
        """For a file its writer keeps open, in append mode: what it holds goes to `to` and it starts again from
        nothing. Returns what came during the copy, not read yet. What the writer adds between the read that
        finds the end and the truncation, two system calls in a row, is lost: none of 40 000 lines written at
        2000 a second and cut 9 times, about 80 of 400 000 written flat out and cut 57 times."""
        shutil.copyfile(self.path, to)
        copied, at = os.path.getsize(to), self.file.tell()
        fd, pieces = os.open(self.path, os.O_RDWR), []
        try:
            os.lseek(fd, at, os.SEEK_SET)
            while piece := os.read(fd, 1 << 20):
                pieces.append(piece)
            os.ftruncate(fd, 0)
        finally:
            os.close(fd)
        self.file.seek(0)
        rest = b"".join(pieces)
        with open(to, "ab") as f:
            f.write(rest[max(0, copied - at):])         # the copy already holds what came before its end
        return rest

    def close(self):
        if self.file:
            self.file.close()
        self.file, self.moved = None, False


class Proxy:
    """TCP between the NAC transport and the phone; reads the plaintext AAP frame headers."""

    def __init__(self, log, tap):
        self.path, self.tap = log, tap               # without the tap, nothing reads the TLS frames: none kept
        self.log, self.logged = open(log, "w", buffering=1), 0
        self.srv = socket.create_server(("127.0.0.1", 0))
        self.port = self.srv.getsockname()[1]
        self.seen = {}
        self.lock = threading.Lock()
        self.reset()
        threading.Thread(target=self.accept, daemon=True).start()

    def reset(self):
        self.seen = {}
        self.encrypted = collections.deque()  # (channel, flags, length) of the phone's TLS frames Video has not read
        self.bytes = {}

    def write(self, line):
        self.log.write(line)
        self.logged += len(line)
        if self.logged > KEEP:                # the part before in frames.log.1
            self.log.close()
            os.replace(self.path, f"{self.path}.1")
            self.log, self.logged = open(self.path, "w", buffering=1), 0

    def mark(self, key, text):
        if key not in self.seen:
            self.seen[key] = text
            say(text)

    def accept(self):
        while True:
            try:
                c, _ = self.srv.accept()
                u = socket.create_connection(("127.0.0.1", 5277), timeout=5)
                u.settimeout(None)
            except OSError as e:
                say(f"proxy: {e}")
                continue
            self.mark("tcp", "TCP connected: transport -> phone head unit server")
            for a, b, who in ((c, u, "nac"), (u, c, "phone")):
                threading.Thread(target=self.pump, args=(a, b, who), daemon=True).start()

    def pump(self, src, dst, who):
        buf = b""
        while True:
            try:
                data = src.recv(65536)
                if data:
                    dst.sendall(data)
            except OSError:
                data = b""
            if not data:
                break
            buf += data
            while len(buf) >= 4:
                ch, flags, n = struct.unpack(">BBH", buf[:4])
                head = 8 if flags & 3 == 1 else 4
                if len(buf) < head + n:
                    break
                self.frame(who, ch, flags, buf[head:head + n])
                buf = buf[head + n:]
        with self.lock:
            self.write(f"{time.time() - T0:.3f} {who} closed\n")
        for s in (src, dst):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def frame(self, who, ch, flags, body):
        with self.lock:
            if who == "phone" and flags & 8 and self.tap:
                self.encrypted.append((ch, flags, len(body)))
            self.bytes[who, ch] = self.bytes.get((who, ch), 0) + len(body)
            plain = not flags & 8
            mid = int.from_bytes(body[:2], "big") if plain and flags & 1 and len(body) >= 2 else None
            self.write(f"{time.time() - T0:.3f} {who:5} ch={ch} flags={flags:02x} len={len(body)}"
                       + (f" id={mid:04x}" if mid is not None else " tls") + "\n")
            if ch == 0 and mid == 1 and len(body) >= 6:
                self.mark("vreq", "version request (%s) %d.%d" % ((who,) + struct.unpack(">HH", body[2:6])))
            elif ch == 0 and mid == 2 and len(body) >= 8:
                self.mark("vres", "version response (%s) %d.%d status %d" % ((who,) + struct.unpack(">HHh", body[2:8])))
            elif ch == 0 and mid == 3:
                self.mark("tls", "TLS handshake records on channel 0")
            elif ch == 0 and mid == 4:
                self.mark("auth", f"TLS up: authentication complete sent by {who} ({body[2:].hex()})")
            elif ch and flags & 4:
                self.mark((who, ch), f"channel {ch}: channel-open message from the {who}")


def varint(b, i):
    v = s = 0
    while True:
        v |= (b[i] & 0x7F) << s
        s += 7
        i += 1
        if b[i - 1] < 0x80:
            return v, i


def fields(b):
    i = 0
    while i < len(b):
        tag, i = varint(b, i)
        f, w = tag >> 3, tag & 7
        if w == 0:
            v, i = varint(b, i)
        elif w == 2:
            n, i = varint(b, i)
            v, i = b[i:i + n], i + n
        elif w == 5:
            v, i = b[i:i + 4], i + 4
        else:
            v, i = b[i:i + 8], i + 8
        yield f, v


KINDS = {2: "sensor", 3: "media sink", 4: "input", 5: "media source (mic)", 6: "bluetooth", 7: "radio",
         8: "navigation status", 9: "media playback", 10: "phone status", 11: "media browser",
         12: "vendor extension", 13: "generic notification", 14: "wifi projection", 15: "car control",
         16: "car local media", 17: "buffered media sink"}


def services(sdp):
    """{channel id: kind} from a ServiceDiscoveryResponse payload (without its 2 byte id)."""
    out = {}
    for f, v in fields(sdp):
        if f == 1:
            d = dict(fields(v))
            kind = next((k for k in d if k != 1), 0)
            name = KINDS.get(kind, f"field {kind}")
            if kind == 3:
                sink = dict(fields(d[3]))
                name += " video" if 4 in sink or sink.get(1) == 3 else " audio"
            out[d.get(1)] = name
    return out


class Watch(threading.Thread):
    """Follows the service log and the tap log; turns what matters into milestones."""

    def __init__(self, run, proxy):
        super().__init__(daemon=True)
        self.files = {"svc": Tail(run / "service.log"), "tap": Tail(run / "tmp/bench-tap.log")}
        self.tmp = run / "tmp"
        self.rest = dict.fromkeys(self.files, b"")
        self.proxy = proxy
        self.channels = {}
        self.wire_ssl = None            # the TLS session that talks to the phone (06's when its link is on)
        self.focus = []                 # what the service asks its HMI: ("Video"|"Audio", value)
        self.start()

    def run(self):
        tap = self.files["tap"]
        while True:
            for name, tail in self.files.items():
                chunk = self.rest[name] + tail.read()
                end = chunk.rfind(b"\n") + 1
                self.rest[name] = chunk[end:]
                for line in chunk[:end].decode("latin-1").splitlines():
                    getattr(self, name)(line)
            if tap.size() > KEEP:                        # the part before in bench-tap.log.1
                tap.move(tap.path.with_name("bench-tap.log.1"))
            svc = self.files["svc"]
            if svc.size() > KEEP:                        # the part before in service.log.1
                self.rest["svc"] += svc.cut(svc.path.with_name("service.log.1"))
            for name in FEATURE_LOGS:                    # the part before in NAME.1; the library starts a new file
                try:
                    if (self.tmp / name).stat().st_size > KEEP:
                        os.replace(self.tmp / name, self.tmp / (name + ".1"))
                except FileNotFoundError:
                    pass
            time.sleep(0.2)

    def svc(self, line):
        m = re.search(r"NotifyNew(Video|Audio|Navigation)FocusReq .*(?:videoFocus|audioFocus|navigationFocus) (\d+)", line)
        if m:
            self.focus.append((m[1], int(m[2])))
        m = re.search(r"NotifyNewConnectionState .*connState (\d+) errorCode (\d+)", line)
        if m:
            say(f"service: connection state {m[1]} error {m[2]}")
        if (" 409 1:" in line or " 409 2:" in line) and "message of type 32789" not in line:      # see README
            say("service error: " + line.split(": ", 1)[1][:200])

    def tap(self, line):
        m = re.match(r"\S+ (\w+) +ssl=(\S+) by=(\S+) len=\d+ id=([0-9a-f]{4}) data=([0-9a-f]*)", line)
        if not m:
            return
        way, ssl, by, mid, data = m[1], m[2], m[3], int(m[4], 16), bytes.fromhex(m[5])
        mark = self.proxy.mark
        if mid == 5 and way == "read":
            mark("sdpreq", "ServiceDiscoveryRequest received from the phone")
        elif mid == 6 and way == "write" and data[2:3] == b"\x0a":
            try:
                found = services(data[2:])
            except Exception as e:                       # a dump cut short: say so, keep going
                found = {}
                say(f"SDP response not parsed: {e}")
            if len(found) >= len(self.channels) or "sdpres" not in self.proxy.seen:
                self.channels = found                    # the longest list is the one the phone gets
            self.wire_ssl = ssl                          # with 06 linked, its list is written after the library's
            mark("sdpres", "ServiceDiscoveryResponse sent")
            mark(("sdp", ssl), f"  service list written on TLS session {ssl} (by {by}, {len(data)} bytes): "
                 + ", ".join(f"{k}={v}" for k, v in sorted(found.items())))
        elif mid == 0 and way == "read" and len(data) >= 14 and data[10:14] == b"\0\0\0\1":
            mark("video", "first video data received from the phone")
        elif mid == 0x8003 and way == "read" and data[2:3] == b"\x0a" and "car control" in self.channels.values():
            mark("8003", "car control subscription (0x8003) received from the phone: " + data.hex()[:80])


def fake_root_hub(run):
    """One root hub in sysfs. libusb uses sysfs only if a "usbN" entry has these four files; without it it scans
    usbfs and never sees the transport's "phone" (bus 9, shown through sysfs)."""
    hub = run / "usb1"
    hub.mkdir()
    device = bytes([18, 1, 0, 2, 9, 0, 0, 64, 0x6B, 0x1D, 2, 0, 0, 3, 3, 2, 1, 1])
    config = bytes([9, 2, 25, 0, 1, 1, 0, 0xE0, 0, 9, 4, 0, 0, 1, 9, 0, 0, 0, 7, 5, 0x81, 3, 4, 0, 12])
    (hub / "descriptors").write_bytes(device + config)
    for name, value in (("busnum", 1), ("devnum", 1), ("bConfigurationValue", 1), ("speed", 480)):
        (hub / name).write_text(f"{value}\n")
    return hub


def car_06(run):
    """What feature-apply.sh of 06 puts in /tmp for the next phone session: the link is on, as in the car."""
    feature = ROOT / "opt/nac-unchained/features/06-aa-cluster-map"
    config = (feature / "config").read_text()
    (run / "tmp/nacu06-mode").write_text("link cluster nofile turns17\n")
    (run / "tmp/nacu06-cluster-video").write_text(re.search(r'^PICTURE="([^"]*)"', config, re.M)[1] + "\n")
    args = []
    for key in ("nacu06-ca.crt", "nacu06-ca.key", "nacu06-leaf.key"):    # the feature's own keys, shown, not copied
        args += ["--ro-bind", str(feature / "keys" / key), "/tmp/" + key]
    return args


class Service:
    """conn_AndroidAutoProjection.out in a private root, with its own system bus."""

    def __init__(self, run, preload, env, more):
        self.run = run
        sock = f"/tmp/nac-emu-bench-{os.getpid()}"
        for old in pathlib.Path("/tmp").glob("nac-emu-bench-*"):    # left by a bench killed before stop()
            if old.stat().st_uid == os.getuid() and not os.path.exists(f"/proc/{old.name.rsplit('-', 1)[1]}"):
                old.unlink(missing_ok=True)
        conf = run / "dbus.conf"
        conf.write_text((HERE / "dbus.conf").read_text().replace("@SOCKET@", sock))
        self.dbus = subprocess.Popen(["dbus-daemon", f"--config-file={conf}", "--nofork"],
                                     stdout=open(run / "dbus.log", "w"), stderr=subprocess.STDOUT)
        for _ in range(100):
            if os.path.exists(sock):
                break
            time.sleep(0.05)
        self.address = "unix:path=" + sock
        self.sock = sock
        args = ["bwrap", "--unshare-user", "--unshare-pid", "--die-with-parent", "--tmpfs", "/"]
        for d in ("bin", "boot", "etc", "home", "lib", "opt", "sbin", "usr", "var", "Data"):
            args += ["--ro-bind", str(ROOT / d), "/" + d]
        for d in ("run", "tmp", "log", "lock", "cache"):      # /var/volatile is a link to /tmp/volatile
            (run / "tmp/volatile" / d).mkdir(parents=True, exist_ok=True)
        # No GPU and no video processor here: the Vivante video device becomes Cinemo's own "null video" one,
        # the VPU decoder becomes Cinemo's software decoder.
        # These element lines are search anchors in your own copy of the factory file, replaced in a run-time copy.
        classes = (ROOT / "usr/lib/cinemo/cinemo_classes.xml").read_bytes()
        for old, new in ((b"<create>NmeCreateDeviceVIV</create>", b"<create>NmeCreateDeviceNullVideo</create>"),
                         (b"<create>NmeCreateCodecVPU</create>", b"<create>NmeCreateCodecNvdecSW</create>"),
                         (b"<create_dll>NmeVideoVPU</create_dll>", b"<create_dll>NmeVideoSW</create_dll>")):
            assert old in classes, old
            classes = classes.replace(old, new)
        (run / "cinemo_classes.xml").write_bytes(classes)
        args += ["--ro-bind", str(run / "cinemo_classes.xml"), "/usr/lib/cinemo/cinemo_classes.xml"]
        args += ["--proc", "/proc", "--dev", "/dev", "--dir", "/dev/bus/usb",
                 "--bind", str(run / "tmp"), "/tmp", "--tmpfs", "/run",
                 "--tmpfs", "/sys", "--ro-bind", str(fake_root_hub(run)), "/sys/bus/usb/devices/usb1",
                 "--ro-bind", shutil.which("qemu-arm-static"), QEMU,
                 "--ro-bind", str(HERE / "build"), "/run/bench", "--ro-bind", sock, "/run/bus"]
        extra = []
        for i, lib in enumerate(preload):
            if not lib.startswith(("/opt/", "/run/bench/")):     # a host file: show it to the sandbox
                p = pathlib.Path(lib).resolve(strict=True)
                preload[i] = f"/run/extra{i}/{p.name}"
                extra += ["--ro-bind", str(p), preload[i]]
        guest = {"LD_PRELOAD": " ".join(preload), "DBUS_SYSTEM_BUS_ADDRESS": "unix:path=/run/bus",
                 "XDG_RUNTIME_DIR": "/tmp", "WL_SEAT_FILTER": "2", "HOME": "/home/root", **env}
        args += more + extra + [QEMU, "-cpu", "cortex-a9"]
        if os.environ.get("BENCH_STRACE"):               # guest system calls in service.log
            args.append("-strace")
        for k, v in guest.items():
            args += ["-E", f"{k}={v}"]
        args += [SERVICE, "-platform", "offscreen"]
        (run / "command.txt").write_text(" ".join(map(repr, args)) + "\n")
        say("LD_PRELOAD=" + guest["LD_PRELOAD"])
        # in append mode: Watch cuts it when it is too big, and what follows must go to its new end
        self.proc = subprocess.Popen(args, stdout=open(run / "service.log", "a"), stderr=subprocess.STDOUT,
                                     env={"PATH": os.environ["PATH"]})
        self.bus = dbus.bus.BusConnection(self.address)
        for _ in range(300):
            if self.bus.name_has_owner(BUSNAME):
                break
            if self.proc.poll() is not None:
                sys.exit(f"the service died at start, exit {self.proc.returncode}: see {run}/service.log")
            time.sleep(0.1)
        else:
            sys.exit("the service never took its bus name")
        self.obj = self.bus.get_object(BUSNAME, "/com/contiautomotive/AAPService", introspect=False)
        say("service up, bus name " + BUSNAME)

    def call(self, iface, method, signature, *args):
        r = self.obj.get_dbus_method(method, f"{BUSNAME}.{iface}")(*args, signature=signature, timeout=20)
        say(f"D-Bus {method} -> {plain(r)}")
        return r

    def alive(self):
        return self.proc.poll() is None

    def stop(self):
        self.proc.terminate()
        try:
            self.proc.wait(5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        self.dbus.terminate()
        self.dbus.wait()
        if os.path.exists(self.sock):
            os.unlink(self.sock)


def plain(v):
    if isinstance(v, (tuple, list)):
        return "(" + ", ".join(plain(x) for x in v) + ")"
    if isinstance(v, str):
        return repr(str(v))
    return str(int(v)) if isinstance(v, int) else str(v)


def head_unit_cfg():
    """/home/root/cfg of the dump: what the NAC's HMI asks of the service."""
    cfg = dict(l.split("=", 1) for l in (ROOT / "home/root/cfg").read_text().split() if "=" in l)
    res = {"480p": 1, "720p": 2, "1080p": 3}[cfg.get("videoResolution", "480p")]
    size = {1: (800, 480), 2: (1280, 720), 3: (1920, 1080)}[res]
    return (res, int(cfg.get("widthMargin", 0)), int(cfg.get("heigthMargin", 0)), int(cfg.get("videoDPI", 160)),
            int(cfg.get("screenWidth", size[0])), int(cfg.get("screenHeight", size[1])))


def configure(svc, a):
    """The calls the HMI (libAndroidAutoAppLogic) makes before the first session."""
    res, wm, hm, dpi, width, height = head_unit_cfg()
    c = "Configuration"
    d = f"/Data/mnt-wt/public/efs/androidauto/{a.cert}"          # [android_auto_N] of openssl.cnf
    svc.call(c, "setCertificateConfiguration", "(sss)", (f"{d}/rcc.crt", f"{d}/ccc.crt", f"{d}/cpk.crt"))
    make, model = models.announced(a.car)
    svc.call(c, "setVehicleConfiguration", "(ssssi)", (make, model, "2019", "BENCHNAC508000001", 0))
    svc.call(c, "setHeadUnitConfiguration", "(sssss)", ("Continental", "NAC", "bench-pc-44.07.33.32", "44.07.33.32", make))
    svc.call(c, "setScreenConfiguration", "(iuu)", (res, width, height))     # also the touch screen size
    svc.call(c, "setMultipleVideoConfigurations", "qa(iuuiuuuu)", 1,
             [(res, wm, hm, a.fps, dpi, 0, dpi, 0)])
    # sensor types as the service's enum counts them; the pipe is created by the service
    types = [(int(t),) for t in a.sensors.split(",")]
    svc.call(c, "setSensorConfiguration", "qa(i)s", len(types), types, "/tmp/aapSensorPipe")
    svc.call("ServiceControl", "setSvcActivationState", "i", 1)


def answer_focus(svc, watch, dev):
    """What the HMI does when the service asks: the phone streams its picture only once the video focus is given,
    and drops a route it has just started (after some twelve seconds) when the navigation focus it asked for is
    not given. ASSUMED for the navigation: the HMI gives what is asked while the NAC's own navigation does not
    guide."""
    while watch.focus:
        kind, value = watch.focus.pop(0)
        say(f"service asks the HMI: {kind.lower()} focus {value}")
        svc.call("ResourceSynchronization", f"set{kind}Focus", "sii", dev, a_focus(kind, value), 1)


def a_focus(kind, value):
    return value if kind == "Video" else {4: 3}.get(value, value)     # audio: "release" request -> loss


def session(svc, proxy, watch, video, commands, run, seq, a):
    proxy.reset()
    video.reset()
    url = f"usb:///dev/bus/usb/009/{seq:03d}"
    link, done = run / "tmp/nacu02-link", run / "tmp/nacu02-link.done"
    done.unlink(missing_ok=True)
    link.write_text(f"127.0.0.1 {proxy.port} {seq}\n")
    for _ in range(40):                                # the transport's own thread dials
        if done.exists() or proxy.seen.get("tcp"):
            break
        time.sleep(0.1)
    watch.focus.clear()
    watch.channels, watch.wire_ssl = {}, None
    rc = svc.call("CEDevice", "connect", "si", url, 1)
    t = time.time()
    while time.time() - t < a.timeout and svc.alive():
        if all(k in proxy.seen for k in ("sdpres", "video")):
            break
        answer_focus(svc, watch, str(rc[1]))
        time.sleep(0.2)
    t = time.time()
    consent = a.consent
    busy = False
    while "sdpres" in proxy.seen and svc.alive() and (busy or time.time() - t < a.hold):
        answer_focus(svc, watch, str(rc[1]))
        if consent:
            consent = phone_consent()
        busy = time.time() - t > 5 and commands.step()      # commands once the phone's screen has settled
        time.sleep(0.2)
    return str(rc[1])


def report(proxy, channels):
    say("--- milestones of this session")
    steps = [("tcp", "TCP connected"), ("vreq", "version request"), ("vres", "version response"),
             ("tls", "TLS handshake"), ("auth", "TLS up (auth complete)"),
             ("sdpreq", "ServiceDiscoveryRequest"), ("sdpres", "ServiceDiscoveryResponse")]
    for key, label in steps:
        say(f"  {'OK ' if key in proxy.seen else 'NO '} {label}")
    opened = sorted(k[1] for k in proxy.seen if isinstance(k, tuple) and k[0] == "nac")
    say(f"  {'OK ' if opened else 'NO '} channels opened: " + ", ".join(f"{c}={channels.get(c, '?')}" for c in opened))
    say(f"  {'OK ' if 'video' in proxy.seen else 'NO '} first video data")
    say("  bytes from the phone per channel: "
        + str({c: n for (w, c), n in sorted(proxy.bytes.items()) if w == "phone"}))


def record(unit):
    return len(unit).to_bytes(4, "little") + unit


class Decoder:
    """ffmpeg fed access unit by access unit, holding the last picture of the session: a picture can be taken at any
    time without the stream from its start, which a long session cannot keep (the phone sends one keyframe per
    session). IVF frames each unit, so that ffmpeg does not wait for the next one to find its end; ffmpeg still
    gives a picture when the next unit comes, and the phone sends them even when its screen does not move.
    Pictures come out in BMP: converted to RGB where the colours of the stream are known, as the PNG wants them."""

    def __init__(self):
        self.proc = subprocess.Popen(
            [FFMPEG, "-v", "error", "-probesize", "32", "-analyzeduration", "0", "-fpsprobesize", "0", "-flags", "low_delay",
             "-threads", "1", "-f", "ivf", "-i", "pipe:", "-fps_mode", "passthrough", "-flush_packets", "1",
             "-f", "image2pipe", "-c:v", "bmp", "pipe:"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.last, self.errors, self.count = None, 0, 0
        self.feed(b"DKIF" + struct.pack("<HH4sHHIIII", 0, 32, b"H264", 0, 0, 30, 1, 0, 0), header=True)
        threading.Thread(target=self.pictures, daemon=True).start()
        threading.Thread(target=self.complaints, daemon=True).start()

    def feed(self, unit, header=False):
        try:
            self.proc.stdin.write(unit if header else struct.pack("<IQ", len(unit), self.count) + unit)
            self.proc.stdin.flush()
        except (OSError, ValueError):
            return                                   # ffmpeg is gone: its last picture stays
        self.count += not header

    def pictures(self):
        out = self.proc.stdout
        while len(head := out.read(6)) == 6:          # "BM", size of the file
            rest = out.read(int.from_bytes(head[2:], "little") - 6)
            self.last = head + rest

    def complaints(self):
        for _ in self.proc.stderr:
            self.errors += 1

    def save(self, png):
        last = self.last
        if last is None:
            return False
        subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "bmp_pipe", "-i", "pipe:", str(png)], input=last, timeout=60)
        return True

    def close(self):
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()


class Video(threading.Thread):
    """The H.264 of the main video channel: what the TLS session with the phone read (the tap), cut by the frames
    seen on the wire (a frame of n bytes carries n - 29 bytes of plain text). Each access unit goes, as soon as it is
    read, to the session's Decoder, to video.h264 (the first KEEP bytes of the session) and with --live to live.h264,
    [u32 length][bytes]. What has been read is dropped: frames, the tap's files, live.h264 past KEEP."""

    def __init__(self, run, proxy, watch, live):
        super().__init__(daemon=True)
        self.out, self.tmp, self.proxy, self.watch = run, run / "tmp", proxy, watch
        self.live = open(run / "live.h264", "wb", buffering=0) if live else None
        self.config = None                           # the codec configuration unit, first in each live.h264
        self.lock = threading.Lock()
        self.decoder = self.tail = self.saved = None
        self.reset()
        self.start()

    def reset(self):
        """A new session: its own stream, decoder and files of the tap."""
        with self.lock:
            self.close_session()
            self.buf, self.unit, self.pending, self.lost = b"", None, b"", False
            for p in self.tmp.glob("bench-read-*.bin"):
                p.unlink()                           # the tap starts new ones: this session's reads from their start

    def close_session(self):
        for f in (self.decoder, self.tail, self.saved):
            if f:
                f.close()
        self.decoder = self.tail = self.saved = None

    def close(self):
        with self.lock:
            self.close_session()
            if self.live:
                self.live.close()
                self.live = None

    def run(self):
        sweep = 0
        while True:
            time.sleep(0.01)
            with self.lock:
                self.step()
                if time.time() > sweep:              # the tap's files of the other TLS sessions: nobody reads them
                    sweep = time.time() + 1
                    for p in self.tmp.glob("bench-read-*.bin"):
                        if (not self.tail or p != self.tail.path) and p.stat().st_size > KEEP:
                            p.unlink()

    def step(self):
        frames = self.proxy.encrypted
        if self.lost or len(frames) > 20000:         # minutes of frames not read: the tap does not follow the wire
            if not self.lost:
                say("picture: the tap's reads do not follow the wire, no picture for this session")
            self.lost = True
            frames.clear()
            return
        ssl = self.watch.wire_ssl
        video = next((c for c, kind in sorted(self.watch.channels.items()) if kind == "media sink video"), None)
        if "video" not in self.proxy.seen or ssl is None or video is None:
            return                                   # until the video flows, the TLS session with the phone may change
        if self.tail is None:
            self.tail = Tail(self.tmp / f"bench-read-{ssl}.bin")
        buf, at = self.buf + self.tail.read(), 0
        while frames:
            ch, flags, length = frames[0]
            pieces, end, got = [], at, 0
            while got < length - 29 and end + 4 <= len(buf):
                n = int.from_bytes(buf[end:end + 4], "little")
                if end + 4 + n > len(buf):
                    break
                pieces.append(buf[end + 4:end + 4 + n])
                got, end = got + n, end + 4 + n
            if got != length - 29:
                break                                # the end of what has been read so far
            frames.popleft()
            at = end
            if ch == video:
                self.piece(flags, b"".join(pieces))
        self.buf = buf[at:]
        if self.tail.size() > KEEP:
            self.tail.move()

    def piece(self, flags, plain):
        if flags & 1:                                # first piece of a message: picture, configuration, or other
            self.unit = [plain[10:]] if plain[:2] == b"\0\0" else [plain[2:]] if plain[:2] == b"\0\1" else None
            self.is_config = plain[:2] == b"\0\1"
        elif self.unit is not None:
            self.unit.append(plain)
        if flags & 2 and self.unit:                  # last piece
            unit, self.unit = b"".join(self.unit), None
            self.access_unit(unit, self.is_config)

    def access_unit(self, unit, config):
        if config:
            self.config = unit
        if self.live:
            if self.live.tell() > KEEP and self.config:
                # a new file, the configuration first: a reader that keeps its decoder goes on with it
                new = self.out / "live.h264.new"
                f = open(new, "wb", buffering=0)
                f.write(record(self.config))
                os.replace(new, self.out / "live.h264")
                self.live.close()
                self.live = f
            self.live.write(record(unit))
        if self.saved is None:
            self.saved = open(self.out / "video.h264", "wb")
        if self.saved:
            if self.saved.tell() + len(unit) > KEEP:
                say(f"video.h264: the first {KEEP / 2**20:g} MB of the session kept")
                self.saved.close()
                self.saved = False
            else:
                self.saved.write(unit)
        if config:
            self.pending = unit                      # given with the next picture: alone, ffmpeg counts an error
            return
        if self.decoder is None and FFMPEG:
            self.decoder = Decoder()
        if self.decoder:
            self.decoder.feed(self.pending + unit)
            self.pending = b""


def picture(run, video, name="projection.png"):
    """The screen of the NAC: the last picture of the phone's video stream."""
    png = run / name
    with video.lock:
        decoder = video.decoder
    if not decoder or not decoder.save(png):
        say("no picture yet")
        return
    say(f"projected picture: {png}" + (f" (ffmpeg: {decoder.errors} decode errors)" if decoder.errors else ""))


class Commands:
    """What can be done during a session: from --do, or written to the run's "ctl" pipe (--interactive)."""

    def __init__(self, run, a, video):
        self.run, self.video, self.daemon, self.climd = run, video, a.climd, None
        self.sequence = 0                  # of the frames written to the sensor pipe
        self.start_climd()
        self.queue = list(a.do)
        self.open = a.interactive          # the session stays until "quit"
        self.next = 0
        if a.interactive:
            fifo = run / "ctl"
            os.mkfifo(fifo)
            threading.Thread(target=self.listen, args=(fifo,), daemon=True).start()
            say(f"commands: echo 'tap X Y' > {fifo}   (also: swipe, climd, climd-kill, climd-start, fuel, shot, sleep, quit)")

    def start_climd(self):
        """The climate daemon, on the host; its socket is in the service's /tmp."""
        if not self.daemon or self.climd:
            return
        argv = [sys.executable, self.daemon] if self.daemon.endswith(".py") else [self.daemon]
        self.climd = subprocess.Popen(argv + [str(self.run / "tmp/nacu50-clim.sock")], stdin=subprocess.PIPE, text=True,
                                      stdout=open(self.run / "climd.log", "a"), stderr=subprocess.STDOUT)

    def stop_climd(self):
        if self.climd:
            self.climd.kill()
            self.climd.wait()
            self.climd = None

    def listen(self, fifo):
        while True:
            with open(fifo) as f:
                self.queue += [line.strip() for line in f if line.strip()]

    def step(self):
        """Runs the next command when the one before has had its time; True while there is something left."""
        if time.time() < self.next:
            return True
        if not self.queue:
            return self.open
        line = self.queue.pop(0)
        verb, _, rest = line.partition(" ")
        say(f"command: {line}")
        pause = 1.5
        if verb in ("tap", "swipe"):
            with open(self.run / "tmp/bench-touch", "a") as f:
                f.write(line + "\n")
        elif verb == "climd" and self.climd:
            self.climd.stdin.write(rest + "\n")
            self.climd.stdin.flush()
        elif verb == "fuel":            # fuel PERCENT RANGE LOW, "-" = absent: one frame into the sensor pipe
            self.sequence += 1
            values = [None if v == "-" else int(v) for v in rest.split()]
            fd = os.open(self.run / "tmp/aapSensorPipe", os.O_WRONLY | os.O_NONBLOCK)
            os.write(fd, frame.frame(frame.FUEL, frame.fuel(*values), self.sequence, sender=b"bench"))
            os.close(fd)
        elif verb == "climd-kill":
            self.stop_climd()
        elif verb == "climd-start":
            self.start_climd()
        elif verb == "shot":
            picture(self.run, self.video, rest or "projection.png")
            pause = 0
        elif verb == "sleep":
            pause = float(rest)
        elif verb == "quit":
            self.queue.clear()
            self.open = False
        else:
            say(f"unknown command (or no climate daemon): {line}")
        self.next = time.time() + pause
        return True


def library_logs(run):
    for name in FEATURE_LOGS:
        log = run / "tmp" / name
        if log.exists():
            lines = log.read_text(errors="replace").splitlines()
            say(f"--- {log} ({len(lines)} lines), last 8:")
            for line in lines[-8:]:
                print("    " + line[:220])


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--list", default="06+02", choices=LISTS, help="factory preload list (default: as in the car)")
    ap.add_argument("--car", default=os.environ.get("NAC_CAR", ""), metavar="CHOICE",
                    help="the car told to the phone and simulated, BRAND/MODEL/POWERTRAIN (nac-emu cars)")
    ap.add_argument("--first", action="append", default=[], help="library put first in LD_PRELOAD (repeatable)")
    ap.add_argument("--climate", action="store_true", help="libnacu50clim.so after the factory list (the NAC's order), with a daemon")
    ap.add_argument("--climate-first", action="store_true", help="the same with libnacu50clim.so first")
    ap.add_argument("--climd", help="climate daemon run on the host with the socket path as argument")
    ap.add_argument("--do", action="append", default=[],
                    help="command run during each session: 'tap X Y', 'swipe X1 Y1 X2 Y2', 'climd LINE', 'shot F.png', 'sleep S'")
    ap.add_argument("--interactive", action="store_true", help="keep the session open and read commands from run/<label>/ctl")
    ap.add_argument("--live", action="store_true", help="the projected picture as it comes, in run/<label>/live.h264")
    ap.add_argument("--link06", default="car", choices=("car", "off"),
                    help="feature 06: its link on as in the car, or loaded but passive")
    ap.add_argument("--no-tap", action="store_true", help="without the observation library")
    ap.add_argument("--cycles", type=int, default=1, help="connect/disconnect cycles")
    ap.add_argument("--timeout", type=float, default=40, help="seconds to wait for video")
    ap.add_argument("--hold", type=float, default=8, help="seconds kept open after that")
    ap.add_argument("--label", help="name of the run directory")
    ap.add_argument("--cert", type=int, default=0, help="android_auto_N certificate section")
    ap.add_argument("--fps", type=int, default=2, help="frame rate code (1=60, 2=30)")
    ap.add_argument("--sensors", default="1,2,3", help="sensor type numbers given to the service")
    ap.add_argument("--env", action="append", default=[], help="NAME=value for the service")
    ap.add_argument("--keep-server", action="store_true", help="do not restart the phone's head unit server")
    ap.add_argument("--consent", action="store_true", help="tap through the phone's first-connection screens")
    ap.add_argument("--no-phone", action="store_true", help="do not touch the phone")
    a = ap.parse_args()
    try:
        models.parse(a.car)
    except ValueError as e:
        ap.error(f"--car: {e}")
    os.environ["NAC_CAR"] = a.car                   # read by the simulated car (../car/vehicle.py)

    missing = [lib for lib in [SERVICE] + LISTS[a.list] if not (ROOT / lib[1:]).exists()]
    if missing:
        sys.exit(f"not in {ROOT}: {', '.join(missing)}\n"
                 "The phone is reached through feature 02 of nac_unchained: run setup.sh --mods, or point NAC_ROOTFS "
                 "to a system that has it (see README.md).")
    build()
    preload = list(a.first) + LISTS[a.list]
    if a.climate or a.climate_first:
        lib = str(CLIMDIR / "bin/libnacu50clim.so")
        if not os.path.exists(lib):
            sys.exit(f"--climate: {lib} is missing (NAC_FEATURES: the directory that holds 50_AA_Climate)")
        preload.insert(0 if a.climate_first else len(preload), lib)    # last, as the feature's installer orders them
        a.climd = a.climd or str(CLIMDIR / "src/tests/fake_climd.py")
    if not a.no_tap:
        preload.append("/run/bench/libbench-tap.so")
    preload.append("/run/bench/libbench-service.so")

    label = a.label or ("climate-first_" if a.climate_first else "climate_" if a.climate else "") + a.list
    if not re.fullmatch(r"[\w.+-]+", label) or label in (".", ".."):
        sys.exit(f"--label {label!r}: a plain name is expected (letters, digits, '_', '-', '+', '.'): its folder in run/ is emptied")
    run = HERE / "run" / label
    shutil.rmtree(run, ignore_errors=True)
    (run / "tmp").mkdir(parents=True)
    global LOG
    LOG = open(run / "bench.log", "w")

    if not a.no_phone:
        head_unit_server(not a.keep_server)
        adb("logcat", "-c")
    proxy = Proxy(run / "frames.log", not a.no_tap)
    linked = F06 in preload and a.link06 == "car"
    svc = Service(run, preload, dict(e.split("=", 1) for e in a.env), car_06(run) if linked else [])
    watch = Watch(run, proxy)
    video = Video(run, proxy, watch, a.live)
    ok = True
    commands = Commands(run, a, video)
    for _ in range(50):
        if not commands.climd or (run / "tmp/nacu50-clim.sock").exists():
            break
        time.sleep(0.1)
    try:
        configure(svc, a)
        for n in range(1, a.cycles + 1):
            say(f"=== cycle {n}/{a.cycles}")
            commands.queue = commands.queue or list(a.do)
            dev = session(svc, proxy, watch, video, commands, run, 2 * n - 1, a)
            picture(run, video, f"projection-{n}.png")
            if not a.no_phone:
                with open(run / f"phone-{n}.png", "wb") as f:
                    subprocess.run([ADB, "-s", SERIAL, "exec-out", "screencap", "-p"], stdout=f, timeout=30)
            report(proxy, watch.channels)
            ok = ok and "sdpres" in proxy.seen and "video" in proxy.seen
            if not svc.alive():
                say(f"THE SERVICE DIED, exit {svc.proc.returncode}: grep 'BENCH CRASH' service.log*")
                ok = False
                break
            if dev:
                try:
                    svc.call("CEDevice", "disconnect", "s", dev)
                except dbus.DBusException as e:
                    say(f"disconnect not answered: {e.get_dbus_name()}")
                time.sleep(4)
                if not svc.alive():
                    say(f"THE SERVICE DIED during disconnect, exit {svc.proc.returncode}: grep 'BENCH CRASH' service.log*")
                    ok = False
                    break
                say("after disconnect: service alive")
    finally:
        if not a.no_phone:
            tags = ("GH.", "CAR.", "gearhead", "Gearhead")
            log = adb("logcat", "-d", "-v", "time")
            (run / "logcat.txt").write_text("".join(l + "\n" for l in log.splitlines() if any(t in l for t in tags)))
        svc.stop()
        video.close()
        library_logs(run)
        commands.stop_climd()
        say(f"logs: {run}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *x: sys.exit(1))
    main()
