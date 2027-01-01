# Keys of the 508 II as the NAC sees them

Table and API: `keys.py`. Tests: `../data/venv-ui/bin/python -m pytest keys_test.py -q`.
**PROVEN** = read in the binaries of the dump (or executed). **ASSUMED** = deduced, to be checked in the car.

## The path (PROVEN)

Front panel and steering wheel → VuC (microcontroller) → `/dev/vuc_key` and `/dev/vuc_key2`. No CAN, no SensorFramework,
no `/dev/input`.

- `/dev/vuc_key`: HMI. `uifwk::command::CommandReader::readCommand` (`libHMIMasterLib`, 0x3776e934) reads 4 or 5 bytes
  per `read()`; `CommandManager::triggerCommand` passes them to the launcher (`Launcher`) and to the subscribed
  applications.
- `/dev/vuc_key2`: `AudioSystemAdapter` (read at 0x3f9cc, reaction at 0x3efc8): volume, mute, standby.

```
05  type  number  value  [acceleration]
     1 = key    : number = MyEnum::EHnetFlux; value = MyEnum::EPressType
     2 = rotary : number = EHnetFlux − 0x30; value = signed notches (int8)
```

- Byte 0 is 5 (`AudioSystemAdapter` tests it; the HMI ignores it). The 5th byte, optional, is the acceleration.
- Press types: 0 pressed, 2 held, 5 short, 6 long, 7 very long, 8 very very long, 0x0B end of hold,
  0x0D long during the press, 0x0F very very long during the press, 0x10 very short.
- The VuC alone decides short or long: the HMI times nothing.

The names and values of the enumerations come from the Qt metadata of `libHmiCommon`. The subscriptions come from the
calls to the constructor `InputEvents::SInputLine` in each application and in `Launcher::Launcher`.

## What `keys.py` sends

On release before 0.8 s: the short codes. Beyond: the long code leaves during the press, the end on release.
Where a long press ends with 06 (in the table, "same" means 0D then 06), a key that stays down also sends 07 at 5 s and
08 at 10 s, during the press; its release then sends 09 instead of 06.
**This sequence and these thresholds are ASSUMED**; only the codes someone subscribes to are PROVEN.
Seen in a Corsa F: with the vehicle key held for 60 s, the engineering menu, which waits for 08 of that key, opened before
the release. So 08 leaves during the press; its exact threshold was not measured. That 07 does the same is ASSUMED.

| Control (`id`) | Number | Short (after `05 01 nn 00`) | Long | What the NAC does with it | Confidence in the code |
|---|---|---|---|---|---|
| Music `media` | 0x03 | 05 | 0D then 06 | Radio/Media (launcher), Android Auto media | PROVEN |
| Climate `climate` | 0x00 | 05 | same | Climate page | PROVEN |
| Navigation `nav` | 0x01 | 05 (Android Auto and others: from the 00) | same | Navigation | PROVEN |
| Vehicle `vehicle` | 0x02 | 05 | same | Driving | PROVEN |
| Phone `phone` | 0x06 | 05 (action from the 00) | same | Phone, Android Auto / CarPlay | PROVEN |
| Applications `apps` | 0x04 | 05 (launcher from the 00; Android Auto on 05) | same | Connected applications | PROVEN |
| 7th key `amplify` | 0x20 | 05 | same | i-Cockpit Amplify (`MULTIDRIVE`, moods) | PROVEN (code), icon and handbook for the identification |
| Volume, press `volume` | 0x1D | 05 (action on 00) | same | audio standby / mute | ASSUMED (0x1D rather than MUTE 0x1B) |
| Volume, rotation | rotary 0 | `05 02 00 ±n` (+ = louder) | | volume | PROVEN |
| Voice `voice` | 0x1E | 10 | 0F | the system's voice; long: the phone's assistant | code PROVEN, link with the 508 ASSUMED |
| Volume + / − `wheel_vol_*` | 0x0C / 0x0D | 05 | 0D then 06 | ±1; − held: mute | PROVEN (audio) |
| Mute `wheel_mute` | 0x1B | 05 (action on 00) | same | mute | PROVEN (audio) |
| SRC `src` | 0x11 | 05 | 0D then 06 | source; long: mute | PROVEN (code) |
| Wheel phone `wheel_phone` | 0x16 | 05 | 0D then 06 | call; long: reject / hang up | PROVEN (code) |
| Knob, press `wheel` | 0x10 | 05 (action on 00) | same | confirm | PROVEN (code) |
| Knob, rotation | rotary 1 | `05 02 01 ∓n` (up = negative) | | station/track, list | code PROVEN, physical direction ASSUMED |
| List `list` | 0x0F | 05 (action on 00) | same | list of stations / tracks | PROVEN (code) |
| Seek `seek_prev` / `seek_next` | 0x0B / 0x0A | 10 then 05 | 02 then 0B | track/station; held: fast forward | code PROVEN; the 508 has no dedicated key according to its handbook |

Steering wheel knob: according to the factory filter, negative notches trigger `IPLUS` and "focus −", positive notches
`IMINUS` and "focus +". The volume follows the sign (PROVEN, `AudioSystemAdapter`).

Sending the same messages on `vuc_key2` for the audio keys is ASSUMED (what the VuC puts on each channel is not known).

Peugeot handbooks used (identification, expected behaviour):
[508 handbook in English](https://public.servicebox.peugeot.com/APddb/modeles/508.r8/eGuide_r823_ed01-19/pdfs/9999_9999_309_en-GB.pdf)
(steering wheel controls), [Japanese handbook](https://web.peugeot.co.jp/cpn/instructions/pdf/50819J.pdf) (knob: turn =
volume, press = mute; i-Cockpit Amplify page).

## Keys that do not go through the NAC

No `EHnetFlux` for them (PROVEN); that they are wired to the BSI or to the climate computer is ASSUMED.
`keys.py` acts on the simulated car; the NAC only sees the state.

| Key | Simulated car | Light read by the NAC (`LEDS`) | Confidence in the light |
|---|---|---|---|
| Stop&Start OFF | `stop_start` | 0x227, signal 627 = 1 | signal name PROVEN, value ASSUMED |
| Front demist | `defrost` | 0x350, 641 = 1 | ASSUMED (recorded: 650=8, 651=1, 641=1) |
| Recirculation | `recirc` | 0x350, 649 = 3 | PROVEN |
| Rear window | `rear_defrost` | 0x350, 640 = 1 | name PROVEN, meaning ASSUMED |
| Climate OFF | `off` | 0x350, 650 = 1 | PROVEN |
| Hazard lights | `turn_left` + `turn_right` | none | |
| Door locking | disabled | none | |

Climate off: a second press on OFF, or any climate key, starts it again with the previous settings and does nothing else
(PROVEN: 508 handbook, and recorded in the car for OFF).

## Checked by execution

`keys_test.py` loads the factory `libHMIMasterLib` and `libHmiCommon` under qemu, has each emitted message read by
`CommandReader::readCommand`, then presents it to `SSWFilter::acceptInput` against the subscriptions recorded: the bytes
read back are identical and each key only reaches the subscribers of its number and press types.

**Checked in the complete HMI** (2026-12-24): the front panel keys climate, vehicle, applications, settings, media and
phone open their pages. **Not checked**: the volume keys. `AudioSystemAdapter` was not executed (only read).

## What remains to be proven

1. The codes the VuC really sends, their order and the long press thresholds.
2. Which keys go on `vuc_key`, on `vuc_key2`, or both.
3. Pressing the volume knob: 0x1D (standby) or 0x1B (mute).
4. The 508's steering wheel: SRC = 0x11 or `SOURCE_TEL` 0x0E, phone = 0x16, direction of the knob.
5. The values of the Stop&Start, demist and rear window lights.
6. That the volume keys act in the complete HMI (the other front panel keys open their pages, seen on 2026-12-24).

## Recording in the car (2 minutes, read only)

Car stopped, NAC on the connection sharing. Nothing is written on the NAC.

Do in this order, one action every 4 seconds, and note the differences: music, climate, navigation, vehicle, phone,
applications, 7th key; navigation held 3 s; volume knob: one notch right, one left, press; on the steering wheel: voice
(short then long), volume +, volume − (held 3 s), SRC, phone, knob up, down, press, list.

### 1. DLT log (passive, to try first)

`AudioSystemAdapter` logs every message of `vuc_key2` at INFO level (PROVEN); that `dlt-receive` gives it back in the car
is ASSUMED. In this log, `type` 0 = key and 1 = rotary (internal numbering, not that of the message).

```sh
NAC=root@NAC_IP             # address of the NAC on the connection sharing
ssh -tt $NAC 'timeout 120 dlt-receive -a localhost' | tee keys-dlt.txt |
    grep --line-buffered -E 'onVucKeyEvent|KeyEvent received|RotaryEvent|CommandReader|triggerCommand'
```

The DLT timestamps give the long press thresholds.

### 2. Direct reading (if the log shows nothing)

Exact bytes, but **each message read here no longer reaches the HMI**: during these 2 minutes keys will seem to have no
effect, and the recording may miss some. Everything is back to normal at the end. Replace `vuc_key` with `vuc_key2` for
the other channel.

```sh
ssh -tt $NAC 'exec 3</dev/vuc_key
end=$(($(date +%s) + 120))
while [ $(date +%s) -lt $end ]; do
    m=$(timeout 5 dd bs=16 count=1 <&3 2>/dev/null | od -An -tx1)
    [ -n "$m" ] && echo "$(cut -d" " -f1 /proc/uptime) $m"
done' | tee keys-vuc_key.txt
```

### 3. Touch keys and lights

Record the signals for 120 s (`../tools/signal-recorder.py NAC_IP recording.tsv 120`), pressing Stop&Start, demist,
recirculation, rear window and climate OFF, twice each.
