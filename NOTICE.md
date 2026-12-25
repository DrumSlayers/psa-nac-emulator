# Notice

PSA NAC Emulator — Copyright © 2026 DrumSlayer. Licensed under the GNU General Public License, version 3 or later (see [LICENSE](LICENSE)).

## What this repository contains, and what it does not

It contains emulation code written for this project: launchers, stand-ins for hardware that a PC does not have (compositor, graphics, vehicle microcontroller, touch screen, NAND), a simulated car and instrument cluster, small libraries preloaded into the programs of the head unit, and documentation.

It contains **no** program, library, script, picture file, font, key or certificate of the head unit's firmware, and none is downloaded by its scripts. The firmware is read on the user's PC from a dump the user made of a unit they own. Files produced from that dump stay in folders listed in `.gitignore`.

The screenshots in `docs/img/` show the emulator at work, including the screen drawn by the firmware of the author's own unit; that interface is the property of its owners and is shown for illustration only. The simulated cluster in these screenshots is drawn by this project's code, but its figures and texts use a typeface read at run time from the same dump; that typeface is the property of its owners, no font file is included here, and without it the cluster uses a plain sans serif.

## Interface information

To make independent software work with the head unit, some facts about its interfaces were established by observing and analysing a unit the author owns, and are recorded here as data or constants:

- `cockpit/can-table.txt`, `cockpit/usdt-table.txt`: which bit of which CAN frame carries which signal number. These two tables are transcribed from the signal table of the unit's `SensorFramework` program (firmware 44.07.33.32), put in another format, with the signal names of PSA-RE; no byte of the firmware is copied;
- message layouts on the unit's internal channels (`/dev/vuc_*`, sensor pipe, cluster link) described in the READMEs and used by the stand-ins;
- a few function addresses of one binary, used by `android-auto/stubs/service.c` and `sensors/frame_trial.py`, which check the binary before use and are valid for that binary only; other addresses are quoted as references in `cockpit/KEYS.md`;
- names and values of the key and press-type enumerations, read in the Qt metadata of a library of the interface (`cockpit/keys.py`, `cockpit/KEYS.md`);
- the requests and events of the compositor protocol the interface programs speak (`hmi/src/screend.c`);
- the names and signatures of the entry points of Vivante's graphics library that one firmware plugin calls, written again in software from Vivante's published HAL headers and from the plugin's call sites (`system/src/galsw.c`);
- a few exact lines of two factory files, quoted as search anchors only: three XML elements of `cinemo_classes.xml` in `android-auto/bench.py`, four lines of the applications menu in `examples/menu-app/menu.awk`. Both scripts change a copy of the user's own file, made at run time.

Apart from those few quoted lines, no source or object code of the firmware is reproduced.

## What the code does to the software it runs

So that nobody has to find it out by reading the code:

- The Android Auto bench runs the unit's own Android Auto service, which reads the certificates of the user's unit in the user's dump. `android-auto/stubs/tap.c`, loaded into that service on the bench, writes to a log file on the PC what the service reads and writes through its TLS library, for debugging. No key is extracted, nothing is sent anywhere, and nothing of this runs in a car.
- The whole-system level starts the dump's file system with a Debian kernel, not with the unit's kernel or boot loader. Inside the emulator only, it switches off the watchdog and the services of hardware that a PC does not have.
- `system/build.py` changes one sequence of 20 bytes in Debian's dynamic loader (glibc 2.31, not a firmware file), in the image it builds, so that the unit's prelinked libraries load.
- `hmi/src/virglcaps.c` is loaded into the PC's `virgl_test_server` (virglrenderer) and shortens the capability block it sends. No code of virglrenderer is included.
- Small libraries are loaded into the unit's programs with `LD_PRELOAD` to stand for missing hardware, and two files call functions of one firmware binary by their address (listed above).
- Getting a root shell on a unit, which the dump needs, is not part of this project.

## Third parties

- **PSA-RE** (<https://github.com/prototux/PSA-RE>), Apache License 2.0 ([LICENSES/Apache-2.0.txt](LICENSES/Apache-2.0.txt)): names, scales and enumerations of CAN signals used in `cockpit/can-table.txt`, `cockpit/usdt-table.txt`, `cockpit/signals.py` and `cockpit/cirocco.py` were taken from its frame database and reformatted for this project.
- **nac_unchained** (<https://github.com/Omelnyk55/nac_unchained>), PolyForm Noncommercial 1.0.0: not included. `setup.sh --mods` downloads it to the user's PC on request; its licence then applies to the user.
- **Qt 5.5.1 headers** (Ubuntu 16.04 packages, LGPL): not included, downloaded by `examples/qt-app/build.sh`.
- **Debian** packages (glibc, Mesa, libwayland, Linux kernel, busybox), **Zig** and **PyAV**: not included, downloaded by the setup under their own licences.

## Trademarks

Peugeot, Citroën, DS, Opel, Vauxhall, PSA and Stellantis are trademarks of Stellantis N.V. or its subsidiaries. Android Auto and Google Maps are trademarks of Google LLC. CarPlay is a trademark of Apple Inc. Other names belong to their owners. This project is independent: it is not affiliated with, authorised by or endorsed by any of them.
