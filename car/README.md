# car/ — the simulated car behind the real SensorFramework

The factory `SensorFramework` and its factory CAN plugin `libCanPlugIn.so` run under `qemu-arm`, with a simulated car behind `/dev/vuc_can`. Every other part of the emulator gets its car from here.

The car sends **every frame the NAC receives** (71 of them), not only the climate: engine, lights, doors, parking aid, tyres, service, trips, clock, the options the car has and the settings it keeps. `bsi.py` is the body computer and the climate, `vehicle.py` the rest, `profile.txt` the state it starts from.

From this folder (from the top of the repository: `./nac-emu car …`):

```sh
./virtual-sf.sh /var/tmp/daemon.sock --run-dir /var/tmp/car-run   # SensorFramework + simulated car (+ your daemon, see below)
echo fan=6 > /var/tmp/car-run/control                             # car side, one command per line (or type it on stdin)
```

`--delay MS` sets the reaction time of the simulated car to a button (120 by default). `ROOTFS` names another system tree than `../data/rootfs`.

`/var/tmp/car-run/ready` appears when SensorFramework can transmit. Logs are in the run directory: `bsi.log` (frames and buttons), `sf.log`, `climd.log`. `SIGUSR1` stops SensorFramework alone, `SIGUSR2` starts it again.

Needs: `bwrap`, `qemu-arm-static`, `dbus-daemon`, and what `setup.sh` made (`../data/rootfs`, `../data/venv-zig`).

## Car commands

| Command | Effect |
|---|---|
| `temp_l=N` `temp_r=N` | temperature, code 0..22 |
| `fan=N` | 0 automatic, 1 off, 2..9 |
| `dir=N` | air direction, raw value of signal 651 |
| `ac=0\|1\|2`, `off`, `auto`, `defrost`, `acmax` | as the buttons of the car |
| `centre=N`, `mute`, `unmute` | centre vent; ignore the buttons or not |
| `ext=N` | outside temperature, whole degrees C |
| `ignition=off`, `on`, `run` | ignition off, on, engine running (frame `0x0F6`) |
| `sNNN=N`, `NAME=N` | one signal, by its number or its name in [`../cockpit/can-table.txt`](../cockpit/can-table.txt): `s573=1`, `DRIVER_GREETING=1`, `0x267.CRUISE_MENU_INFO_AVAILABILITY=1` when several frames have the name |
| `0xID=HEX` | the 8 bytes of a frame: `0x1E1=8080808700000000` |
| `sNNN`, `NAME`, `0xID` | without `=`: the value the car holds, written to `bsi.log` (`value 0x260 8034…`) |
| `can=ID:HEX` | a frame another device of the car sends, once: `can=268:3210000000000000` |
| `vuc=strict\|open` | the rules of the real VuC (`strict`, at each start), or [permissive mode](#permissive-mode) |
| `stop=ID[,ID...]`, `resume=ID[,ID...]` | the car stops sending these frames, as when their device has failed, and sends them again: `stop=2AD,350`; `all` for every frame |
| `reset`, `show` | initial state; print the state |
| `replay=FILE[,HH:MM:SS[,SPEED]]` | replays a recording of CAN signals instead of the simulated car (`replay.py`), `replay=off` comes back |

A replayed file must be readable from the sandbox, so not in `/tmp`. The 582 CAN signals of at most 8 bytes are replayed, not the NAC's supply voltage nor the other signals of the microcontroller (913 to 926).

## The rest of the car

`vehicle.py` keeps 8 bytes per frame, sends each at its period and at once when it changes, and answers what the NAC sends:

| The NAC sends | The car does |
|---|---|
| `0x15B` settings (language, units, lighting, locking, driving aids) | copies them into `0x260`, group by group when the group's "valid" bit is set |
| `0x21B` settings 2, `0x19B` and `0x1DB` speed presets | copies the signals the NAC changed into `0x220`, `0x267`, `0x2A7` |
| `0x39B` clock update | sets its clock (`0x276`), which then runs from there; before, it is the time of the PC |
| `0x1A9` buttons | trip 1 or trip 2 back to zero (`0x2A1`, `0x261`); a function's button turns its light on or off in `0x227` |
| `0x364` climate keys | the climate above |

These pairs of frames have the same layout on both sides, read in the NAC's own table. **That the real car answers this way was not observed: it is inferred from that symmetry.** The climate is the only part compared with a car.

`profile.txt` is the state at the start: a Peugeot 508 II at standstill with the engine running. It comes from a recording of one car, made anonymous: the VIN, the mileage, the service, trip and clock data are invented; the options (`0x361`) and settings (`0x260`) are those of that car.

Your own car: record it ([docs/MODDING.md](../docs/MODDING.md), recipe 5), then

```sh
../tools/profile-from-recording.py drive.tsv 18:05:30 > profile.local.txt    # a time at standstill, engine running
```

`--anonymous` (before the file) replaces the VIN, mileage, service and trip data, and the owner's habits (charge and climate schedules, consumption and eco driving histories, language), with invented or empty values and parks the car: it is how `profile.txt` was made. `profile.local.txt` is read in place of `profile.txt`. Without `--anonymous` it holds your VIN and mileage: it is in `.gitignore`, keep it there.

## Another car

`NAC_CAR=electric ./virtual-sf.sh …` (words of [../docs/CARS.md](../docs/CARS.md), the default of `--car` elsewhere) changes the few signals that go with the choice (`models.py`): today the charge of a traction battery, `BATTERY_STATUS` of `0x3E0`. `reset` keeps the choice.

A choice of car can also start from a state recorded in such a car, `profile-MODEL.txt` ([../docs/CARS.md](../docs/CARS.md)).

## Your own daemon next to SensorFramework

`CLIMD=/path/to/arm-binary ./virtual-sf.sh SOCKET` starts it once SensorFramework transmits, on the same private D-Bus system bus:

```
qemu-arm-static -L ../data/rootfs CLIMD --commands --socket RUN/climate.sock --log RUN/climd.log
```

`SOCKET` is a link to `RUN/climate.sock`. If the daemon exits, the whole car stops. Without `CLIMD`, the `nacu50-climd` of a `50_AA_Climate` feature found in `$NAC_FEATURES` is used; if there is none, no daemon runs. That feature is not published ([NAC_FEATURES](../README.md#optional-features-nac_features)).

## Talking to SensorFramework

What a client does to reach SensorFramework, as `../tools/signal-recorder.py` does on a real NAC (a working client, read only) and as `virtual-sf.sh` and `../hmi/factory.py` set it up here:

- **The bus**: a private D-Bus system bus, `RUN/sysbus` with `car`, `/run/nac/car/sysbus` inside the factory screens of `../hmi`. `DBUS_SYSTEM_BUS_ADDRESS` is already set to it for `CLIMD` and for `hmi --run`.
- **The address of the signals**: on that bus, name `com.contiautomotive.sensor`, object `/com/contiautomotive/sensor`, interface `com.contiautomotive.sensor.ISensorConnection`, method `getSockAddress` (no argument). It answers a D-Bus address under `/tmp` (on the NAC, `unix:path=/tmp/ovip-SensorServer…`). Connect to that address directly: it is not a bus, and it is only reachable from the car's `/tmp`, which `CLIMD` and `hmi --run` share.
- **Subscribing**: there, object `/com/contiautomotive/sensorserver`, interface `com.contiautomotive.sensor.ISensorServer`, method `registerFor`, argument `ai` (signal numbers). Ask for one number per call: one number SensorFramework does not know makes it refuse the whole list.
- **Values**: then come `newSignalNotification` signals of that interface; their first argument is a list of (signal number, …, bytes of the value).
- **Signal numbers** are those of [`../cockpit/can-table.txt`](../cockpit/can-table.txt).

Sending signals (`setSignals`, the call a climate daemon makes) is not described here: no client in this repository calls it.

## Testing a climate daemon against it

`bsi_trial.py` sends every request of the protocol of `nacu50-climd` (the daemon of the `50_AA_Climate` feature, not published: [NAC_FEATURES](../README.md#optional-features-nac_features)) to the factory `SensorFramework` and CAN plugin, with `bsi.py` as the car, and checks the frames and the states that come back. It is skipped when `$NAC_FEATURES/50_AA_Climate/bin/nacu50-climd` is not there (`CLIMD=/path` names another build).

```sh
NAC_FEATURES=/path/of/nac python3 bsi_trial.py
```

## Real and simulated

- **Real**: `SensorFramework`, `libCanPlugIn.so` (those of your dump).
- **Simulated**: the vehicle microcontroller (VuC), the body computer (BSI) and the other computers of the car, in `bsi.py` and `vehicle.py`. `vuc_shim.so` only diverts `open()` of `/dev/vuc_can` (a `SOCK_SEQPACKET` socket, one message per `read`) and of `/sys/bus/vuc/drivers/vuc_rtp/sync_state` (`1`).

## Frames on `/dev/vuc_can`

Proven: read in the plugin, and it works with it.

| Direction | Bytes |
|---|---|
| plugin → VuC | `42 00 00 00 00 01` ready; `42 0f T` catalogue received; `42 0d` stop; `42 01 id(2) len data` one CAN frame; `42 02 id(2) len data` a long message |
| VuC → plugin | `02 0e T` catalogue type; `02 01 id(2) len data` CAN frame received; `02 03 ms(4) id(2) len data` the same with the VuC's clock; `02 02 id(2) len data` long message; `02 81`, `02 83` as `01`, `03`, for a default value |

The first byte received is not read by the plugin. Not used: `0a` (sync; without it the plugin leaves the time of the frames at 0), `05` to `0c` (states of the VuC).
Climate state: `0x350` (signals 641..652), `0x2AD` (634), `0x0F6` (405, 407), sent by the car on change and every 500 ms. The periods of `profile.txt` are assumed (a recording does not hold them): 100 ms for the four fastest frames, 1 s for the VIN, 500 ms for the rest. The same frame never leaves twice within 20 ms.

### What the NAC may send

As the real VuC does, `vuc.py` lets only some frames through. The others never reach the car: `bsi.log` has them as `refused`, with the line the VuC writes in its own log, for example `[RTR] CAN TxUUDT (0x268) not updatable by SOC`. The NAC is told nothing, as on the car.

- `42 01`: 8 bytes at most, and 28 identifiers (the TX frames of [`can-table.txt`](../cockpit/can-table.txt)). A frame the NAC only receives, such as `0x268`, is refused.
- `42 02`: 246 bytes at most, and `0x0A9`, `0x229`, `0x328` only.

Read in the VuC's firmware 44.07.33.32. The refusal of `0x268` was seen on a NAC of 42.01.72.32, whose VuC has the same rules and identifiers, except that it also refuses `0x0DB`.

### What the NAC receives

The simulated car sends its 71 frames cyclically; `vuc.py` passes them on as the real VuC does:

- each once when the NAC starts, then **only when its data change**. A program that starts later and waits for a repeat gets nothing, as on the car;
- `0x0E6`, `0x0F6`, `0x2E7`, `0x31F`, `0x345`, `0x369` and `0x3C5` each time the car sends them;
- with their real length (1 to 8 bytes), and with a time for `0x0B6`, `0x0E1`, `0x0E6`, `0x0F6`, `0x10B` and `0x3F0`;
- a frame the VuC does not know is not passed on, also when it is injected (`can=`, `can.sock`, the cockpit's Bus panel).

When the car has not sent a frame for 5.1 s, the VuC gives the NAC a **default value**, once (`default values for ...` in `bsi.log`): zeros, but a few signals that keep their last value (`KEPT` in `vuc.py`). The next frame of the car ends it.

- None for `0x036`, `0x2E7`, `0x31F`, `0x345`, `0x369` and `0x3C5`: the NAC keeps the last value.
- The NAC's CAN plugin ignores the default value of `0x0E6`, `0x1D0`, `0x2AD`, `0x350` and `0x3D0` if it is a change: the climate screen goes on showing the last state.
- A frame lost before the NAC is ready has none, but `0x162` and `0x166`.
- During a replay, a frame that is not in the recording is taken for present.

Try it with `stop=ID`, or "Cut the heartbeat" in the cockpit.

Read in the VuC's firmware 44.07.33.32, not compared with a real NAC. The frames sent only on change were also seen on a NAC of 42.01.72.32. Not modelled: see the top of `vuc.py`.

**When the plugin restarts alone**, without the NAC, the places differ. Here and in the cockpit, its new connection is taken for a start of the NAC: it gets every frame again. In the whole system ([`../system`](../system/README.md)) the connection to the car stays, and it gets only the frames that change, and the few that are always sent. The latter is what the real VuC does (read in its firmware).

What the VuC is, its devices and what this means for a mod: [docs/VUC.md](../docs/VUC.md).

### Permissive mode

The rules above are the **strict** mode, the default at each start and the only one that tells what a car would do. `vuc=open` (or "VuC filter: Permissive" in the cockpit's Bus panel) lifts them, to see further into a mod:

- every well-formed `42 01` or `42 02` message with an 11-bit identifier reaches the simulated car (same longest data as above). What the VuC would refuse is logged as `let through`, with the line it would write;
- every frame of the car reaches the NAC each time the car sends it, whole and under any identifier, with no time and no default value.

`vuc=strict` applies the rules again at once: the NAC is not sent again what it already has.

## The model of the car is an assumption

Observed on a Peugeot 508 II: Auto (A/C, fan and direction automatic), A/C MAX and its second press, front defrost, off, directions that add up, a second press on Auto does nothing, removing the last direction brings automatic back, a direction chosen in Auto leaves the fan automatic, a second press on OFF switches back on.
Invented: the fan level taken when leaving automatic, the fan floor at 1, the 120 ms reaction time (about 50 ms in the car).

## Found with it

**SensorFramework's gyroscope thread runs flat out when there is no gyroscope** (found by disassembly, confirmed by measure). That thread sleeps for the time `Gyro::doDataAcquisition()` gives it (`libgyro3dPlugIn.so`); without a gyroscope that time is 0, and it called `nanosleep(0)` about 50 000 times a second: 70 % of one processor of the PC under qemu. `vuc_shim.so` stands in for `oslib_TaskMilliSleep` and makes a zero sleep last 40 ms: SensorFramework then takes under 2 %.

**SensorFramework accepts commands before it can send them** (proven under qemu). Its `SensorDataTx` thread starts about 3 s after launch, once every plugin is loaded (here the gyroscope has no driver). Until then `setSignals` answers success and keeps the writes: a client times out, then the frame leaves anyway and the car applies it. `virtual-sf.sh` waits for this thread before it starts a daemon and creates `ready`.
