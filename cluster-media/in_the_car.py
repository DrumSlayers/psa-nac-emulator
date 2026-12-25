#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""ExportProtocol, ExportController and MediaApp's export calls in a virtual car that already
runs (the cockpit's: factory SensorFramework and NodeStateManager). To be run inside that car's
user, mount and IPC namespaces (../cockpit/nac_music.py does it).

usage: in_the_car.py RUN BUS
  RUN  directory for log/ and fb2/ (the frames sent to the cluster)
  BUS  socket of the car's system bus
stdin:  "feature 0|1"  (re)start ExportProtocol and ExportController, the factory's or those of nac_unchained 1.6
        "track TAB title TAB album TAB artist TAB cover"  one track, as MediaApp exports it
stdout: "ready 0|1"  ExportController serves
The end of stdin stops everything.
"""
import os
import pty
import signal
import subprocess
import sys
import threading
import time
import tty
from contextlib import suppress

from nac import AUDIO_AA, CAR_CODING, HERE, LVDS_FIFO, ROOTFS, AudioShm, Stack

UPDATED = HERE + "/../data/rootfs-mods"                  # the NAC's system with nac_unchained 1.6, feature 10 on
APPNAME = "Spotify"                              # the phone's music application, object 12


class Car(Stack):
    def __init__(self, run):
        super().__init__(coding=CAR_CODING)
        self.run = run

    def spawn(self, name, argv, env=None):
        """As Stack.spawn, logs in RUN/log, lines watched; killed with us."""
        out = open(f"{self.run}/log/{name}.log", "wb", buffering=0)
        master, slave = pty.openpty()
        tty.setraw(slave)
        p = subprocess.Popen(["setpriv", "--pdeathsig", "KILL", "--", *argv],
                             stdin=subprocess.PIPE if name == "mediaapp" else subprocess.DEVNULL,
                             stdout=slave, stderr=slave, env=dict(os.environ, **(env or {})))
        os.close(slave)
        threading.Thread(target=self.follow, args=(master, out), daemon=True).start()
        self.procs.append((name, p))
        return p

    def follow(self, fd, out):
        while True:
            try:
                data = os.read(fd, 65536)
            except OSError:
                return
            if not data:
                return
            out.write(data)

    def log(self, name):
        try:
            with open(f"{self.run}/log/{name}.log", "rb") as f:
                return f.read().decode("utf-8", "replace")
        except OSError:
            return ""

    def __enter__(self):
        AudioShm().set(AUDIO_AA)
        self.ep = self.ec = self.mediaapp = None
        return self

    def programs(self, updated):
        system = UPDATED if updated else ROOTFS
        for name, p in (("ec", self.ec), ("ep", self.ep)):
            if p:
                p.kill()
                p.wait()
                self.procs.remove((name, p))
        with suppress(FileNotFoundError):
            os.unlink(LVDS_FIFO)
        self.ep = self.qemu("ep", system + "/usr/bin/ExportProtocol",
                            {"LD_PRELOAD": HERE + "/build/fb2_shim.so", "FB2_DIR": f"{self.run}/fb2"})
        self.wait(lambda: os.path.exists(LVDS_FIFO), "ExportProtocol")
        env = {"LD_PRELOAD": HERE + "/build/coding_shim.so"}
        env.update({"CODING_ERG_OVIP_" + (k if "LVDS_OBJECT" in k else "BTEL_" + k): str(v)
                    for k, v in self.coding.items()})
        self.ec = self.qemu("ec", system + "/usr/bin/ExportController", env)
        self.wait(lambda: "Export server started" in self.log("ec"), "ExportController")
        time.sleep(1.5)
        if not self.mediaapp:                    # MediaApp starts after it, and lives on
            self.mediaapp = self.qemu("mediaapp", HERE + "/build/mediaapp")
            time.sleep(1.5)
        # AndroidAutoApp's own CAN text ("Android Auto") is not played: under this car's real NodeStateManager
        # (HmiSessionState 3, not the bench's 2) ExportController offers no SendSignals on D-Bus
        say(f"ready {int(updated)}")

    def play(self, title, album, artist, cover):
        self.mediaapp.stdin.write("\t".join((APPNAME, title, album, artist, cover)).encode() + b"\n")
        self.mediaapp.stdin.flush()


def say(text):
    print(text, flush=True)


def main():
    run, bus = sys.argv[1:]
    os.environ["DBUS_SYSTEM_BUS_ADDRESS"] = f"unix:path={bus}"
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    for d in ("log", "fb2"):
        os.makedirs(f"{run}/{d}", exist_ok=True)
    with Car(run) as car:
        for line in sys.stdin:
            word, _, rest = line.rstrip("\n").partition("\t" if line.startswith("track") else " ")
            if word == "feature":
                car.programs(rest == "1")
            elif word == "track":
                car.play(*rest.split("\t"))


if __name__ == "__main__":
    main()
