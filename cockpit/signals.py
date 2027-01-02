# SPDX-License-Identifier: GPL-3.0-or-later
"""CAN signals: the NAC's table (can-table.txt) and the frames of the simulated car.

Frame and signal names: PSA-RE (https://github.com/prototux/PSA-RE), Apache-2.0,
taken from its frame database, reformatted and modified. See NOTICE.md.
Bit positions: PROVEN (g_CanAppMsg table of the SensorFramework). Names: DEDUCED (PSA-RE).
Physical scales and enumeration values: DEDUCED from PSA-RE AEE2010, not checked in the car.
"""
import re
from pathlib import Path
from typing import NamedTuple

EMU = Path(__file__).resolve().parent.parent
TABLE_FILE = Path(__file__).with_name("can-table.txt")
USDT_FILE = Path(__file__).with_name("usdt-table.txt")


class Sig(NamedTuple):
    sid: int
    byte: int       # 1 = first byte
    bit: int        # 7 = most significant
    length: int
    name: str


class Message(NamedTuple):
    name: str
    signals: tuple


def load(path=TABLE_FILE):
    """{(direction, identifier): Message}, direction "tx" (sent by the NAC) or "rx" (received by it)."""
    table, signals, key = {}, [], None
    for line in path.read_text().splitlines():
        if m := re.match(r"## (TX|RX) 0x([0-9A-F]+) (\S+)", line):
            ident = int(m[2], 16)
            key = (m[1].lower(), ident) if ident != 0xFFFF else None
            if key:
                signals = []
                table[key] = Message("" if m[3] == "?" else m[3], signals)
        elif key and (m := re.match(r"\s+s(\d+) bit=(\d+)\.(\d) len=(\d+) ?(.*)", line)):
            signals.append(Sig(int(m[1]), int(m[2]), int(m[3]), int(m[4]), m[5].strip()))
    return {k: Message(v.name, tuple(v.signals)) for k, v in table.items()}


def long_names(path=USDT_FILE):
    """{identifier: name} of the long frames (ISO-TP, delivered whole by /dev/vuc_can)."""
    if not path.exists():
        return {}
    return {int(m[1], 16): m[2] for m in re.finditer(r"^## frame \d+ CAN 0x([0-9A-F]+) (\S+)", path.read_text(), re.M)}


def get(data, byte, bit, length):
    """Big-endian value whose most significant bit is bit `bit` of byte `byte`; None if the frame is short."""
    shift = 8 * len(data) - ((byte - 1) * 8 + 7 - bit) - length
    if shift < 0:
        return None
    return int.from_bytes(data, "big") >> shift & (1 << length) - 1


def put(buf, byte, bit, length, value):
    shift = 8 * len(buf) - ((byte - 1) * 8 + 7 - bit) - length
    if shift < 0:
        raise ValueError(f"signal {byte}.{bit}/{length} outside a frame of {len(buf)} bytes")
    mask = (1 << length) - 1
    number = int.from_bytes(buf, "big") & ~(mask << shift) | (max(0, min(mask, value)) << shift)
    buf[:] = number.to_bytes(len(buf), "big")


def frame(length=8, *fields):
    """`fields` (byte, bit, length, value) put on `length` zero bytes, or on the bytes given."""
    buf = bytearray(length)
    for byte, bit, size, value in fields:
        put(buf, byte, bit, size, int(round(value)))
    return bytes(buf)


# --------------------------------------------------------------------------- simulated car -> NAC and cluster

GEARS = {"P": (0, 0), "R": (1, 0), "N": (2, 0), "D": (3, 0), **{f"D{n}": (3, n) for n in range(1, 7)}}
# What moves the car. It decides which instruments there are, in the frames here and in the Vehicle panel.
COMBUSTION, ELECTRIC = "combustion", "electric"
ELECTRIC_GEARS = ("P", "R", "N", "D")       # one fixed reduction gear: no gear number
MAIN_STATUS = {"off": (0, 0), "on": (1, 0), "start": (2, 0), "run": (1, 2)}    # (MAIN_STATUS, POWERTRAIN_STATUS)
LIGHTS = (("side", 7), ("low", 6), ("high", 5), ("fog_front", 4), ("fog_rear", 3), ("drl", 0))
DOORS = (("trunk", 7), ("driver", 6))     # the only doors with a signal in 0x236

# Starting values: INVENTED, to be changed in the Vehicle panel.
VEHICLE = {"ignition": "run", "speed": 0.0, "rpm": 800, "gear": "P", "reverse": False, "parking_brake": True,
           "fuel": 62, "coolant": 88, "oil_temp": 84, "odometer": 23456.7, "ext_temp": 9.0, "range_km": 540,
           "consumption": 0.0, "night": False, "brightness": 12, "turn_left": False, "turn_right": False,
           "lights": {name: name == "drl" for name, _ in LIGHTS}, "doors": {name: False for name, _ in DOORS},
           "rear_defrost": False, "stop_start_off": False, "rear_obstacle": 0,
           "drivetrain": COMBUSTION,
           # electric car only. pedal: see motor_power()
           "charge": 70, "ev_range_km": 250, "drive_mode": "normal", "mode_b": False, "pedal": 0}

# An electric car: everything below was RECORDED in a Corsa-e on a short drive (2027-01-01), names from PSA-RE.
DRIVE_MODES = {"normal": 0, "sport": 1, "eco": 3}       # CURRENT_VEHICLE_MODE
GEAR_B = 15                                 # GEAR_POSITION_TO_DISPLAY in mode B, the stronger recuperation
MOTOR_IDLE, MOTOR_DRIVING, MOTOR_RECUPERATING = 0, 1, 2
MODE_SELECTOR_ECO_NORMAL_SPORT = 5
NO_TEMPERATURE = 0x3C                       # coolant and oil: this constant, whatever the car does
INVALID_16_BIT = 0xFFFF
INSTANT_CONSUMPTION_FROM = 30               # km/h: below, the consumption per distance is invalid
SPEED_MENU_FROM = 10                        # km/h: below, the menu of the stored speeds is absent

# Power of the electric motor, in kW. The curve is INVENTED; on the recorded drives it is within about 20 % of what the
# battery gives at a steady 40 to 80 km/h. The limits are rounded from the extremes of the same drives.
MOTOR_POWER = 100
FULL_POWER_SPEED = 180                      # km/h: where holding the speed would take MOTOR_POWER
POWER_PER_SPEED = 2                         # kW per km/h: at low speed the torque is the limit
RECUPERATION_POWER = 50
RECUPERATION_PER_SPEED = 1.25               # kW per km/h

# Obstacle at the middle of the rear: distance code (1 = very close) -> beep rate. Recorded in the car on 23/12;
# the rate varies by a few units for one code (12 to 17 for 1), this is a middle value.
REAR_BEEP = {1: 14, 2: 20, 3: 26, 4: 32, 5: 38, 6: 44}

PERIODS = {0x0B6: 0.1, 0x0F6: 0.5, 0x128: 0.2, 0x036: 0.5, 0x161: 0.5, 0x221: 0.5, 0x236: 0.5, 0x227: 0.5, 0x0E1: 0.2}


def motor_power(v):
    """Power of the electric motor in kW, negative when it charges the battery. "pedal" says how far the driver is
    from the pedal position that holds the speed: 0 the power grows with the square of the speed, up to 100 towards
    the most the motor gives at this speed, down to -100 towards its strongest recuperation."""
    speed, pedal = v["speed"], v["pedal"] / 100
    steady = MOTOR_POWER * min(1, (speed / FULL_POWER_SPEED) ** 2)
    if pedal < 0:
        return steady + pedal * (steady + min(RECUPERATION_POWER, RECUPERATION_PER_SPEED * speed))
    return steady + pedal * (min(MOTOR_POWER, POWER_PER_SPEED * speed) - steady)


def electric_fields(v):
    """{identifier: ((byte, bit, length, value), ...)} of what an electric car says otherwise than vehicle_frames()
    does for a combustion engine. Speed and pedal give the rest: the reduction gear is fixed, and the car does not
    tell the NAC the speed of its motor (RPM stays invalid)."""
    speed, reverse, power = v["speed"], bool(v["reverse"]), motor_power(v)
    if not speed:
        direction, motor = 0, MOTOR_IDLE
    elif reverse:
        direction, motor = 2, MOTOR_RECUPERATING        # recorded so: a torque against the forward direction
    else:
        direction, motor = 1, MOTOR_RECUPERATING if power < 0 else MOTOR_DRIVING
    position = GEAR_B if v["mode_b"] else GEARS[v["gear"]][0]
    return {
        0x0B6: ((1, 7, 16, INVALID_16_BIT),),
        0x0F6: ((2, 7, 8, NO_TEMPERATURE),),
        0x128: ((2, 7, 4, position), (6, 7, 1, 0)),
        0x036: ((1, 7, 2, direction),),
        0x161: ((3, 7, 8, NO_TEMPERATURE), (4, 7, 8, 0)),
        # HYBRID_POWER_TRACTION: 0.5 % per bit from -50 %, place and scale of PSA-RE. The NAC does not read it
        0x1E7: ((4, 0, 9, (100 * power / MOTOR_POWER + 50) * 2),),
        0x221: ((2, 7, 16, 0 if speed > INSTANT_CONSUMPTION_FROM else INVALID_16_BIT), (4, 7, 16, INVALID_16_BIT)),
        0x268: ((8, 7, 4, DRIVE_MODES[v["drive_mode"]]),),
        0x31A: ((1, 7, 9, v["ev_range_km"]),),
        0x361: ((4, 4, 1, speed > SPEED_MENU_FROM),),
        0x3A3: ((5, 4, 4, MODE_SELECTOR_ECO_NORMAL_SPORT),),
        0x3E0: ((1, 7, 8, v["charge"]),),
        0x3E1: ((5, 5, 2, motor),),
    }


def vehicle_frames(v, base=None):
    """{identifier: 8 bytes} of the frames the simulated car sends for this state, put on those of `base`
    ({identifier: bytes}, the state of ../car/vehicle.py): the rest of each frame is kept."""
    base = base or {}
    b = lambda can_id: bytes(base.get(can_id, bytes(8)))
    main, powertrain = MAIN_STATUS[v["ignition"]]
    position, ratio = GEARS[v["gear"]]
    turns = v["turn_right"] | v["turn_left"] << 1
    lights = v["lights"]
    reverse = bool(v["reverse"])
    # Parking aid, codes recorded in the car on 23/12: 6 ignition off, 5 standby, 4 active. The front one
    # wakes around 10 km/h going forward and goes back to sleep in P, the rear one wakes in reverse.
    obstacle = v["rear_obstacle"] if reverse else 0
    if v["ignition"] == "off":
        rear = front = 6
    else:
        rear = 4 if reverse else 5
        front = 4 if reverse or (v["gear"][0] in "DM" and v["speed"] < 10) else 5
    frames = {
        0x0B6: frame(b(0x0B6), (1, 7, 16, v["rpm"] * 8), (3, 7, 16, v["speed"] * 100)),
        0x0F6: frame(b(0x0F6), (1, 4, 2, main), (1, 1, 2, powertrain), (2, 7, 8, v["coolant"] + 40),
                     (3, 7, 24, v["odometer"] * 10), (7, 7, 8, (v["ext_temp"] + 40) * 2),
                     (8, 7, 1, v["reverse"]), (8, 5, 2, 1), (8, 1, 2, turns)),
        0x128: frame(b(0x128), *[(1, bit, 1, lights.get(name, False)) for name, bit in LIGHTS],
                     (1, 2, 1, v["turn_right"]), (1, 1, 1, v["turn_left"]), (2, 7, 4, position), (2, 3, 3, ratio),
                     (4, 1, 1, v["parking_brake"]), (6, 7, 1, v["fuel"] <= 10)),
        0x036: frame(b(0x036), (4, 5, 1, v["night"]), (4, 3, 4, v["brightness"])),
        0x161: frame(b(0x161), (3, 7, 8, v["oil_temp"] + 40), (4, 7, 8, v["fuel"])),
        0x221: frame(b(0x221), (2, 7, 16, v["consumption"] * 10), (4, 7, 16, v["range_km"])),
        0x236: frame(b(0x236), *[(6, bit, 1, v["doors"].get(name, False)) for name, bit in DOORS]),
        0x227: frame(b(0x227), (4, 3, 2, v["stop_start_off"])),
        # 7 = no obstacle; reverse asks for the display (6.1); beep: side 3, active, rate (63 = silent)
        0x0E1: frame(b(0x0E1), (1, 7, 3, rear), (1, 4, 3, front), (2, 7, 2, 3 if obstacle else 0), (2, 4, 1, bool(obstacle)),
                     (2, 3, 3, 6), (3, 5, 6, REAR_BEEP.get(obstacle, 63)),
                     *[(byte, bit, 3, 7) for byte in (4, 5, 6) for bit in (7, 4) if (byte, bit) != (4, 4)],
                     (4, 4, 3, obstacle or 7), (6, 1, 1, reverse)),
    }
    if v["drivetrain"] == ELECTRIC:
        for can_id, fields in electric_fields(v).items():
            frames[can_id] = frame(frames.get(can_id, b(can_id)), *fields)
    return frames


# Physical quantities shown in the inspector: {(identifier, signal): (conversion, unit)}
PHYSICAL = {(0x0B6, 366): (lambda x: x / 8, "rpm"), (0x0B6, 368): (lambda x: x / 100, "km/h"),
            (0x0F6, 403): (lambda x: x - 40, "°C"), (0x0F6, 404): (lambda x: x / 10, "km"),
            (0x0F6, 405): (lambda x: x / 2 - 40, "°C"), (0x161, 486): (lambda x: x - 40, "°C"),
            (0x161, 487): (lambda x: x, "%"), (0x221, 755): (lambda x: x, "km"),
            (0x3E0, 744): (lambda x: x, "%"), (0x31A, 346): (lambda x: x, "km")}


class Table:
    def __init__(self):
        self.messages = load()
        self.long = long_names()

    def name(self, way, can_id):
        msg = self.messages.get((way, can_id))
        return msg.name if msg and msg.name else self.long.get(can_id, "")

    def decode(self, way, can_id, data):
        """[(number, name, raw value, physical text or "")]; empty if the table does not know the frame."""
        msg = self.messages.get((way, can_id))
        if not msg or len(data) > 8:
            return []
        out = []
        for s in msg.signals:
            value = get(data, s.byte, s.bit, s.length)
            if value is None:
                continue
            physical = PHYSICAL.get((can_id, s.sid))
            text = f"{physical[0](value):g} {physical[1]}" if physical else ""
            out.append((s.sid, s.name or f"s{s.sid}", value, text))
        return out
