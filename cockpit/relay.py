#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Takes the place of bsi.py in a NAC (NAC_BSI of system/car.py, virtual-sf.sh of the bench) and relays to
the single car of the cockpit (COCKPIT_VUC, see bus.py). Same arguments as bsi.py.
"""
import argparse
import os
import selectors
import signal
import socket
import sys


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--socket", required=True)
    ap.add_argument("--control")
    ap.add_argument("--log")                     # the cockpit's car keeps the log
    ap.add_argument("--delay")
    args = ap.parse_args()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    car = os.environ["COCKPIT_VUC"]
    sel = selectors.DefaultSelector()
    if os.path.exists(args.socket):
        os.unlink(args.socket)
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    listener.bind(args.socket)
    listener.listen(1)
    sel.register(listener, selectors.EVENT_READ, None)

    def connect():
        s = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        s.connect(car)
        return s

    commands = None                              # link for the "control" FIFO, no plugin behind it
    if args.control:
        if not os.path.exists(args.control):
            os.mkfifo(args.control, 0o600)
        sel.register(os.open(args.control, os.O_RDWR | os.O_NONBLOCK), selectors.EVENT_READ, "control")
        commands = connect()
        sel.register(commands, selectors.EVENT_READ, "car")
    peer = {}                                    # socket <-> its twin
    text = b""
    while True:
        for key, _ in sel.select():
            if key.data is None:
                nac, up = listener.accept()[0], connect()
                peer[nac], peer[up] = up, nac
                sel.register(nac, selectors.EVENT_READ, "peer")
                sel.register(up, selectors.EVENT_READ, "peer")
            elif key.data == "control":
                *lines, text = (text + os.read(key.fd, 4096)).split(b"\n")
                for line in lines:
                    if line.strip():
                        commands.send(b"cmd " + line.strip())
            elif key.data == "car":              # the car sends nothing to an absent plugin, or it is leaving
                if not key.fileobj.recv(4096):
                    sys.exit("relay: the cockpit's car is gone")
            elif key.fileobj in peer:
                conn = key.fileobj
                other = peer[conn]
                data = conn.recv(4096)
                if data:
                    other.send(data)
                    continue
                for s in (conn, other):
                    sel.unregister(s)
                    del peer[s]
                    s.close()


if __name__ == "__main__":
    main()
