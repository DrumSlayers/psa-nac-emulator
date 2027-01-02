# hmi/ — the factory screens of the NAC, in 20 to 45 s

The real interface programs of the NAC under `qemu-arm` (user mode), without booting the whole system. First page in 20 to 45 s, while [`../system`](../system/README.md) is much slower: its side panels are drawn (`ready`) after about 4 min 30 s and its first page after 6 to 9 min on an idle laptop (4 min 30 s with `--light`), twice that or more on a loaded one. The other pages follow one by one (less than 30 s more); a key pressed too early shows "The module is loading", press it again. Measured on 2026-12-25 on a laptop doing nothing else (Core i7-1185G7, 4 cores and 8 threads): the window of the first page after 22 s, `ready` after 35 s, then a page 3 to 7 s after its key the first time and 2 to 4 s afterwards (nine keys). On the same laptop saturated by other work: 3 to 34 s, and over a minute for the first climate page.

From this folder (from the top of the repository: `./nac-emu hmi …` for `factory.py`, `./nac-emu hmi-ctl …` for `src/nac.py`):

```sh
python3 factory.py                  # foreground; Ctrl-C stops everything
python3 factory.py --page climate   # first page: apps (default), climate or config
python3 src/nac.py shot page.png  # from another terminal: screenshot, then tap X Y, key NAME [SECONDS], car COMMAND
python3 factory.py nsm              # only the programs named (PROGRAMS in factory.py); nsm alone: no factory application
```

`src/nac.py` also takes `-d RUN` (another run directory), `surfaces` (the windows on screen) and `wait-ready` (returns once `ready` exists). `NAC_BSI=script` puts another simulated car in place of `../car/bsi.py`.

[`../cockpit`](../cockpit/README.md) starts it and shows the screen in a window. Alone, it is driven through its run directory (`$XDG_RUNTIME_DIR/nac-emu-hmi`, or `--run-dir`):

| File | Role |
|---|---|
| `screen/frame`, `screen/ctl` | picture and touch, format in `src/screend.c` |
| `keys.sock` | lines `key climate down`, `key climate up`, `car temp_r=16`, `vuckey HEX`, `vuckey2 HEX` |
| `ready` | written once the page's window is there and the programs have finished starting, some tens of seconds after the window (`log/ready.log` shows how that was decided) |
| `log/` | one log per program |
| `car/` | the simulated car: `bsi.log`, `control` ([`../car`](../car/README.md)) |

At the stop, `factory.py` removes the screen, the sockets and `ready`; `log/`, `car/*.log` and `coding.txt` stay. Its programs die with it even when it is killed outright.

| Key or icon | Page | Program |
|---|---|---|
| `climate` | climate | `ClimateApplication` |
| `apps` | applications menu | `InternetApplication` |
| `car` | driving aids, vehicle settings | `DriveApplication` |
| `media` | radio; "SOURCES": sources menu | `RadioApp`, `AudioApp` |
| `phone` | telephone | `PhoneApplication` |
| `config`, cogwheels (touch 1810,140) | settings, profiles; audio settings | `SettingsApp`, `AudioApp` |
| left icon (touch 106,142) | notifications | `UIFwkMasterProcess` |
| `nav` | "loading" frame only | missing, see Navigation |
| `media` held 5 s, `car` held 10 s | engineering menu, only if the coding allows it: `--coding ERG_OVIP_DTR_BTEL_ENGINEERING_MODE_000=01` (0 in the one dump tried) | `SEMApplication`, `sem_dm_server` |

The left icon only reacts on its drawing: the compositor ignores a touch on a transparent pixel.

The car starts as [`../car/profile.txt`](../car/README.md) has it: at standstill, engine running. `hmi-ctl car ignition=off` turns the ignition off.

The *i-Cockpit Amplify* button of the vehicle applications tab opens nothing here, and tapping it leaves "The module is loading" on the screen. Found on 2026-12-25 by reading the firmware and by runs: the page belongs to `PpsApplication`, which `factory.py` does not start; started (with the persistence administrator `pers_admin_svc` it needs), it accepts only the car lines 6 and 7 of the coding key `ERG_OVIP_E3W_BTEL_DAT_DG_CARLINE_002`, and the car this was tried with has another one; with `--coding ERG_OVIP_E3W_BTEL_DAT_DG_CARLINE_002=06` it still waits for a key kept per user profile (`ERG_OVIP_VEH_NON_PPS`) that the emulator cannot give. What the button does in a real car of another car line was not seen.

## Try your own changes

Nothing is written into `build/`: these options put your files over the factory ones for one run.

```sh
M=/mnt/mmc_ovip/media/datastore/ui/HMIApplications/Conn/Internet/qml/InternetHMILib
python3 factory.py --stock --bind my-menu.qml:$M/INTERNET_0006SkinLogic.qml   # a file or folder of the PC at a path of the NAC
python3 factory.py --bind out:/opt/mod --preload climate=/opt/mod/libmod.so   # LD_PRELOAD of one program (or of all: no NAME=)
python3 factory.py --bind out:/opt/mod --run "/opt/mod/my-daemon --verbose"   # an ARM program in the NAC, log in log/run-1.log
```

```sh
python3 factory.py --coding ERG_OVIP_SSW_TELECODING_FCT_ION=01   # one key of the car's coding with another value
python3 factory.py --car ds/ds7                                  # another brand, model or powertrain (../docs/CARS.md)
```

Give as many bytes as the key has. `--coding` is kept in `RUN/coding.txt` for the next runs; `--coding NAME=` removes one. The names are those of the registry in your dump (`data/rootfs/usr/share/ovip/Si/*EmbRegistryIDs.csv`).

`/run/nac` in the NAC is the run directory: a file written there is readable from the PC. Paths under `/mnt/mmc_ovip` are those of the applications' data partition. Program names for `--preload` are those of `PROGRAMS` in `factory.py`. Build ARM code with `../tools/zig` ([docs/MODDING.md](../docs/MODDING.md)).

## Real and simulated

- **Real**: `UIFramework`, `ApplicationFwkCore`, the programs of the table, `SensorFramework`, their QML screens, the coding of your car.
- **Replaced**: the compositor (`src/screend.c`), the graphics chip (Mesa, which draws with the PC's graphics card or in software), glibc (Debian 2.31), the vehicle microcontroller (`factory.py`, `../system/src/vucshim.c`), the car (`../car`), any audio hardware behind `AudioManager` (the factory daemon runs without it), two answers of the factory storage (`src/luc.c`: last page, folder of the profile pictures, without which `SettingsApp` crashes), two things `DriveApplication` expects of the car's graphics driver (`src/sprites.c`: without it the wheels of the energy page do not turn).
- **Language**: the NAC sets it itself when it starts: it sends its language to the car with the "valid" bit (frame `0x15B`), and the simulated car keeps it and says it back (`0x260`). With the dump this was tried with, that is French, whatever `../car/profile.txt` says; whether the NAC takes it from its saved settings or from a default was not looked into. `hmi-ctl car VEHICLE_LANGUAGE=N` changes it while the screens run, as a change coming from the car: on 2026-12-25, 1 gave English (`Driving functions`, `Vehicle settings`) and 2 German (`OPTIONEN`); 0 is French. The NAC then repeats the new value in its own `0x15B`.
- **Missing**:
  - navigation: `NavigationApp` crashes without the `org.genivi.navigationcore` and `mapviewer` services of the navigation engine (`NavKitApp`, `GenKit`, maps);
  - sound: nothing comes out, audio settings act on nothing; in "SOURCES" only the radio is active;
  - USB and Bluetooth media (`MediaApp`), radio tuner, telephone: the radio and telephone pages are empty;
  - behind these pages, no factory daemon (Bluetooth, Wi-Fi, profiles, time).

## Drawing with the PC's graphics card

The programs draw with the graphics card of the PC when it can be used, without any option: `virgl_test_server` of virglrenderer must be installed ([docs/REQUIREMENTS.md](../docs/REQUIREMENTS.md)), and the OpenGL it finds must belong to a graphics card. `factory.py` asks it at each start, which takes about 0.2 s, and one line of its output says what was chosen and why: `drawing with the graphics card: NAME` or `drawing in software: REASON`. Everything works without a card too, only slower.

`NAC_GPU=0` in the environment keeps the drawing in software, for the cockpit too. `--gpu` or `NAC_GPU=1` uses the server without asking it, and the start fails when it is missing.

In software everything is drawn by the emulated processor (Mesa). With the graphics card, the programs' Mesa sends its drawing commands to a server on the PC, `virgl_test_server` of virglrenderer, which draws with the graphics card and hands the pictures back. Nothing changes on the screen; the processor has less to do. Measured once on 2026-12-25, on a PC that other work kept busy, for the same sequence of thirteen keys and four touches: 258 s of processor time for the programs of the NAC without it, 88 s with it; 159 s then 108 s for the start.

Two things make it work with the Mesa of the emulated side, which is from 2021 (20.3.5), and a server of today:

- that Mesa reads the end of the server's list of capabilities, the part it does not know, into 308 bytes of its stack: a server of today sends more, and the programs stopped with "stack smashing detected". `src/virglcaps.c`, preloaded into the server, cuts the list to the 692 bytes that Mesa knows;
- it talks to the server on one socket without a lock: the programs with several windows, one drawing thread each, mixed their commands on it. `QSG_RENDER_LOOP=basic` gives each program a single drawing thread.

Measured on 2027-01-01 on a desktop PC without other heavy work (Ryzen 7 5700X3D, GeForce RTX 3080 with NVIDIA's driver 620.70, Debian 13, virglrenderer 1.1), with the change between the two tabs of the driving page, touched six times:

| Setting | The movement ends after | Pictures per second |
|---|---|---|
| in software, pictures every 33 ms | 0.9 to 1.9 s (five of the six; the first one showed two pictures only) | 5 to 8 |
| graphics card, pictures every 33 ms | 0.49 to 0.52 s | 22 to 24 |
| graphics card, pictures every 16 ms (`FRAME_MS` in `src/screend.c`, as it is now) | 0.44 s | 39 to 41 |

After an update of `src/screend.c`, `python3 src/sysroot.py tools` builds the compositor again.

Tried with virglrenderer 1.1 and 1.3 on two PCs (Mesa 26 and NVIDIA's driver, one graphics card each). The whole system of [`../system`](../system/README.md) has a `--gpu` too, through a relay; what it gains there is only partly measured.

## Sound

`AudioApp` draws the sources menu and the audio settings. "SOURCES" does nothing until someone owns the name `com.contiautomotive.Multimedia.AudioManager`: the factory `AudioManager` is started without hardware and is ready about twenty seconds after its start.

Measured on 2026-12-23, page `media` then "SOURCES", seven times in a row on a laptop: the first two tries did not open the menu, the next five did, same picture each time. Right after the start a page change can take more than 5 s and the first press on `media` can be ignored. Press again.

## Navigation

`NavigationApp` (`/usr/bin/ovip/Nav`, variables of `navapp.service`), started once here, ends on a segmentation fault. Its last D-Bus calls, none of which has a receiver:

1. `org.genivi.navigationcore.Session.CreateSession`, `org.genivi.mapviewer.Session.CreateSession`;
2. `com.tomtom.safetylocationinfo…GetSafetyLocationInfo`, `org.genivi.trafficincidentsservice…AddFeedInformationListener`;
3. `com.tomtom.mapdataaccess…GetMapData`, `org.genivi.navigationcore.MapMatchedPosition.GetPosition` and `GetAddress`.

It also watches about twenty other `org.genivi.*` and `com.tomtom.*` names, all provided by the engine (`genkit.service`). Stubs would have to give answers of the right signature for many services, and the map itself is a surface `mapviewer` draws. Nothing was done. Not established: which missing answer causes the crash, and whether the main page would draw with stubs.

## Settings page of a feature (optional)

`51_Settings_App` is not published ([NAC_FEATURES](../README.md#optional-features-nac_features)); without it this section does not apply. With a `51_Settings_App` feature in `$NAC_FEATURES` and `../data/rootfs-mods`, `setup.sh --mods` installs it with its own installer in `build/nac`; its daemon runs there and its entry shows in the applications menu. `--stock` shows the factory menu.

`src/wlif.py`, `src/surf.py` and `src/nac.py` are helper tools (they need `python-pillow`).
