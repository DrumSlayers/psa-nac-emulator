#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Virtual body computer (BSI) of the 508 II, behind the factory libCanPlugIn.so.

Listens on a SOCK_SEQPACKET unix socket that stands for /dev/vuc_can (vuc_shim.c)
and speaks the plugin's framing, one message per packet:

  SensorFramework -> VuC   42 00 00 00 00 01            ready
                           42 0f <catalogue>            catalogue type acknowledged
                           42 0d                        shutdown
                           42 01 <id:2 BE> <len> <data>      send this CAN frame
                           42 02 <id:2 BE> <len> <data>      send this long message (ISO-TP)
  VuC -> SensorFramework   02 0e <catalogue>            catalogue type (0 sent here)
                           02 01, 02 02, 02 03 ...      received CAN frame (vuc.py)

Of the frames the NAC sends, only those the real VuC puts on the bus reach the car (vuc.py); the others are logged as
"refused", with the line the VuC writes in its own log. vuc=open lifts these rules, both ways (vuc.py).

The car sends every frame the NAC receives, cyclically and on change; as the real VuC does, vuc.py passes most of them
on to the NAC only when they change (vehicle.py: their state, and what
the car does with the settings, presets, clock and buttons the NAC sends). The climate is modelled here: its state
goes into 0x350, 0x2AD and 0x0F6 (the latter with the outside temperature), and it reacts to the rising edges of
the button bits of 0x364 like the car.

Commands, one per line, on stdin or on --control FIFO:
  temp_l=N temp_r=N (code 0..22)  centre=N (0..7)  fan=N (0 auto, 1 off, 2..9)
  dir=N (651/652 raw)  ac=0|1|2 (raw 641)  off  auto  defrost  acmax  mute  unmute
  ext=N (outside temperature, whole degrees C)  reset (car back to its initial state)  show
  ignition=off|on|run  (frame 0x0F6: main status, engine, generator)
  sNNN=N or NAME=N  one signal of ../cockpit/can-table.txt, by number or name (0xID.NAME if several frames have it)
  0xID=HEX          the 8 bytes of a frame
  stop=ID[,ID...]|all  the car does not send these frames any more (after 5 s the VuC gives the NAC default values)
  resume=ID[,ID...]|all
  can=ID:HEX        a frame another device of the car sends, once (the car takes its own back at the next cycle)
  vuc=strict|open   the rules of the real VuC (strict, at each start), or every frame passes (vuc.py)
  sNNN, NAME, 0xID  without "=": writes the value the car holds in the log
  replay=FILE[,HH:MM:SS[,SPEED]]  a trip recorded by signal-recorder.py takes the car's place (replay.py), buttons then
  do nothing;  replay=off  back to the simulated car
"""
import argparse
import contextlib
import heapq
import json
import os
import selectors
import signal
import socket
import sys
import time

import vuc
from vehicle import Vehicle

# button signal id -> (byte, bit mask) in CAN 0x364
BUTTONS = {253: (0, 0x80), 254: (0, 0x40), 255: (0, 0x20), 256: (0, 0x10), 257: (0, 0x08), 258: (0, 0x04),
           259: (0, 0x02), 260: (0, 0x01), 261: (1, 0x80), 262: (1, 0x40), 263: (1, 0x20), 264: (1, 0x10),
           265: (1, 0x08), 266: (1, 0x04), 270: (2, 0x40), 278: (4, 0x01)}

FAN_AUTO, FAN_OFF, FAN_MIN, FAN_MAX = 0, 1, 2, 9
AC_ON, AC_DEFROST, AC_OFF = 0, 1, 2
DIR_AUTO, DIR_AUTO_VISIBILITY, DIR_NONE = 0, 1, 9
# direction buttons toggle a bit; 651 raw value <-> set of bits (face 1, feet 2, windscreen 4)
DIR_BIT = {260: 1, 259: 2, 261: 4}
DIR_RAW = {0: DIR_NONE, 1: 3, 2: 2, 3: 5, 4: 4, 5: 7, 6: 6, 7: 8}
DIR_MASK = {raw: mask for mask, raw in DIR_RAW.items() if mask}
# ignition=...: MAIN_STATUS (s410), POWERTRAIN_STATUS (s409) and GEN_STATUS (s402) of 0x0F6; "run" as recorded in the car
IGNITION = {"off": (0, 0, 0), "on": (1, 0, 0), "run": (1, 2, 1)}


class Car:
    """The climate state, as the car reports it. Rules marked INFERRED were never observed."""

    def __init__(self):
        self.state = {"centre": 3, "temp_l": 11, "temp_r": 11, "ac": AC_ON, "acmax": 0, "fan": FAN_AUTO,
                      "dir_l": DIR_AUTO, "dir_r": DIR_AUTO, "recirc": 0, "aqs": 0, "mono": 0}
        self.auto_level = 3          # raw fan the automatic mode is blowing at (INFERRED)
        self.before_max = None       # (temp_l, temp_r, ac) restored by the second A/C MAX press
        self.before_defrost = None
        self.before_off = FAN_AUTO   # fan restored when the climate comes back on
        self.ext_temp = 15           # outside temperature, degrees C

    def frames(self, base=None):
        """(frame, 8 bytes) of the climate, laid over `base` ({frame: bytes}): the rest of each frame is kept."""
        s = self.state
        fields = {      # frame -> (byte from 0, shift, width, value)
            0x350: ((0, 2, 2, s["ac"]), (3, 7, 1, s["acmax"]), (3, 6, 1, s["mono"]), (3, 0, 5, s["temp_l"]),
                    (4, 0, 5, s["temp_r"]), (5, 7, 1, s["aqs"]), (5, 4, 3, 3 if s["recirc"] else 1),
                    (5, 0, 4, s["fan"]), (6, 4, 4, s["dir_l"]), (6, 0, 4, s["dir_r"])),     # signals 641..652
            0x2AD: ((0, 2, 3, s["centre"]),),                                                 # signal 634
            # signal 407 (driver on the left) and 405
            0x0F6: ((7, 4, 2, 1), (6, 0, 8, (self.ext_temp + 40) * 2)),
        }
        out = []
        for can_id, items in fields.items():
            frame = bytearray((base or {}).get(can_id, bytes(8)))
            for byte, shift, width, value in items:
                mask = (1 << width) - 1
                frame[byte] = frame[byte] & ~(mask << shift) & 0xFF | (value & mask) << shift
            out.append((can_id, bytes(frame)))
        return out

    def set_dir(self, raw):
        self.state["dir_l"] = self.state["dir_r"] = raw

    def leave_max(self):
        self.state["acmax"] = 0
        self.before_max = None

    def auto(self):
        """A/C on, fan and both directions automatic (observed)."""
        self.state["ac"], self.state["fan"] = AC_ON, FAN_AUTO
        self.set_dir(DIR_AUTO)

    def is_off(self):
        return self.state["fan"] == FAN_OFF

    def off(self):
        """The OFF key. Again, or any other key: back on as before (owner's manual; seen in the car)."""
        if self.is_off():
            self.wake()
        else:
            self.before_off, self.state["fan"] = self.state["fan"], FAN_OFF

    def wake(self):
        self.state["fan"] = self.before_off

    def defrost(self):
        """Front demist button (not on 0x364). Observed: 650=8, 651=1, 641=1; again: A/C + auto."""
        if self.before_defrost is None:
            self.before_defrost = True
            self.state["ac"], self.state["fan"] = AC_DEFROST, 8
            self.set_dir(DIR_AUTO_VISIBILITY)
        else:
            self.before_defrost = None
            self.auto()

    def press(self, button):
        s = self.state
        if self.is_off():            # the press only switches it back on
            self.wake()
            return
        if button in (253, 254, 255, 256):
            key = "temp_l" if button in (253, 254) else "temp_r"
            step = 1 if button in (253, 255) else -1
            s[key] = min(22, max(0, s[key] + step))
            self.leave_max()         # INFERRED
        elif button in (257, 258):
            step = 1 if button == 257 else -1
            level = self.auto_level if s["fan"] == FAN_AUTO else s["fan"]
            s["fan"] = min(FAN_MAX, max(FAN_MIN, level + step))   # floor at level 1: INFERRED
        elif button in DIR_BIT:
            mask = DIR_MASK.get(s["dir_l"], 0) ^ DIR_BIT[button]
            # seen in the car: from automatic, the pressed outlet only; the last one removed, automatic again
            self.set_dir(DIR_RAW[mask] if mask else DIR_AUTO)
        elif button == 265:
            s["ac"] = AC_ON if s["ac"] == AC_OFF else AC_OFF
        elif button == 266:
            self.auto()              # already automatic: nothing changes (seen in the car)
        elif button == 270:
            if self.before_max is None:
                self.before_max = (s["temp_l"], s["temp_r"], s["ac"])
                s["temp_l"] = s["temp_r"] = 0
                s["ac"], s["acmax"] = AC_ON, 1
            else:
                s["temp_l"], s["temp_r"], s["ac"] = self.before_max
                self.leave_max()
        elif button == 278:
            self.off()
        elif button == 262:
            s["recirc"] ^= 1
        elif button == 263:
            s["aqs"] ^= 1
        elif button == 264:
            s["mono"] ^= 1

    def command(self, key, value):
        """A change made on the car side."""
        if value is None:
            if self.is_off():
                self.wake()
                return
            {"off": self.off, "auto": self.auto, "defrost": self.defrost, "acmax": lambda: self.press(270)}[key]()
            return
        value = int(value)
        if key == "ext":
            if not -40 <= value <= 85:
                raise ValueError("out of range")
            self.ext_temp = value
            return
        limit = {"centre": 7, "temp_l": 22, "temp_r": 22, "fan": FAN_MAX, "ac": AC_OFF, "dir": DIR_NONE}[key]
        if not 0 <= value <= limit:
            raise ValueError("out of range")
        if key == "dir":
            self.set_dir(value)
        else:
            self.state[key] = value


class Bsi:
    def __init__(self, args):
        self.delay = args.delay / 1000
        self.car = Car()
        self.vehicle = Vehicle()
        self.vuc = vuc.Receiver()
        self.strict = True           # the rules of the real VuC (vuc.py); the one place that holds the mode
        self.watchers = set()        # sockets told of the mode (vuc.MODE_QUERY)
        self.muted = False
        self.replay = None
        self.presses = {}
        self.peer = None
        self.ready = False
        self.buttons = bytes(8)      # last 0x364 seen
        self.timers = []             # (due, sequence, button)
        self.sequence = 0
        self.send_state()
        self.log_file = open(args.log, "a", buffering=1) if args.log else None
        self.selector = selectors.DefaultSelector()
        if os.path.exists(args.socket):
            os.unlink(args.socket)
        self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self.listener.bind(args.socket)
        self.listener.listen(2)
        self.selector.register(self.listener, selectors.EVENT_READ, self.accept)
        if args.control:
            if not os.path.exists(args.control):
                os.mkfifo(args.control, 0o600)
            # read-write: the FIFO never reaches end of file between two writers
            self.add_input(os.open(args.control, os.O_RDWR | os.O_NONBLOCK))
        try:
            self.add_input(sys.stdin.fileno())
        except (PermissionError, ValueError, OSError):
            pass                     # /dev/null or closed: the FIFO is enough

    def log(self, text):
        line = f"{time.monotonic():.3f} {text}\n"
        sys.stdout.write(line)
        sys.stdout.flush()
        if self.log_file:
            self.log_file.write(line)

    def add_input(self, fd):
        buffer = bytearray()

        def readable(_):
            data = os.read(fd, 4096)
            if not data:
                self.selector.unregister(fd)
                return
            buffer.extend(data)
            while (end := buffer.find(b"\n")) >= 0:
                line = buffer[:end].decode("ascii", "replace").strip()
                del buffer[:end + 1]
                if line:
                    self.command(line)

        self.selector.register(fd, selectors.EVENT_READ, readable)

    def command(self, line):
        key, _, value = line.partition("=")
        try:
            if line == "show":
                self.log("show " + json.dumps(dict(self.car.state, muted=self.muted, ready=self.ready,
                                                   presses=self.presses), sort_keys=True))
                return
            if key == "replay":
                self.replay = None
                if value != "off":
                    from replay import Replay
                    path, start, speed = (value.split(",") + ["", ""])[:3]
                    replay = Replay(path, start or None, float(speed or 1))
                    replay.start(time.monotonic())
                    self.replay = replay
                    self.log(f"replay of {len(replay.changes)} changes, {replay.length:.0f} s")
                self.send_state()
                return
            if line in ("mute", "unmute"):
                self.muted = line == "mute"
            elif key == "ignition":
                main, engine, generator = IGNITION[value]
                for signal, state in (("s410", main), ("s409", engine), ("s402", generator)):
                    self.vehicle.set(signal, state)
            elif line == "reset":
                self.car, self.muted, self.presses, self.timers = Car(), False, {}, []
                self.vehicle.reset()
                self.send_state()
            elif not _ and (key.startswith("0x") or key[:1].isupper() or (key[:1] == "s" and key[1:].isdigit())):
                held = (self.vehicle.frames[int(key, 16)].hex() if key.startswith("0x") and "." not in key
                        else self.vehicle.value(key))
                self.log(f"value {key} {held}")
                return
            elif key in ("stop", "resume"):
                ids = list(self.vehicle.frames) if value == "all" else [int(i, 16) for i in value.split(",")]
                if unknown := [f"{i:03X}" for i in ids if i not in self.vehicle.frames]:
                    raise ValueError(f"the car does not send {', '.join(unknown)}")
                getattr(self.vehicle, key)(*ids)
            elif key == "vuc":
                self.set_strict(vuc.MODES[value])
            elif key == "can":
                can_id, data = value.split(":")
                can_id, data = int(can_id, 16), bytes.fromhex(data)
                if not 0 <= can_id <= 0x7FF or len(data) > 255:
                    raise ValueError("11-bit identifier and 255 bytes at most")
                self.transmit(can_id, data)
            elif key.startswith("0x") and "." not in key:
                data = bytes.fromhex(value)
                if len(data) != 8:
                    raise ValueError("8 bytes")
                self.vehicle.set_frame(int(key, 16), data)
            elif key[:1].isupper() or "." in key or (key[:1] == "s" and key[1:].isdigit()):
                self.vehicle.set(key, int(value, 0))
            else:
                self.car.command(key, value or None)
                self.send_state()
            self.log("command " + line)
        except (KeyError, ValueError, OSError):
            self.log("bad command " + line)

    def set_strict(self, strict):
        self.strict = strict
        for conn in list(self.watchers):
            self.tell_mode(conn)

    def tell_mode(self, conn):
        with contextlib.suppress(OSError):          # gone: found at its next read
            conn.send(vuc.mode(self.strict), socket.MSG_DONTWAIT | socket.MSG_NOSIGNAL)

    def accept(self, _):
        conn, _address = self.listener.accept()
        self.drop()
        self.peer = conn
        self.vuc.nac_starts()        # a new plugin: taken for that
        self.selector.register(conn, selectors.EVENT_READ, self.receive)
        self.log("plugin connected")

    def drop(self):
        if self.peer:
            self.selector.unregister(self.peer)
            self.peer.close()
            self.peer = None
            self.watchers.clear()
            self.ready = False
            self.buttons = bytes(8)
            self.log("plugin gone")

    def send(self, message):
        """Whether the plugin has it."""
        if self.peer:
            try:
                self.peer.send(message, socket.MSG_DONTWAIT)
                return True
            except BlockingIOError:
                # reader behind (SensorFramework under qemu-arm on a loaded PC, a paused virtual machine): this
                # frame is skipped; the caller makes the VuC forget it, so that the next cycle carries it even if it
                # has not changed. Dropping the plugin here left the car silent for
                # the rest of the session, as the plugin says "ready" only once.
                pass
            except OSError:
                self.drop()
        return False

    def transmit(self, can_id, data, now=None):
        """A frame on the car's bus: the VuC passes it on to the NAC, or not."""
        message = self.vuc.message(can_id, data, self.ready, now, self.strict)
        if message and not self.send(message):
            self.vuc.forget(can_id)

    def flush_defaults(self, now):
        """What the VuC gives for the frames the car has stopped sending."""
        given = []
        for can_id, message in self.vuc.defaults(self.ready, now, self.strict):
            if self.send(message):
                given.append(f"0x{can_id:03x}")
            else:
                self.vuc.forget(can_id)
        if given:
            self.log("default values for " + " ".join(given))

    # A real ECU never sends the same frame twice within a millisecond. The NAC's CAN plugin hands
    # frames to several buffers and threads: such a burst comes out in the wrong order (measured:
    # 14 bursts of 25 at 0 ms, 1 of 25 at 2 ms). vehicle.py keeps 20 ms between two sendings of a frame.
    def send_state(self):
        """The climate state into the car's frames: what changed leaves at once."""
        for can_id, data in self.car.frames(self.vehicle.frames):
            if data != self.vehicle.frames.get(can_id):
                self.vehicle.set_frame(can_id, data)

    def flush_vehicle(self, now):
        for can_id, data in self.vehicle.due(now):
            if not self.replay:
                self.transmit(can_id, data, now)

    def flush_replay(self, now):
        ended = self.replay.finished
        for can_id, data in self.replay.frames(now):
            if can_id not in self.vehicle.stopped:
                self.transmit(can_id, data, now)
        # a recording holds the changes, not each frame the car sent: it never says that a frame had stopped
        for can_id in self.vuc.heard.keys() - self.vehicle.stopped:
            self.vuc.present(can_id, now)
        if self.replay.finished and not ended:
            self.log("replay finished, last values held")

    def receive(self, conn):
        try:
            message = conn.recv(512)
        except OSError:
            message = b""
        if not message:
            self.drop()
            return
        if message == vuc.MODE_QUERY:
            self.watchers.add(conn)
            self.tell_mode(conn)
            return
        kind = message[1] if len(message) > 1 and message[0] == 0x42 else None
        if kind == 0x00:
            self.log("plugin ready")
            self.ready = True
            self.send(bytes((0x02, 0x0E, 0)))
            self.vehicle.resend()
        elif kind == 0x0F:
            self.log(f"catalogue {message[2]} acknowledged")
        elif kind == 0x0D:
            self.log("plugin shutdown")
        elif kind in (0x01, 0x02, 0x03, 0x04):
            try:
                can_id, data, refusal = vuc.gate(message, self.strict)
            except vuc.Refused as why:
                self.log(f"refused {message.hex()} {why}")
                return
            if refusal:
                self.log(f"let through {message.hex()} (a real car refuses it) {refusal}")
            self.log(f"tx 0x{can_id:03x} {data.hex()}")
            self.vehicle.on_tx(can_id, data)
            if can_id == 0x364 and len(data) == 8:
                self.frame_364(data)
        else:
            self.log("unknown message " + message.hex())

    def frame_364(self, data):
        for button, (byte, bit) in BUTTONS.items():
            was, now = self.buttons[byte] & bit, data[byte] & bit
            if was == now:
                continue
            if not now:
                self.log(f"release {button}")
                continue
            self.presses[button] = self.presses.get(button, 0) + 1
            self.log(f"press {button}" + (" ignored (muted)" if self.muted else ""))
            if not self.muted:
                self.sequence += 1
                heapq.heappush(self.timers, (time.monotonic() + self.delay, self.sequence, button))
        self.buttons = data

    def run(self):
        while True:
            due = min([self.vehicle.next_due()] + [t[0] for t in self.timers[:1]]
                      + ([self.replay.due()] if self.replay else []))
            for key, _ in self.selector.select(min(0.1, max(0, due - time.monotonic()))):   # 0.1: flush_defaults
                key.data(key.fileobj)
            now = time.monotonic()
            while self.timers and self.timers[0][0] <= now:
                button = heapq.heappop(self.timers)[2]
                self.car.press(button)
                self.log(f"applied {button}")
                self.send_state()
            self.flush_vehicle(time.monotonic())
            if self.replay:
                self.flush_replay(time.monotonic())
            self.flush_defaults(time.monotonic())


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--socket", required=True, help="unix socket standing for /dev/vuc_can")
    parser.add_argument("--control", help="FIFO for car-side commands (created if missing)")
    parser.add_argument("--log", help="also append every event to this file")
    parser.add_argument("--delay", type=int, default=120, help="reaction time to a button, ms")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    signal.signal(signal.SIGINT, lambda *_: sys.exit(0))
    Bsi(parser.parse_args()).run()


if __name__ == "__main__":
    main()
