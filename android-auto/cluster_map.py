#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""The map of the cluster: receives the video that feature 06 sends to the CIROCCO, in place of its decoder.

    cluster_map.py <tmp folder of the bench> <output.h264>    records the messages (length on 4 bytes, then data)
"""
import os
import socket
import sys


def listen(tmp, kind=socket.SOCK_SEQPACKET):
    path = os.path.join(tmp, "nacu06-cluster.sock")
    if os.path.lexists(path):
        os.unlink(path)
    s = socket.socket(socket.AF_UNIX, kind)
    s.bind(path)
    s.listen(2)
    return s


if __name__ == "__main__":
    s = listen(sys.argv[1])
    with open(sys.argv[2], "wb", buffering=0) as out:
        while True:
            c, _ = s.accept()
            print("the library is connected", flush=True)
            n = 0
            while data := c.recv(1 << 20):
                out.write(len(data).to_bytes(4, "little") + data)
                n += 1
                if n < 6:
                    print(len(data), data[:48].hex(), flush=True)
            print("disconnected after", n, "messages", flush=True)
