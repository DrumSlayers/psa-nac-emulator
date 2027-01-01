#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Host side of the virtual NAC: plays the vehicle microcontroller behind vucd (guest).

  vuc_sys  lifecycle: tells the head unit "user on" (screen and HMI active)
  vuc_can  relayed to the virtual body computer ../car/bsi.py (climate state and buttons)
  others   accepted and logged, nothing answered

usage: car.py RUNDIR        car commands (see bsi.py) go to RUNDIR/control, log in RUNDIR/car.log

RUNDIR/can.sock (stream, several clients): one line per CAN frame, identifier and data in hex:
"tx 364 00001e78e0000000" sent by the head unit, "rx 350 ..." sent to it. What the head unit writes and the
microcontroller does not put on the bus (../car/vuc.py) is not there, but in RUNDIR/bsi.log; a frame of the car that it
does not pass on (most of those that have not changed) is not there either. A "rx ID DATA" line written by a client is
a frame on the car's bus, sent once (command can= of bsi.py; the body computer keeps sending its own state frames:
change the car's state through RUNDIR/control). In permissive mode (command vuc=open) all of it is there.

Front panel (the server says "caps rx key" to each new client):
  key NAME down|up   NAME: climate nav car media apps config phone (held 0.8 s or more = long press,
                     5 s = very long, 10 s = very very long, both sent while still held),
                     volume+ volume- (one knob step on "down")
  vuckey HEX         these bytes as one read() of /dev/vuc_key
  vuckey2 HEX        the same on /dev/vuc_key2 (volume, mute, standby)
"""
import contextlib
import os
import selectors
import signal
import socket
import struct
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, f"{HERE}/../car")
import vuc  # noqa: E402

BSI = os.environ.get("NAC_BSI") or f"{HERE}/../car/bsi.py"
NAMES = ["can", "sys", "key", "key2", "pers", "swl", "aud", "dia", "rad", "spy", "canspy", "engsnd", "tra", "rtp", "test"]
CAN, SYS, KEY, KEY2 = 0, 1, 2, 3
# /dev/vuc_key{,2} message (CommandReader of libHMIMasterLib and AudioSystemAdapter):
# 5, 1 key | 2 knob, key number, press type or signed steps
KEYS = {name: number for number, name in enumerate("climate nav car media apps config phone".split())}
PRESS, SHORT, LONG, VERY_LONG, VERY_VERY_LONG, RELEASE = 0, 5, 6, 7, 8, 9
# (seconds held, press type) sent during the press. ASSUMED: the real thresholds are in the VuC's firmware
VERY_LONG_TYPES = (5, VERY_LONG), (10, VERY_VERY_LONG)
GONE = object()          # owner of a key that is down, once its client has left
USER_ON = bytes([0xC1, 0x02, 0x02])      # RTP lifecycle frame: type 2, mode 2 (libNodeStateMachine)


def connect(path, kind=socket.SOCK_STREAM, timeout=60.0):
    end = time.monotonic() + timeout
    while True:
        s = socket.socket(socket.AF_UNIX, kind)
        try:
            s.connect(path)
            return s
        except OSError:
            s.close()
            if time.monotonic() > end:
                raise
            time.sleep(0.1)


def received_line(msg):
    """'rx 350 00..' for a CAN message to the head unit, else None."""
    frame = vuc.received(msg)
    return f"rx {frame[0]:x} {frame[1].hex()}\n".encode() if frame else None


def sent_line(msg, strict=True):
    """'tx 364 00..' for a message of the head unit that ends up on the bus, else None."""
    try:
        can_id, data, _ = vuc.gate(msg, strict)
    except vuc.Refused:
        return None
    return f"tx {can_id:x} {data.hex()}\n".encode()


def injected(line):
    """Command of bsi.py for a client's 'rx ID DATA' line, else None."""
    words = line.split()
    try:
        if len(words) != 3 or words[0] != b"rx":
            return None
        ident, data = int(words[1], 16), bytes.fromhex(words[2].decode())
        return f"can={ident:x}:{data.hex()}\n".encode() if 0 <= ident <= 0x7FF and len(data) <= 255 else None
    except ValueError:
        return None


def cancel(number, pending):
    """Takes what a key still had to send out of pending; returns how many messages."""
    waiting = [p for p in pending if p[1] == KEY and p[2][2] == number]
    for item in waiting:
        pending.remove(item)
    return len(waiting)


def key_messages(words, held, pending, client=None):
    """(device, message) list for a client's 'key NAME down|up' or 'vuckey[2] HEX' line; held: name -> (press time,
    client). What leaves later, if the key stays down, goes to pending: (time, device, message)."""
    if len(words) == 2 and words[0] in (b"vuckey", b"vuckey2"):
        try:
            message = bytes.fromhex(words[1].decode())
        except ValueError:
            return []
        if words[0] == b"vuckey2":
            return [(KEY2, message)]
        if len(message) > 3 and message[:2] == b"\x05\x01" and message[3] in (SHORT, LONG, RELEASE):
            cancel(message[2], pending)                 # released, in raw bytes
            for name in [n for n in held if KEYS[n] == message[2]]:
                del held[name]
        return [(KEY, message)]
    if len(words) != 3 or words[0] != b"key":
        return []
    name, down = words[1].decode(errors="replace"), words[2] == b"down"
    if name in ("volume+", "volume-"):
        return [(KEY2, bytes([5, 2, 0, 1 if name == "volume+" else 0xFF]))] if down else []
    if name not in KEYS:
        return []
    now = time.monotonic()
    waiting = cancel(KEYS[name], pending)
    if down:
        held[name] = now, client
        pending += [(now + s, KEY, bytes([5, 1, KEYS[name], t])) for s, t in VERY_LONG_TYPES]
        return [(KEY, bytes([5, 1, KEYS[name], PRESS]))]
    if name not in held:
        return []
    since, owner = held.pop(name)
    press = LONG if now - since >= 0.8 else SHORT
    release = (KEY, bytes([5, 1, KEYS[name], RELEASE]))
    if waiting < len(VERY_LONG_TYPES) and owner is not GONE:        # a very long press type has left already
        return [release]
    return [(KEY, bytes([5, 1, KEYS[name], press])), release]


def let_go(client, held, pending):
    """A client that leaves with a key down: no very long press leaves without it (Ctrl-C during "key car 12" opened
    the engineering menu), and one that has begun ends. Before that the key waits for its "up", which may come from
    another connection."""
    out = []
    for name in [name for name, (_, owner) in held.items() if owner is client]:
        if cancel(KEYS[name], pending) == len(VERY_LONG_TYPES):
            held[name] = held[name][0], GONE
        else:
            del held[name]
            out.append((KEY, bytes([5, 1, KEYS[name], RELEASE])))
    return out


def main(run):
    bsi_sock, control = f"{run}/bsi.sock", f"{run}/control"
    # told (SIGTERM) also when car.py is killed outright: it stayed, holding the lock of the run directory
    bsi = subprocess.Popen(["setpriv", "--pdeathsig", "TERM", "--",
                            sys.executable, BSI, "--socket", bsi_sock, "--control", control, "--log", f"{run}/bsi.log"],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    log = open(f"{run}/car.log", "w", buffering=1)
    try:
        link = connect(f"{run}/vuc-link.sock")
        sel = selectors.DefaultSelector()
        sel.register(link, selectors.EVENT_READ, "link")
        server = socket.socket(socket.AF_UNIX)
        server.bind(f"{run}/can.sock")
        server.listen()
        sel.register(server, selectors.EVENT_READ, "accept")
        clients = {}                     # socket -> partial line
        held = {}                        # front panel key -> (time it went down, client)
        can, buf, seen = None, b"", set()
        strict = True                    # the mode of the virtual car, which holds it: see vuc.MODE_QUERY
        pending = []                     # (time, device, data) to send to the guest
        # the CAN plugin says "ready" (42 00 ...) once, when it starts; bsi.py sends nothing to a connection that has
        # not said it, so a new connection to bsi.py hears it again from here
        plugin_ready = None

        def send(dev, data):
            link.sendall(struct.pack("<BBH", dev, 0, len(data)) + data)

        def press(dev, message):
            print(f"{time.strftime('%T')} {NAMES[dev]} tx {message.hex()}", file=log)
            send(dev, message)

        def drop(client):
            sel.unregister(client)
            del clients[client]
            client.close()
            for dev, message in let_go(client, held, pending):
                press(dev, message)

        def publish(line):
            for client in list(clients) if line else ():
                try:
                    client.send(line, socket.MSG_DONTWAIT | socket.MSG_NOSIGNAL)
                except OSError:
                    drop(client)         # gone or not reading

        while True:
            now = time.monotonic()
            for item in [p for p in pending if p[0] <= now]:
                pending.remove(item)
                (press if item[1] == KEY else send)(item[1], item[2])
            for key, _ in sel.select(max(0, min(p[0] for p in pending) - now) if pending else None):
                if key.data == "accept":
                    client = server.accept()[0]
                    sel.register(client, selectors.EVENT_READ, "client")
                    clients[client] = b""
                    with contextlib.suppress(OSError):          # it has sent its line and left: the line is read below
                        client.send(b"caps rx key\n", socket.MSG_NOSIGNAL)
                    continue
                if key.data == "client":
                    client = key.fileobj
                    if client not in clients:
                        continue
                    try:
                        data = client.recv(4096)
                    except OSError:
                        data = b""
                    if not data:
                        drop(client)
                        continue
                    *lines, clients[client] = (clients[client] + data).split(b"\n")
                    for line in lines:
                        if command := injected(line):
                            try:
                                fd = os.open(control, os.O_WRONLY | os.O_NONBLOCK)
                                try:
                                    os.write(fd, command)
                                finally:
                                    os.close(fd)
                            except OSError as e:
                                print(f"{time.strftime('%T')} {command!r} lost: {e}", file=log)
                        for dev, message in key_messages(line.split(), held, pending, client):
                            press(dev, message)
                    continue
                if key.data == "can":
                    data = can.recv(4096)
                    if data.startswith(b"vuc="):         # for this program, not for the head unit
                        strict = data != vuc.mode(False)
                    elif data:
                        send(CAN, data)
                        publish(received_line(data))
                    else:
                        sel.unregister(can)
                        can.close()
                        can, strict = None, True
                    continue
                chunk = link.recv(65536)
                if not chunk:
                    return
                buf += chunk
                while len(buf) >= 4:
                    dev, kind, size = struct.unpack("<BBH", buf[:4])
                    if len(buf) < 4 + size:
                        break
                    data, buf = buf[4:4 + size], buf[4 + size:]
                    if (dev, kind) not in seen or kind != 0:
                        print(f"{time.strftime('%T')} {NAMES[dev]} {('data', 'open', 'close')[kind]} {data.hex()}", file=log)
                        seen.add((dev, kind))
                    if dev == CAN:
                        if kind == 0 and data[:2] == b"\x42\x00":
                            plugin_ready = data
                        if can is None and kind != 2:
                            can = connect(bsi_sock, socket.SOCK_SEQPACKET)
                            sel.register(can, selectors.EVENT_READ, "can")
                            can.send(vuc.MODE_QUERY)
                            if kind == 0 and plugin_ready and data != plugin_ready:
                                can.send(plugin_ready)
                        if kind == 0:
                            can.send(data)
                            publish(sent_line(data, strict))
                    elif dev == SYS and kind == 0:
                        print(f"{time.strftime('%T')} sys rx {data.hex()}", file=log)
                        if data[:1] == b"\xc1" and not any(data[1:]):      # initial request of the lifecycle reader
                            pending += [(now + d, SYS, USER_ON) for d in (0.5, 5.0, 20.0)]
    finally:
        bsi.terminate()


if __name__ == "__main__":
    main(os.path.abspath(sys.argv[1]))
