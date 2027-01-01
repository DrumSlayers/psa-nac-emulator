# PSA NAC Emulator

**Run the software of a PSA / Stellantis NAC infotainment head unit (Peugeot, Citroën, DS, Opel, Vauxhall) on a Linux PC, to develop and test NAC mods without the car.**

The emulator takes a dump of *your own* NAC and runs its real programs under QEMU: the factory touch screens, the Android Auto service, the CAN stack. Around them it simulates what the head unit talks to: the car on the CAN bus, the instrument cluster, the keys of the dashboard and of the steering wheel, a phone.

![The cockpit window: simulated instrument cluster, the NAC's real screen, dashboard keys and the CAN bus](docs/img/cockpit.webp)

*[Lire en français](README.fr.md)*

> [!IMPORTANT]
> **No firmware is in this repository, and none is downloaded.** It only holds emulation code: shims, stand-ins for the missing hardware, a simulated car. You need a dump of a NAC you own ([docs/DUMP.md](docs/DUMP.md)). Never share or publish a dump: it holds proprietary software and personal data.

## Why

A mod for the NAC is usually tried in the car: slow, and a mistake can leave the screen black. Here you get, on your desk:

- the **real programs** of your firmware, so a patch that works here was tried against the real code;
- a **root shell**, every log, `strace`, a debugger, a CAN bus you can read and write;
- a system you **cannot brick**: every run starts again from your dump, which is only read.

## Screenshots

In every picture, the NAC's screen (1920x720) is drawn by the factory programs of one dump, running in the emulator. The window around it, the instrument cluster and the panels are drawn by this project. That NAC starts in French; where its screens are in English, the simulated car was told to ask for it (`hmi-ctl car VEHICLE_LANGUAGE=1`).

The NAC's own screens, with the factory interface programs alone (`./nac-emu hmi`):

| Climate, following the simulated car | Connectivity |
|---|---|
| ![Climate page](docs/img/hmi-climate.webp) | ![Applications page](docs/img/hmi-apps.webp) |
| **Vehicle settings** | **Settings and profiles** |
| ![Vehicle settings page](docs/img/hmi-driving.webp) | ![Settings page](docs/img/hmi-settings.webp) |

The whole firmware booted in a virtual machine (`./nac-emu system`), with the simulated car behind it: what you switch on the screen goes to the car, and what the car says comes back to the screen. These four are in French, the language that NAC starts in:

| Climate | Driving functions |
|---|---|
| ![Climate page of the whole system](docs/img/system-climate.webp) | ![Driving functions of the whole system](docs/img/system-driving.webp) |
| **Vehicle settings** | **Vehicle applications of the car's coding** |
| ![Vehicle settings of the whole system](docs/img/system-vehicle-settings.webp) | ![Vehicle applications](docs/img/system-apps.webp) |

The cockpit window with its vehicle panel: sliders and boxes for what the simulated car sends.

![Cockpit, vehicle panel](docs/img/cockpit-vehicle.webp)

The views of the simulated instrument cluster. Shapes and layout are drawn by this project; the figures use the car's typeface, read at run time from the dump (no font file is in this repository; without a dump a plain sans serif is used). For this picture the frames a NAC sends (guidance, a track with its cover, a call) were made by a script, as the tests do, and the map and the cover are test pictures. As in the car, the dials view shows neither guidance nor track. The simulated cluster draws neither alert messages nor the parking aid.

![Six views of the simulated cluster](docs/img/cluster-views.webp)

The CAN bus as the cockpit shows it: every frame with its source (the NAC, or the simulated car), the signals of the selected frame, and a line to send a frame to the NAC.

![Bus panel of the cockpit](docs/img/cockpit-bus.webp)

Four pages of the BSI panel, the simulated car's computer: its climate, the options the car says it has, the settings it keeps, its alerts.

![BSI panel: climate, options, settings, alerts](docs/img/cockpit-bsi.webp)

Android Auto in the cockpit: the NAC's real Android Auto service against the Android Auto application of an Android emulator (its position is simulated: Paris, with a route under way in Google Maps). The climate bars on both sides of the phone's picture are drawn by a climate feature that is not published ([NAC_FEATURES](#optional-features-nac_features)); here its "+" was touched twice on the screen, and the BSI panel shows the presses reaching the simulated car. The simulated cluster, in its navigation view, shows what nac_unchained's feature 06 puts there: the map the phone sends to the cluster and, on the cluster's own navigation widget, the next manoeuvre of the phone's route.

![Cockpit with Android Auto: the phone's route, the climate bars, the BSI panel, the phone's map and its next manoeuvre on the cluster](docs/img/cockpit-android-auto.webp)

The Android Auto tab: the state of the session, the music sent to the cluster without a phone, and the milestones of the bench.

![Android Auto tab of the cockpit](docs/img/cockpit-android-auto-tab.webp)

An application of your own in the factory menu ([`examples/menu-app`](examples/menu-app/README.md)):

| Your own button in the Applications menu | Your own page |
|---|---|
| ![Example button](docs/img/menu-app-button.webp) | ![Example page](docs/img/menu-app-page.webp) |

## What you can build with it

- **Patches** of the factory software: change a QML page, a script or a configuration file, or patch a binary, and see the real program run with it. `hmi --bind yours:/path/in/the/NAC` puts your file over the factory one for one run; `nac-emu shell` runs your installer in a copy you made (`cp -a --reflink=auto data/rootfs /var/tmp/try`), and `diff` shows what it changed.
- **Mods**: libraries preloaded into a factory program (`--preload`), daemons next to the real `SensorFramework` that read and send car signals, features in the format of nac_unchained (`setup --mods your/NN_Feature` installs them with its installer), libraries inside the Android Auto service (`android-auto --first lib.so`).
- **Native applications** in the NAC's own Applications menu: [`examples/menu-app`](examples/menu-app/README.md) adds a button to the factory menu and opens a QML page of yours inside it, with the factory style; shown, opened and touched in the emulator. For logic behind the page, compile a daemon in C with `nac-emu zig cc` and start it with `hmi --run`. A program with its own Qt 5.5 window is possible too: [`examples/qt-app`](examples/qt-app/README.md), alone on the screen only.

Step by step: [docs/MODDING.md](docs/MODDING.md).

## What runs

| Part | What it is | Ready in |
|---|---|---|
| [`cockpit/`](cockpit/README.md) | A window: the NAC screen (touch with the mouse), dashboard and steering wheel keys, a drawn instrument cluster, the CAN bus (frames, signals, record, replay, inject) | seconds |
| [`hmi/`](hmi/README.md) | The factory interface programs alone (climate, settings, applications, radio, phone pages), with options to put your QML, libraries and daemons in | 20 to 45 s |
| [`android-auto/`](android-auto/README.md) | The NAC's Android Auto service against the real Android Auto app of an Android emulator: video, touch, your `LD_PRELOAD` libraries | 40 s a session |
| [`car/`](car/README.md) | The NAC's real `SensorFramework` and CAN plugin with a simulated car behind them: every frame the NAC receives, the settings and buttons it sends answered | 5 s |
| [`system/`](system/README.md) | The whole firmware booted with its systemd under `qemu-system-arm`: every program of the NAC at once, stock or as an installer left it | 4 min 30 s to 9 min |
| [`cluster-media/`](cluster-media/README.md) | The coding of your car served to the factory programs, and what the NAC sends to the instrument cluster for music | |
| [`sensors/`](sensors/README.md) | Frames of the sensor pipe of the Android Auto service (fuel, outside temperature) | |
| [`tools/`](tools/README.md) | A root shell in a folder of the system (give it a copy, to run an installer safely), a C compiler set for the NAC, the dump script, the recorder of a drive | |

### How fast

Measured on 2026-12-25 on a laptop doing nothing else (Core i7-1185G7, 4 cores and 8 threads, 15 GB, QEMU 11.2). A page is counted as there when a capture of the screen matches a picture of it.

| Level | First page | Then a page after its key | What it is for |
|---|---|---|---|
| one program ([docs/MODDING.md](docs/MODDING.md), recipe 8) | no screen | | a library or a daemon alone |
| factory screens alone, `hmi` | 22 s, `ready` after 35 s | 3 to 7 s the first time, then 2 to 4 s | everyday work on a page, a library, a daemon |
| whole system, `system` | 6 to 9 min | 33 to 51 s in the first quarter of an hour, then 15 to 17 s | the last check: the real boot, every program at once |
| whole system, `system --light` | 4 min 30 s | 9 to 27 s | the same without four costly factory services |
| whole system, `system --light --gpu` | 4 min 30 s | 13 to 23 s | an experiment: no gain |

On a PC busy with other work these times double or more ([hmi/README.md](hmi/README.md), [system/README.md](system/README.md)).

What is real and what is simulated is listed in each folder's README. In short: programs, libraries, QML and the coding of the car are real; the graphics chip, the vehicle microcontroller, the car, the instrument cluster and the sound hardware are replaced.

## Tested with

One dump only here, so far (`setup` was also run by its owner with the dump of a NAC without NAND, from a Corsa F):

| | |
|---|---|
| Car | Peugeot 508 II, 1920x720 screen |
| Firmware | NAC Wave 4, 44.07.33.32 |
| PC | Arch Linux and CachyOS, x86_64, QEMU 11.1 and 11.2 |

Another firmware, screen size or brand may need changes. Some parts say so themselves: the touch of the Android Auto bench uses addresses of this firmware's binary and checks them before use. Reports and patches for other versions are welcome.

Run for 0.2.0 (2027-01-01): `./nac-emu test`, `setup` from nothing, the whole system (`system --light`: strict and permissive mode, climate both ways, the engineering menu, and as a DS 7, a 508 Hybrid and a Corsa-e) and the Android Auto bench with a phone (`android-auto/end_to_end.py`: 28 checks). The rest was run for earlier versions. For 0.1.4 (2026-12-27): `./nac-emu test`, `setup` and `setup --mods` from a fresh clone, and the Android Auto bench without a phone. Last run for 0.1.2 (2026-12-26; 0.1.3 changed the documentation only): the Android Auto bench with a phone (`android-auto/end_to_end.py`: 28 checks) and a session through the cockpit with a route guided by the phone. The rest was last run for 0.1.1 (2026-12-25 and 2026-12-26), from a clone and a dump: `setup` and `setup --mods` (with a feature folder), `./nac-emu test`, the factory screens alone (`hmi`, and `hmi --gpu`), the cockpit with its music box and its Reboot NAC button, the simulated car (`car`), the Android Auto bench against an Android emulator (`android-auto/end_to_end.py`, which needs the unpublished climate feature: 28 checks) and through the cockpit, the whole system (`system --mods`: start, commands in the guest, car commands, a daemon installed as a feature), `cluster-media` (`test.py today`), `sensors`, both examples, and the dump script against a stand-in for the NAC. Run on 2026-12-26 on the commit of 0.1.2: two starts each of `system --mods --light`, `--mods --gpu` and `--mods --net` to the first page (between 4 min 22 s and 6 min 31 s, 6 min 22 s without any of them; a minute and a half later the failed units were the nine of the system without option, eight with `--light`, which removes one of them), `android-auto/demo.py --photo` with the virtual phone (its three climate presses reached the simulated car; the phone was still on its first-connection screen, so no Android Auto page was looked at), and the recipes of [docs/MODDING.md](docs/MODDING.md) as written, in a fresh clone (recipe 9 in the work tree). The `fix` and `carplay` cases of `cluster-media` passed too, but with a feature that is not published: a reader cannot repeat them.

## Quick start

1. **Tools** (Arch; other distributions: [docs/REQUIREMENTS.md](docs/REQUIREMENTS.md)):

   ```sh
   sudo pacman -S --needed qemu-user-static bubblewrap gcc make e2fsprogs libarchive rsync git wayland dbus \
       python-dbus python-gobject python-pillow python-pytest pyside6 uv ffmpeg clang lld
   ```

2. **A dump of your NAC**: [docs/DUMP.md](docs/DUMP.md). About 7 GB on a USB stick, made over SSH; the NAC's storage is only read.

3. **Set up** (a few minutes and 8 GB; the dump is checked, then only read):

   ```sh
   git clone https://github.com/DrumSlayers/psa-nac-emulator
   cd psa-nac-emulator
   ./nac-emu setup /path/to/nac-dump
   ```

   `/path/to/nac-dump` is the folder the dump script made, the one that holds `MD5SUMS`, `system.tar`, `mmcblk1p1.part0000`, `mmcblk1p2.part0000…` and `mtd0.part0000` (`mmcblk1boot0.part0000` on a NAC without NAND) (for instance `/run/media/$USER/DISK/nac-dump`). Give the folder itself, not a file in it, and leave the names as the script wrote them.

   You should see `== checking the dump (a few minutes)`, then one `== data/…` line per thing built, and at the end `== ready: ./nac-emu cockpit --no-phone`. Run again, it only builds what is missing. If it stops instead:

   | Message | What to do |
   |---|---|
   | `missing: …` | install the tools it names (step 1, or [docs/REQUIREMENTS.md](docs/REQUIREMENTS.md)), run it again |
   | `not a NAC dump, FILE is missing in …` | the path is not the dump folder, or a file was renamed: give the folder that holds `MD5SUMS` and `system.tar` |
   | `the dump does not match its MD5SUMS` | the lines above it name the files: copy them again from the stick; if you renamed a file, put its name back (or correct its line in `MD5SUMS`) |
   | `mmcblk1p3 is not in the dump` | not an error: everything works but `system` |

4. **Run**:

   ```sh
   ./nac-emu cockpit --no-phone     # the window
   ./nac-emu test                   # self-tests, no window, about a minute
   ./nac-emu                        # every command
   ```

   The window opens at once with the simulated cluster and the keys; the NAC's own screen comes up in it after about half a minute (its status line goes from `starting` to `ready`). `./nac-emu test` must end with `all passed`.

`./nac-emu version` prints the version; what each version brings is in [CHANGELOG.md](CHANGELOG.md).

Android Auto needs two more things, an Android emulator and [nac_unchained](https://github.com/Omelnyk55/nac_unchained) in the emulated system: [docs/ANDROID-AUTO.md](docs/ANDROID-AUTO.md).

Keep the dump folder where it is: `setup.sh` links it as `data/dump`, and `system/` reads it again through that link when it builds its images. If you move it, set `NAC_DUMP=/new/path` (or run `./nac-emu setup /new/path` again, which checks it and makes the link again).

## When it fails

One line per case: what you see, what to check, what to do.

| You see | Check | Do |
|---|---|---|
| `setup.sh: put the emulator in a path without spaces, outside /tmp` | `pwd` | clone it again elsewhere, e.g. under your home |
| `setup.sh: missing: …` | `./nac-emu setup --check` | install what it lists ([docs/REQUIREMENTS.md](docs/REQUIREMENTS.md)) |
| `missing  Linux 6.7 or later`, `bubblewrap 0.10`, `not setuid` or `user namespaces` in `setup --check` | the line itself says which | see "Check your PC" in [docs/REQUIREMENTS.md](docs/REQUIREMENTS.md) |
| `cockpit.sh: …/data/venv-ui/bin/python is missing, run setup.sh`, the same from `zig` or `test.sh` | `ls data/` | `./nac-emu setup DUMP` |
| `build/sysroot is missing: run src/sysroot.py` | `ls hmi/build` | `./nac-emu setup DUMP` (it runs that step for you) |
| A step of `setup` is not redone after a `git pull` | `setup.sh` keeps every step whose result exists | delete what the step made (`hmi/build/.done` for the factory screens), run `setup` again |
| `virtual-sf: missing …` | the path it gives | `./nac-emu setup DUMP`; with `CLIMD`, a path that exists |
| `virtual-sf: … did not start, see RUN/*.log` | `sf.log`, `bsi.log` in that run directory | the log says which program stopped |
| `not in …: …conn_AndroidAutoProjection.out` or `libnacu02wl.so` (android-auto) | `ls data/rootfs-mods` | `./nac-emu setup --mods` ([docs/ANDROID-AUTO.md](docs/ANDROID-AUTO.md)) |
| `--gpu needs virgl_test_server` | `command -v virgl_test_server` | install virglrenderer, or run without `--gpu` |
| The factory screens are slow | the line `drawing …` of `hmi`, or of the factory log in the cockpit's Logs tab | `in software` gives the reason; with `virgl_test_server` and a graphics card they are several times faster ([hmi/README.md](hmi/README.md)) |
| `virtual-nac: … is in use by another system` | the pid it gives, `pgrep -af virtual-nac` | stop that system, or give this one another `--run-dir` |
| `virtual-nac: car.py ended, see …/car.err` | that file | the last lines say why the car stopped; the whole system stops with it |
| `A cockpit already runs with the directory …` | another cockpit is open | close it, or give this one `--run DIR` |

Where the logs are:

- factory screens: `RUN/log/` (one file per program), `RUN/car/` for the car; RUN is `$XDG_RUNTIME_DIR/nac-emu-hmi` or `--run-dir`;
- started by the cockpit: `cockpit/run/factory.log`, and `$XDG_RUNTIME_DIR/nac-emu-cockpit-*/log/`;
- whole system: `system/run/` or `--run-dir`: `serial.log` (console), `car.err`, `bsi.log`, `car.log`;
- car alone: the `--run-dir` you gave: `bsi.log`, `sf.log`, `climd.log`.

## Optional features: `NAC_FEATURES`

`NAC_FEATURES` is a folder of feature folders (`NN_Name/`, in the format of nac_unchained). By default it is `features/` at the top of the repository, which git ignores.

Some sections of the folder READMEs use three features: `50_AA_Climate`, `51_Settings_App` and `52_AA_Cluster_Music`. They are mods of this repository's author and are not published at the time of writing. Without them, those sections do not apply; the rest of the emulator works.

## Variables

| Name | Used by | Default | Effect |
|---|---|---|---|
| `NAC_FEATURES` | `setup --mods`, `car`, `android-auto --climate`, `cockpit`, `hmi`, `cluster-media` | `features/` | folder of the optional features, above |
| `NAC_DUMP` | `system` | the target of `data/dump` | the dump folder read when the images are built |
| `NAC_ROOTFS` | `system`, `android-auto` | `system`: `data/rootfs` (`--mods`: `data/rootfs-mods`); `android-auto`: `data/rootfs-mods` if it exists, else `data/rootfs` | the system tree to run |
| `ROOTFS` | `car` | `data/rootfs` | the system tree SensorFramework is taken from |
| `CLIMD` | `car` | `nacu50-climd` of `$NAC_FEATURES/50_AA_Climate`, if there | an ARM daemon started next to SensorFramework |
| `NAC_BSI` | `hmi`, `system` | `car/bsi.py` | another simulated car, same options |
| `NAC_CAR` | `hmi`, `system`, `cockpit`, `android-auto`, `car` | unset: the car of the dump | the default of `--car`: brand, model, powertrain ([docs/CARS.md](docs/CARS.md)) |
| `NAC_P2` | `system` | `data/p2.img` | the data partition image |
| `NAC_SNAPSHOT` | `system` | `on` | `off` keeps the guest's writes in the images ([system/README.md](system/README.md)) |
| `NAC_APPEND` | `system` | empty | added to the kernel command line of the virtual machine |
| `NAC_SMP`, `NAC_MEM` | `system` | `8`, `2048` | processors and memory (MiB) of the virtual machine |
| `NAC_NET_PORTS` | `system --net` | `5288` | TCP ports of the PC that lead to the NAC, as `PORT` or `PC_PORT:NAC_PORT` |
| `NAC_LOCK` | `system` | unset | a file: a start waits until no other system started with the same file runs |
| `NAC_GPU` | `hmi`, `cockpit` | unset | unset: the factory screens draw with the PC's graphics card when it can be used, else in software; `0`: always in software; `1`: as `hmi --gpu`, an error when `virgl_test_server` is missing |
| `NACU_REF`, `NACU_FEATURES`, `NACU_BASE`, `NACU_THEN` | `setup --mods` | version 1.6; `01 02 03 05 06 07 10`; none; none | version and features of nac_unchained, the answer to feature 06's question about the car's cluster, a command run after its installers ([docs/ANDROID-AUTO.md](docs/ANDROID-AUTO.md)) |
| `ANDROID_HOME` | `android-auto`, `cockpit` | `~/Android/Sdk` | where `adb` is looked for (`platform-tools/`) when it is not in `PATH` |
| `BENCH_SERIAL` | `android-auto`, `cockpit` | `emulator-5580` | the phone `adb` talks to |
| `PCL_ERG_LOG` | `cluster-media/erg/pcl_erg.so` (`hmi`, `system`) | unset | set: each read of the coding is written to the program's error output |
| `XDG_RUNTIME_DIR` | `hmi`, `hmi-ctl`, `cockpit` | unset: `/tmp` (`hmi`), `cockpit/run` (cockpit) | parent of the run directories `nac-emu-hmi` and `nac-emu-cockpit-*` |
| `STEP` | `tools/nac-dump-usb.sh` | `10` | seconds between two looks at the dump's progress |

## Another car

The dump is of one car; the screens can be those of another brand, model or powertrain: `./nac-emu hmi --car ds/ds7`, `--car electric`, or the three lists on the cockpit's Coding page. `./nac-emu cars` lists them, and says what your dump has pictures for: [docs/CARS.md](docs/CARS.md).

## Develop a mod

What passes between your mod and the car is decided by the vehicle microcontroller: [docs/VUC.md](docs/VUC.md).

[docs/MODDING.md](docs/MODDING.md) has the recipes, and says which ones were run:

- run an installer script in a copy of the system and see what it changed, without a car;
- compile C for the NAC (ARM, glibc 2.18) and preload it into a factory program;
- put a QML file over the factory one and see the page;
- start your daemon next to the real `SensorFramework`, read and send CAN signals;
- press the dashboard keys, change the climate from the car side, replay a drive recorded in your car;
- load your library into the Android Auto service and watch what goes to the phone.

## How it fits together

```mermaid
flowchart LR
    dump[(your dump)] -->|setup.sh| data[data/: system, data partition, coding]
    data --> hmi[hmi: factory screens<br/>qemu-arm]
    data --> aa[android-auto: AA service<br/>qemu-arm]
    data --> sys[system: whole firmware<br/>qemu-system-arm]
    car[car: SensorFramework<br/>+ simulated car] <-->|CAN frames| hmi
    car <--> aa
    car <--> sys
    cockpit[cockpit window] --- hmi
    cockpit --- aa
    cockpit --- sys
    cockpit --- cluster[simulated instrument cluster]
    phone[Android emulator<br/>Android Auto app] <--> aa
```

Everything extracted from the dump, downloaded or compiled lands in `data/`, in the `build/`, `run/`, `img/` and `deb/` folders of the parts, and in a few compiled files next to their sources. All of it is in `.gitignore`: keep it out of any commit.

## Limits

- No navigation (its engine and maps are not emulated), no sound, no radio tuner, no Bluetooth, no Wi-Fi, no CarPlay.
- The whole-system mode takes four and a half to nine minutes to show its first page and 9 to 51 s to open another (the table under "How fast"); its navigation stays on "loading".
- The model of the car is partly assumed from one Peugeot 508; each README separates what was proven from what was assumed.
- No USB media, no GPS, no cameras, no parking aid.
- In the whole system, three factory programs that wait for hardware which is not there (`brsCore` for the radio tuner, `DispMgrDaemon` for the display link, `GenKit`) are ended 16 to 19 minutes after the start, and the services of absent hardware are off: a program that calls one of them over D-Bus waits 25 s for its error ([system/README.md](system/README.md)).
- Android Auto only through the TCP transport of nac_unchained's feature 02: no USB, no wireless.
- **No phone can be connected to the whole system (`system`) yet.** Android Auto is tried on the bench (`android-auto`, and the cockpit's Android Auto tab), a machine apart that runs the NAC's Android Auto service alone, with the same simulated car.
- In `hmi`, no factory daemon behind the pages (Bluetooth, Wi-Fi, profiles, time).
- Timing is not emulated: speeds and delays are those of qemu on your PC, not those of the NAC.

## Glossary

- **NAC**: the infotainment head unit of PSA / Stellantis cars, the unit this project emulates.
- **BSI**: the body computer of the car; `car/bsi.py` plays it, with the climate.
- **VuC**: the vehicle microcontroller of the NAC, between its programs and the CAN bus (`/dev/vuc_*`); replaced here.
- **DLT**: the log system the NAC's applications write to (`dlt-receive` reads it).
- **ERG**: the coding of the car as the NAC stores it, served here by `cluster-media/erg/`.
- **SDP**: the service discovery of Android Auto (`ServiceDiscoveryResponse`), the first exchange of a session.

## Legal

- This project is not affiliated with, endorsed by or supported by Stellantis, PSA, Peugeot, Citroën, DS Automobiles, Opel, Vauxhall, Continental, Google or Apple. Their names are used only to say what the software works with.
- It contains no file, key or certificate of the firmware, and no code of it apart from a few single lines quoted as search anchors and two tables transcribed from it ([NOTICE.md](NOTICE.md) lists them). The firmware you run is the one of a unit you own, read from your own dump; you are responsible for having the right to do so where you live.
- Interface facts (positions of CAN signals, message formats, a few function addresses) were found by analysing a head unit for interoperability; signal names come from [PSA-RE](https://github.com/prototux/PSA-RE). Details: [NOTICE.md](NOTICE.md).
- A car is not a toy. What works in an emulator can still fail in a car: try a mod parked, keep a way back, and never put on the road something that touches driving or safety functions. No warranty of any kind, see the licence.

## Credits

- [nac_unchained](https://github.com/Omelnyk55/nac_unchained): the mods this emulator was first built to try, and the transport its Android Auto bench relies on. Downloaded by `setup.sh --mods` on your request, never redistributed here.
- [PSA-RE](https://github.com/prototux/PSA-RE): names and scales of the CAN signals.
- [open-my-nac](https://github.com/ludwig-v/open-my-nac): root access to a NAC.
- [@morcibacsi](https://github.com/morcibacsi): the rules of the vehicle microcontroller.
- [@hartrusion](https://github.com/hartrusion): the NAC without NAND, the graphics card, the engineering menu, the keyboard that blinked.
- QEMU, Debian, Mesa, Zig, bubblewrap.

Development of this project was assisted by AI (Claude Opus 5.6 and Mythos 5.2, by Anthropic).

## Licence

[GPL-3.0-or-later](LICENSE). Copyright © 2026 DrumSlayer.
