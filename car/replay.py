# SPDX-License-Identifier: GPL-3.0-or-later
"""Replays a drive recorded by signal-recorder.py: the signals become again the CAN frames they come from.

The table can-table.txt gives the frame and the position of each signal. The starting state is that of the time
asked for; then each change leaves at its time, and all frames are repeated every second.
Gaps of more than 5 s in the recording are cut to 1 s.
"""
import gzip
import heapq
import re
from pathlib import Path

TABLE = Path(__file__).resolve().parent.parent / "cockpit/can-table.txt"
GAP = 0.02          # never the same frame twice within less than this (see bsi.py)
REPEAT = 1.0


def positions(path=TABLE):
    """{signal: (frame, offset of the least significant bit in 8 bytes, length)} for the frames the NAC receives"""
    found, can_id = {}, None
    for line in path.read_text().splitlines():
        if m := re.match(r"## (TX|RX) 0x([0-9A-F]+) ", line):
            can_id = int(m[2], 16) if m[1] == "RX" and m[2] != "FFFF" else None
        elif can_id is not None and (m := re.match(r"\s+s(\d+) bit=(\d+)\.(\d) len=(\d+)", line)):
            byte, bit, length = int(m[2]), int(m[3]), int(m[4])
            shift = 64 - ((byte - 1) * 8 + 7 - bit) - length
            if shift >= 0:      # past 8 bytes: long frame, not replayed
                found[int(m[1])] = can_id, shift, length
    return found


def seconds(clock):
    h, m, s = clock.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


class Replay:
    def __init__(self, path, start=None, speed=1.0):
        where = positions()
        opened = gzip.open if str(path).endswith(".gz") else open
        self.values, self.changes = {}, []
        begin = seconds(start) if start else None
        clock = last = 0.0
        with opened(path, "rt") as f:
            for line in f:
                parts = line.rstrip("\n").split("\t")
                if len(parts) != 3 or not parts[2] or int(parts[1]) not in where:
                    continue
                at, (can_id, shift, length) = seconds(parts[0]), where[int(parts[1])]
                mask = (1 << length) - 1 << shift
                value = int(parts[2], 16) << shift & mask
                if begin is None:
                    begin = at + 2      # the first 2 seconds give the starting state
                if at < begin:
                    self.values[can_id] = self.values.get(can_id, 0) & ~mask | value
                    continue
                last = last or begin
                clock += 1.0 if at - last > 5 else max(0.0, at - last)
                last = at
                self.changes.append((clock / speed, can_id, mask, value))
        self.length = clock / speed
        self.origin, self.index, self.queue, self.sent = None, 0, [], {}

    def start(self, now):
        self.origin = now
        for i, can_id in enumerate(sorted(self.values)):
            self.sent[can_id] = 0.0
            heapq.heappush(self.queue, (now + i * 0.005, can_id, True))

    def due(self):
        """time of the next thing to do"""
        next_change = self.origin + self.changes[self.index][0] if self.index < len(self.changes) else float("inf")
        return min(next_change, self.queue[0][0] if self.queue else float("inf"))

    def frames(self, now):
        while self.index < len(self.changes) and self.origin + self.changes[self.index][0] <= now:
            _, can_id, mask, value = self.changes[self.index]
            self.index += 1
            self.values[can_id] = self.values.get(can_id, 0) & ~mask | value
            heapq.heappush(self.queue, (max(now, self.sent.get(can_id, 0.0) + GAP), can_id, False))
        while self.queue and self.queue[0][0] <= now:
            _, can_id, cyclic = heapq.heappop(self.queue)
            if cyclic:
                heapq.heappush(self.queue, (now + REPEAT, can_id, True))
            if now - self.sent.get(can_id, 0.0) >= GAP * 0.9:
                self.sent[can_id] = now
                yield can_id, self.values[can_id].to_bytes(8, "big")
            elif not cyclic:
                heapq.heappush(self.queue, (self.sent[can_id] + GAP, can_id, False))

    @property
    def finished(self):
        return self.index >= len(self.changes)
