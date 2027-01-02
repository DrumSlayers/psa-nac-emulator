#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Which car the NAC is in: brand, model, powertrain. The one place that says so (docs/CARS.md).

A choice is words separated by "/", in any order, each optional: a brand, a model, a powertrain
("peugeot/208", "ds", "corsa-f", "electric", "peugeot/508-pse"). "dump", or nothing: the car of the dump,
nothing changed. A choice only overrides: what it does not name keeps the dump's value, and the user's own
values of the coding win over it.

usage: models.py list [BRAND|all]          what can be chosen
       models.py coding CHOICE [FILE]      the lines of FILE (the user's NAME=HEX), then those of the choice
"""
import os
import struct
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
ROOTFS = HERE.parent / "data/rootfs"                                    # the dump: names of the firmware
UNIVERSES = HERE.parent / "hmi/build/p2/media/datastore/ui/HMIResources/Universes"          # its pictures
DUMP = "dump"
KEPT = "car-choice.txt"                                                 # in a run directory, as coding.txt


class Brand(NamedTuple):
    code: int           # ERG_OVIP_DME_BTEL_DAT_DG_BRAND_CFG_000
    name: str
    universe: str       # the skin the firmware loads for it (libUniversePlugin_NAME.so, Universes/NAME_hd)
    table: str          # g_apcCarlineTABLE of libSystemConfiguration.so


BRANDS = {
    "peugeot": Brand(0, "Peugeot", "Pixel", "PeugeutEu"),
    "citroen": Brand(1, "Citroen", "Essentiel", "CitroenEu"),
    "ds": Brand(2, "DS", "Hypnose", "DSEu"),
    "toyota": Brand(3, "Toyota", "Toyota", "Toyota"),
    "opel": Brand(4, "Opel", "GM", "Opel"),
    "vauxhall": Brand(5, "Vauxhall", "GM", "Opel"),
    "holden": Brand(6, "Holden", "Holden", "Opel"),      # named by the firmware, which has no skin for it
    "fiat": Brand(7, "Fiat", "Fiat", "Fiat"),
}


class Powertrain(NamedTuple):
    energy: int         # ERG_OVIP_D32_BTEL_TYPE_ENERGIE_000 (values as published for the NAC's telecoding)
    name: str
    hybrid: int         # ERG_OVIP_DLZ_BTEL_ATT_DG_HY_PRESENT_000: the energy pages
    combustion: int     # ERG_OVIP_BTEL_DAT_DG_HY_MTH_000_1
    electric: int       # ERG_OVIP_BTEL_DAT_DG_BEV_000_1
    rear_motor: int     # ERG_OVIP_BTEL_DAT_DG_HY_MELAR_000_1
    motor: int          # ERG_OVIP_BTEL_ELECTRICAL_MOTOR_000_1: an electric motor


POWERTRAINS = {
    "petrol": Powertrain(0, "petrol", 0, 1, 0, 0, 0),
    "lpg": Powertrain(1, "petrol and LPG", 0, 1, 0, 0, 0),
    "cng": Powertrain(2, "petrol and natural gas", 0, 1, 0, 0, 0),
    "diesel": Powertrain(3, "diesel", 0, 1, 0, 0, 0),
    "phev": Powertrain(4, "petrol plug-in hybrid", 1, 1, 0, 0, 1),
    "phev-4wd": Powertrain(4, "petrol plug-in hybrid with a rear motor (HYBRID4, PSE)", 1, 1, 0, 1, 1),
    "flex": Powertrain(5, "petrol and alcohol", 0, 1, 0, 0, 0),
    "diesel-hybrid": Powertrain(6, "diesel hybrid", 1, 1, 0, 0, 1),
    "electric": Powertrain(7, "electric", 1, 0, 1, 0, 1),
    "hydrogen": Powertrain(8, "hydrogen", 0, 0, 0, 0, 0),
}
# What the simulated car says differently, signal of ../cockpit/can-table.txt -> value. The profile is a car without
# a traction battery; with one, the energy page draws its charge (per cent; seen with an electric car).
_BATTERY = {"0x3E0.BATTERY_STATUS": 70}
CAN = {name: _BATTERY for name, p in POWERTRAINS.items() if p.hybrid}
CAN_SIGNALS = sorted({signal for signals in CAN.values() for signal in signals})


class Model(NamedTuple):
    brand: str          # whose carline table; Vauxhall has Opel's
    name: str
    carline: int        # ERG_OVIP_E3W_BTEL_DAT_DG_CARLINE_002
    real: str           # powertrains the real car was sold with (public knowledge, not read in the firmware)
    powertrain: str = None      # set when the choice names none: a car that exists with one only
    coding: dict = {}           # {key: value} read in a real car of this model; names as in coding()


def _models(brand, *rows):
    return {slug: Model(brand, *row) for slug, *row in rows}


# What the screens show of a real Opel Corsa-e (2023), decoded from a diagnostic export of its NAC: the keys that
# differ from the 508's and whose meaning is known (docs/CARS.md). The brand, carline and powertrain are above.
CORSA_E = {
    "DRE_BTEL_THEME_DEFAULT_000": 0x05,                 # theme of the skin at the start
    "EBR_BTEL_PPS_MODE_CFG_000": 0,                     # no i-Cockpit application
    "DT2_BTEL_HY_HISTO_PRESENT_000": 1,                 # history of the consumption
    "DO7_BTEL_DAT_DG_HY_BAT_LEVEL1_000": 0x0A,          # levels of the battery gauge, per cent
    "DO6_BTEL_DAT_DG_HY_BAT_LEVEL2_000": 0x17,
    "DO5_BTEL_DAT_DG_HY_BAT_LEVEL3_000": 0x23,
    "DO4_BTEL_DAT_DG_HY_BAT_LEVEL4_000": 0x2F,
    "DO3_BTEL_DAT_DG_HY_BAT_LEVEL5_000": 0x3B,
    "DO2_BTEL_DAT_DG_HY_BAT_LEVEL6_000": 0x47,
    "DOA_BTEL_DG_HY_BAT_HYST_DOWN_000": 1,
    "AKS_BTEL_AAS_000": 2,                              # parking sensors: front, rear and sides
    "E88_BTEL_ODS_TYPE_000": 2,
    "D7L_BTEL_ATT_DG_CFG_CITYPARK_000": 2,              # park assist, parallel and perpendicular
    "D8Q_BTEL_ATT_DG_CITYPARK_PUSH_000": 1,
    "DUB_BTEL_RVC_LEGAL_000": 1,                        # reversing camera
    "DUC_BTEL_RVC_REF_000": 1,
    "EO5_BTEL_CLIM_HEATED_SEAT_CFG_000_1": 1,
    "EBQ_BTEL_MASSAGING_SEAT_CFG_000": 1,
    # the menu of the vehicle settings: families and their entries
    "DRS_BTEL_MENU_AMBIANCE_2_000": 0,
    "DRU_BTEL_FAMILY_NAME_1_000": 0,
    "ERG_DSA_BTEL_NOM_ITEM1_FAMILLE__1_000": 0x00,
    "ERG_DS9_BTEL_NOM_ITEM1_FAMILLE__2_000": 0x0A,
    "ERG_DS8_BTEL_NOM_ITEM2_FAMILLE__2_000": 0x04,
    "ERG_DS7_BTEL_NOM_ITEM3_FAMILLE__2_000": 0x0F,
    "ERG_DS6_BTEL_NOM_ITEM4_FAMILLE__2_000": 0x03,
    "ERG_DS2_BTEL_NOM_ITEM1_FAMILLE__3_000": 0x07,
    "ERG_DS3_BTEL_NOM_ITEM2_FAMILLE__3_000": 0x09,
    "ERG_DS4_BTEL_NOM_ITEM3_FAMILLE__3_000": 0x00,
    "ERG_DS5_BTEL_NOM_ITEM4_FAMILLE__3_000": 0x23,
    "DZ7_BTEL_NOM_ITEM5_FAMILLE_3_000": 0x06,
    "ERG_DS0_BTEL_NOM_ITEM2_FAMILLE__4_000": 0x00,
    "ERG_DRZ_BTEL_NOM_ITEM3_FAMILLE__4_000": 0x18,
    "DYN_BTEL_NOM_ITEM5_FAMILLE_4_000": 0x1C,
    "DYL_BTEL_NOM_ITEM7_FAMILLE_4_000": 0x0E,
}
# The carline numbers and their codenames are the firmware's; the sales names are ASSUMED from public knowledge
# (in part confirmed by PyPSADiag's description of the NAC's zones). The codenames themselves are read in the dump.
MODELS = {
    **_models("peugeot",
              ("traveller", "Traveller", 0, "diesel electric"),
              ("expert", "Expert", 3, "diesel electric"),
              ("3008-2016", "3008 (2016)", 6, "petrol diesel"),
              ("5008-2017", "5008 (2017)", 7, "petrol diesel"),
              ("308", "308", 14, "petrol diesel"),
              ("308-sw", "308 SW", 15, "petrol diesel"),
              ("rifter", "Rifter", 16, "petrol diesel electric"),
              ("508", "508", 20, "petrol diesel"),
              ("508-sw", "508 SW", 21, "petrol diesel"),
              ("208", "208", 22, "petrol diesel"),
              ("2008", "2008", 23, "petrol diesel"),
              ("e-2008", "e-2008", 24, "electric", "electric"),
              ("e-208", "e-208", 25, "electric", "electric"),
              ("3008-hybrid-2019", "3008 Hybrid (2019)", 26, "phev phev-4wd", "phev"),
              ("508-sw-hybrid", "508 SW Hybrid", 28, "phev", "phev"),
              ("508-hybrid", "508 Hybrid", 29, "phev", "phev"),
              ("3008", "3008", 30, "petrol diesel"),
              ("5008", "5008", 31, "petrol diesel"),
              ("3008-hybrid", "3008 Hybrid", 32, "phev phev-4wd", "phev"),
              ("508-pse", "508 PSE", 34, "phev-4wd", "phev-4wd"),
              ("508-sw-pse", "508 SW PSE", 35, "phev-4wd", "phev-4wd")),
    **_models("citroen",
              ("spacetourer", "SpaceTourer", 0, "diesel electric"),
              ("jumpy", "Jumpy", 3, "diesel electric"),
              ("c3", "C3", 8, "petrol diesel"),
              ("berlingo", "Berlingo", 14, "petrol diesel electric"),
              ("c5-aircross", "C5 Aircross", 18, "petrol diesel phev"),
              ("c4", "C4", 19, "petrol diesel"),
              ("e-c4", "e-C4", 20, "electric", "electric")),
    **_models("ds",
              ("ds7", "DS 7", 2, "petrol diesel"),
              ("ds3", "DS 3", 3, "petrol diesel"),
              ("ds3-cabrio", "DS 3 Cabrio", 4, "petrol diesel"),
              ("ds3-crossback", "DS 3 Crossback", 5, "petrol diesel"),
              ("ds9", "DS 9", 6, "petrol"),
              ("ds3-e-tense", "DS 3 Crossback E-Tense", 9, "electric", "electric"),
              ("ds7-e-tense", "DS 7 E-Tense", 10, "phev phev-4wd", "phev-4wd"),
              ("ds9-e-tense", "DS 9 E-Tense", 11, "phev", "phev")),
    **_models("opel",
              ("crossland", "Crossland X", 0, "petrol diesel lpg"),
              ("grandland", "Grandland X", 1, "petrol diesel phev phev-4wd"),
              ("combo", "Combo Life", 2, "petrol diesel electric"),
              ("corsa-f", "Corsa F", 6, "petrol diesel"),
              ("corsa-e", "Corsa-e", 7, "electric", "electric", CORSA_E),
              ("mokka", "Mokka", 8, "petrol diesel"),
              ("mokka-e", "Mokka-e", 9, "electric", "electric"),
              ("zafira-life", "Zafira Life", 10, "diesel electric"),
              ("grandland-2021", "Grandland (2021)", 16, "petrol diesel phev")),
    **_models("fiat",
              ("scudo", "Scudo", 0, "diesel electric"),
              ("doblo", "Doblo", 1, "diesel electric")),
    **_models("toyota",
              ("proace", "Proace", 0, "diesel electric"),
              ("proace-city", "Proace City", 6, "petrol diesel electric")),
}
# seen on the factory screens of the one dump tried (2027-01-01): the brand's skin, the model's own pictures,
# the pages of the powertrain
# carlines whose pictures a real Corsa-e has in its dump (folders carline_N+1), not seen on screen here
ELSEWHERE = {"opel": (6, 7, 8, 9, 16)}
SEEN_BRANDS = ("peugeot", "citroen", "ds", "opel", "vauxhall", "toyota", "fiat")
SEEN_MODELS = ("508", "208", "e-208", "508-pse", "508-hybrid", "ds7")
SEEN_POWERTRAINS = ("petrol", "diesel", "phev", "phev-4wd", "electric")


class Choice(NamedTuple):
    brand: str = None
    model: str = None           # a name of MODELS
    carline: int = None
    powertrain: str = None


def family(brand):
    """The brand whose carline numbers `brand` uses."""
    return "opel" if BRANDS[brand].table == "Opel" else brand


def slug(text):
    return "-".join(text.lower().replace("(", " ").replace(")", " ").split())


def firmware_carlines(brand, rootfs=ROOTFS):
    """{carline number: [codename of the thermal car, of the electric one, of the hybrid one]} that the firmware of
    the dump has for `brand`, "" where it has only the number. Empty without a dump."""
    library = rootfs / "usr/lib/libSystemConfiguration.so"
    try:
        out = subprocess.run(["nm", "-D", "--print-size", str(library)], capture_output=True, text=True,
                             check=True).stdout
        data = library.read_bytes()
    except (OSError, subprocess.CalledProcessError):
        return {}
    wanted = "g_apcCarline" + BRANDS[brand].table
    symbol = next((line.split() for line in out.splitlines() if line.endswith(" " + wanted)), None)
    if symbol is None:
        return {}
    start, size = int(symbol[0], 16), int(symbol[1], 16)
    # 32-bit ELF: the loadable segments give the place in the file of an address
    at, = struct.unpack_from("<I", data, 28)
    count, = struct.unpack_from("<H", data, 44)
    loads = [(va, offset, length) for kind, offset, va, _, length, *_ in
             (struct.unpack_from("<8I", data, at + 32 * i) for i in range(count)) if kind == 1]

    def place(address):
        return next(offset + address - va for va, offset, length in loads if va <= address < va + length)

    def name(address):
        begin = place(address)
        text = data[begin:data.index(b"\0", begin)].decode("ascii", "replace")
        return "" if text.startswith("Carline ") else text

    names = [name(a) for a, in struct.iter_unpack("<I", data[place(start):place(start) + size])]
    return {n // 3: names[n:n + 3] for n in range(0, len(names), 3)}


def _named(brand, carline):
    return next((key for key, m in MODELS.items() if m.brand == family(brand) and m.carline == carline), None)


def parse(spec, rootfs=ROOTFS):
    """Choice of "word/word/word"; ValueError when a word is unknown or says a second time what another said."""
    brand = model = carline = powertrain = None
    words = [w for w in (spec or "").lower().split("/") if w and w != DUMP]
    unknown = []
    for word in words:
        if word in BRANDS and brand is None:
            brand = word
        elif word in POWERTRAINS and powertrain is None:
            powertrain = word
        else:
            unknown.append(word)
    for word in unknown:
        if model is not None or carline is not None:
            raise ValueError(f"{spec!r}: {word!r} names a second brand, model or powertrain")
        if word in MODELS:
            model = word
            owner, carline = MODELS[word].brand, MODELS[word].carline
            if brand is None:
                brand = owner
            elif family(brand) != owner:
                raise ValueError(f"{spec!r}: {word} is a model of {owner}")
            continue
        if word.startswith("carline-") and word[8:].isdigit() and int(word[8:]) < 36:
            carline = int(word[8:])
        elif brand is not None:
            carline = next((number for number, names in firmware_carlines(brand, rootfs).items()
                            if word in map(slug, filter(None, names))), None)
        if carline is None:
            raise ValueError(f"{spec!r}: unknown brand, model or powertrain {word!r} (nac-emu cars lists them; a "
                             "codename of the firmware needs its brand and the dump)")
        if brand is not None:
            model = _named(brand, carline)
    if powertrain is None and model is not None:
        powertrain = MODELS[model].powertrain
    return Choice(brand, model, carline, powertrain)


def coding(spec):
    """{key of the NAC's registry: hexadecimal value} that the choice puts over the dump's coding."""
    choice = parse(spec)
    out = dict(MODELS[choice.model].coding) if choice.model else {}
    if choice.brand is not None:
        out["DME_BTEL_DAT_DG_BRAND_CFG_000"] = BRANDS[choice.brand].code
    if choice.carline is not None:
        out["E3W_BTEL_DAT_DG_CARLINE_002"] = choice.carline
    if choice.powertrain is not None:
        p = POWERTRAINS[choice.powertrain]
        out.update({"D32_BTEL_TYPE_ENERGIE_000": p.energy, "DLZ_BTEL_ATT_DG_HY_PRESENT_000": p.hybrid,
                    "BTEL_DAT_DG_HY_MTH_000_1": p.combustion, "BTEL_DAT_DG_BEV_000_1": p.electric,
                    "BTEL_DAT_DG_HY_MELAR_000_1": p.rear_motor, "BTEL_ELECTRICAL_MOTOR_000_1": p.motor})
    # a few keys of the registry have no "OVIP" in their name: those are written in full
    return {key if key.startswith("ERG_") else f"ERG_OVIP_{key}": f"{value:02x}" for key, value in out.items()}


def signals(spec):
    """{CAN signal: value} that the choice's car sends in place of the profile's."""
    return CAN.get(parse(spec).powertrain, {})


def is_electric(spec):
    """Whether the choice names a car driven by its battery alone. A hybrid is not one, nor a car "as in the dump"."""
    powertrain = parse(spec).powertrain
    return powertrain is not None and bool(POWERTRAINS[powertrain].electric)


def layered(user, spec):
    """The coding file of a run: the user's lines, then the choice's. The preload takes the first line of a key, so
    the user's values win."""
    lines = [line for line in user.splitlines() if line]
    lines += [f"{name}={value}" for name, value in coding(spec).items()]
    return "".join(line + "\n" for line in lines)


def kept(run, spec=None):
    """The choice of the run directory `run`: `spec` when given is kept there ("" or "dump" forgets it). "" is the
    car of the dump."""
    path = Path(run) / KEPT
    if spec is None:
        try:
            return path.read_text().strip()
        except OSError:
            return ""
    parse(spec)
    spec = "" if spec.lower() == DUMP else spec.lower()
    if spec:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(spec + "\n")
    else:
        path.unlink(missing_ok=True)
    return spec


def pictures(brand, carline=None, universes=UNIVERSES):
    """Whether the dump has the pictures of the brand's skin, or of that carline in it. None: not set up."""
    if not universes.is_dir():
        return None
    folder = universes / f"{BRANDS[brand].universe}_hd"
    if carline is not None:
        folder /= f"projects/carline_{carline + 1}"            # the folder counts from 1
    return folder.is_dir()


def state_file(spec):
    """The CAN state recorded in a real car of this choice, made anonymous, when there is one: car/profile-MODEL.txt."""
    choice = parse(spec)
    if choice.model is None or choice.powertrain != MODELS[choice.model].powertrain:
        return None
    path = HERE / f"profile-{choice.model}.txt"
    return path if path.exists() else None


def remarks(spec):
    """What is not sure about a choice, one line each."""
    choice = parse(spec)
    out = []
    if choice.brand == "holden":
        out.append("the firmware has no skin for Holden: the screens stay white")
    elif choice.brand:
        if pictures(choice.brand) is False:
            out.append("this dump has no pictures of this brand: its colours and typeface only")
        elif choice.carline is not None and pictures(choice.brand, choice.carline) is False:
            out.append("this dump has no pictures of this model")
        if choice.brand not in SEEN_BRANDS:
            out.append("brand not tried")
    real = choice.model and MODELS[choice.model].coding         # its coding is a real car's
    if choice.carline is not None and choice.model not in SEEN_MODELS and not real:
        out.append("model not tried")
    if choice.model and choice.powertrain and choice.powertrain not in MODELS[choice.model].real.split():
        out.append("no real car is known with this model and powertrain")
    if choice.powertrain and choice.powertrain not in SEEN_POWERTRAINS:
        out.append("powertrain not tried")
    return out


def describe(spec):
    choice = parse(spec)
    if choice == Choice():
        return "as in the dump"
    words = [BRANDS[choice.brand].name if choice.brand else "",
             MODELS[choice.model].name if choice.model else
             f"carline {choice.carline}" if choice.carline is not None else ""]
    text = " ".join(filter(None, words))
    if choice.powertrain:
        text = ", ".join(filter(None, (text, POWERTRAINS[choice.powertrain].name)))
    return "; ".join([text, *remarks(spec)])


def announced(spec):
    """(make, model) that the Android Auto bench tells the phone."""
    choice = parse(spec)
    if choice.brand is None:
        return "Peugeot", "508"
    model = MODELS[choice.model].name if choice.model else "508" if choice.brand == "peugeot" else "NAC"
    return BRANDS[choice.brand].name, model


def listing(which=None):
    """Lines of `nac-emu cars`."""
    yes = {True: "yes", False: "no", None: "?"}
    if which is None:
        yield "Brands (--car BRAND; pictures: in this dump):"
        for key, brand in BRANDS.items():
            seen = "seen on screen" if key in SEEN_BRANDS else "screens stay white" if key == "holden" else "not tried"
            yield f"  {key:10} skin {brand.universe:10} pictures {yes[pictures(key)]:4} {seen}"
        yield "Powertrains (--car BRAND/MODEL/POWERTRAIN, or --car POWERTRAIN):"
        for key, p in POWERTRAINS.items():
            yield f"  {key:14} {p.name}{'' if key in SEEN_POWERTRAINS else '  (not tried)'}"
        yield "Models: nac-emu cars BRAND (or all). Back to the car of the dump: --car dump"
        return
    for brand in (BRANDS if which == "all" else [which]):
        if which == "all" and family(brand) != brand:
            continue
        firmware = firmware_carlines(brand)
        yield f"{brand}: name, carline, codename in the firmware, powertrains of the real car, pictures"
        for number in sorted(set(firmware) | {m.carline for m in MODELS.values() if m.brand == family(brand)}):
            key = _named(brand, number)
            names = " | ".join(filter(None, firmware.get(number, [])))
            if key is None and not names:
                continue
            name = key or f"carline-{number}"
            real = MODELS[key].real if key else "-"
            seen = ", seen on screen" if key in SEEN_MODELS else ""
            if not pictures(brand, number) and number in ELSEWHERE.get(family(brand), ()):
                seen += ", pictures present in a Corsa-e dump"
            if key and MODELS[key].coding:
                seen += f", values from a real {MODELS[key].name}"
            yield f"  {name:18} {number:2}  {names:38.38} {real:24} pictures {yes[pictures(brand, number)]}{seen}"


def main(argv):
    if argv[:1] == ["list"] and len(argv) <= 2:
        which = argv[1] if len(argv) > 1 else None
        if which not in (None, "all", *BRANDS):
            sys.exit(f"models.py: unknown brand {which!r}: {', '.join(BRANDS)}, all")
        print("\n".join(listing(which)))
    elif argv[:1] == ["coding"] and len(argv) in (2, 3):
        user = Path(argv[2]).read_text() if len(argv) == 3 and argv[2] else ""
        try:
            sys.stdout.write(layered(user, argv[1]))
        except ValueError as e:
            sys.exit(f"--car: {e}")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except BrokenPipeError:             # `nac-emu cars all | head`
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
