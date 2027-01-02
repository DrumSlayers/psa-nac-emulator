#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""The choice of the car (models.py): words, coding, layering, CAN state.   python3 -B models_test.py"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import models
from vehicle import Vehicle

BRAND, CARLINE, ENERGY = ("ERG_OVIP_DME_BTEL_DAT_DG_BRAND_CFG_000", "ERG_OVIP_E3W_BTEL_DAT_DG_CARLINE_002",
                          "ERG_OVIP_D32_BTEL_TYPE_ENERGIE_000")


def cli(*words):
    return subprocess.run([sys.executable, "-B", models.__file__, *words], capture_output=True, text=True)


class Words(unittest.TestCase):
    def test_the_dump_changes_nothing(self):
        for spec in ("", "dump", None):
            self.assertEqual((models.coding(spec), models.signals(spec)), ({}, {}))

    def test_a_brand_alone_keeps_the_model_and_the_powertrain(self):
        self.assertEqual(models.coding("ds"), {BRAND: "02"})

    def test_a_model_brings_its_brand(self):
        self.assertEqual(models.coding("corsa-f"), {BRAND: "04", CARLINE: "06"})
        self.assertEqual(models.coding("vauxhall/corsa-f"), {BRAND: "05", CARLINE: "06"})

    def test_a_car_with_one_powertrain_brings_it_unless_one_is_named(self):
        self.assertEqual(models.coding("e-208")[ENERGY], "07")
        self.assertEqual(models.coding("e-208/petrol")[ENERGY], "00")
        self.assertNotIn(ENERGY, models.coding("208"))

    def test_the_corsa_e_brings_what_was_read_in_a_real_one(self):
        keys = models.coding("vauxhall/corsa-e")
        self.assertEqual((keys[BRAND], keys["ERG_OVIP_AKS_BTEL_AAS_000"]), ("05", "02"))
        self.assertNotIn("ERG_OVIP_AKS_BTEL_AAS_000", models.coding("corsa-f"))

    def test_only_a_car_without_an_engine_is_electric(self):
        self.assertEqual([models.is_electric(spec) for spec in ("electric", "opel/corsa-e", "508-pse", "208", "dump", "")],
                         [True, True, False, False, False, False])

    def test_words_in_any_order_and_case(self):
        self.assertEqual(models.coding("Electric/208/Peugeot"), models.coding("peugeot/208/electric"))

    def test_unknown_and_contradicting_words_are_refused(self):
        for spec in ("peugot", "ds/208", "peugeot/citroen", "508/208", "petrol/diesel", "carline-36"):
            with self.assertRaises(ValueError, msg=spec):
                models.parse(spec)

    def test_a_carline_by_number_and_the_name_it_has(self):
        self.assertEqual(models.parse("peugeot/carline-34").model, "508-pse")
        self.assertEqual(models.coding("citroen/carline-6"), {BRAND: "01", CARLINE: "06"})

    def test_a_combination_no_car_has_is_offered_with_a_remark(self):
        self.assertEqual(models.coding("508/electric")[CARLINE], "14")
        self.assertIn("no real car", models.describe("508/electric"))


class Layers(unittest.TestCase):
    def test_the_users_values_come_first(self):
        # the preload takes the first line of a key
        text = models.layered(f"{CARLINE}=15", "peugeot/508-pse")      # a last line without its newline too
        values = {}
        for line in text.splitlines():
            values.setdefault(*line.split("=", 1))
        self.assertEqual((values[CARLINE], values[ENERGY]), ("15", "04"))

    def test_the_command_line_layers_a_file_and_the_choice(self):
        with tempfile.TemporaryDirectory() as d:
            user = Path(d) / "coding.txt"
            user.write_text(f"{BRAND}=01\n")
            self.assertEqual(cli("coding", "ds", str(user)).stdout, f"{BRAND}=01\n{BRAND}=02\n")
            self.assertEqual(cli("coding", "dump", str(user)).stdout, f"{BRAND}=01\n")
        refused = cli("coding", "nothing")
        self.assertEqual((refused.returncode, refused.stdout), (1, ""))

    def test_the_listing_names_every_brand_and_needs_no_dump(self):
        out = cli("list").stdout
        for word in (*models.BRANDS, *models.POWERTRAINS):
            self.assertIn(word, out)
        self.assertIn("508-pse", cli("list", "peugeot").stdout)

    def test_a_run_directory_keeps_the_choice_until_dump(self):
        with tempfile.TemporaryDirectory() as d:
            run = Path(d) / "run"
            self.assertEqual(models.kept(run), "")
            self.assertEqual(models.kept(run, "DS/ds7"), "ds/ds7")
            self.assertEqual(models.kept(run), "ds/ds7")
            with self.assertRaises(ValueError):
                models.kept(run, "nothing")
            self.assertEqual(models.kept(run), "ds/ds7")
            self.assertEqual(models.kept(run, "dump"), "")
            self.assertEqual(models.kept(run), "")


class SimulatedCar(unittest.TestCase):
    BATTERY = "0x3E0.BATTERY_STATUS"

    def test_a_traction_battery_only_for_a_car_that_has_one(self):
        car = Vehicle()
        car.choose("")
        empty = car.value(self.BATTERY)
        car.choose("e-208")
        self.assertEqual(car.value(self.BATTERY), 70)
        car.reset()                                                    # the car's own "reset" keeps the choice
        self.assertEqual(car.value(self.BATTERY), 70)
        car.choose("diesel")
        self.assertEqual(car.value(self.BATTERY), empty)

    def test_a_recorded_state_is_the_start_of_its_car_only(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(models, "HERE", Path(d)):
            (Path(d) / "profile-corsa-e.txt").write_text("3E0  500  2a00000000000000\n")
            car = Vehicle()
            car.choose("")
            usual = car.value(self.BATTERY)
            car.choose("vauxhall/corsa-e")
            self.assertEqual((car.value(self.BATTERY), list(car.frames)), (42, [0x3E0]))
            car.reset()
            self.assertEqual(car.value(self.BATTERY), 42)
            car.choose("corsa-e/petrol")                 # not the car that was recorded
            self.assertEqual(car.value(self.BATTERY), usual)
            self.assertGreater(len(car.frames), 1)

    def test_the_recorded_state_in_the_tree_is_anonymous(self):
        car = Vehicle()
        car.choose("corsa-e")
        self.assertEqual([bytes(car.frames[i]).rstrip(b"\0") for i in (0x336, 0x3B6, 0x2B6)],
                         [b"VR3", b"EMU508", b"00000001"])
        # mileage, range, charge, delayed charge, language
        self.assertEqual([car.value(n) for n in (404, 346, 744, 709, 572)], [234567, 250, 70, 0, 0])

    def test_the_environment_chooses_at_the_start(self):
        before = os.environ.get("NAC_CAR")
        os.environ["NAC_CAR"] = "508-pse"
        try:
            self.assertEqual(Vehicle().value(self.BATTERY), 70)
        finally:
            os.environ.pop("NAC_CAR")
            if before is not None:
                os.environ["NAC_CAR"] = before


@unittest.skipUnless((models.ROOTFS / "usr/lib/libSystemConfiguration.so").exists(), "no dump")
class Firmware(unittest.TestCase):
    def test_the_carline_tables_of_the_dump(self):
        names = models.firmware_carlines("peugeot")
        self.assertEqual((len(names), names[20][0], names[25][1]), (36, "R83", "P21 Elec"))
        self.assertEqual(models.parse("opel/p2jo").model, "corsa-f")
        self.assertEqual(models.parse("citroen/b785mv").carline, 6)

    def test_every_key_of_every_choice_is_in_the_registry(self):
        # the preload ignores a line whose name it does not know
        registry = models.ROOTFS / "usr/share/ovip/Si/OIP_PSA_NAC_WAVE2_ERG_EmbRegistryIDs.csv"
        names = {line.split(";")[1] for line in registry.read_text(errors="replace").splitlines() if line.count(";") > 2}
        for spec in (*models.MODELS, *models.POWERTRAINS):
            self.assertLessEqual(set(models.coding(spec)), names, spec)


if __name__ == "__main__":
    unittest.main()
