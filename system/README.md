# system/ — the whole NAC under qemu-system-arm (slow, experimental)

The whole head unit of your dump booted under `qemu-system-arm`, with its own systemd, its stock HMI and a simulated car. Tried with one dump: Peugeot 508 II, firmware 44.07.33.32. For everyday work the factory screens of [`../hmi`](../hmi/README.md) are ready in 20 to 45 s; this one, whose first page comes after 6 to 9 minutes (4 min 30 s with `--light`), is for what needs the real boot and every program of the NAC at once.

No phone can be connected to it yet (no USB, no Wi-Fi, no TCP transport): Android Auto is tried on the bench, [`../android-auto`](../android-auto/README.md).

```sh
./virtual-nac.sh                     # opens a window (scalable; mouse = finger)
./virtual-nac.sh --headless          # no window
./virtual-nac.sh --mods              # the modified system of ../data/rootfs-mods (setup.sh --mods)
./virtual-nac.sh --coding my.txt     # keys of the car's coding with other values (lines NAME=HEX)
python3 guest.py shot screen.png     # screenshot
python3 guest.py tap 108 142         # touch
python3 guest.py key climate         # a front panel key: climate nav car media apps config phone volume+ volume-
python3 guest.py car temp_l=22       # one command of the simulated car (../car/README.md)
python3 guest.py sh 'ps'             # root shell in the NAC
```

From the top of the repository these are `./nac-emu system ...` and `./nac-emu system-ctl ...`. Arguments after the options go to `qemu-system-arm`. `guest.py` also takes `qmp '{json}'` (one QMP command), `wait-ready`, `sh CMD TIMEOUT` (seconds, 60 by default) and `key NAME SECONDS`. `NAC_APPEND` adds to the kernel command line.

Stop: close the window, Ctrl-C, or SIGTERM to the script; the system also stops when `car.py` (the car) or, with
`--gpu`, `gpu.py` ends, and says which in its output (the reason is in `RUNDIR/car.err` or `RUNDIR/gpu.err`). Nothing
written by the guest is kept, and the dump is only read. The first start builds `img/` (about 3 GB; a start stopped
during the build leaves `img/*.partial`, made again at the next start) from the dump (`../data/dump`, the link `setup.sh` made) and Debian
armhf packages, downloaded from snapshot.debian.org and checked against its index. It needs `qemu-system-arm`, `dtc`,
`mke2fs` and `depmod`. Sockets for other programs: `INTERFACE.md`.

Several systems can run at once, each with its own `--run-dir` (then `guest.py -d RUNDIR`); a start in a run directory
that another system uses is refused (`virtual-nac: … is in use by another system`, lock `RUNDIR.lock`). `NAC_SMP` and `NAC_MEM`
size the virtual machine: 8 processors and 2048 MiB by default, which already fills an 8-core PC; a smaller one
starts more slowly. At each start `guest/` is copied to `RUNDIR/guest`, which the NAC sees at `/qemu` (read-only):
put your files, and an executable `start.sh` that runs at each boot (bind mounts go there), in `guest/` before the
start, or in `RUNDIR/guest` while the system runs. `NAC_LOCK=FILE` makes a start wait until no other system
started with the same `FILE` runs, for when two at once would be too much for the PC.

`--net` gives the NAC a network card, for a program of yours that must be reached from the PC (a phone
emulator on the PC, a test client). In the NAC it is named `unifi1` and has the address `172.31.254.1/24`, as
the Wi-Fi hotspot interface of the car. The TCP ports of `NAC_NET_PORTS` (`5288` by default; several, and
`PC_PORT:NAC_PORT` for another number on the PC) lead from `127.0.0.1` of the PC to the same ports of the NAC;
from an Android emulator the PC is `10.0.2.2`. The NAC itself reaches nothing: neither the PC nor the Internet.
Tried on 2026-12-25: a listener in the NAC on 5288 and a client on the PC exchanged a line both ways, and
`1.1.1.1` was unreachable from the NAC. The Wi-Fi and Bluetooth services of the firmware stay off.

### A lighter system

`--light` starts the system without four factory services and one habit of the log daemon. It is not the whole
factory system any more, and the start says so; what is off cannot be tried:

| Off with `--light` | What cannot be tried then | Why it costs here |
|---|---|---|
| `ovip-sys-swl-app-installer` (`ApplicationInstaller`) | installing applications | it never rests in the emulator and keeps systemd as busy as itself |
| `navapp`, `navkit` (`NavigationApp`, `NavKitApp`) | navigation (which stays on "loading" here anyway) | both crashed within a quarter of an hour in three starts out of three, and are started again |
| `ovip-sys-mirrorlink` (`MirrorApp`) | MirrorLink screen mirroring | it crashed in two starts out of three |
| the log daemon's files in `/tmp/dltoffline` | reading the DLT messages afterwards from those files (live, `guest.py sh 'dlt-receive -a localhost'` still gives them) | it writes every message there |

Measured on 2026-12-25, two starts each way, over the first ten minutes: whole, the installer used 222 and 306 s of
processor and systemd 252 and 328 s, and the guest was busy for 2773 and 3057 s of processor; with `--light`
systemd used 55 and 81 s and the guest was busy for 1987 and 2152 s. The first application page comes after
about 4 min 30 s instead of 6 to 9 min, and in the minutes that follow a page takes 9 to 27 s instead of 33 to
51 s (one start each way, the table under "Time of a page"); once the whole system has calmed down, a quarter of
an hour after its start, two keys took 15 and 17 s there too.

`--gpu` (experimental) makes the programs of the NAC draw with the PC's graphics card, as the factory screens
alone do with [`../hmi`](../hmi/README.md)'s `--gpu`. A relay in the NAC (`src/virgld.c`) carries each program's
connection over a virtio serial port to `gpu.py`, which runs the PC's `virgl_test_server`; no memory can be shared
with a virtual machine, so the pixels travel in the stream. The screens are complete and answer keys and touches,
but no gain was measured: the same nine keys took 13 to 23 s with it and 9 to 27 s without (the table below), and
the relay takes about one emulated processor. With `--gpu` the pages are not drawn to the very same points as
without it: a comparison of captures needs its own pictures.

`NAC_SNAPSHOT=off` keeps guest writes in the images across restarts (`guest.py sh sync` before stopping). Do it
only in a copy of this directory (`cp -a --reflink=auto system my-system`), whose images are then its own, and with
`NAC_P2=/path/of/a/copy-of-p2.img`: without it the shared `../data/p2.img` is opened for writing.

## A modified system

`--mods` boots the tree `../data/rootfs-mods` instead of the dump: the system as an installer left it (`setup.sh
--mods` runs the NAC UNCHAINED installer in a copy). `NAC_ROOTFS=/path/of/a/tree` boots any other tree. Each tree
has its own image, `img/<name of the folder>.img`, built once from the dump plus what the tree changes: delete the
image after changing the tree. `build.py` prints what the tree changes, and refuses a tree that changes a file the
emulation replaces (the C library, the EGL libraries).

Without `--mods` the NAC UNCHAINED services found in the car's system are masked by `guest/units/nac*.d` (they
poll busily), and the screens are the factory ones. With `--mods` they run.

Tried on 2026-12-24 with NAC UNCHAINED 1.6 (features 01 02 03 05 06 07 10) installed by `setup.sh --mods` over the
system of a car that already had an older version (hence a feature 08 too):
ready after about 4 min 30 s as the stock system, its files in `/opt/nac-unchained`, seven of its services
running, keys and touches taken, the factory pages as in the stock system.

One of its services stays off: the touch relay of feature 05 (`guest/units/nacu-touchd.service.d`). It makes its
own input device and has the compositor listen to it, and the touches of the emulator never came out of it: with
it, keys worked and no touch reached the screens.

What a modified system cannot show here: the map in the instrument cluster (its service finds no cluster video
and stops), the rear camera (the parking aid is off), wireless Android Auto (no Wi-Fi, no Bluetooth).

## Looking inside

- `guest.py sh 'journalctl -b'`: systemd's journal. The applications log to DLT: `guest.py sh 'dlt-receive -a
  localhost > /tmp/dlt.txt &'`, then read that file; the times in its first column are those of the reading, the
  third column is the time since boot in 0.1 ms.
- A crash is one line in the kernel log: `crash: pid=... signal=... PROGRAM`. An empty file `guest/cores` (`RUNDIR/guest/cores` while the system runs) keeps the
  first core of each program in `RUNDIR/out`; with program names in it, one per line, only theirs.
- The car's own crash reports: a real NAC keeps them on the third partition of its eMMC, in
  `/mnt/mmc_ovip_rw/media/datastore_rw/var/local/sem`: `cores/` (one archive for each crash,
  `crash.PROGRAM-TIME-full.tar`) and `spy/`. If your dump has `mmcblk1p3`, those of your car are there, at the same
  path in the emulated NAC. They come from a car in use and can hold personal data: do not publish them. Whether the
  emulated NAC adds its own there was not tried.
In the NAC, files of `/qemu` open by their path, but its directories can list as empty (`ls /qemu` shows nothing
when the PC's folder is on ext4): give full paths. The units of `guest/units` are passed as one archive for that
reason.

## State

Tried on 2026-12-24 with the stock system of one dump (Peugeot 508 II, firmware 44.07.33.32) on an 8-core PC, with
the simulated car of [`../car`](../car/README.md):

- **Start**: the frame of the factory screens is drawn about 4 min 30 s after the start (`RUNDIR/ready` appears),
  the frame of the first application page 6 to 9 min after it (355 s and 532 s in two starts; 262 to 282 s in
  four starts with `--light`).
- **Time of a page**, on 2026-12-25, a laptop doing nothing else (Core i7-1185G7, 4 cores and 8 threads, 15 GB,
  QEMU 11.2), keys climate, driving, applications in rounds, a capture every 2 s, the page counted as there
  when a capture matches a picture of it (a sample of each run was also read by eye):

  | Setting | Keys | A page is there after |
  |---|---|---|
  | whole system | 5 | 33 to 51 s the first time (11 to 14 min after the start), then 15 and 17 s |
  | `--light` | 9 | 9 to 27 s, half of them within 15 s |
  | `--light --gpu` | 9 | 13 to 23 s, half of them within 15 s |
  | factory screens alone ([`../hmi`](../hmi/README.md)) | 9 | 3 to 7 s the first time, then 2 to 4 s |

  In another start with `--light`, 36 keys in a row all brought their page, between 5 and 30 s. A page is drawn
  piece by piece: captures in between show it half drawn. While a page is awaited no thread is saturated; the
  busiest are the compositor, the drawing threads of the application (it draws without a graphics card) and
  the relay of the car's bus.
- **Front panel keys** open their pages: climate, driving, applications, settings, radio, telephone.
- **Climate**: the page opens; a touch on a temperature arrow sends the button to the car (frame `0x364`), the car
  answers and the page shows the new temperature, as do the strips on both sides.
- **Driving functions and vehicle settings**: the lists are those of the car's options. Switching the parking aid
  off sends its button (`0x1A9`), the car turns its light on (`0x227`) and the line shows OFF. Switching a
  lighting setting off sends `0x15B`, the car keeps it (`0x260`) and the line shows OFF; set back from the car's
  side (`guest.py car ADAPTIVE_LIGHTING=1`), the line shows ON again.
- **Applications**: the Connectivity tab (CarPlay, Android Auto) and the vehicle applications of the car's coding
  (here i-Cockpit Amplify). With `--coding` and four more keys set, their four buttons are there too
  ([docs/MODDING.md](../docs/MODDING.md), recipe 6). The pages of i-Cockpit Amplify and of the trip computer did
  not open; why was not looked for.
- **Engineering menu** (`media` held 5 s, `car` held 10 s): it opens only if the coding allows it, a line
  `ERG_OVIP_DTR_BTEL_ENGINEERING_MODE_000=01` in the file of `--coding` (0 in the one dump tried). Its application starts with its daemon, not in the last phase of the start as in the car
  (`guest/early-init-qemu.sh`): that phase waits for units of which several never get ready here, and had not come
  after 6 minutes.
- **Navigation** stays on "loading". The radio page opens, without any station.
- **What holds the start up**: `RUNDIR/out/services.log` ("Whole system: services" in the cockpit's Logs tab) says
  which units start, for how long already, and which ones wait for them (`guest/services-log.sh`).
- After 17 minutes: twelve units failed, all of them for hardware that is not there (radio tuner, display
  manager, LVDS, speech data, MirrorLink, the VLow store).
- **Crash lines** of the kernel log (`crash: pid=… signal=… PROGRAM` in `RUNDIR/serial.log`), over six starts
  of the stock system on 2026-12-25, three of them with navigation and MirrorLink switched off: `sem_cfg` with
  signal 6 in four of the six; in each of the three with navigation, `NavigationApp` (11) then `NavKitApp` (3),
  once or twice; `MirrorApp` (11) in two of those three. The first is the factory's own doing: the unit of the
  log daemon gives `sem_cfg` 15 s to read its settings from the persistence, aborts it and goes on with
  `LoggingMode=3` (`dlt.service.d/sem-dlt.conf`); here the persistence often answers later than that.
  `brsCore`, `DispMgrDaemon` and `GenKit` end on signal 6 between 16 and 19 minutes after the start, in each of
  the three starts that lasted that long, `--light` or not. The likely cause, read in the units and not looked up
  in the journal: all three must report that they are ready and never do here (the radio tuner, the display
  link and the navigation data are not there), and this emulator gives every unit 900 s to start
  (`guest/slow.conf`) where the car gives the display manager 40 s and `GenKit` 120 s.
- **Not there**: sound, radio reception, Bluetooth, Wi-Fi, USB, GPS, cameras, parking aid, a phone. A program
  that calls one of the services switched off for it over D-Bus (Bluetooth, USB, the audio manager, connman,
  wpa_supplicant, the node health monitor) gets its error only after 25 s: the bus waits that
  long for the service to start. Making them fail at once changed nothing to the time of a page (tried in one
  start, the same keys before, during and after).
- **Cost**: `SensorFramework` takes half an emulated processor or more (55 to 78 % in three starts on
  2026-12-25). The threads with the most processor time since the start were its three of the CAN side
  (`CanPluginThread`, `SensorDataRx`, `CanPluginParseT`); why they cost that much here, when the same program
  with the same simulated car takes under 2 % of a processor under qemu-user, is not known. While the system
  is loaded, the side panels on the right follow the ones on the left several seconds late (seen on
  2026-12-25 by comparing captures).

The first screen after the start shows the profile name stored in your car: mind it in screenshots you publish.

## Real and simulated

Real: the NAC's root filesystem, compositor `winston`, systemd, D-Bus services, SensorFramework with its CAN
plugin, persistence daemons, HMI, the car's persistence partition and eMMC.

Simulated or replaced:

| Car | Here |
|---|---|
| i.MX6 board, Linux 3.10 | QEMU `virt`, Debian armhf 5.10 kernel |
| glibc 2.18 | Debian 2.31 (ld.so patched for the prelinked libraries) |
| Vivante GPU: EGL/GLES | Mesa software rendering |
| Vivante 2D engine (compositor) | `src/galsw.c` |
| Vehicle microcontroller, car | `src/vucshim.c` + `src/vucd.c` in the guest, `car.py` + `../car/bsi.py` on the PC |
| Touch screen driver | `src/touchbridge.c` |
| NAND (persistence) | `nandsim`, filled with the car's mtd0 |
| eMMC boot partition (persistence of a NAC without NAND) | a disk with the car's mmcblk1boot0, in place of `nandsim` |
| Kernel module serving the coding images | files in `/var/lib/nac-iio` (from the dump) + `../cluster-media/erg/pcl_erg.so`, which answers the programs' reads of the car's coding from them |
| Watchdogs, reboot on failure | off (`guest/`) |
| "VLow" persistence store (`/dev/vlow`, a driver of the car) | `src/vlowstub.c` in place of its plugin: "no data" at once, the programs use their default values |

Also off in `guest/units/`: audio manager, sound server, USB manager, Bluetooth, Wi-Fi, camera, parking aid,
health monitor and the other services needing absent hardware (several would be restarted every few seconds for
ever), and, unless `--mods` is given, the NAC UNCHAINED additions.

Three things `guest/early-init-qemu.sh` must do as the car's own early start does, found the hard way:

- copy the bus daemon's pid file to `/tmp/system_bus.pid`: `dbus.service` only waits for that file. Without it
  every unit ordered after it waits, the unit fails after its timeout, and the lifecycle manager then asks for a
  restart of the whole system ("Application Failure");
- make the `/dev/vuc_*` nodes with `mknod`: under the preload a shell redirection to them is a connection to the
  simulated microcontroller and creates nothing, and programs that test the node first never start;
- not lengthen the stop timeouts with the start ones (`guest/slow.conf`): a program that does not stop would hold
  the restart of the ones ordered after it for a quarter of an hour.
