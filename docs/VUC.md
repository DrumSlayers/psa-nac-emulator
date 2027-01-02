# The VuC, for people who write mods

The VuC ("vehicle microcontroller") is a second, small computer inside the NAC. The Linux system you mod runs on an i.MX6 processor; the VuC sits between it and the car. Linux has no CAN interface of its own (CAN is the network the computers of a car talk over): everything goes through the VuC, and the VuC decides what passes. The emulator replaces it.

Facts below are marked by where they come from (table at the end). Unless said otherwise, they hold for firmware 44.07.33.32.

## What it is in charge of

- **CAN**: sends and receives the frames, and filters both ways.
- **Keys**: front panel keys and knobs, and steering wheel keys, reach Linux as key messages from the VuC.
- **Temperatures and supply voltage** of the NAC's boards: signals 919 to 921.
- **System state**: it tells Linux, for example, that the user is there (screen and interface active).
- **Power and supervision**: it switches the supplies of the i.MX6, holds its reset line, follows its boot and restarts it when it stops answering ([below](#power-and-supervision)).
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
| Link to the i.MX6 | SPI, on the i.MX6's first SPI controller (ECSPI1) with one extra "MRQ" line (device tree, node `conti,ntw`). The VuC drives the clock. A framing protocol named "RTP" carries one channel per `/dev/vuc_*` device ([frames](#the-link-to-linux)). |
| CAN | The VuC application starts one CAN channel only. 125 kbit/s, deduced from its timing settings. |
| Firmware | In the official update package: an application (`VuC_1MB.s`) and a loader (`OvipSwl_1MB.s`), in S-record format, with integrity hashes. |
| Update | The update scripts call the `MotherboardLoader` service, which sends the new firmware through `/dev/vuc_swl`; it asks the VuC for its loader and application versions. |

A mod has no reason to open `/dev/vuc_swl`: it rewrites the firmware of the VuC.

## The devices `/dev/vuc_*`

The kernel module `ntw.ko` creates them. One `read` or `write` is one message.

**Each message from the VuC has one reader.** The module lets a second program open a device, and that program then takes messages away from the factory one. Do not read a device to "listen": ask the service that owns it, or use `vuc_spy` ([below](#watching-and-injecting-on-a-real-nac)). The emulator does not reproduce this: it gives a message to every connection.

Who opens what is found in the programs of the dump. "To Linux" and "to VuC" give the direction. The first byte of a message is the number of its channel, in hex below without its two highest bits: `42` and `02` are both channel 2. Only what `vuc_spy` and `vuc_canspy` give is different.

**When you write, set bit `40` of the first byte** (`42` for `vuc_can`). The module uses it to choose the link: without it, `write` reports success and the message is thrown away. Bit `80` makes the message urgent. A message has 251 bytes at most. Until the link is synchronised, a blocking `write` waits and a non-blocking one returns 0.

| Device | Channel | Opened by | Direction | What goes through |
|---|---|---|---|---|
| `vuc_sys` | `01` | `libNodeStateMachine.so` | both | system state ([messages](#system-state-vuc_sys)) |
| `vuc_can` | `02` | `SensorFramework` (`libCanPlugIn.so`) | both | CAN frames and signals ([frames](../car/README.md#frames-on-devvuc_can)) |
| `vuc_amp` | `04` | no user identified | both | amplifier |
| `vuc_key` | `05` | `libHMIMasterLib` | to Linux | keys and knobs ([messages](#keys-vuc_key-vuc_key2)) |
| `vuc_key2` | `31` | `AudioSystemAdapter` | to Linux | the module's copy of `vuc_key`; its reader uses volume, mute, standby |
| `vuc_key3` | `33` | nobody | to Linux | another copy of `vuc_key` |
| `vuc_pers` | `06` | `DispMgrDaemon` | both | persistence: Linux reads and writes 28 numbered values the VuC keeps |
| `vuc_tra` | `07` | `sem_dm_server` | both | the VuC's text log; trace level, trace configuration, versions |
| `vuc_swl` | `09` | `MotherboardLoader` | both | VuC firmware update |
| `vuc_engsnd` | `0b` | `SoundGenerator` | both | engine sound |
| `vuc_lvds` | `0f` | named in `lvds_ts.ko` | both | diagnostic exchange with the screen (request `0x743`, answer `0x643`) |
| `vuc_dia` | `10` | `diagMgrProcess` (also named in `lvds_ts.ko`) | both | requests to the NAC's own diagnostic server, and its answers; faults (DTC) Linux reports |
| `vuc_pro` | `11` | no user identified | both | production diagnostics |
| `vuc_usbvbus` | `13` | no user identified | both | `13 00 C P` resets (`C` = 0), switches off (2) or on (4) USB port `P` (1 to 4); the answer is `13 00 C+1 P result` |
| `vuc_aud` | `21` | `AudioSystemAdapter` | both | parking beep level, volume, sound before Linux is up |
| `vuc_rad` | `22` | `RadioApp` | both | radio |
| `vuc_dab` | `25` | `Cinemo` (through `rtprouter`) | not known | digital radio; the VuC has no case for what Linux writes here |
| `vuc_spy` | `26` | `rtp_tracer` | to Linux | the module's copy of all traffic ([below](#watching-and-injecting-on-a-real-nac)) |
| `vuc_canspy` | `27` | `sem_dm_server`, read only | to Linux | the module's own record of the last 255 messages of `vuc_can`, both ways ([below](#watching-and-injecting-on-a-real-nac)); it cannot be written |
| `vuc_test` | `32` | no user identified | both | an echo test of the link (not a CAN test mode) |

The module has a few more names whose use is not known: `vuc_sel` (`12`), `vuc_ecnr` (`15`), `vuc_lcevent` (`16`), `vuc_blu` (`23`), `vuc_dabserv` (`30`), `vuc_err` (`ff`, no message can reach it). `/dev/rtp_error` and `/dev/rtp_trace` watch the link itself ([below](#the-link-to-linux)).

### What stands in for them in the emulator

| Where | Stand-in |
|---|---|
| [`car/`](../car/README.md), cockpit | `vuc_shim.so` turns `open()` of `/dev/vuc_can` into a socket: `bsi.py --socket`, in practice `RUN/vuc.sock`. |
| [`hmi/`](../hmi/README.md) | `hmi/factory.py` serves one socket per device; it answers `vuc_sys` and sends the keys. |
| [`system/`](../system/README.md) | `src/vucshim.c` in each program, `src/vucd.c` in the guest, `system/car.py` on the PC: `vuc_can` goes to `bsi.py`, `vuc_sys` is answered, keys are sent, the rest is only logged. |

To watch or inject frames from your own program, use `RUN/can.sock`, not the devices ([system/INTERFACE.md](../system/INTERFACE.md)).

## Power and supervision

Read in the firmware, not tried.

- **Power.** The VuC switches the supplies of the i.MX6 and holds its reset line. It has a power save mode and can start from a wake-up on the CAN bus. Its log names the limits of the battery voltage: degraded below 8 V, reset below 6 V or above 19 V.
- **Boot.** Four lines from the i.MX6 tell how far the boot is (loader, kernel loader, kernel, system running). If the loader does not start, the VuC restarts the i.MX6 the same way again. If the system is not running in time, it restarts it once the same way, then with the alternate version of the part that hung: loader, kernel loader or kernel.
- **Sign of life.** Once the system runs, Linux must keep a line moving. The VuC looks every 400 ms; after 25 looks without a change, about 10 s, it gives up on Linux and restarts it. This line is not a `/dev/vuc_*` message: the kernel's watchdog driver moves it, as long as `systemd` feeds `/dev/watchdog`. When that stops, the line stops for good. Leave `/dev/watchdog` and the `disable` file of this driver in `/sys` alone.
- **Other reasons for a restart** in its log: a change of system state that takes too long, a link that cannot be synchronised again, a request from Linux or from a diagnostic tool.
- **The VuC itself** is watched by the watchdog of its chip.

So a mod that freezes the kernel should make the NAC restart, and one that keeps a service from starting can too: `libNodeStateMachine.so` asks for a restart when an application fails.

### System state: `vuc_sys`

From the VuC:

| Bytes | Meaning |
|---|---|
| `01 02 M 00` | go to state `M`: 1 down, 2 user on, 3 visual off (running, screen off) |
| `01 07`, `01 11` | fast shutdown, with or without saving the traces; the VuC waits 22 s or 12 s |
| `01 04 N` | diagnostic session: `08` none, `14` programming, `1c` extended, `04` any other |
| `01 0b N` | an event begins (highest bit set) or ends: 1 economy mode, 2 phone stop, 3 phone in economy mode, 4 phone call going on, 5 communication lost or internal error, 6 too hot, 7 diagnostics |
| `01 10 N` | parts that do not answer, one bit each; bit 0 is the front panel, 1 and 2 the [controls at the steering wheel](#where-keys-come-from) |

From Linux, which writes `c1` as first byte:

| Bytes | Meaning |
|---|---|
| `c1 00` + 4 bytes | ready, with a version |
| `c1 03 M` | state `M` reached (as above) |
| `c1 05 N` | phone: 1 inactive, 2 active |
| `c1 08`, `c1 12` | fast shutdown reached (with, without traces) |
| `c1 0c T` | temperature of the i.MX6, in degrees |
| `c1 0d N` | restart, please: 0 failure, 1 diagnostics, 2 software update, 3 application; 4 security update, 5 cancel it |
| `c1 0e N` | a part of an update that must not be cut begins (1) or ends (0); the VuC allows 9 minutes |
| `c1 0f N` | interface not ready (0), ready (1) |

Do not write to it from a mod: a wrong message restarts the NAC or shuts it down.

### Messages of the other devices

What is known of them, read in the firmware and not tried. `vuc_usbvbus` is in the [table above](#the-devices-devvuc_), `vuc_key` [below](#keys-vuc_key-vuc_key2).

| Device | From Linux | From the VuC |
|---|---|---|
| `vuc_amp` | `04 01 N` mute (`N` 0 all, 1 front, 2 rear), `04 02 N` gain (`N` 0 to 3) | `04 04 N 00` mute done (`N` as on the left, 3 for no longer muted), `04 05 T 00` heat warning |
| `vuc_pers` | `06 01 ID` read a value, `06 03 ID LEN data` write it ([what they hold](#what-it-stores)) | `06 02 ID S LL LL data`: answer to a read; `S` is 0 when it worked, 1 when it failed, 2 for an unknown `ID`; `LL LL` is the length, lowest byte first. A write gets no answer: one that is too long is refused, a shorter one is filled up with zeros |
| `vuc_tra` | `07 01 00 L R` trace level and routing, `07 05 …` trace configuration, `07 07 …` version | the text log (`07 02 00 02 LEN 00 text`); `07 06 00 02 ID 00 LEN text` the ["spy"](#the-log); `07 04 N` save the traces, `07 07 00` send your version |
| `vuc_engsnd` | `0b 01 N` start (1) or stop | confirmation |
| `vuc_lvds` | `0f 00` + 4 bytes ready, `0f 02 …` answer | `0f 01 …` request |
| `vuc_dia` | `10 00` + 4 bytes ready, `10 02 data` answer, `10 05 …` long answer in pieces, `10 03 N S` [fault](#diagnostics) `N` has state `S`, `10 06` + 8 bytes a fault of the screen, `10 08 data` the coding | `10 01 data` request, `10 04 …` long request in pieces, `10 07` asks for the coding |
| `vuc_pro` | `11 00` + 4 bytes ready, `11 05 …`, `11 06 …` answers | requests |
| `vuc_aud` | `21 01 N` parking beep level, `21 04 N` volume, `21 05 N` switches the VuC's beep for reverse gear off (not 0) or on (0) | sound before Linux is up, not known in detail |
| `vuc_rad` | `22 01 N` switching frequency of the power supply and the amplifier (0: 500, 1: 417, 2: 357 kHz), probably to keep it away from the station | `22 02 N` done |
| `vuc_test` | `32 00 00` start, `32 00 02` stop, `32 00 03 ...` a test message | `32 00 01 S` ready; the test message comes back |

In the pieces of `vuc_lvds` and `vuc_dia`, the three bytes after the type are the total size (2 bytes, lowest first), then the number of this piece (high half) and of the last one (low half). In `vuc_lvds` the CAN identifier follows (2 bytes, lowest first).

The data in `vuc_dia` are ordinary diagnostic requests and answers (UDS).

## Keys: `vuc_key`, `vuc_key2`

`05 01 K S` is a key, `05 02 K N A` a knob (`N` signed steps, `A` 1 when turned fast). Key numbers and what the interface does with them: [cockpit/KEYS.md](../cockpit/KEYS.md).

The VuC times the keys; `S` tells what happened. It looks at them every 50 ms.

Every press starts with `00`. A key that stays down then sends the "while held" codes of each line it passes; its release sends those of the line it is in.

| Key held for | While held | On release, in this order |
|---|---|---|
| less than 0.6 s | | `10`, `05`, `09` |
| 0.6 to 2 s | `02` at 0.6 s | `05`, `09`, `0b` |
| 2 to 4 s | `04` and `0d` at 2 s | `06`, `0c`, `09`, `0b` |
| 4 to 8 s | `0e` at 4 s | `07`, `0c`, `09`, `0b` |
| more than 8 s | `0f` at 8 s | `08`, `0c`, `09`, `0b` |

From 0.6 s on, `03` also comes every 150 ms. A second press soon after the first adds `01`; `0a` replaces `00` when another key went down almost at the same time. The emulator sends a simpler sequence, with assumed times.

A short press (`00 10 05 09`) was recorded on a NAC; the rest is read in the firmware.

**Held keys the VuC acts on itself**, when they are released: phone on the front panel (`06`) or the phone source key (`0e`) after more than 8 s, and source (`09`) after 4 to 8 s, restart the NAC. Vehicle (`02`) or menu (`24`) after 4 to 8 s make Linux save its traces.

**The steering wheel** comes over CAN, and so does the front panel ([all sources](#where-keys-come-from)). The VuC keeps `0x21F` for itself (it never shows on `vuc_can`) and turns its bits into the same key messages as the front panel:

| `0x21F` | Key |
|---|---|
| byte 0, `08` | `0c` volume up |
| byte 0, `04` | `0d` volume down |
| byte 0, `0c` (both) | `1b` mute |
| byte 0, `80` | `0a` seek up |
| byte 0, `40` | `0b` seek down |
| byte 2, `40` | `11` source |

## Watching and injecting on a real NAC

Two devices of the module help to find out what the real VuC does. Both need root. Tried on a NAC of 42.01.72.32; the module of 44.07.33.32 has them too.

**`/dev/vuc_spy`: watch.** The module copies every message of every channel to it, both ways. It does so even when nobody has it open, so the first reads give older messages. Reading it takes nothing from the factory programs (but check that `rtp_tracer` does not have it open). Each `read` gives:

| Bytes | Content |
|---|---|
| 0 | 1 from the VuC, 0 to the VuC |
| 1 | 1 for this link |
| 2, 3 | not set |
| 4 to 7 | time in ms, lowest byte first |
| 8 on | the [frame of the link](#the-link-to-linux): `aa aa`, type and sequence number, length (0 for an acknowledgement), message (channel first), checksum |

A copy is cut at 150 bytes of the frame, so read with a buffer of at least 158. When you read too slowly, the oldest copies are lost. The VuC's log passes here on channel `07` (when its routing `R` is 1; the VuC starts with 2, not to Linux), so **a refused frame can be seen on a real NAC**:

```
<3>00h02m59s683~M07~ERR~[RTR] CAN TxUUDT (0x268) not updatable by SOC
```

For keys alone, read `/dev/vuc_key3`: nobody else does.

**`/dev/vuc_canspy`: the last CAN messages.** Not tried. One `read` empties the record, so it takes the messages away from `sem_dm_server`: prefer `vuc_spy`. The buffer must hold at least 65540 bytes, or the read fails. It gives a count (4 bytes), then 256 bytes per message: length (1 byte), message (251), time in ms (4); numbers have their lowest byte first. Bit `80` of the first byte of a message is 1 when it came from the VuC.

**`/dev/vuc_sim`: inject.** Write one message, channel byte first, and Linux receives it as if the VuC had sent it. Nothing goes to the VuC nor to the car. `05 01 0c 00`, then `10`, `05`, `09` as last byte, turns the volume up one step. What you inject does not show in `vuc_spy`. The programs act on it as on the real thing: keep to keys, and leave `vuc_sys`, `vuc_pers` and `vuc_dia` alone.

The emulator has neither `vuc_sim` nor a working `vuc_spy`: use `RUN/can.sock`.

## What the VuC restricts

The full rules are in [car/README.md](../car/README.md#what-the-nac-may-send) and [`car/vuc.py`](../car/vuc.py). In short:

- **Sending**: 28 identifiers for single frames (8 data bytes at most) and 3 for long messages (`0x0A9`, `0x229`, `0x328`, 246 bytes at most). Anything else is dropped without an error: only the VuC's own log knows.
- **Signal by signal**: in a periodic frame, the VuC takes only the signals Linux may write. It leaves out 2 of the 4 signals of `0x165`, 1 of the 31 of `0x1A9` and 1 of the 5 of `0x224`. The emulator does not model this.
- **The VuC's own frames**: it fills `0x3F1`, `0x4A4`, `0x524` (network supervision) and `0x5E4` (software version) itself; names as in PSA-RE.
- **The VuC keeps the time**: Linux writes a value, and the VuC sends the periodic frames at its own pace, from 100 ms (`0x131`, `0x165`) to 1 s (`0x364`). In the code, each write also sends the frame at once (except `0x35A`), changed or not, but the same identifier at most every 25 to 30 ms. A bench test with `0x169` did not show this extra frame, so do not count on it.
- **No raw frame**: Linux names an identifier, and the VuC sends only what its fixed table holds. You cannot send a diagnostic request to another computer of the car, and its diagnostic answers are not passed to Linux.
- **The NAC is a diagnostic target**: it answers a tool (request `0x764`, answer `0x664`).
- **Receiving is on change**: most frames ([all but seven](#can-from-the-car)) reach Linux once when the NAC starts, then only when their data change. `SensorFramework` started again without the NAC does not get them again.
- **Default values**: when the car stops sending a watched frame for 5.1 s (102 checks, one every 50 ms), Linux gets a default value once (mostly zeros).

For your mod:

- Do not write to `/dev/vuc_can`. Go through `SensorFramework`: `registerFor` to receive, `setSignals` to send ([how to reach it](../car/README.md#talking-to-sensorframework)).
- Never wait for a repeat. Subscribe, act on changes, and cope with a value that has not come yet.
- A send that "succeeds" does not prove that a frame left the NAC. Check `bsi.log` for `refused`, or the VuC's log on a real NAC.
- Test with the emulator's strict rules: in the Bus tab of the cockpit, the list "VuC filter" is "Strict" at every start (the rules of the real VuC, as in a car) and can be set to "Permissive" (every well-formed `01`/`02` frame of the NAC, with any 11-bit identifier, reaches the simulated car, every frame of the car reaches the NAC each cycle and there are no default values), which helps to explore but proves nothing about a real car.

## How it works inside

This part is for whoever wants to understand or imitate the VuC itself; a mod does not need it. All of it comes from reading the firmware 44.07.33.32, and none of it was tried. The source is a decompilation without the original names: "deduced" and "probably" mark what the code suggests but does not show. The constants the program copies into RAM at start were not decoded, so some tables are missing.

### The program

- The chip starts in the **loader** (below address `0x20000`), which starts the **application** (from `0x20000`).
- The application runs on a small real-time system of the OSEK type (Vector osCAN), with a clock tick of 1 ms.
- It has five tasks. A task higher in the table interrupts the ones below it:

| Task | Work |
|---|---|
| Network | CAN frames and diagnostics |
| Link | the SPI link to Linux |
| System | system states, power, temperatures, keys, messages from Linux |
| Signature | runs only during an update |
| Idle | writes the log, refreshes the watchdog of the chip |

- **Tasks talk by messages.** The network task and the system task each have a mailbox; a message is a number with a few bytes. A timer that ends is a message too. Most of what follows is "message arrives, state changes".
- **The watchdog is refreshed by the lowest task.** So any task that never stops working starves it, and the chip resets. Just before, an interrupt writes the state of the tasks to the log.
- The VuC measures the load of its processor per task about once a second and logs it.

### The link to Linux

The VuC is the master of the SPI link: it makes the clock. Linux cannot start a transfer; it pulls the MRQ line low to say that it has something, and the VuC then reads. While the VuC sends a frame, it reads one at the same time.

| Bytes of a frame | Content |
|---|---|
| 0, 1 | `aa aa` |
| 2 | type in the 3 highest bits (0 data, 1 acknowledgement, 2 refusal, 3 synchronisation), sequence number in the 5 others |
| 3 | length of the message, 1 to 251; 0 in the other types |
| 4 on | the message, channel first |
| last | checksum: the sum of byte 2, length and message, its 5 lowest bits times 8, plus 1 |
| | zeros, up to a multiple of 4 bytes |

- **One frame at a time.** The next one leaves when Linux has acknowledged the last one. Without an answer in 10 to 20 ms the VuC repeats the frame, up to 75 times (the log names only the first two), then synchronises the link again. After a refusal it repeats at once. A frame that arrives twice is acknowledged and dropped.
- **Synchronisation** sets the sequence numbers back to 0; either side can ask for it. The VuC sends its request about every 110 ms, and after about 60 s it takes Linux as absent.
- **Three queues** wait for the link, sent in this order: urgent (385 bytes), normal (1793 bytes), low (211 bytes). When the urgent one is full, its messages go to the normal one; when that is full, messages are lost, with a line in the log.
- **Messages for Linux before the first synchronisation are dropped**, not kept.
- If MRQ stays low for 500 ms, the VuC reads anyway.

The Linux side, from the source of `ntw.ko`:

- It waits 10 ms for an acknowledgement and repeats the frame up to 74 times. Then it synchronises again: a request every 250 ms, for 60 s at most.
- It ignores further requests for synchronisation in the first 750 ms after one.
- It knows two checksums, the one above and a plain XOR, and takes the one it sees in the first synchronisation frame.
- It leaves at least 150 us between two frames, or the VuC could miss the second change of MRQ.
- `vuc_key` is copied to `vuc_key2` and `vuc_key3` only while somebody has them open. When the last reader of one of the three closes it, its waiting keys are deleted.
- `/dev/rtp_trace` gives counters of the link: frames, repeats, refusals, lost messages. A read of `/dev/rtp_error` waits until the link cannot be synchronised any more, then gives the reason (4 bytes); a write simulates such an error. `rtprouter` names both, so leave them alone.
- The module also has a second link, over USB ("STL"), for messages without bit `40`. Here, the code that would send them is switched off.

### CAN: from the car

1. The chip compares a frame with 31 rules; the last one lets everything else through, and the program then looks the identifier up in its own table. Unknown identifiers and frames that are too short end here.
2. The frame is compared with its last copy, then split into signals. The VuC holds about 770 signals, those of received and of sent frames together.
3. Signals the VuC needs itself (next table) become messages to its tasks.
4. If the data changed, the frame goes to Linux. Seven go every time: `0x0E6`, `0x0F6`, `0x2E7`, `0x31F`, `0x345`, `0x369`, `0x3C5`. `0x21F` never goes.

A check every 50 ms finds the frames that stopped coming ([default values](#what-the-vuc-restricts)).

**What the VuC reads for itself.** Bit 0 is the lowest bit of a byte.

| Frame | Where | Used for |
|---|---|---|
| `0x036` | byte 4, bits 0 to 2 | phase of the network, given by the car's body computer (BSI): 0 sleep, 1 normal, 2 going to sleep, 3 wake-up, 4 communication off |
| `0x036` | byte 6, bit 1 | on/off button; also becomes key `61` |
| `0x036` | byte 6, bit 7 | request to switch the media system off; only when the coding allows it |
| `0x0F6` | byte 0, bits 3 and 4 | ignition: off, on, starting |
| `0x236` | byte 0, bits 4 to 7 | state of the electrical network; 1 and 2 mean economy mode |
| `0x0B6` | bytes 2 and 3 | vehicle speed, for the fan, the parking beep and the engine sound |
| `0x350` | | speed of the climate fan, for the NAC's own fan |
| `0x0E1` | | parking aid: which beep, from where |
| `0x2B6` | 8 bytes | end of the VIN, compared with the VIN stored in the VuC. When they differ, the VuC tells Linux on `vuc_can`, and its log calls this "scrambled mode" |
| `0x122`, `0x21F`, `0x0A2`, `0x1E8`, `0x221`, `0x268` | | [keys](#where-keys-come-from) |

### CAN: to the car

- **Linux does not send frames, it writes signals.** A message of Linux is split into signals, and each is stored if Linux may write it. The frame is built from the stored signals when it is sent.
- **A periodic frame** has its own counter. A second value per frame delays its start, so that they do not all leave at once. Besides its period, it leaves after each write of Linux, like an event frame.
- **An event frame** leaves each time Linux writes it, even with the same data, but the same identifier never twice within about 25 to 30 ms. What comes sooner waits, in order, in a list of 16.
- All frames share one transmit buffer of the chip and a queue of 8. A frame that nobody acknowledges within 17 ms is taken back, and the VuC waits 10 ms.
- **Bus-off** (the chip left the bus after too many errors): three quick attempts to come back, then one every second. Meanwhile, nothing is accepted for sending.
- **Long messages** (`0x0A9`, `0x229`, `0x328`) follow ISO-TP: first frame, flow control from the receiver, consecutive frames. The VuC rounds the pause the receiver asks for up to the next multiple of 5 ms, and gives up after 3 "wait" answers. Up to 10 messages can queue; Linux gets a result for each. The flow control comes on `0x0E9` for `0x0A9`, `0x269` for `0x229` and `0x2DC` for `0x328`. For the long messages it receives (`0x1B6`, `0x2A2`, `0x305`) the VuC sends it on `0x376`, `0x271` and `0x2C5`.
- **Refused for a while:** `0x1A9` and `0x329` while a diagnostic tool simulates one of their signals, and all frames while the system switches off.

| Period | Frames |
|---|---|
| 100 ms | `0x131`, `0x165` |
| 200 ms | `0x1A9`, `0x2E9`, `0x329`, `0x3A4` |
| 500 ms | `0x1A5`, `0x1E5`, `0x1E9`, `0x224` |
| 1 s | `0x069`, `0x129`, `0x169`, `0x264`, `0x35A`, `0x364`, `0x385`, `0x3A1`, `0x524` |
| no period in the table | `0x01C`, `0x0DB`, `0x15B`, `0x19B`, `0x1DB`, `0x21B`, `0x25B`, `0x29B`, `0x2DB`, `0x39B`, `0x3F1`, `0x4A4`, `0x5E4` |

**Permission to send** has three levels: everything, only the answers of the diagnostics, nothing. The state of the network sets it.

### The state of the network

The BSI leads; the VuC follows the phase in `0x036`. Simplified (the firmware has 20 states):

```mermaid
stateDiagram-v2
    [*] --> Waiting: power, CAN wake-up or reset
    Waiting --> WakeUp: phase 3
    Waiting --> Normal: phase 1
    WakeUp --> Normal: phase 1
    Normal --> ComOff: phase 4
    ComOff --> Normal: phase 1
    Normal --> GoingToSleep: phase 2
    GoingToSleep --> Normal: phase 1
    GoingToSleep --> Asleep: phase 0
    Waiting --> Asleep: nothing heard
    Asleep --> Waiting: CAN wake-up
```

- While waiting, the VuC listens for a short time (150 ms after power on, 1 s after a wake-up or reset) before it decides.
- In "asleep", CAN is stopped, the transceiver is in standby, and the system task is told to switch off. If that has not happened after 3 minutes, the VuC resets itself.
- A diagnostic session or a phone call can keep the network up for 15 s more.
- At too low a voltage the VuC goes silent on CAN and comes back when the voltage does.

### The state of the system

The system task turns network, ignition, button, phone, voltage and temperature into one state, and tells Linux on `vuc_sys`. Simplified (39 states in the firmware):

```mermaid
stateDiagram-v2
    [*] --> Check: network awake
    Check --> SwitchOn: temperature fine
    Check --> TooHot: board too hot
    TooHot --> SwitchOn: cooled down
    SwitchOn --> VisualOff: Linux ready
    VisualOff --> UserOn: ignition on, button, phone
    UserOn --> VisualOff: ignition off, button, economy
    VisualOff --> Down: network goes to sleep
    Down --> Off: Linux has stopped
    UserOn --> Restart: failure or request
    VisualOff --> Restart: failure or request
    Restart --> SwitchOn
    Off --> [*]
```

- **Each change is a question and an answer.** The VuC sends `01 02 M` and waits for `c1 03 M`. In user on and visual off it waits 10 s, then restarts Linux. For down it waits up to 100 s.
- **User on** needs a network that is normal or has communication off, and a reason: ignition, on/off button, or a phone call. Switching the ignition off during a call keeps it on for at most 9 minutes.
- **Before sleep**, a NAC in user on always passes through visual off.
- **A restart Linux asks for** (`c1 0d`) is granted only in user on or visual off, once Linux has confirmed the state. An update that must not be cut (`c1 0e 01`) holds back the way out of user on, for 9 minutes at most.
- **The last state** and the last position of the on/off button stay in a part of RAM that survives a reset, so after a restart the VuC goes back to where it was.
- **Other states:** fast shutdown (with or without saving the traces), too hot, diagnostic and production modes, and "only the VuC runs".
- **Counters of restarts** are cleared after 6 minutes without a new one.

### Power and boot of the i.MX6

The supplies go on one after the other: 5 V, 3.3 V, 1.2 V, 1.5 V, 1.8 V (only these names are in the log; what each feeds is not known). The VuC checks each. A bad one is logged, but the sequence goes on. Then it releases the reset line. Switching off goes the other way. The antenna supplies (AM/FM, second FM, DAB, GPS) come last, and the first three only when the coding says the antenna exists.

Four lines from the i.MX6 form a number that tells where the boot is. The VuC believes it after reading it three times alike.

| Number (hex) | Stage |
|---|---|
| `f` | in reset |
| `3`, `7`, `b` | loader started, running (with a debug shell), finished |
| `2`, `6`, `a`, `e` | kernel loader started, reserved, image found, finished |
| `0`, `4`, `8`, `c` | kernel started |
| `1`, `5`, `9`, `d` | system running; the [sign of life](#power-and-supervision) is watched from here |

- The loader must start within 2 s. From its start (number `3`) to "system running" the limit is 10 s. Then Linux has 10 s more to send `c1 00`.
- A number that goes back to `3` or `f` once the system runs is logged as a kernel panic.
- When the loader has started, the VuC sends it 4 bytes over the link: which loader, kernel loader and kernel to use (normal or alternate), display on or off, hardware version, and why the last reset happened.

**Battery.** The voltage limits are three comparator inputs with interrupts, not a measured value. Below the first limit (8 V in the log) the state is "degraded"; below the second (6 V) or above the high one (19 V) the system is stopped.

**USB.** Each of the four ports has its own switch. A reset of a port is 1 s without supply. During a voltage failure the VuC refuses to switch them.

### Temperature and fan

- The VuC checks every second the temperature of the board (a resistor sensor and a table of 11 points) and the temperature Linux reports for the i.MX6 (`c1 0c T`; the log calls it "Daughter").
- **Too hot:** 95 degrees on the board, or 115 degrees for the i.MX6 (105 on one hardware variant). The VuC then shuts Linux down, looks again every minute, and starts Linux when the board is at 85 degrees or less. At the first start the board must be at 85 degrees or less too. So a wrong `c1 0c T` can switch the NAC off.
- **The fan** has four columns of speeds, by how much noise the driver would accept. The first line that fits counts:

| Noise | When |
|---|---|
| low | standing, climate fan above 1, ignition on |
| very low | below 25 km/h with the climate fan below 4, or ignition off |
| medium | below 60 km/h with the climate fan below 6 |
| high | the rest |

The temperature of the i.MX6 goes through the same kind of table, and the higher speed wins. One hardware variant has a table of its own.

| From, degrees | Low | Very low | Medium | High |
|---|---|---|---|---|
| 50 | 15 % | 0 | 40 % | 60 % |
| 60 | 15 % | 0 | 40 % | 60 % |
| 65 | 15 % | 15 % | 40 % | 60 % |
| 75 | 40 % | 40 % | 40 % | 60 % |
| 85 | 100 % | 100 % | 100 % | 100 % |

Each step is left again 2 degrees lower. From standstill the fan starts with a push of 300 ms at full speed. The speed is decided every second. Diagnostics can take the fan over.

### Where keys come from

The table of steering wheel keys [above](#keys-vuc_key-vuc_key2) is one of several sources. All of them end in the same key messages.

| Frame | Log name | Content |
|---|---|---|
| `0x122` | Fmux | front panel: 44 bits for keys in bytes 0 to 5, and counters of the knobs |
| `0x21F` | Csv | controls at the steering column, with a wheel in byte 1 |
| `0x0A2` | Vmf | keys and two wheels on the steering wheel |
| `0x1E8`, `0x221`, `0x268` | | a few single keys |
| `0x036` | | on/off button |

- **So the front panel is on CAN too.** Its 44 bits have no fixed meaning: a list stored in the VuC (the "FMUX calibration") gives the key for each bit. Without it the keys of the panel do nothing.
- **A knob** is a counter in the frame. The VuC sends the difference to the last value, at most 127 steps. The "fast" mark comes from the time between two changes, compared with a limit from the calibration.
- When one of the first three frames stays away for 2 s, its keys are released and Linux is told: in `01 10 N`, bit 0 is `0x122`, bit 1 `0x21F`, bit 2 `0x0A2`.

### Sound

- **The amplifier** is controlled over I2C (7-bit address `0x6c`). Its registers, gains (12, 20, 26, 32 dB) and switching frequencies fit a TAS5414 type chip (deduced). The VuC starts it, tests the four loudspeaker outputs for short and open circuit, which gives the loudspeaker faults, and then lets it play. It reads the chip regularly: when it is stuck or not playing, it starts it again. Three levels of heat warning go to Linux.
- **Mute:** in `04 01 N`, `N` is 0 for all, 1 for front, 2 for rear. When the system goes down, the VuC mutes by a hardware line too, against the "plop".
- **Early parking beep.** Linux takes long to start, so the VuC makes the parking beep itself. It reads `0x0E1` and lets the sound chip (DIRANA3) play it on the loudspeakers the frame asks for (front, rear or all, on one side or both). It does so only with the built-in amplifier, when the volume chosen by the user is not 0, and below 12 (probably km/h). It also makes a beep for reverse gear, unless `21 05 N` says not to. Volumes 1 to 5 are -8 to +8 dB in steps of 4.
- **Engine sound.** After `0b 01 01` from Linux, the VuC passes vehicle values from CAN to the same sound chip, and confirms to Linux. They are the speed (`0x0B6`) and two values of `0x3F0` (bytes 0 and 1, and byte 3) whose meaning is not known.

### What it stores

The VuC keeps numbered values in the data flash of the chip, each with a length and a default. Writing the same data again is ignored. Most writes wait; some are forced at once, and all at shutdown.

At start, a value that is missing, unreadable or of another length is replaced. Values of two of the four groups (factory, customer, user, update) have a second copy in a separate area, which is tried first; the others get their default.

What the numbers of `vuc_pers` hold, as far as the code that uses them shows it:

| `ID` (hex) | Bytes | Content |
|---|---|---|
| `02` | 17 | VIN |
| `03`, `04` | 1, 7 | factory data, traceability |
| `05` | 2 | traceability of the coding |
| `06`, `07` | 2, 1 | access to diagnostics |
| `08` | 24 | identification of the NAC, with the reference of its calibration |
| `09` | 17 | identification, with the production date |
| `0a`, `0b` | 196, 20 | list of faults, state of each fault |
| `0c` | 2 | setting of the CAN supervision |
| `11` | 2 | NAC operational or not |
| `12` | 464 | results of the production tests |
| `15` | 44 | key list of the front panel |
| `16` | 50 | copy of the coding |
| `17`, `18` | 3, 4 | software version, its date |
| `19` | 4 | mark of the software the version belongs to |
| `1a` | 1 | coding has been changed |
| `1b`, `1c` | 10, 10 | hardware configuration, hardware variant |
| `01`, `0f`, `13`, `14`, `1d` to `1f` | 1, 99, 1, 1, 1 each | not known |

`0d`, `10` and `20` have a number but no value behind them in this firmware; `0e` does not exist. A read returns 165 bytes at most.

**The coding** (telecoding) belongs to Linux. The VuC asks for it with `10 07`, Linux answers `10 08 data`, and the VuC keeps a copy for what it must know before Linux runs: amplifier and loudspeakers, antennas, second microphone, type of parking aid, a few options.

### Diagnostics

- A request from the car arrives on `0x764`. The VuC answers what it knows itself and passes the rest to Linux on `vuc_dia`. Some answers need both; the VuC then compares or combines them.
- Services (UDS numbers, in hex): `10` session, `11` reset, `14` and `19` faults, `22` and `2e` read and write data, `27` access, `2f` control an output, `31` routine, `34`, `36`, `37` transfer, `3e` keep the session, `85`, and `ba`, a private one. Anything else is refused.
- If Linux is slow, the VuC tells the tool to wait, every 190 ms. A session without requests ends after 5 s.
- There are sessions beside the usual ones for production and workshop tests. They start the NAC in the diagnostic states.

**Faults (DTC).** There are 77, from the VuC's own checks and from Linux, and a placeholder for those of the screen. The VuC numbers them for itself; **Linux uses other numbers in `10 03 N S`** (second table). The ones whose meaning was found:

| Number in the VuC (hex) | Code | Fault |
|---|---|---|
| `00` to `05` | B1501, B1502, B1503, B1504, B154F, B1550, each `-11` | loudspeaker: short to ground |
| `06` to `0b` | the same, `-12` | short to the battery |
| `0c` to `0f` | B1501 to B1504, `-13` | open circuit |
| `10` to `13` | B1501 to B1504, `-1A` | short between the two wires (deduced) |
| `14` to `1b` | B1505, B154E | microphones 1 and 2: open, short to ground, short to battery, short between the wires |
| `1c` to `1f` | B1507-13, B1508-13, B153D-13, B1537-13 | antenna open: AM, FM, DAB, GPS |
| `20` to `22`, `39` | B1507-19, B1508-19, B153D-19, B1537-19 | antenna short: AM, FM, DAB, GPS |
| `23` | B153C-04 | fan |
| `24` | U1F03-87 | no communication with the BSI |
| `27` | U1F00-00 | the log names it when the fault list is full |
| `2b` | B1003-55 | coding |
| `2c` | B1000-51 | NAC not operational |
| `4a` | B1004-04 | the VuC's own storage failed |

The numbers of Linux. Any other is refused, with a line in the log:

| `N` in `10 03 N S` | Number in the VuC | Code |
|---|---|---|
| `00` | `32` | U1F6D-00 |
| `01` | `33` | U1FA1-00 |
| `02` | `29` | U18A1-00 |
| `03` | `4c` | B155D-04 |
| `04` | `2a` | B1506-00 |
| `05` | `4b` | B155C-04 |
| `06` | `3e` | B1517-04 |
| `07` | `3f` | B154D-00 |
| `08` | `3b` | B1539-04 |
| `09` | `40` | B1535-00 |
| `0a` | `41` | B155B-04 |
| `0b` | `42` | U1EF5-00 |
| `0c` | `43` | B1579-00 |
| `0d` | `44` | B1591-62 |
| `0e` | `45` | B1592-00 |
| `0f` | `46` | B158F-00 |
| `10` | `3a` | B1538-04 |
| `11` | | not accepted |
| `12` | `2e` | B1563-00 |
| `13` | `2f` | B1562-00 |
| `14` | `30` | B1561-00 |
| `15` | `31` | B1560-00 |
| `16` | `35` | U1EF3-00 |
| `17` | `34` | B153F-00 |
| `18` | `3c` | B1512-01 |
| `19` | `28` | U18A0-00 |
| `1a` | `3d` | U1F24-87 |
| `1b` | `47` | B1590-87 |

- B1501 and B1502 are the front loudspeakers, B1503 and B1504 the rear ones, B154F and B1550 centre and subwoofer. Which is left and right was not checked.
- An antenna fault needs three bad measurements in a row. Parts that the coding says are absent are not checked.
- A new fault goes into a list of 12 with a time counter, the state of network and ignition, and one more value from CAN (probably the mileage), is stored, and is announced on CAN, with up to 9 attempts after 100 ms or 1 s. It can also make Linux save its traces.

### The log

- A message of the log holds module, level, a text and up to 4 values. It first goes to a buffer of 897 bytes; the lowest task writes it out later. So a busy VuC logs late, and when the buffer is full messages are lost, which the log then says.
- Levels: 3 error, 4 warning, 5 and 6 information, 7 debug. Up to 6 is written by default; `07 01` changes this.
- A line is `<level>HHhMMmSSsmmm~Mnn~LVL~text`. `Mnn` is the module: 10 is diagnostics, 13 the amplifier, 17 storage, 21 the early beep.
- The time is that of the VuC, not of Linux.
- **The "spy"** is a second kind of line: 25 numbered values (temperature, states of power and system, voltage, economy mode, phone, fan, load, last restart, faults, versions). Linux chooses which it wants, and the VuC sends one when it changes.

### Update

The loader and the application cannot rewrite themselves, so each writes the other: the running application replaces the loader, then restarts into the loader, which replaces the application. Each part is checked after writing, and the application also checks a signature. If the loader is not fine, the VuC starts the application again. This order is deduced from the texts of the log; the messages were not followed.

## What is proven, and how

| Fact | Source |
|---|---|
| Message format on `/dev/vuc_can` | read in `libCanPlugIn.so`, and it works with it in the emulator |
| Send and receive rules, default values | read in the VuC firmware 44.07.33.32 by the author of these rules ([`car/vuc.py`](../car/vuc.py)) |
| Refusal of `0x268`, frames sent on change | also seen on a NAC of 42.01.72.32 |
| Chip, CAN channel, channel uses, diagnostics filter | static analysis of the VuC firmware 44.07.33.32, not tried on a car |
| SPI link, device names and channels, `vuc_canspy`, bit `40`, the Linux side of the link | source of `ntw.ko` (GPL), folder `ovip-ssw-networking` of the open source package 42.01.37.32 that [Peugeot publishes](https://www.peugeot.com/en/oss-source-codes.html). The module of 44.07.33.32 has the same version number (1.1.16) and the same functions, of the same size except `rtp_dispatch`, which is longer |
| Watchdog driver, `0x743` and `0x643` on `vuc_lvds` | source of the kernel and of the screen's driver, in the same package |
| Who opens the devices | strings of the programs of the dump |
| Power, supervision, messages of `vuc_sys` and of the other devices, key times and held keys, directions of the devices | static analysis of the VuC firmware 44.07.33.32, not tried |
| Channel numbers, `vuc_spy`, `vuc_sim`, `vuc_key3`, `0x21F` turned into keys, short press, the VuC's log | tried on a NAC of 42.01.72.32, on a bench |
| Periods of the frames sent | static analysis of the VuC firmware 42.01.72.32 and 44.07.33.32 |
| How it works inside | static analysis of the decompiled VuC firmware 44.07.33.32, not tried |
| Key messages, temperatures and voltage | recorded on a Peugeot 508 II, and read in the programs that receive them |

Not known:

- the exact chip model;
- when exactly `08` comes: the firmware sends it on release, but on a Corsa F the engineering menu, which waits for it, opened while the key was still held;
- the messages of `vuc_swl`, `vuc_dab` and the devices without a known use; for the others, the parts marked "not known" above, some of the values of `vuc_pers` and some fault numbers of `vuc_dia`;
- inside the VuC: everything marked "deduced" or "probably" in [that part](#how-it-works-inside), the use of some input lines, which CAN frame announces a fault, and the meaning of most of its 770 signals;
- how the default values behave on a real car;
- why the extra frame after a write, which the code sends, did not show in a bench test with `0x169`.

Firmware 42.01.72.32 has the same sending rules and identifiers, except that it also refuses `0x0DB`.
