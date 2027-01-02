# Changelog

Versions follow [semantic versioning](https://semver.org); the number is in the file `VERSION` and `./nac-emu version` prints it. Before 1.0.0, commands, file names and the dump's format may still change between minor versions.

## Unreleased

- **The cockpit's Vehicle panel for an electric car**: with the powertrain Electric, it has the gears P, R, N, D with a button B, the drive modes Normal, Sport and Eco and the charge of the battery, in place of engine speed, fuel, coolant and oil. The slider "Pedal Emulation" takes the power of the motor from recuperation to full at any speed. What the simulated car sends then follows a recording of a real Corsa-e (cockpit/README.md).
- **The consumption history of an electric car**: the tab next to the energy flows was empty. The simulated car now keeps the history as the real one does, from the speed and the pedal of the Vehicle panel, and its buttons + and - work (cockpit/README.md).
- **The wheels turn on the energy page** of an electric or hybrid car. The program draws them in a way that only the car's graphics driver accepts; `hmi/src/sprites.c` makes up for it. It is built at the next start, without a new setup.

## 0.2.0 (2027-01-02)

The simulated car follows the rules of the real vehicle microcontroller, a NAC without NAND can be dumped and set up, and the NAC can be put in another car. A minor version and not a patch: a mod that worked here only because the emulator let everything through stops working.

**To update a clone you already have**: `git pull`, `rm hmi/build/.done`, then `./nac-emu setup /path/to/nac-dump` again. It builds the changed programs; what was read from the dump is kept.

The vehicle microcontroller (VuC), from [@morcibacsi](https://github.com/morcibacsi) (#1):

- **Not every frame the NAC sends reaches the simulated car any more.** The NAC's vehicle microcontroller (VuC), now simulated too, lets through 28 CAN identifiers and three long messages; the rest is logged as `refused` and has no effect (`car/vuc.py`, car/README.md). A program that sends another frame seemed to work here and did nothing in the car.
- **The NAC gets most frames of the car only when they change**, as from the real microcontroller, with their real length and, for six of them, a time. A program that relied on the repeats worked here and not in the car.
- **Default values for a frame the car has stopped sending**, after 5.1 s, as from the real microcontroller. `stop=ID` and `resume=ID` (or `all`), new commands of the simulated car, make a frame go missing.
- **`can=ID:HEX`**, a command of the simulated car: a frame another device sends. The `rx` lines of `can.sock` use it; a script given as `NAC_BSI` must have it for them to work.
- **For those who have their own `NAC_BSI` or read `/dev/vuc_can`**: the messages to the NAC now begin with `02`, as from the real microcontroller, no longer with `42`. With an older `NAC_BSI`, `can.sock` has no `rx` line at all. In its `tx` lines a frame shorter than 8 bytes is filled with zeros up to 8, as on the bus.

And on top of it:

- **Permissive mode, to try a mod**: "VuC filter" in the cockpit's Bus panel, or the command `vuc=open`, lets every frame through both ways and logs what a real car would refuse. Strict, the rules above, is back at every start and with `vuc=strict`.
- **Messages wait for a program of the NAC that is late**, in order, up to 256 kB: a lost frame would leave a wrong value until its next change. Beyond that they are dropped, and `RUN/serial.log` says so once.
- **docs/VUC.md**, new: what the VuC is, its devices, and what this means for a mod.

NAC without NAND, from [@hartrusion](https://github.com/hartrusion) (#2):

- **`tools/nac-dump-usb.sh` and `setup` take a NAC that has only an eMMC** (seen on a Corsa F). `system` has what it needs to start from such a dump, but no such start is confirmed yet: reports are welcome. The dump script finds out by itself which kind it is; for a NAC with a NAND nothing changes. On an unknown storage it stops without copying a partition and leaves `report.txt` on the stick.

Screens, from [@hartrusion](https://github.com/hartrusion) (#3, #4):

- **The factory screens (`hmi`, `cockpit`) use the PC's graphics card when there is one**, and 60 pictures per second instead of 30. On its author's PC (GeForce RTX 3080) the change between two tabs went from 5 to 8 pictures per second to about 40. `NAC_GPU=0` keeps them in software. An existing clone needs the update above. In the whole system the card stays on request (`--gpu`): with a GeForce RTX 3070 it changed neither the time of a page nor the pictures per second there.
- **The on-screen keyboard no longer blinks in the whole system**: only complete pictures reach the display.
- **Very long presses**: a key held 5 s or 10 s sends the codes of the car while it is still held. `media` for 5 s or `car` for 10 s opens the engineering menu, if the coding allows it (`ERG_OVIP_DTR_BTEL_ENGINEERING_MODE_000=01`).
- **`RUN/out/services.log`** ("Whole system: services" in the cockpit's Logs tab): which services are starting, for how long, and which ones wait for them.

Another car:

- **Choose the car**: `--car BRAND/MODEL/POWERTRAIN` (`hmi`, `cockpit`, `system`, `android-auto`), the variable `NAC_CAR`, and three lists on the cockpit's Coding page give the NAC another brand (skin), model (drawings) and powertrain (energy pages of a hybrid or electric car). `nac-emu cars` lists them (docs/CARS.md).
- **`corsa-e` has the settings and the state of a real car**, made anonymous. `tools/profile-from-recording.py --anonymous` now also empties what tells a driver's habits in an electric car: charge and climate schedules, consumption, range.

Fixed:

- **The whole system stopped when a client of `can.sock` sent a line and left at once.**
- **`guest.py key`**: Ctrl-C lets go of the key; it stayed down for the NAC.

Known: in permissive mode the line "a program does not read /dev/vuc_can, messages lost" can show in `RUN/serial.log` without any visible effect. `SensorFramework` opens the device twice; the second connection probably only writes (not checked).

Thanks to the two new contributors, [@morcibacsi](https://github.com/morcibacsi) for reading the rules of the VuC in its firmware and writing them down as code, and [@hartrusion](https://github.com/hartrusion) for the NAC without NAND, the graphics card, the engineering menu and the keyboard.

Run for 0.2.0: `./nac-emu test`; `setup` from nothing with the dump of a NAC with a NAND; the whole system (`system --light`) in strict and permissive mode, with the pages climate, driving and applications, climate both ways, the engineering menu, and as a DS 7, a 508 Hybrid and a Corsa-e; the Android Auto bench with a virtual phone (`android-auto/end_to_end.py`: 28 checks). Not run again: `setup --mods`, `system` without `--light` and with `--net`, a phone through the cockpit, `cluster-media`, `sensors`, the examples. Not run here: the dump script on a real NAC, a dump without NAND (its author ran `setup` with his; a start of the whole system from one is not confirmed).

## 0.1.4 (2026-12-27)

`setup --mods` failed on a dump without feature 06 of nac_unchained: if it did for you, run it again with this version.

- **`android-auto` without `--label` runs again**: the bench refused the name it gives itself, `06+02`, and stopped at once, also with the command of docs/ANDROID-AUTO.md that checks the bench without a phone. The cockpit was not concerned: it names its run.
- **`setup --mods` works on a dump without nac_unchained's feature 06**: that feature makes keys at its first installation, and `tools/nac-shell.sh` gave the installer no `/dev/urandom`, so the whole step failed. A dump that already had the feature kept its keys and did not show it.
- **`setup --mods` no longer answers for the car** when nac_unchained's feature 06 asks which cluster it has: the settings of the dump stay, `NACU_BASE` answers. It always answered 1, which means another car in nac_unchained 2.0. Version 1.6 remains the default; what was tried with 2.0 is in docs/ANDROID-AUTO.md.
- **The cockpit cuts the phone's cluster map as the installed feature 06 says** (`CROP_FULL` or `SRC_FULL` of its config), no longer always as 1.6 does.

Run for 0.1.4: `./nac-emu test`, `setup` and `setup --mods` from a fresh clone, the Android Auto bench without a phone. The dump without feature 06 was imitated by removing the feature from a dump that had it. Not run again: a session with a phone, the whole system.

## 0.1.3 (2026-12-26)

Documentation only; the programs are those of 0.1.2.

- What the READMEs listed as "not run again" was run on the commit of 0.1.2 (`system --light`, `--gpu` and `--net`, `android-auto/demo.py`, the recipes of docs/MODDING.md as written, the `fix` and `carplay` cases of `cluster-media`), and the list says so. No command had to be corrected.

Run for 0.1.3: `./nac-emu test` and `setup` from a fresh clone.

## 0.1.2 (2026-12-26)

The phone's route on the cluster.

- **Cockpit: the phone's manoeuvres on the simulated cluster.** With NAC UNCHAINED's feature 06, a route guided by the phone (Android Auto) shows its arrow, distance and road on the cluster, as in the car. The values are those the feature's link hands to the NAC's navigation; the cockpit takes the place of that program. Assumed: that the pictogram numbers are those of the NAC's frames, and the rounding of the metres to the steps of those frames. The lanes are read but not drawn.
- **`android-auto/bench.py`** gives the navigation focus the phone asks for, as the HMI does: without it the phone dropped a route some twelve seconds after starting it. Starting the phone's head unit server no longer fails on a busy phone.
- Both READMEs: the picture of an Android Auto session shows a route and its next manoeuvre on the cluster; its caption no longer says that the virtual phone has no account (it has one: docs/ANDROID-AUTO.md asks for it); one more line in the credits.

Run for 0.1.2: `./nac-emu test`, `setup` from a fresh clone, the Android Auto bench against an Android emulator (`android-auto/end_to_end.py`: 28 checks), and a session through the cockpit with a route guided by the phone (manoeuvres on the cluster, climate presses reaching the simulated car). Not run again since 0.1.1: the whole system (`system`), `hmi --gpu`, `cluster-media`, `sensors`, the examples and the dump script.

## 0.1.1 (2026-12-26)

The cluster looks like the car's, Android Auto is shown in the documentation, and the cockpit holds better over a long session.

Changed:

- **Cluster.** Figures and words are drawn in typefaces of the car, read from your dump at run time (no font file is in this repository; without a dump a plain sans serif is used). The navigation view draws its two dials as drums. The dials view no longer shows guidance nor the track played, as in the car.
- **Android Auto.** Both READMEs show a session in the cockpit: the phone's map, the climate bars, the presses reaching the simulated car, and the phone's map on the cluster. Android Auto runs on the bench, tied to the cockpit; no phone can be connected to the whole system (`system`) yet.
- **Cockpit.** A "Reboot NAC" button was added in 0.1.0; it now starts nothing after the window was closed, and comes back to the whole system's screen. Only the latest picture of the phone waits for the window: they used to pile up, 4 MB each, while a stop was under way. A log view that was hidden no longer loads all that was written meanwhile.

Fixed:

- **`system` started an old image.** After `setup --mods` was run again (or with another folder of the same name in `NAC_ROOTFS`), the whole system silently started what the image held before. The image is now made again.
- **`car/virtual-sf.sh`** waits 30 s for each of its programs instead of 10: on a loaded PC SensorFramework did not make it. `CLIMD_READ_ONLY=1` starts the climate daemon without `--commands`.
- **`android-auto/bench.py`** looks for the stand-in climate daemon under its present name.
- **Logs out of `/tmp`.** The console logs of `android-auto/end_to_end.py` and `demo.py` go to `android-auto/run/`, the pictures of `cockpit/cirocco_test.py` to the user's runtime folder.
- **`system`** stops watching for the first screen after an hour; `.gitignore` also ignores `data` when it is a link.

Documentation: [docs/KNOWN-ISSUES.md](docs/KNOWN-ISSUES.md) lists what is known and not fixed yet, mostly for sessions of several hours; `docs/REQUIREMENTS.md` says how each download is checked; `REUSE.toml` gives the licence of the files that carry no header.

Run for 0.1.1, from a clone and a dump: `setup` and `setup --mods` (with a feature folder), `./nac-emu test`, the factory screens alone (`hmi`, and `hmi --gpu`), the cockpit with its music box and its Reboot NAC button, the simulated car (`car`), the Android Auto bench against an Android emulator (`android-auto/end_to_end.py`, which needs the unpublished climate feature: 28 checks) and through the cockpit, the whole system (`system --mods`: start, commands in the guest, car commands, a daemon installed as a feature), `cluster-media` (`test.py today`), `sensors`, both examples, and the dump script against a stand-in for the NAC. **Not run again**: `system --light`, `--gpu` and `--net`, `android-auto/demo.py`, the `fix` and `carplay` cases of `cluster-media` (they need an unpublished feature), and the recipes of `docs/MODDING.md` as written.

## 0.1.0 (2026-12-25)

First public version. Everything is built on the user's PC from a dump of their own NAC; no firmware file is included.

What works:

- `setup`: builds the emulator's data from a dump (`docs/DUMP.md`).
- `hmi`: the factory screens alone under qemu-user, driven through sockets (`hmi-ctl`).
- `cockpit`: the window with the NAC's screen, the dashboard keys, the simulated CIROCCO cluster, the simulated car and BSI, and the CAN bus panel.
- `system`: the whole firmware under qemu-system-arm (slow; `--light`, `--mods`; `--gpu` experimental).
- `android-auto`: the NAC's Android Auto service against an Android emulator, with nac_unchained in the emulated system.
- `cluster-media`: what the NAC sends to the cluster for a track.
- `examples/menu-app`, `examples/qt-app`, and the recipes of `docs/MODDING.md`.

Run for 0.1.0, from a fresh clone and a dump: `setup`, `./nac-emu test`, the factory screens alone (`hmi`), the cockpit, the simulated car (`car`), both examples, and the dump script against a stand-in for the NAC. **Not re-run for 0.1.0** (last tried on 2026-12-24 and 2026-12-25, before the last changes): the Android Auto bench (`android-auto`), the whole system (`system`), `setup --mods`, `hmi --gpu`, `cluster-media`, `sensors` and the music box of the cockpit.

`./nac-emu test` (about a minute, no phone) covers the simulated car, the cockpit, the cluster, the keys and the start of the factory screens. The documentation has no picture of the Android Auto tab of the cockpit yet.

Limits: each folder's `README.md` has a section on what is assumed, deduced or not emulated. The dump the emulator was built with was made by an earlier form of the dump script; the present form was run against a stand-in for the NAC, not yet on a real one (`docs/DUMP.md`).
