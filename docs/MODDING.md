# Developing a NAC mod with the emulator

All nine recipes were run as written on 2026-12-26 (the commit of 0.1.2), in a fresh clone, with the dump of a Peugeot 508 II (firmware 44.07.33.32): recipe 7 without a phone (`--no-phone`); recipe 5 with a hand-made file, since the recorder needs a car; recipe 9 in the work tree, which already had the system's image. Commands are given from the root of the repository, after `./nac-emu setup DUMP`.

A mod that works here was tried against the real programs of your firmware, not against the real hardware: timing, the graphics chip, sound, the radio and the networks of the car are not emulated. Try it parked before you trust it.

## 1. Compile for the NAC

The NAC is an ARM Cortex-A9 with glibc 2.18. `tools/zig` is a compiler set for it:

```sh
./nac-emu zig cc -target arm-linux-gnueabihf.2.18 -mcpu=cortex_a9 -O1 -Wl,-z,lazy -o mydaemon daemon.c
./nac-emu zig cc -target arm-linux-gnueabihf.2.18 -mcpu=cortex_a9 -O1 -Wl,-z,lazy -shared -fPIC -o libmod.so mod.c
```

Keep `-Wl,-z,lazy`: without it some files make the NAC's loader crash.

## 2. Run an installer in a copy of the system

`tools/nac-shell.sh` gives a root shell of the NAC (its busybox, its ARM programs through qemu) in a folder. It works in that folder itself and adds `stubs/`, `proc/`, `dev/` and `tmp/` to it: always give it a copy, never `data/rootfs`. `mount`, `systemctl`, `sync` and `reboot` do nothing there; what your script asked of them is listed in `stubs/calls`.

```sh
cp -a data/rootfs /var/tmp/try
./nac-emu shell /var/tmp/try 'uname -m; sh /path/in/the/copy/install.sh'
cat /var/tmp/try/stubs/calls                 # e.g. "mount -o remount,rw /", "systemctl daemon-reload"
diff -rq -x stubs -x proc -x dev data/rootfs /var/tmp/try | head      # what the installer changed
```

A feature folder in the format of nac_unchained (`NN_Name/install.sh`) can be installed with nac_unchained itself, by its `install-all.sh`:

```sh
./nac-emu setup --mods path/to/90_MyFeature   # data/rootfs-mods; installer's output in data/rootfs-mods.log
```

`NACU_THEN='command'` runs one more command in the NAC afterwards. To build it again, delete `data/rootfs-mods`, and `system/img/rootfs-mods.img` if you boot it with `system --mods`: that image is built once and not rebuilt by itself.

Where your change shows: `data/rootfs-mods` is used by `system --mods` and `android-auto` only. `hmi` runs the stock `data/rootfs` (its `build/sysroot` is copied from it): lay your feature's files over it with `--bind` and start its daemon with `--run` (recipe 3). The `51_Settings_App` feature is the one exception ([hmi/README.md](../hmi/README.md)).

## 3. Change a factory screen

The factory screens take your files for one run, without changing anything on disk ([hmi/README.md](../hmi/README.md)):

```sh
# your QML over the factory one (here: the applications menu)
M=/mnt/mmc_ovip/media/datastore/ui/HMIApplications/Conn/Internet/qml/InternetHMILib
./nac-emu hmi --stock --bind my-menu.qml:$M/INTERNET_0006SkinLogic.qml

# your library preloaded into the climate application, your daemon started in the NAC
./nac-emu hmi --page climate --bind out:/opt/mod --preload climate=/opt/mod/libmod.so --run "/opt/mod/mydaemon"
```

The factory files to start from are in `hmi/build/p2` (data partition) and `data/rootfs`. In the NAC, `/run/nac` is the run directory of the PC (`$XDG_RUNTIME_DIR/nac-emu-hmi`): write a log there and read it from the PC. Each program has its log in `log/`.

From another terminal:

```sh
./nac-emu hmi-ctl shot page.png       # screenshot, 1920x720
./nac-emu hmi-ctl tap 1810 140        # touch
./nac-emu hmi-ctl key climate         # dashboard key: climate nav car media apps config phone
./nac-emu hmi-ctl car fan=6           # the car's side: one command of car/README.md
```

The cockpit window (`./nac-emu cockpit --no-phone`) starts its own stock factory screens and cannot take these options: your `--bind`, `--preload` and `--run` do not show there. Drive yours with `hmi-ctl`.

## 4. Talk to the car: SensorFramework and CAN

Everything the NAC knows of the car goes through its `SensorFramework` service, on D-Bus. `car/` runs the real one with a simulated car behind ([car/README.md](../car/README.md)):

```sh
CLIMD=$PWD/mydaemon ./nac-emu car /var/tmp/my.sock --run-dir /var/tmp/car   # your ARM daemon next to it, on its bus
echo ext=3 > /var/tmp/car/control                                          # outside temperature 3 °C, from the car
```

Your daemon is started as `mydaemon --commands --socket /var/tmp/car/climate.sock --log /var/tmp/car/climd.log`, with `DBUS_SYSTEM_BUS_ADDRESS` set to the car's bus. If it exits, the whole car stops. The bus, its names and methods: [car/README.md](../car/README.md), "Talking to SensorFramework".

The simulated car sends every frame the NAC receives, and any signal can be set from the car's side, by its number or its name in `cockpit/can-table.txt`:

```sh
echo DRIVER_GREETING=1 > /var/tmp/car/control             # a setting the car keeps (frame 0x260)
echo s664=3 > /var/tmp/car/control                        # tyre pressure status
echo 0x1E1=8080808700000000 > /var/tmp/car/control        # a whole frame
```

With the factory screens running, `./nac-emu hmi-ctl car LINE` does the same.

- `/var/tmp/car/bsi.log`: every frame and every button the NAC sent.
- `cockpit/can-table.txt`: which signal number is where in which frame, for this firmware.
- In the cockpit, the Bus panel shows frames and decoded signals live, records them, and sends frames by hand; the BSI panel has a box or a number for every signal of the car ([cockpit/README.md](../cockpit/README.md)).

## 5. Replay a drive from your car

`tools/signal-recorder.py NAC_IP FILE [SECONDS]` records, from the PC and read-only (D-Bus over SSH, subscriptions only), every CAN signal SensorFramework knows. Without SECONDS it records until Ctrl-C. Used on a 508 and on a Corsa-e (a NAC without NAND): there too every one of the 596 signals had a value, and none was wider than the table says.

The recorder logs in as root without a password prompt (`ssh -oBatchMode=yes`): put your public key in root's `authorized_keys` on the NAC first.

The emulator plays the file back in place of the simulated car:

```sh
./nac-emu hmi-ctl car replay=/var/tmp/drive.tsv            # or replay=FILE,HH:MM:SS,SPEED ; replay=off
```

One line per change: `HH:MM:SS<TAB>signal number<TAB>hex value`. The file must not be in `/tmp`. A recording holds where and when you drove: keep it private.

## 6. Another car: options, settings and coding

What a NAC shows depends on the car it is in. Brand, model and powertrain are chosen by name: `./nac-emu hmi --car ds/ds7`, `--car 508-pse`, `--car electric`, or the lists at the top of the cockpit's Coding page ([CARS.md](CARS.md)). Below that, three levels can be changed without a car:

- **What the car says on the CAN bus**: the options it has (frame `0x361`), the settings it keeps (`0x260`). Recipe 4, or the Options and Settings pages of the cockpit's BSI panel.
- **The coding of the car** (which functions the factory enabled): `./nac-emu hmi --coding NAME=HEX`, or the Coding page of the BSI panel, gives a key another value for the factory screens. The names are those of the registry in your dump (`data/rootfs/usr/share/ovip/Si/*EmbRegistryIDs.csv`); start with the ones that hold `TELECODING_FCT`.
- **Your own car's state** in place of the 508 that comes with the emulator: `tools/profile-from-recording.py` ([car/README.md](../car/README.md)).

The programs read the coding when they start: a change needs a restart of the factory screens. Nothing is written to the dump.

Keys read by the applications menu for its vehicle applications, found in its program (one byte each). In the 508 of the tests only the first is 01, and the menu shows i-Cockpit Amplify alone; with the next four set to 01 in a `--coding` file, the whole system showed their four buttons too, the fragrance and ioniser ones greyed. The pages behind these buttons did not open in the emulator; why was not looked for.

![Vehicle applications with four more keys of the coding set](img/system-coded-apps.webp)


| Key | Application |
|---|---|
| `ERG_OVIP_EBR_BTEL_PPS_MODE_CFG_000` | i-Cockpit Amplify ("multidrive") |
| `ERG_OVIP_E84_BTEL_FRAGRANCE_CFG_000` | fragrance diffuser |
| `ERG_OVIP_E83_BTEL_CLIM_IONISOR_CFGS_000` | air ioniser |
| `ERG_DUH_BTEL_OBC_000` | trip computer |
| `ERG_OVIP_EO7_BTEL_ECOACH_CFG_000_1` | eco coaching |
| `ERG_OVIP_DLZ_BTEL_ATT_DG_HY_PRESENT_000` | hybrid pages |
| `ERG_OVIP_OPTION_IDVR` | dashboard camera |
| `ERG_OVIP_DG5_BTEL_CLIM_ACTIVATION_000` | the climate pages as a whole |

## 7. A library in the Android Auto service

```sh
./nac-emu android-auto --first $PWD/libmod.so --interactive --label try
```

Your library is first in the service's `LD_PRELOAD`; `/tmp` of the service is `android-auto/run/try/tmp`. `tmp/bench-tap.log` shows every Android Auto message in clear after your library, so what really goes to the phone. Needs the phone side: [ANDROID-AUTO.md](ANDROID-AUTO.md). Without a phone, `--no-phone` still starts the service and loads your library.

## 8. Run one program of the NAC

One ARM program of your dump, alone under qemu, without any sandbox:

```sh
qemu-arm-static -L data/rootfs -cpu cortex-a9 data/rootfs/usr/bin/PROGRAM     # PROGRAM: a program of your dump
cluster-media/erg/run.sh data/rootfs/usr/bin/PROGRAM                          # the same, with the coding of your car served
```

`cluster-media/erg/run.sh` adds the preload that answers the program's reads of the car's coding ([cluster-media/README.md](../cluster-media/README.md)). Neither gives the program a car, a screen or the other services of the NAC. The program runs as you, on your PC: `-L` only makes it find the libraries and files of the dump first, and what it creates or does not find there is on your PC (`/tmp`, `/var`, your home folder).

## 9. The whole system

When a mod depends on the boot, on systemd units or on persistence, or when you want every program of the NAC at once, [system/](../system/README.md) boots the complete firmware: 6 to 9 minutes to its first page (4 min 30 s with `--light`), experimental.

```sh
./nac-emu system --headless --mods            # the system as your installer left it (setup --mods), its services running
./nac-emu system-ctl key car                  # a front panel key
./nac-emu system-ctl tap 1288 340             # a touch
./nac-emu system-ctl shot page.png
./nac-emu system-ctl car ADAPTIVE_LIGHTING=1  # the car's side, as in recipe 4
./nac-emu system-ctl sh 'systemctl status your.service'
```

`--coding FILE` gives keys of the car's coding other values, as in recipe 6. Files put in `system/guest/` before the start appear at `/qemu` in the NAC, and `guest/start.sh` runs at each boot. Several systems can run at once, each with its `--run-dir`.

## Before the car

- Run your installer **and your uninstaller** in a copy (recipe 2) and compare with the original.
- Make a backup of your unit ([DUMP.md](DUMP.md)) and know how you would undo the mod if the screen stayed black.
- Nothing here checks behaviour while driving. Do not touch functions that matter for driving or safety.
