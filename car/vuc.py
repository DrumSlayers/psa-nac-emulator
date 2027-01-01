# SPDX-License-Identifier: GPL-3.0-or-later
"""What the vehicle microcontroller (VuC) does between /dev/vuc_can and the CAN bus: frame() for what the NAC writes,
Receiver for what the car sends.

From the NAC. The VuC does not put everything on the bus. A message it refuses is only written in its own log, and the
NAC is told nothing. The rules, in the order the VuC applies them:

  42 01 <id:2 BE> <len> <data>   one CAN frame: 8 bytes at most, and only the identifiers of FRAMES
  42 02 <id:2 BE> <len> <data>   a long message, which the VuC cuts up itself (ISO-TP): 246 bytes at most, and only
                                 the identifiers of LONG
  42 03, 42 04                   the same with a time: not implemented by the VuC

Read in the VuC's firmware 44.07.33.32; the refusal of 0x268 was seen on a NAC of 42.01.72.32, whose VuC has the same
rules and the same identifiers but 0x0DB, which it refuses. The CAN plugin of the NAC chooses 01 or 02 with a table of
its own, which has the same identifiers in each version.
Not modelled: the VuC also ignores frames while the system is switching off; and in a frame it accepts, it copies only
the signals the NAC may write, leaving out 2 of the 4 of 0x165, 1 of the 31 of 0x1A9 and 1 of the 5 of 0x224.

To the NAC. The VuC does not pass on each frame of the bus either (read in the firmware 44.07.33.32; the frames sent
without change were also seen on a NAC of 42.01.72.32):

  02 01 <id:2 BE> <len> <data>               a CAN frame of RECEIVED, with its real length
  02 03 <ms:4 BE> <id:2 BE> <len> <data>     the same for the frames of TIMED, with the VuC's clock
  02 02 <id:2 BE> <len> <data>               a long message of LONG_RECEIVED, whole

A frame goes to the NAC the first time after the NAC has started, then only when its data change, except those of
ALWAYS, which go each time the car sends them. A NAC program that says "ready" again without a restart of the NAC does
not get the unchanged frames again.
When the car has not sent a frame for 5.1 s (102 checks, one every 50 ms), the VuC gives the NAC a default value, once:
zeros, but the few signals of KEPT. The message is 02 81 or 02 83 instead of 02 01 or 02 03, if the value is not the one
the frame had; the plugin ignores these two for 0x0E6, 0x1D0, 0x2AD, 0x350 and 0x3D0 and takes them as 01 and 03 for the
others. The next frame of the car ends it. No default for the frames of UNWATCHED, nor while the network is not in its
normal state (0x036), nor for a frame lost before the NAC was ready, but those of AT_READY, which are given then.
Not modelled: the clock message 02 0a (the plugin leaves the time at 0 without it) and the state messages 02 05 to
02 0c; the VuC's own filtering of the day and night bit of 0x036, and a repeat of 0x0E1 for two values of its beep
delay; the end of the watch when the whole bus goes to sleep.

All of the above is the strict mode, the default of the simulated car. In permissive mode (command vuc=open), for the
author of a mod to see further than a real car would let him: every well-formed 42 01 or 42 02 message with an 11-bit
identifier reaches the car, what the VuC would refuse being said in the log; and the NAC gets every frame of the car
each time, whatever its identifier, with no default value. The mode is held by the simulated car (bsi.Bsi.strict).
"""
import time

FRAMES = frozenset((0x01C, 0x069, 0x0DB, 0x129, 0x131, 0x15B, 0x165, 0x169, 0x19B, 0x1A5, 0x1A9, 0x1DB, 0x1E5, 0x1E9,
                    0x21B, 0x224, 0x25B, 0x264, 0x29B, 0x2DB, 0x2E9, 0x329, 0x35A, 0x364, 0x385, 0x39B, 0x3A1, 0x3A4))
# 0x3F1, 0x4A4, 0x524 and 0x5E4 are in the VuC's table too, but it fills them itself: refused from the NAC
LONG = frozenset((0x0A9, 0x229, 0x328))
LENGTHS = {7: (0x0E0, 0x10B, 0x161, 0x162, 0x1A3, 0x1E2, 0x221, 0x261, 0x267, 0x2A1, 0x2A7, 0x2E0, 0x369, 0x3E1,
            0x3E7),
           6: (0x0E8, 0x1E1, 0x320, 0x3B6, 0x3D0),
           5: (0x112, 0x1A2, 0x2D7),
           3: (0x126, 0x2A8, 0x31F, 0x336, 0x3C5),
           2: (0x160, 0x1A0, 0x3A9),
           1: (0x0E7, 0x1D0),
           8: (0x036, 0x0A0, 0x0A1, 0x0B6, 0x0E1, 0x0E2, 0x0E6, 0x0F6, 0x120, 0x128, 0x166, 0x168, 0x19C, 0x1A1,
               0x1DC, 0x1E7, 0x1E8, 0x217, 0x220, 0x227, 0x228, 0x236, 0x25C, 0x260, 0x268, 0x276, 0x2AD, 0x2B6,
               0x2E1, 0x2E7, 0x31A, 0x345, 0x350, 0x361, 0x39A, 0x3A3, 0x3E0, 0x3F0)}
RECEIVED = {can_id: length for length, ids in LENGTHS.items() for can_id in ids}     # frame of the car -> its length
TIMED = frozenset((0x0B6, 0x0E1, 0x0E6, 0x0F6, 0x10B, 0x3F0))
ALWAYS = frozenset((0x0E6, 0x0F6, 0x2E7, 0x31F, 0x345, 0x369, 0x3C5))
LONG_RECEIVED = frozenset((0x1B6, 0x2A2, 0x305))
LOST_AFTER = 102 * 0.05
UNWATCHED = frozenset((0x036, 0x2E7, 0x31F, 0x345, 0x369, 0x3C5))
AT_READY = frozenset((0x162, 0x166))
# bits of the last frame that stay in the default value. The VuC means to keep more signals (in 0x128, 0x162, 0x220,
# 0x260, 0x2D7, 0x361, 0x3A9 and others of these) but does not move them to their place: what it writes there is 0
KEPT = {can_id: bytes.fromhex(mask) for can_id, mask in {
    0x0E0: "000007ff0007ff", 0x0E6: "007fff7fff000000", 0x217: "00000000000000ff", 0x236: "0f000000001f0000",
    0x2E0: "000007ff0007ff", 0x350: "0300001f1f0f0f00", 0x3D0: "001f1f000000"}.items()}
KINDS = {1: ("TxUUDT", 8), 2: ("TxUSDT", 246)}      # kind -> (name in the VuC's log, longest data)
MODES = {"strict": True, "open": False}             # command vuc=...: Bsi.strict
MODE_QUERY = b"vuc?"        # written on the socket of the car by who has to follow its mode (system/car.py)


class Refused(ValueError):
    """The VuC does not send this message; the text is that of its log. frame: (identifier, data) if the message is
    well-formed and only its identifier is not in the VuC's table, else None."""

    def __init__(self, text, frame=None):
        super().__init__(text)
        self.frame = frame


def frame(message):
    """(identifier, data) of what the VuC sends on the bus for this message of the NAC, or Refused."""
    kind = message[1] if len(message) > 1 and message[0] == 0x42 else None
    if kind in (3, 4):
        raise Refused(f"[RTR] CAN {KINDS[kind - 2][0]} timestamped from SOC : not implemented")
    if kind not in KINDS or len(message) < 5:
        raise Refused("not a CAN frame")
    name, longest = KINDS[kind]
    can_id, size, data = int.from_bytes(message[2:4], "big"), message[4], bytes(message[5:])
    if size > longest:
        raise Refused(f"[RTR] CAN {name} (0x{can_id:x}) from SOC : length too long (0x{size:x})")
    if len(data) != size:
        raise Refused(f"[RTR] CAN {name} (0x{can_id:x}) from SOC : bad length (0x{size:x})")
    if kind == 1:
        data = data.ljust(8, b"\0")                 # the VuC lays a short frame over 8 zero bytes
        if can_id not in FRAMES:
            raise Refused(f"[RTR] CAN TxUUDT (0x{can_id:x}) not updatable by SOC",
                          (can_id, data) if can_id <= 0x7FF else None)
    elif can_id not in LONG:
        raise Refused(f"[RTR] CAN TxUSDT (0x{can_id:x}) from SOC - Size {size} - CAN Id ERROR",
                      (can_id, data) if can_id <= 0x7FF else None)
    return can_id, data


def gate(message, strict=True):
    """(identifier, data, why) of what reaches the car, or Refused. why: None, or, in permissive mode, the text of the
    refusal of the real VuC for a message that is let through."""
    try:
        return (*frame(message), None)
    except Refused as why:
        if strict or why.frame is None:
            raise
        return (*why.frame, str(why))


def mode(strict):
    """The answer to MODE_QUERY, also written at each change."""
    return b"vuc=strict" if strict else b"vuc=open"


class Receiver:
    """The way from the bus to one NAC. It listens to the bus from the start of the car, also without a NAC."""

    def __init__(self):
        self.sent = {}               # frame -> data the NAC has
        self.last = {}               # frame -> last data of the car
        self.heard = {}              # frame -> time of that
        self.lost = set()            # frames with their default value
        self.lost_early = set()      # those of AT_READY, lost while the NAC was not ready
        self.checked = None          # time of the last defaults()

    def nac_starts(self):
        self.sent.clear()

    def message(self, can_id, data, ready=True, now=None, strict=True):
        """What the NAC reads when this frame is on the bus, or None. ready: whether the NAC has said so.

        Permissive mode keeps the same state as strict mode, so that going back to it repeats nothing."""
        length = RECEIVED.get(can_id)
        if length is not None:
            kept = bytes(data[:length]).ljust(length, b"\0")
            self.last[can_id] = kept
            self.present(can_id, now)
        if not ready:
            return None
        frame = can_id.to_bytes(2, "big") + bytes((len(data),)) + data     # as on the bus
        if can_id in LONG_RECEIVED or not strict and len(data) > 8:
            return b"\x02\x02" + frame
        if length is None:
            return None if strict else b"\x02\x01" + frame
        if strict and can_id not in ALWAYS and self.sent.get(can_id) == kept:
            return None
        self.sent[can_id] = kept
        return self._build(can_id, kept) if strict else b"\x02\x01" + frame

    def present(self, can_id, now=None):
        """The car sends this frame, whatever its data."""
        self.heard[can_id] = time.monotonic() if now is None else now
        self.lost.discard(can_id)
        self.lost_early.discard(can_id)

    def defaults(self, ready=True, now=None, strict=True):
        """[(identifier, message)]: what the NAC reads for the frames the car has stopped sending. To be called often."""
        now = time.monotonic() if now is None else now
        gap, self.checked = now - (now if self.checked is None else self.checked), now
        if not strict:
            return []
        if gap > 1:                  # the emulator was stopped or late, not the car
            self.heard = {can_id: min(now, at + gap) for can_id, at in self.heard.items()}
        if 0x036 in self.last and self.last[0x036][4] & 7 in (0, 2, 3, 4):      # not the normal state of the network
            self.heard = dict.fromkeys(self.heard, now)
            self.lost.clear()
            self.lost_early.clear()
            return []
        out = []
        for can_id, at in self.heard.items():
            if can_id in self.lost or can_id in UNWATCHED or now - at < LOST_AFTER:
                continue
            if not ready and can_id in AT_READY:
                self.lost_early.add(can_id)
                continue
            self.lost.add(can_id)
            if not ready:
                continue
            before, data = self.last[can_id], default(can_id, self.last[can_id])
            changed = data != before and can_id not in self.lost_early and can_id != 0x120
            self.sent[can_id] = data
            out.append((can_id, self._build(can_id, data, 0x80 if changed else 0)))
        return out

    def forget(self, can_id):
        """The message could not be delivered: the next one goes even if it is the same."""
        self.sent.pop(can_id, None)
        self.lost.discard(can_id)

    @staticmethod
    def _build(can_id, data, flag=0):
        frame = can_id.to_bytes(2, "big") + bytes((len(data),)) + data
        if can_id in TIMED:
            clock = int(time.monotonic() * 1000) & 0xFFFFFFFF
            return bytes((0x02, 0x03 | flag)) + clock.to_bytes(4, "big") + frame
        return bytes((0x02, 0x01 | flag)) + frame


def default(can_id, last):
    """What the VuC gives for a frame the car has stopped sending."""
    data = bytes(a & b for a, b in zip(last, KEPT.get(can_id, bytes(8))))
    if can_id == 0x2AD:              # signal 634, 3 bits: its value is 4 or more -> that bit, two places too low
        data = bytes((last[0] >> 2 & 4,)) + data[1:]
    return data


def received(message):
    """(identifier, data) of a CAN message to the NAC, None for another message."""
    at = {1: 2, 2: 2, 3: 6, 0x81: 2, 0x83: 6}.get(message[1]) if len(message) > 1 and message[0] == 0x02 else None
    if at is None or len(message) < at + 3:
        return None
    return int.from_bytes(message[at:at + 2], "big"), bytes(message[at + 3:at + 3 + message[at + 2]])
