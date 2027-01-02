# Which car: brand, model, powertrain

The NAC of one dump behaves as another car when its coding says so. You choose:

```sh
./nac-emu cars                          # brands and powertrains
./nac-emu cars peugeot                  # its models (cars all: every brand)
./nac-emu hmi --car ds/ds7              # the factory screens as in a DS 7
./nac-emu hmi --car peugeot/208         # a model
./nac-emu hmi --car electric            # the dump's car, electric
./nac-emu hmi --car 508-pse             # a model that exists with one powertrain brings it
./nac-emu hmi --car dump                # back to the car of the dump
./nac-emu cockpit --car citroen/c4      # also: system --car, android-auto --car
```

In the cockpit: the three lists Brand, Model and Powertrain at the top of the Coding page (BSI panel), then "Apply car and restart".

A choice is up to three words separated by `/`, in any order: a brand, a model, a powertrain. What it does not name keeps the dump's value; with nothing chosen, nothing changes. A model is a name of the list, `carline-N`, or a codename of the firmware with its brand (`opel/p2jo`). The variable `NAC_CAR` is the default of `--car`.

The factory screens keep the choice in their run directory (`car-choice.txt`), as they keep `--coding`. **Your own values of the coding win** over the car's (`--coding`, the "Override" column, `system --coding FILE`).

## What the choice changes

| | Key of the coding (`ERG_OVIP_…`) | Values |
|---|---|---|
| brand | `DME_BTEL_DAT_DG_BRAND_CFG_000` | 0..7, table below |
| model | `E3W_BTEL_DAT_DG_CARLINE_002` | 0..35, the "carline": its meaning depends on the brand |
| powertrain | `D32_BTEL_TYPE_ENERGIE_000` | 0..8, table below |
| | `DLZ_BTEL_ATT_DG_HY_PRESENT_000` | 1: the energy pages |
| | `BTEL_DAT_DG_HY_MTH_000_1`, `BTEL_DAT_DG_BEV_000_1` | combustion engine, battery electric |
| | `BTEL_DAT_DG_HY_MELAR_000_1`, `BTEL_ELECTRICAL_MOTOR_000_1` | rear electric motor; an electric motor |

And one signal of the simulated car (unless the car has a recorded state, below), for a car with a traction battery: the charge, `BATTERY_STATUS` of frame `0x3E0`, at 70 (per cent, drawn on the energy page). In the cockpit, `electric` also gives the simulated car the [instruments of an electric car](../cockpit/README.md#the-vehicle-panel-of-an-electric-car). No other CAN signal was found to be needed to tell the car; the VIN frames keep the profile's.

The Android Auto bench tells the phone the chosen make and model.

Where this comes from: the brand and carline tables of `libSystemConfiguration.so` (`scGetBrand`, `scGetCarline`: each key indexes them), the skin chosen from the brand by `PsaProjectConfiguration::getCodedUniverse`, the energy values of `ConfigurationClient::getWelcomeScreen` (4 and 6: plug-in hybrid picture, 7: electric). Names of the energy values and of the keys: the registry of the dump and [PyPSADiag's NAC.json](https://github.com/Barracuda09/PyPSADiag/blob/main/json/TELEMAT/NAC.json).

## Brands

"Pictures" is about the one dump tried (a Peugeot 508 II, 44.07.33.32): `nac-emu cars` says it for yours. A brand without pictures keeps its colours and typeface, which are in the firmware's libraries, but its icons and car drawings are missing from the screens.

| `--car` | Value | Skin of the firmware | Pictures | Seen on screen |
|---|---|---|---|---|
| `peugeot` | 0 | Pixel | yes | yes |
| `citroen` | 1 | Essentiel | no | colours and typeface |
| `ds` | 2 | Hypnose | yes | yes |
| `toyota` | 3 | Toyota | no | colours and typeface |
| `opel` | 4 | GM | no | colours and typeface |
| `vauxhall` | 5 | GM | no | colours and typeface |
| `holden` | 6 | none | | the screens stay white |
| `fiat` | 7 | Fiat | no | colours and typeface |

## Powertrains

| `--car` | Energy value | Seen on screen |
|---|---|---|
| `petrol` | 0 | no energy application |
| `lpg`, `cng` | 1, 2 | not tried |
| `diesel` | 3 | the dump's own |
| `phev` | 4 | energy application: flows, statistics, charge, e-Save; front motor |
| `phev-4wd` | 4, rear motor | the same with a motor on each axle (HYBRID4, PSE) |
| `flex` | 5 | not tried |
| `diesel-hybrid` | 6 | not tried |
| `electric` | 7 | energy application: flows, statistics, charge |
| `hydrogen` | 8 | not tried; only the energy value was found for it |

Any model takes any powertrain; `nac-emu cars BRAND` says which ones the real car was sold with, and a choice outside them is remarked.

Sport and performance versions: the firmware tells the Peugeot 508 PSE and 508 SW PSE apart, as carlines of their own (`508-pse`, `508-sw-pse`), with their pictures. No key or carline for GT or GTi was found. `EOH_BTEL_DYNAMIC_SPORT_000_1` is the Sport driving mode as an option, not a trim level.

## Models

The carline numbers and their codenames (`R83`, `P21 Elec`, `P2JO`) are the firmware's; `nac-emu cars` and the cockpit read the codenames from your dump. The sales names of the presets (`508`, `e-208`, `corsa-f`) are **assumed** from public knowledge, in part confirmed by PyPSADiag's list. A carline without a preset is chosen by its number or codename.

In the dump tried, the pictures of carline N are in `HMIResources/Universes/SKIN_hd/projects/carline_N+1`. Seen with their own pictures: 508 (the dump), 208, e-208, 508 Hybrid, 508 PSE, DS 7. The others are offered and **not tried**.

**Add a preset**: one line in `MODELS` of [`car/models.py`](../car/models.py): name, sales name, carline, powertrains of the real car, the powertrain it brings if it has only one, and the keys read in a real one, if you have them. Add its name to `SEEN_MODELS` once you saw it on screen.

## Opel Corsa

`--car corsa-e` (carline 7, electric) carries **values from a real Corsa-e** (2023), decoded from a diagnostic export of its NAC with the layout the firmware has for its telecoding zones (`etc/SysCfg/CodingCstCodingFile.xml` and `SysCfgMapCodingFile.xml`). Its brand, carline and powertrain keys are the ones above. It also sets the keys that differ from the 508's and are understood (`CORSA_E` in [`car/models.py`](../car/models.py)): default theme, no i-Cockpit application, consumption history and levels of the battery gauge, parking sensors on the sides, park assist, reversing camera, heated and massaging seats, and the menu of the vehicle settings. `--car corsa-f` (carline 6, `P2JO`) comes from the firmware's table alone. Both also with `vauxhall/`.

Seen with the 508's dump: the Opel colours and typeface, the energy application with its statistics and charge pages, "Park Assist" among the driving functions, and a vehicle settings menu without its parking family. **The Opel pictures are not in that dump**: no icons and no drawing of the car. The language and the units, which differ too, are the owner's settings and are not part of the preset; the simulated cluster stays the 508's.

**Its state on the CAN bus** was recorded on a real Corsa-e, made anonymous and published with its owner's consent: [`car/profile-corsa-e.txt`](../car/profile-corsa-e.txt). `--car corsa-e` (and `vauxhall/corsa-e`) starts from it; your `car/profile.local.txt` wins over it. `--car electric` does not use it: these are this car's options and settings.

The recording itself, replayed (`replay=FILE,HH:MM:SS`), drives the factory screens with `--car corsa-e`: the park assist page with its steps, the energy application, the outside temperature. The drawings (energy flows, parking view) need the Opel pictures and stay empty here.

**Pictures**: a real Corsa-e has in its dump the folders `carline_7` (Corsa, combustion), `carline_8` (electric), `carline_9`, `carline_10` (probably Mokka) and `carline_17` (probably Grandland): this agrees with "folder = carline + 1" and with the Opel carlines 6, 7, 8, 9 and 16. Not seen on screen here.

This is about the car. What is particular to a NAC *unit* is not chosen here but found in its dump: a NAC without NAND, first seen on a Corsa F, is handled by `tools/nac-dump-usb.sh`, `setup.sh` and `system/` whatever `--car` says ([DUMP.md](DUMP.md)).
