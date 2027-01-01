# SPDX-License-Identifier: GPL-3.0-or-later
"""The rest of the car: every CAN frame the NAC receives, one state per frame, sent cyclically.

The state starts from profile.txt (a Peugeot 508 II at standstill with the engine running, made anonymous), or
from profile.local.txt when you made one from a recording of your own car (../tools/profile-from-recording.py).
Another car chosen (NAC_CAR, models.py) changes the few signals that go with it, or, when there is one, starts from
the state recorded in such a car (profile-MODEL.txt); profile.local.txt wins over it.
Signals are those of ../cockpit/can-table.txt, addressed by number ("s573") or by name ("DISTANCE_UNIT",
"0x260.DISTANCE_UNIT" when several frames have that name).

What the car does with the frames the NAC sends. The pairs have the same layout on both sides (read in the NAC's
table); that the car answers this way was not observed, it is INFERRED from that symmetry:
  0x15B settings        -> 0x260   language and units when their "valid" bit is set, vehicle settings likewise
  0x21B settings 2      -> 0x220   the signals the NAC changes
  0x19B, 0x1DB presets  -> 0x267, 0x2A7   likewise
  0x39B clock update    -> 0x276   the clock then runs from that time (before: the time of the PC)
  0x1A9 buttons         -> trip 1 and trip 2 back to zero (0x2A1, 0x261); a press on a function's button turns
                           its light on or off in 0x227 (parking aid, blind spot, lane, Stop & Start...)
"""
import os
import re
import time
from pathlib import Path

import models

HERE = Path(__file__).resolve().parent
TABLE = HERE.parent / "cockpit/can-table.txt"
PROFILES = (HERE / "profile.local.txt", HERE / "profile.txt")
GAP = 0.02              # never the same frame twice faster (see bsi.py)

# request frame of the NAC -> state frame of the car, same layout
MIRRORS = {0x21B: 0x220, 0x19B: 0x267, 0x1DB: 0x2A7}
# 0x15B -> 0x260: (byte, bit) of the "valid" bit -> the fields it covers, as (byte, bit, length)
SETTINGS = {(1, 7): ((1, 6, 5), (1, 1, 1), (1, 0, 1), (2, 7, 1), (2, 6, 1)),      # language and units
            (2, 2): ((2, 5, 3), (2, 1, 2)) + tuple((byte, 7, 8) for byte in range(3, 9))}
# 0x1A9: (byte, bit) of a button -> (byte, bit, length) of its light in 0x227
LIGHTS = {(1, 2): (4, 6, 2), (4, 5): (3, 1, 2), (4, 4): (2, 5, 2), (4, 3): (4, 4, 1), (4, 2): (1, 7, 2),
          (7, 7): (4, 3, 2)}
TRIP_RESETS = {(1, 1): 0x2A1, (1, 0): 0x261}
CLOCK = ((1, 6, 7), (2, 3, 4), (3, 5, 6), (4, 4, 5), (5, 5, 6))       # year, month, day, hour, minute: both frames


def get(data, byte, bit, length):
    """Big-endian value whose top bit is bit `bit` (7 = most significant) of byte `byte` (1 = first)."""
    shift = 8 * len(data) - ((byte - 1) * 8 + 7 - bit) - length
    return int.from_bytes(data, "big") >> shift & (1 << length) - 1


def put(buf, byte, bit, length, value):
    shift = 8 * len(buf) - ((byte - 1) * 8 + 7 - bit) - length
    mask = (1 << length) - 1
    buf[:] = (int.from_bytes(buf, "big") & ~(mask << shift) | (int(value) & mask) << shift).to_bytes(len(buf), "big")


def load_table(path=TABLE):
    """{number: (frame, byte, bit, length, name)} and {frame: name} of what the NAC receives, 8 bytes at most."""
    signals, frames, can_id = {}, {}, None
    for line in path.read_text().splitlines():
        if m := re.match(r"## (TX|RX) 0x([0-9A-F]+) (\S+)", line):
            can_id = int(m[2], 16) if m[1] == "RX" and m[2] != "FFFF" else None
            if can_id is not None:
                frames[can_id] = "" if m[3] == "?" else m[3]
        elif can_id is not None and (m := re.match(r"\s+s(\d+) bit=(\d+)\.(\d) len=(\d+) ?(\S*)", line)):
            byte, bit, length = int(m[2]), int(m[3]), int(m[4])
            if (byte - 1) * 8 + 7 - bit + length <= 64:
                signals[int(m[1])] = (can_id, byte, bit, length, m[5])
    return signals, frames


def load_profile(paths=PROFILES):
    """{frame: (period in seconds, bytearray)} of the first file that exists."""
    out = {}
    for path in paths:
        if path.exists():
            for line in path.read_text().splitlines():
                words = line.split("#")[0].split()
                if len(words) >= 3:
                    out[int(words[0], 16)] = (int(words[1]) / 1000, bytearray.fromhex(words[2]))
            break
    return out


def profile_paths(spec):
    """Where the state of the car `spec` is read, the first file that exists: the user's, the recorded one of that
    car, the emulator's."""
    recorded = models.state_file(spec)
    return (PROFILES[0], *([recorded] if recorded else []), *PROFILES[1:])


class Vehicle:
    def __init__(self, profile=None, clock=time.time):
        self.signals, self.names = load_table()
        self.given = profile            # a caller's own state: a choice then only changes its signals
        self.choice = os.environ.get("NAC_CAR", "")
        self.profile = load_profile(profile_paths(self.choice)) if profile is None else profile
        self.wall = clock
        self.dropped = set()
        self.reset()

    def reset(self):
        kept = {can_id: state for can_id, state in self.profile.items() if can_id not in self.dropped}
        self.frames = {can_id: bytearray(data) for can_id, (_, data) in kept.items()}
        self.period = {can_id: period for can_id, (period, _) in kept.items()}
        self.due_at = dict.fromkeys(self.frames, 0.0)
        self.sent = {}
        self.stopped = set()         # frames the car does not send for now
        self.seen = {}               # last content of each frame the NAC sent
        self.clock_offset = 0.0
        self.choose(self.choice)
        self.tick_clock()

    def choose(self, spec):
        """The signals of the car `spec` (models.py) in place of the profile's, "" the profile's own."""
        self.choice = spec
        wanted = models.signals(spec)
        if self.given is None:
            paths = profile_paths(spec)
            profile = load_profile(paths)
            if profile != self.profile:
                self.profile = profile
                self.reset()            # comes back here, with that state
                return
            recorded = models.state_file(spec)
            if recorded and next(path for path in paths if path.exists()) == recorded:
                wanted = {}             # a recorded car says itself what it has
        for key in models.CAN_SIGNALS:
            can_id, byte, bit, length, _ = self.find(key)
            if can_id in self.frames and can_id in self.profile:
                self.field(can_id, byte, bit, length, wanted.get(key, get(self.profile[can_id][1], byte, bit, length)))

    # ------------------------------------------------------------------ signals
    def find(self, key):
        """(frame, byte, bit, length, name) of "s573", 573, "NAME" or "0x260.NAME"."""
        if isinstance(key, int) or re.fullmatch(r"s?\d+", key):
            return self.signals[int(str(key).lstrip("s"))]
        frame, _, name = key.rpartition(".")
        found = [s for s in self.signals.values() if s[4] == name and (not frame or s[0] == int(frame, 16))]
        if len(found) != 1:
            raise KeyError(f"{key}: {'no such signal' if not found else 'several frames have it, write 0xID.NAME'}")
        return found[0]

    def value(self, key):
        can_id, byte, bit, length, _ = self.find(key)
        return get(self.frames[can_id], byte, bit, length)

    def set(self, key, value):
        """Changes one signal; the frame it is in."""
        can_id, byte, bit, length, _ = self.find(key)
        if not 0 <= int(value) < 1 << length:
            raise ValueError("out of range")
        self.field(can_id, byte, bit, length, value)
        return can_id

    def field(self, can_id, byte, bit, length, value):
        frame = self.frames.setdefault(can_id, bytearray(8))
        before = bytes(frame)
        put(frame, byte, bit, length, value)
        if bytes(frame) != before:
            self.touch(can_id)

    def set_frame(self, can_id, data):
        self.frames[can_id] = bytearray(data)
        self.touch(can_id)

    def touch(self, can_id):
        """To be sent at once (and cyclically from now on, if it was not)."""
        self.frames.setdefault(can_id, bytearray(8))
        self.period.setdefault(can_id, 0.5)
        self.due_at[can_id] = 0.0

    def resend(self):
        """Everything at the next turn: a NAC has just arrived."""
        self.due_at = dict.fromkeys(self.due_at, 0.0)

    def drop(self, *can_ids):
        """Frames another part of the emulator sends itself (the instrument cluster of the cockpit), for good."""
        self.dropped.update(can_ids)
        for can_id in can_ids:
            for table in (self.frames, self.period, self.due_at):
                table.pop(can_id, None)

    # ------------------------------------------------------------------ what the NAC sends
    def on_tx(self, can_id, data):
        """A frame sent by the NAC: the car's reaction, as changes of its own frames."""
        before = self.seen.get(can_id)
        self.seen[can_id] = bytes(data)
        if len(data) != 8:
            return
        if can_id == 0x15B:
            for valid, fields in SETTINGS.items():
                if get(data, *valid, 1):
                    for field in fields:
                        self.field(0x260, *field, get(data, *field))
        elif can_id in MIRRORS and before is not None and before != data:
            for frame, byte, bit, length, _ in self.signals.values():
                if frame == MIRRORS[can_id] and get(before, byte, bit, length) != get(data, byte, bit, length):
                    self.field(frame, byte, bit, length, get(data, byte, bit, length))
        elif can_id == 0x39B and before is not None and before != data and get(data, 2, 3, 4):
            year, month, day, hour, minute = (get(data, *field) for field in CLOCK)
            try:
                wanted = time.mktime((2000 + year, month, day, hour, minute, 0, 0, 0, -1))
            except (OverflowError, ValueError):
                return
            self.clock_offset = wanted - self.wall()
            self.field(0x276, 1, 7, 1, get(data, 1, 7, 1))
            self.tick_clock()
        elif can_id == 0x1A9 and before is not None:
            pressed = lambda at: get(data, *at, 1) and not get(before, *at, 1)
            for at, trip in TRIP_RESETS.items():
                if pressed(at):
                    self.set_frame(trip, bytes(8))
            for at, light in LIGHTS.items():
                if pressed(at) and 0x227 in self.frames:
                    self.field(0x227, *light, 0 if get(self.frames[0x227], *light) else 1)

    # ------------------------------------------------------------------ time
    def tick_clock(self):
        if 0x276 in self.frames:
            now = time.localtime(self.wall() + self.clock_offset)
            for field, value in zip(CLOCK, (now.tm_year - 2000, now.tm_mon, now.tm_mday, now.tm_hour, now.tm_min)):
                self.field(0x276, *field, value)

    def next_due(self):
        return min((at for can_id, at in self.due_at.items() if can_id not in self.stopped), default=float("inf"))

    def stop(self, *can_ids):
        """These frames are not sent any more, as when their device has failed; their state goes on."""
        self.stopped.update(can_ids)

    def resume(self, *can_ids):
        for can_id in self.stopped.intersection(can_ids):
            self.stopped.discard(can_id)
            self.due_at[can_id] = 0.0

    def due(self, now):
        """The frames to send now, as (frame, bytes)."""
        self.tick_clock()
        out = []
        for can_id, at in self.due_at.items():
            if can_id in self.stopped:
                continue
            if at <= now and now - self.sent.get(can_id, 0.0) >= GAP * 0.9:
                self.sent[can_id] = now
                self.due_at[can_id] = now + self.period[can_id]
                out.append((can_id, bytes(self.frames[can_id])))
            elif at <= now:
                self.due_at[can_id] = self.sent[can_id] + GAP
        return out
