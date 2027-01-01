#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""The state of your own car for the virtual BSI, out of a recording made with signal-recorder.py.

usage: profile-from-recording.py [--anonymous] RECORDING HH:MM:SS > car/profile.local.txt

Takes the value every signal had at that time of the recording (choose a standstill with the engine running)
and writes one line per CAN frame the NAC receives: identifier, period in ms, 8 bytes, name. car/vehicle.py
reads car/profile.local.txt in place of the profile.txt that comes with the emulator.

A profile holds the identity of the car (VIN, mileage, service and trip data): profile.local.txt is in
.gitignore, keep it there. --anonymous replaces those, and what tells the owner's habits (charge and climate
schedules, consumption and eco driving histories, language), with invented or empty values and parks the car
(gear P, lights and instruments of ../cockpit/signals.py at their starting values). Read the result before you
give it to anyone: another car may say more than the two it was written from.
The periods are not in a recording: 100 ms for the frames that change fastest, 1 s for the identity, 500 ms
for the rest.
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path[:0] = [str(HERE.parent / "car"), str(HERE.parent / "cockpit")]
import replay     # noqa: E402
import signals    # noqa: E402
import vehicle    # noqa: E402

FAST, SLOW = {0x0B6, 0x0E6, 0x10B, 0x3F0}, {0x336, 0x3B6, 0x2B6, 0x112}
# invented values: whole frames, then signals by number
ANONYMOUS_FRAMES = {0x336: b"VR3".ljust(8, b"\0"), 0x3B6: b"EMU508".ljust(8, b"\0"), 0x2B6: b"00000001",
                    0x1A1: bytes.fromhex("7fff000000000000"),      # no message on screen
                    0x120: bytes.fromhex("7c00000000000000"),      # empty alert log
                    0x276: bytes.fromhex("8000000000000000")}      # the clock is set when the emulator runs
ANONYMOUS_SIGNALS = {404: 234567,                       # mileage: 23456.7 km
                     823: 0x00100000,                   # time counter of the car
                     632: 300, 633: 1000,               # service: time and distance left
                     754: 0xFFFF, 755: 540, 756: 0,     # instant consumption (none), range, distance left
                     809: 42, 810: 1234, 811: 62,       # trip 1: mean speed, distance, mean consumption
                     806: 51, 807: 5678, 808: 58,       # trip 2
                     821: 0, 822: 0}                    # boot and driver's door closed


def numbers(first, last, value):
    return dict.fromkeys(range(first, last + 1), value)


# What tells the habits of the owner, in frames the recording has: the schedules of charge and of preconditioning,
# the histories of consumption and eco driving, the language and the privacy choice
HABITS = {572: 0, 668: 2,                                   # language: French; privacy mode: as profile.txt
          709: 0, 710: 0,                                   # delayed charge: no time, no target
          **{n: 0 for n in range(672, 703) if n != 685},    # preconditioning: no schedule (685: the car has it)
          751: 0, **numbers(745, 750, 0xFF),                # consumption history of a hybrid, eco time
          **numbers(812, 814, 0),                           # how long the engine stopped
          **numbers(849, 857, 15), 858: 14,                 # eco driving scores: none
          **numbers(859, 865, 14),                          # daily scores of the week: none
          **numbers(866, 896, 0),                           # eco driving advice
          **numbers(898, 903, 63), 904: 496,                # electric consumption, by period and of the trip
          905: 496,
          **numbers(908, 912, 0)}                           # medals
# Only where the car says something: a car without a traction battery keeps its zeros
ELECTRIC = {346: 250, 744: 70}                              # range (km), charge of the traction battery (%)


def main():
    args = [a for a in sys.argv[1:] if a != "--anonymous"]
    if len(args) != 2:
        sys.exit(__doc__)
    car = vehicle.Vehicle(profile={})
    recording = replay.Replay(args[0], args[1])
    for can_id, value in recording.values.items():
        car.frames[can_id] = bytearray(value.to_bytes(8, "big"))
    if "--anonymous" in sys.argv:
        for can_id, data in ANONYMOUS_FRAMES.items():
            car.frames[can_id] = bytearray(data)
        for number, value in ANONYMOUS_SIGNALS.items():
            can_id, byte, bit, length, _ = car.signals[number]
            vehicle.put(car.frames.setdefault(can_id, bytearray(8)), byte, bit, length, value)
        for number, value in [*HABITS.items(), *((n, v) for n, v in ELECTRIC.items() if car.signals[n][0] in car.frames
                                                and car.value(n))]:
            if car.signals.get(number, (None,))[0] in car.frames:
                car.set(number, value)
        for can_id, data in signals.vehicle_frames(signals.VEHICLE, car.frames).items():
            car.frames[can_id] = bytearray(data)
    print("# id  period (ms)  8 bytes           name in ../cockpit/can-table.txt")
    for can_id in sorted(car.frames):
        period = 100 if can_id in FAST else 1000 if can_id in SLOW else 500
        print(f"{can_id:03X}  {period:4d}  {car.frames[can_id].hex()}  {car.names.get(can_id, '')}")


if __name__ == "__main__":
    main()
