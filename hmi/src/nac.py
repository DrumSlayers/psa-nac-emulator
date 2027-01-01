#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Bench client of the factory screens: nac.py [-d RUN] shot FILE | tap X Y | key NAME | car CMD... |
surfaces | wait-ready"""
import os, socket, sys, time

args = sys.argv[1:]
RUN = f"{os.environ.get('XDG_RUNTIME_DIR', '/tmp')}/nac-emu-hmi"
if args[:1] == ["-d"]:
    RUN, args = args[1], args[2:]


def send(sock, line, reply=False):
    s = socket.socket(socket.AF_UNIX)
    s.connect(f"{RUN}/{sock}")
    s.sendall(line.encode() + b"\n")
    out = b""
    if reply:
        s.settimeout(3)
        while not out.endswith(b".\n"):
            chunk = s.recv(4096)
            if not chunk:       # screend gone mid-reply: recv gives b"" at once, forever
                sys.exit("the compositor closed the connection")
            out += chunk
    s.close()
    return out.decode()


def shot(path):
    from PIL import Image
    with open(f"{RUN}/screen/frame", "rb") as f:
        while True:
            f.seek(0)
            _, w, h, seq, _, _ = __import__("struct").unpack("<4s5I", f.read(24))
            data = f.read(w * h * 4)
            f.seek(12)
            if not seq & 1 and int.from_bytes(f.read(4), "little") == seq:
                break
            time.sleep(0.01)
    Image.frombuffer("RGB", (w, h), data, "raw", "BGRX", 0, 1).save(path)


if not args:
    sys.exit(__doc__)
cmd, rest = args[0], args[1:]
if cmd == "shot":
    shot(rest[0])
elif cmd == "tap":
    send("screen/ctl", f"down {rest[0]} {rest[1]}")
    time.sleep(0.15)
    send("screen/ctl", "up")
elif cmd == "key":
    with socket.socket(socket.AF_UNIX) as s:        # one connection: a very long press ends with its client
        s.connect(f"{RUN}/keys.sock")
        s.sendall(f"key {rest[0]} down\n".encode())
        time.sleep(float(rest[1]) if rest[1:] else 0.15)
        s.sendall(f"key {rest[0]} up\n".encode())
elif cmd == "car":
    send("keys.sock", "car " + " ".join(rest))
elif cmd == "surfaces":
    print(send("screen/ctl", "surfaces", True), end="")
elif cmd == "wait-ready":
    while not os.path.exists(f"{RUN}/ready"):
        time.sleep(0.2)
else:
    sys.exit(__doc__)
