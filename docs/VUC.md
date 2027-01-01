# The VuC, for people who write mods

The VuC ("vehicle microcontroller") is a second, small computer inside the NAC. The Linux system you mod runs on an i.MX6 processor; the VuC sits between it and the car. Linux has no CAN interface of its own (CAN is the network the computers of a car talk over): everything goes through the VuC, and the VuC decides what passes. The emulator replaces it.

Facts below are marked by where they come from (table at the end). Unless said otherwise, they hold for firmware 44.07.33.32.

## What it is in charge of

- **CAN**: sends and receives the frames, and filters both ways.
- **Keys**: front panel keys and knobs, and steering wheel keys, reach Linux as key messages from the VuC.
- **Temperatures and supply voltage** of the NAC's boards: signals 919 to 921.
- **System state**: it tells Linux, for example, that the user is there (screen and interface active). That it also handles power, wake-up and watching that Linux is alive is likely, not proven.
- **Diagnostics**: carries the requests of a diagnostic tool to the NAC and its answers back.
- **Its own update**.

```mermaid
flowchart LR
    app["Application or mod"] -->|"D-Bus: com.contiautomotive.sensor"| sf["SensorFramework"]
    sf --> plugin["libCanPlugIn.so"]
    plugin -->|"/dev/vuc_can"| drv["kernel module ntw.ko"]
    drv -->|"SPI"| vuc["VuC"]
    vuc -->|"CAN"| car["Car"]
```

## The chip

| What | Known |
|---|---|
| Maker and core | Renesas, RH850 core (V850E3), 1 MB of code flash. Probably an F1x family part (deduced from its registers); exact model not known. The update package calls it "NEC". |
| Link to the i.MX6 | SPI, on the i.MX6's first SPI controller (ECSPI1) with one extra "MRQ" line (device tree, node `conti,ntw`). The module calls its side `spi_slave`, so the VuC probably drives the clock (deduced). A framing protocol named "RTP" carries one channel per `/dev/vuc_*` device. |
| CAN | The VuC application starts one CAN channel only. 125 kbit/s, deduced from its timing settings. |
| Firmware | In the official update package: an application (`VuC_1MB.s`) and a loader (`OvipSwl_1MB.s`), in S-record format, with integrity hashes. |
| Update | The update scripts call the `MotherboardLoader` service, which sends the new firmware through `/dev/vuc_swl`; it asks the VuC for its loader and application versions. |

A mod has no reason to open `/dev/vuc_swl`: it rewrites the firmware of the VuC.

## The devices `/dev/vuc_*`

The kernel module `ntw.ko` creates them. One `read` or `write` is one message.

**Each message from the VuC has one reader.** The module lets a second program open a device, and that program then takes messages away from the factory one. Do not read a device to "listen": ask the service that owns it. The emulator does not reproduce this: it gives a message to every connection.

Who opens what is found in the programs of the dump. "To Linux" and "to VuC" give the direction.

| Device | Opened by | Direction | What goes through |
|---|---|---|---|
| `vuc_can` | `SensorFramework` (`libCanPlugIn.so`) | both | CAN frames and signals ([frames](../car/README.md#frames-on-devvuc_can)) |
| `vuc_sys` | `libNodeStateMachine.so` | both | system state |
| `vuc_key` | `libHMIMasterLib` | to Linux | keys and knobs |
| `vuc_key2` | `AudioSystemAdapter` | to Linux | volume, mute, standby |
| `vuc_dia` | `diagMgrProcess` (also named in `lvds_ts.ko`) | both | requests to the NAC's own diagnostic server, and its answers |
| `vuc_swl` | `MotherboardLoader` | both | VuC firmware update |
| `vuc_pers` | `DispMgrDaemon` | not known | persistence |
| `vuc_aud` | `AudioSystemAdapter` | not known | audio |
| `vuc_engsnd` | `SoundGenerator` | not known | engine sound |
| `vuc_rad` | `RadioApp` | not known | radio |
| `vuc_dab` | `Cinemo` (through `rtprouter`) | not known | digital radio |
| `vuc_tra` | `sem_dm_server` | not known | VuC settings and trace configuration |
| `vuc_spy` | `rtp_tracer` | not known | traces |
| `vuc_canspy` | `sem_dm_server`, read only | to Linux | probably the VIN and two identifiers (deduced from sizes); the VuC accepts nothing written to it |
| `vuc_lvds` | named in `lvds_ts.ko` | not known | diagnostic exchange with a remote screen (deduced) |
| `vuc_pro`, `vuc_test`, `vuc_usbvbus` | no user identified | not known | production diagnostics; an echo test of the link (not a CAN test mode); resetting or switching off USB ports |

The module has a few more names whose use is not known.

### What stands in for them in the emulator

| Where | Stand-in |
|---|---|
| [`car/`](../car/README.md), cockpit | `vuc_shim.so` turns `open()` of `/dev/vuc_can` into a socket: `bsi.py --socket`, in practice `RUN/vuc.sock`. |
| [`hmi/`](../hmi/README.md) | `hmi/factory.py` serves one socket per device; it answers `vuc_sys` and sends the keys. |
| [`system/`](../system/README.md) | `src/vucshim.c` in each program, `src/vucd.c` in the guest, `system/car.py` on the PC: `vuc_can` goes to `bsi.py`, `vuc_sys` is answered, keys are sent, the rest is only logged. |

To watch or inject frames from your own program, use `RUN/can.sock`, not the devices ([system/INTERFACE.md](../system/INTERFACE.md)).

## What the VuC restricts

The full rules are in [car/README.md](../car/README.md#what-the-nac-may-send) and [`car/vuc.py`](../car/vuc.py). In short:

- **Sending**: 28 identifiers for single frames (8 data bytes at most) and 3 for long messages (`0x0A9`, `0x229`, `0x328`, 246 bytes at most). Anything else is dropped without an error: only the VuC's own log knows.
- **Signal by signal**: in a periodic frame, the VuC takes only the signals Linux may write. It leaves out 2 of the 4 signals of `0x165`, 1 of the 31 of `0x1A9` and 1 of the 5 of `0x224`. The emulator does not model this.
- **The VuC's own frames**: it fills `0x3F1`, `0x4A4`, `0x524` (network supervision) and `0x5E4` (software version) itself; names as in PSA-RE.
- **No raw frame**: Linux names an identifier, and the VuC sends only what its fixed table holds. You cannot send a diagnostic request to another computer of the car, and its diagnostic answers are not passed to Linux.
- **The NAC is a diagnostic target**: it answers a tool (request `0x764`, answer `0x664`).
- **Receiving is on change**: most frames reach Linux once when the NAC starts, then only when their data change. `SensorFramework` started again without the NAC does not get them again.
- **Default values**: when the car stops sending a watched frame for 5.1 s (102 checks; the 50 ms between them is deduced), Linux gets a default value once (mostly zeros).

For your mod:

- Do not write to `/dev/vuc_can`. Go through `SensorFramework`: `registerFor` to receive, `setSignals` to send ([how to reach it](../car/README.md#talking-to-sensorframework)).
- Never wait for a repeat. Subscribe, act on changes, and cope with a value that has not come yet.
- A send that "succeeds" does not prove that a frame left the NAC. Check `bsi.log` for `refused`.
- Test with the emulator's strict rules: in the Bus tab of the cockpit, the list "VuC filter" is "Strict" at every start (the rules of the real VuC, as in a car) and can be set to "Permissive" (every well-formed `01`/`02` frame of the NAC, with any 11-bit identifier, reaches the simulated car, every frame of the car reaches the NAC each cycle and there are no default values), which helps to explore but proves nothing about a real car.

## What is proven, and how

| Fact | Source |
|---|---|
| Message format on `/dev/vuc_can` | read in `libCanPlugIn.so`, and it works with it in the emulator |
| Send and receive rules, default values | read in the VuC firmware 44.07.33.32 by the author of these rules ([`car/vuc.py`](../car/vuc.py)) |
| Refusal of `0x268`, frames sent on change | also seen on a NAC of 42.01.72.32 |
| Chip, CAN channel, channel uses, diagnostics filter | static analysis of the VuC firmware 44.07.33.32, not tried on a car |
| SPI link, device names, who opens them | device tree, strings of `ntw.ko` and of the programs of the dump |
| Key messages, temperatures and voltage | recorded on a Peugeot 508 II, and read in the programs that receive them |

Not known:

- the exact chip model;
- whether the VuC controls the power and wake-up of the i.MX6, and what watches whom;
- how steering wheel keys get into the VuC;
- the messages of most devices other than `vuc_can`, `vuc_sys`, `vuc_key` and `vuc_key2`;
- how the default values behave on a real car.

Firmware 42.01.72.32 has the same sending rules and identifiers, except that it also refuses `0x0DB`.
