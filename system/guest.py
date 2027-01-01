#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Bench helper for the running virtual NAC.
usage: guest.py [-d RUNDIR] sh 'command' [timeout] | shot FILE.png | tap X Y | key NAME [SECONDS] | car COMMAND |
                qmp '{json}' | wait-ready
key: a front panel key (climate nav car media apps config phone volume+ volume-), held SECONDS (0.2; 0.8 or more
is a long press, 5 a very long one, 10 a very very long one).
car: one command of the simulated car (../car/README.md)."""
import json, os, socket, sys, time, uuid

HERE = os.path.dirname(os.path.abspath(__file__))


def shell(run, cmd, timeout=60):
    s = socket.socket(socket.AF_UNIX)
    s.connect(f"{run}/sh.sock")
    mark = uuid.uuid4().hex[:8]
    s.sendall(f"stty -echo 2>/dev/null; echo B{mark}; {{ {cmd}\n}} 2>&1; echo E{mark}\n".encode())
    s.settimeout(1)
    out, end = b"", time.time() + timeout
    while time.time() < end and f"\nE{mark}".encode() not in out:
        try:
            chunk = s.recv(65536)
        except TimeoutError:
            continue
        if not chunk:           # QEMU gone: no more answer, and recv no longer waits
            break
        out += chunk
    text = out.decode(errors="replace").replace("\r", "")
    if f"B{mark}\n" in text:
        text = text.split(f"B{mark}\n", 1)[1]
    return text.split(f"E{mark}")[0]


def panel_drawn(pixels):
    """Whether a 1920x720 picture (RGB) has something on its left side, below the status bar. Nothing is there during
    the start, the brand's logo is in the middle. Then it depends on the brand (--car): Peugeot and DS fill it, Opel and
    Citroen only write the temperature, some 1400 points, of which one in four is looked at."""
    lit = 0
    for y in range(90, 620, 2):
        row = pixels[y * 5760:y * 5760 + 750]
        lit += sum(max(point) > 25 for point in zip(row[0::6], row[1::6], row[2::6]))
    return lit > 200


def wait_ready(run):
    """Create RUNDIR/ready once the stock HMI has drawn its left side panel. Applications may
    still be loading then. Uses its own QMP socket, so it does not block other clients."""
    while not os.path.exists(f"{run}/qmp-ready.sock"):
        time.sleep(1)
    qmp, shot = QMP(run, "qmp-ready.sock"), f"{run}/ready.ppm"
    end = time.monotonic() + 3600
    while True:
        if time.monotonic() > end:              # a system that never draws: no screen capture every 10 s for ever
            print("not ready after an hour: the left side panel was never drawn; no longer watched", flush=True)
            return
        time.sleep(10)
        qmp.cmd("screendump", filename=shot)
        with open(shot, "rb") as f:
            magic, size, depth, pixels = f.read().split(b"\n", 3)
        if int(size.split()[0]) == 1920 and panel_drawn(pixels):
            break
    os.remove(shot)
    open(f"{run}/ready", "w").close()


class QMP:
    def __init__(self, run, name="qmp.sock"):
        self.s = socket.socket(socket.AF_UNIX)
        self.s.connect(f"{run}/{name}")
        self.f = self.s.makefile("rw")
        self.f.readline()
        self.cmd("qmp_capabilities")

    def cmd(self, execute, **args):
        self.f.write(json.dumps({"execute": execute, "arguments": args}) + "\n")
        self.f.flush()
        while True:
            r = json.loads(self.f.readline())
            if "return" in r or "error" in r:
                return r

    def tap(self, x, y, hold=0.25, w=1920, h=720):
        def pos():
            return [{"type": "abs", "data": {"axis": "x", "value": x * 32767 // (w - 1)}},
                    {"type": "abs", "data": {"axis": "y", "value": y * 32767 // (h - 1)}}]
        btn = lambda down: {"type": "btn", "data": {"button": "left", "down": down}}
        self.cmd("input-send-event", events=pos())
        self.cmd("input-send-event", events=[btn(True)])
        time.sleep(hold)
        self.cmd("input-send-event", events=[btn(False)])



def wait_reading(s, seconds):
    """Waits, and reads the frames that car.py publishes: it hangs up on a client that does not, and its key with it."""
    end = time.monotonic() + seconds
    while (left := end - time.monotonic()) > 0:
        s.settimeout(left)
        try:
            if not s.recv(65536):
                sys.exit("car.py closed the connection")
        except TimeoutError:
            return


if __name__ == "__main__":
    a = sys.argv[1:]
    run = f"{HERE}/run"
    if a[:1] == ["-d"] and len(a) > 1:
        run, a = a[1], a[2:]
    if not a:
        sys.exit(__doc__)
    if a[0] == "sh":
        sys.stdout.write(shell(run, a[1], float(a[2]) if len(a) > 2 else 60))
    elif a[0] == "shot":
        print(QMP(run).cmd("screendump", filename=os.path.abspath(a[1]), format="png"))
    elif a[0] == "wait-ready":
        wait_ready(run)
    elif a[0] == "tap":
        QMP(run).tap(int(a[1]), int(a[2]))
    elif a[0] == "key" and len(a) > 1:
        with socket.socket(socket.AF_UNIX) as s:
            s.connect(f"{run}/can.sock")
            try:
                s.sendall(f"key {a[1]} down\n".encode())
                wait_reading(s, float(a[2]) if len(a) > 2 else 0.2)
            finally:                    # Ctrl-C lets go of the key
                s.sendall(f"key {a[1]} up\n".encode())
                wait_reading(s, 0.3)    # car.py reads the line before the socket closes
    elif a[0] == "car" and len(a) > 1:
        fd = os.open(f"{run}/control", os.O_WRONLY | os.O_NONBLOCK)
        os.write(fd, (" ".join(a[1:]) + "\n").encode())
        os.close(fd)
    elif a[0] == "qmp":
        print(QMP(run).cmd(**json.loads(a[1])))
    else:
        sys.exit(__doc__)
