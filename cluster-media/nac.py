# SPDX-License-Identifier: GPL-3.0-or-later
"""Real NAC binaries under qemu, in a private /tmp, IPC namespace and system bus.

SensorFramework + libCanPlugIn (factory) behind the virtual BSI of ../car,
ExportController and ExportProtocol (factory), fed through ExportController's FIFO.
can() gives the frames that reach the CAN bus (0x328 = audio text); the LVDS side
is what tools/fb2_shim.c records from ExportProtocol.
"""
import ctypes
import os
import pty
import re
import struct
import subprocess
import sys
import threading
import time
import tty

HERE = os.path.dirname(os.path.abspath(__file__))
ROOTFS = os.path.normpath(HERE + "/../data/rootfs")
BSI = os.path.normpath(HERE + "/../car")

EXPORT_FIFO = "/tmp/data_export_fifo"
LVDS_FIFO = "/tmp/lvds_prototcol_fifo"

# audio manager source ids, as found in the audio shared memory
AUDIO_AA, AUDIO_RADIO = 39, 1
SRC_RADIO = 0  # export client source
# the car's real coding (read with erg/): LVDS only, third generation cluster
CAR_CODING = {"TYPE_EXPORT_MEDIA_000": 1, "LVDS_OBJECT_TE1_1": 4, "LVDS_OBJECT_TE2_1": 4, "N_AS_LVDS_OBJECT_1": 4}


def enter_sandbox():
    """Re-execute the calling script inside bwrap (private /tmp and SysV IPC)."""
    if os.environ.get("NAC_SANDBOX"):
        return
    env = dict(os.environ, NAC_SANDBOX="1")
    os.execvpe("bwrap", ["bwrap", "--die-with-parent", "--dev-bind", "/", "/", "--tmpfs", "/tmp",
                         "--bind", HERE, HERE, "--unshare-ipc", "--unshare-pid", "--proc", "/proc",
                         sys.executable, os.path.abspath(sys.argv[0]), *sys.argv[1:]], env)


_libc = ctypes.CDLL(None, use_errno=True)
_libc.shmat.restype = ctypes.c_void_p


class AudioShm:
    def __init__(self):
        ident = _libc.shmget(0x21100F83, 2, 0o1000 | 0o666)
        self.word = ctypes.c_uint16.from_address(_libc.shmat(ident, None, 0))

    def set(self, source, secondary=None):
        self.word.value = (source << 8) | (source if secondary is None else secondary)


def frame(source, objects, pid=None):
    """One export client message, as libExportClient writes it."""
    body = b"".join(b"\x77\x8d" + struct.pack("<BH", tag, len(data)) + data for tag, data in objects)
    head = b"\xa8\x52\x77\x8d" + struct.pack("<HBIBB", 7 + len(body), 0, pid or os.getpid(), source, len(objects))
    return head + body


class Stack:
    # vehicle coding ExportController reads (ASSUMED for this car): CAN and LVDS export,
    # third generation cluster, every LVDS object
    CODING = {"OPTION_EXPORT_MEDIA_000": 1, "TYPE_EXPORT_MEDIA_000": 2, "TYPE_EXP_MEDIA_CAN_000": 2,
              "LVDS_OBJECT_TE1_1": 255, "LVDS_OBJECT_TE2_1": 255, "N_AS_LVDS_OBJECT_1": 255}

    def __init__(self, preload=None, env=None, coding=None):
        self.procs = []
        self.preload = preload
        self.env_extra = env or {}
        self.coding = dict(self.CODING, **(coding or {}))

    def __enter__(self):
        with open("/tmp/bus.conf", "w") as f:
            f.write('<busconfig><type>custom</type><listen>unix:path=/tmp/sysbus</listen><auth>EXTERNAL</auth>'
                    '<policy context="default"><allow user="*"/><allow own="*"/>'
                    '<allow send_destination="*" eavesdrop="true"/><allow eavesdrop="true"/></policy></busconfig>')
        os.environ["DBUS_SYSTEM_BUS_ADDRESS"] = "unix:path=/tmp/sysbus"
        self.audio = AudioShm()
        self.audio.set(AUDIO_AA)
        self.spawn("dbus", ["dbus-daemon", "--config-file=/tmp/bus.conf", "--nofork", "--nopidfile"])
        self.wait(lambda: os.path.exists("/tmp/sysbus"), "bus")
        self.spawn("bsi", [sys.executable, HERE + "/tools/cluster.py", "--socket", "/tmp/vuc.sock",
                           "--control", "/tmp/control", "--log", "/tmp/bsi.log"])
        self.wait(lambda: os.path.exists("/tmp/vuc.sock"), "virtual BSI")
        sf = self.qemu("sf", ROOTFS + "/usr/bin/SensorFramework",
                       {"LD_PRELOAD": BSI + "/vuc_shim.so", "VUC_SOCKET": "/tmp/vuc.sock"})
        self.wait(lambda: self.has_thread(sf, "SensorDataTx"), "SensorFramework")
        self.spawn("nsm", ["/usr/bin/python3", HERE + "/tools/fake_nsm.py"])
        time.sleep(0.5)
        self.qemu("ep", os.environ.get("NAC_EP", ROOTFS + "/usr/bin/ExportProtocol"),
                  {"LD_PRELOAD": HERE + "/build/fb2_shim.so"})
        self.wait(lambda: os.path.exists(LVDS_FIFO), "ExportProtocol")
        env = {"LD_PRELOAD": " ".join(filter(None, [HERE + "/build/coding_shim.so", self.preload]))}
        env.update({"CODING_ERG_OVIP_" + (k if "LVDS_OBJECT" in k else "BTEL_" + k): str(v) for k, v in self.coding.items()})
        self.ec = self.qemu("ec", os.environ.get("NAC_EC", ROOTFS + "/usr/bin/ExportController"), env)
        self.wait(lambda: "Export server started" in self.log("ec"), "ExportController")
        time.sleep(1.5)
        return self

    def __exit__(self, *exc):
        for _name, p in reversed(self.procs):
            p.kill()
            p.wait()
        return False

    def spawn(self, name, argv, env=None):
        out = open(f"/tmp/{name}.out", "ab", buffering=0)
        master, slave = pty.openpty()          # a terminal: the guest's stdio stays line-buffered
        tty.setraw(slave)
        p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=slave, stderr=slave,
                             env=dict(os.environ, **(env or {})))
        os.close(slave)
        threading.Thread(target=self.drain, args=(master, out), daemon=True).start()
        self.procs.append((name, p))
        return p

    @staticmethod
    def drain(fd, out):
        while True:
            try:
                data = os.read(fd, 65536)
            except OSError:
                return
            if not data:
                return
            out.write(data)

    def qemu(self, name, binary, guest_env=None, args=()):
        guest_env = dict(guest_env or {}, **self.env_extra)
        argv = ["qemu-arm-static", "-L", ROOTFS, "-cpu", "cortex-a9"]
        for k, v in guest_env.items():
            argv += ["-E", f"{k}={v}"]
        return self.spawn(name, argv + [binary, *args], {"DLT_LOCAL_PRINT_MODE": "FORCE_ON", "LC_ALL": "C"})

    @staticmethod
    def has_thread(proc, name):
        base = f"/proc/{proc.pid}/task"
        try:
            return any(open(f"{base}/{t}/comm").read().strip() == name for t in os.listdir(base))
        except OSError:
            return False

    def wait(self, condition, what, timeout=20):
        end = time.monotonic() + timeout
        while not condition():
            if time.monotonic() > end:
                for name, _ in self.procs:
                    print(f"--- {name}\n{self.log(name)[-1500:]}")
                raise SystemExit(f"{what} did not start")
            time.sleep(0.05)

    def log(self, name):
        try:
            with open(f"/tmp/{name}.out" if name != "fb2" else "/tmp/fb2.log", "rb") as f:
                return f.read().decode("utf-8", "replace")
        except OSError:
            return ""

    def send(self, data, settle=1.2):
        fd = os.open(EXPORT_FIFO, os.O_WRONLY)
        os.write(fd, data)
        os.close(fd)
        time.sleep(settle)

    def car(self, command):
        with open("/tmp/control", "w") as f:
            f.write(command + "\n")

    def cluster(self, seconds):
        """Acknowledge every LVDS frame as it is sent, for `seconds`."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            expected = re.findall(r"invalid session count - expected:\s+(\d+)", self.log("ep"))
            n = int(expected[-1]) if expected else 1
            sent = self.log("fb2").count(" send ")
            for k in {n, n + 1, sent % 256, (sent + 1) % 256}:
                self.car(f"can=31F:40{k:02x}0000")
                time.sleep(0.03)
            self.car("can=31F:0000000000")
            time.sleep(0.15)

    def can(self, can_id=0x328):
        """CAN frames SensorFramework has handed to the VuC."""
        return [bytes.fromhex(h) for h in re.findall(rf" tx 0x{can_id:03x} ([0-9a-f]+)", self.log("bsi"))]
