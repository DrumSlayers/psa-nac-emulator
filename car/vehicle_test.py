#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""The car's answers to what the NAC sends (vehicle.py), without a NAC.   python3 -B vehicle_test.py"""
import argparse
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import vehicle
from bsi import Bsi
from vehicle import Vehicle, put


def tx(**fields):
    """8 bytes with these (byte, bit, length): value fields set."""
    data = bytearray(8)
    for where, value in fields.items():
        put(data, *(int(x) for x in where.split("_")[1:]), value)
    return bytes(data)


class Answers(unittest.TestCase):
    def setUp(self):
        self.car = Vehicle(clock=lambda: 1800000000.0)

    def test_the_profile_is_sent_once_then_at_its_periods(self):
        now = time.monotonic()
        first = dict(self.car.due(now))
        self.assertEqual(set(first), set(self.car.frames))
        self.assertEqual(self.car.due(now + 0.05), [])
        self.assertEqual({can_id for can_id, _ in self.car.due(now + 0.11)}, {0x0B6, 0x0E6, 0x10B, 0x3F0})

    def test_settings_are_kept_only_for_the_group_declared_valid(self):
        language, lighting = self.car.value("0x260.VEHICLE_LANGUAGE"), self.car.value("0x260.AMBIENT_LIGHTING_LEVEL")
        self.car.on_tx(0x15B, tx(f_1_6_5=7, f_2_5_3=(lighting + 1) % 8, f_2_2_1=1))       # vehicle group only
        self.assertEqual(self.car.value("0x260.VEHICLE_LANGUAGE"), language)
        self.assertEqual(self.car.value("0x260.AMBIENT_LIGHTING_LEVEL"), (lighting + 1) % 8)
        self.assertEqual(self.car.value("0x260.VEHICLE_CONFIGURATION_DATA_VALID"), 1)
        self.car.on_tx(0x15B, tx(f_1_7_1=1, f_1_6_5=7, f_1_1_1=1))                         # language and units
        self.assertEqual(self.car.value("0x260.VEHICLE_LANGUAGE"), 7)
        self.assertEqual(self.car.value("0x260.DISTANCE_UNIT"), 1)
        self.assertEqual(self.car.value("0x260.AMBIENT_LIGHTING_LEVEL"), (lighting + 1) % 8)

    def test_a_preset_the_nac_changes_is_the_only_one_that_moves(self):
        before = bytes(self.car.frames[0x267])
        self.car.on_tx(0x19B, bytes(8))                      # what the NAC sends at start: nothing is taken from it
        self.assertEqual(bytes(self.car.frames[0x267]), before)
        self.car.on_tx(0x19B, tx(f_2_7_8=77))
        self.assertEqual(self.car.value("0x267.SPEED_LIMIT_ZONE_2_SPEED"), 77)
        self.assertEqual(self.car.value("0x267.SPEED_LIMIT_ZONE_1_SPEED"), before[0])

    def test_the_clock_runs_from_the_time_the_nac_sets(self):
        self.car.on_tx(0x39B, bytes(8))
        self.car.on_tx(0x39B, tx(f_1_6_7=27, f_2_3_4=3, f_3_5_6=14, f_4_4_5=9, f_5_5_6=41))
        clock = lambda: [self.car.value(f"s{n}") for n in (735, 737, 738, 739, 740)]
        self.assertEqual(clock(), [27, 3, 14, 9, 41])
        self.car.wall = lambda: 1800000000.0 + 120
        self.car.tick_clock()
        self.assertEqual(clock(), [27, 3, 14, 9, 43])

    def test_buttons_reset_a_trip_and_turn_a_light_on_then_off(self):
        light = lambda: self.car.value("START_STOP_PUSH_LED_CONTROL")
        was = light()
        self.car.on_tx(0x1A9, bytes(8))
        self.car.on_tx(0x1A9, tx(f_1_1_1=1, f_7_7_1=1))      # reset of trip 1, Stop & Start
        self.assertEqual(bytes(self.car.frames[0x2A1]), bytes(8))
        self.assertNotEqual(bytes(self.car.frames[0x261]), bytes(8))
        self.assertEqual(light(), 0 if was else 1)
        self.car.on_tx(0x1A9, tx(f_1_1_1=1, f_7_7_1=1))      # still held: nothing more
        self.assertEqual(light(), 0 if was else 1)
        self.car.on_tx(0x1A9, bytes(8))
        self.car.on_tx(0x1A9, tx(f_7_7_1=1))
        self.assertEqual(light(), was)

    def test_a_frame_taken_out_stays_out_after_a_reset(self):
        self.car.drop(0x31F)
        self.car.reset()
        self.assertNotIn(0x31F, dict(self.car.due(time.monotonic())))
        self.assertIn(0x260, self.car.frames)

    def test_a_signal_is_reached_by_number_or_name_and_refused_out_of_range(self):
        self.assertEqual(self.car.set("s573", 1), 0x260)
        self.assertEqual(self.car.value("0x260.DISTANCE_UNIT"), 1)
        with self.assertRaises(ValueError):
            self.car.set("DRIVER_GREETING", 2)
        with self.assertRaises(KeyError):
            self.car.find("CRUISE_MENU_INFO_AVAILABILITY")   # in several frames


class Anonymous(unittest.TestCase):
    """tools/profile-from-recording.py --anonymous leaves nothing of the recorded car or of its owner."""
    # signal -> value "recorded": mileage, delayed charge, preconditioning time, consumption, daily eco score,
    # language, range, charge of the battery
    SECRETS = {404: 345678, 709: 1350, 683: 415, 898: 42, 904: 123, 861: 7, 572: 2, 346: 123, 744: 33}

    def profile(self, values):
        car = Vehicle(profile={})
        for number, value in values.items():
            car.set(number, value)
        vin = {0x336: b"XYZ".ljust(8, b"\0"), 0x3B6: b"SECRET".ljust(8, b"\0"), 0x2B6: b"98765432"}
        frames = {can_id: bytes(data) for can_id, data in car.frames.items()} | vin
        lines = []
        for number, (can_id, byte, bit, length, _) in car.signals.items():
            if can_id in frames:
                lines.append(f"10:00:00.000\t{number}\t{vehicle.get(frames[can_id], byte, bit, length):x}\n")
        tool = Path(__file__).resolve().parent.parent / "tools/profile-from-recording.py"
        with tempfile.TemporaryDirectory() as d:
            recording = Path(d) / "drive.tsv"
            recording.write_text("".join(lines))
            out = subprocess.run([sys.executable, "-B", tool, "--anonymous", recording, "10:00:01"],
                                 capture_output=True, text=True, check=True).stdout
            profile = Path(d) / "profile.txt"
            profile.write_text(out)
            return Vehicle(profile=vehicle.load_profile((profile,)))

    def test_identity_and_habits_are_replaced(self):
        car = self.profile(self.SECRETS)
        for number, value in self.SECRETS.items():
            self.assertNotEqual(car.value(number), value, car.find(number)[4])
        sent = b"".join(bytes(frame) for frame in car.frames.values())
        for piece in (b"XYZ", b"SECRET", b"98765432"):
            self.assertNotIn(piece, sent)

    def test_a_car_without_a_traction_battery_gets_none(self):
        car = self.profile({404: 345678, 346: 0, 744: 0})
        self.assertEqual((car.value(346), car.value(744)), (0, 0))


class Commands(unittest.TestCase):
    def test_a_signal_named_with_its_frame_reaches_the_car(self):
        with tempfile.TemporaryDirectory() as d:
            bsi = Bsi(argparse.Namespace(delay=120, socket=f"{d}/vuc.sock", control=None, log=None))
            try:
                name = "0x267.CRUISE_MENU_INFO_AVAILABILITY"
                wanted = 0 if bsi.vehicle.value(name) else 1
                bsi.command(f"{name}={wanted}")
                self.assertEqual(bsi.vehicle.value(name), wanted)
            finally:
                bsi.listener.close()


if __name__ == "__main__":
    unittest.main()
