# android-auto/ — the NAC's real Android Auto service against a real phone app

`conn_AndroidAutoProjection.out` (ARM, from your dump) runs under `qemu-arm` in a private root; the Android Auto application of an Android emulator plays the phone. Full session: video, touches, and your own libraries in the service.

From this folder (from the top of the repository: `./nac-emu android-auto …`):

```sh
./bench.py                              # features 06+02 of nac_unchained preloaded, as in a car that has them
./bench.py --list 02 --cycles 3         # --list 02 | 06+02
./bench.py --first /path/libmine.so     # your library first in LD_PRELOAD (repeatable)
```

Exit code 0 = at each cycle, ServiceDiscoveryResponse and first video, service alive. A session takes about 40 s.

**The phone is reached through feature 02 of [nac_unchained](https://github.com/Omelnyk55/nac_unchained)** (its transport, in place of USB). So the system must have it: `../setup.sh --mods` makes `../data/rootfs-mods`, used by default; or a dump of a NAC that already has nac_unchained. Setting up the phone: [docs/ANDROID-AUTO.md](../docs/ANDROID-AUTO.md).

- PC: `qemu-arm-static`, `clang` + `lld`, `bwrap`, `dbus-daemon`, `ffmpeg`, `python-dbus`, `adb`. Nothing is installed by this bench.
- `NAC_ROOTFS` changes the system, `BENCH_SERIAL` the phone (default `emulator-5580`). One bench at a time (one phone, port 5277).
- First connection of a new phone to this "car": `--consent` taps Continue/Allow on the phone.

## Plug a library

`LD_PRELOAD` of the service = `--first…` + the `--list` + [`libnacu50clim.so` with `--climate`] + `libbench-tap.so` + `libbench-service.so`.

- `--first /path/lib.so` (repeatable, first). `--climd PROGRAM`: a program of yours run on the PC next to the service, given the path of a socket in the service's `/tmp` as argument.
- `/tmp` of the service = `run/<label>/tmp`: the logs of the libraries are there (`nacu06-usb.log`, `nacu02-wl.log`, yours).
- `libbench-tap.so` observes `SSL_read`/`SSL_write` after your library: it sees what really leaves to the phone. `--no-tap` removes it (no picture nor SDP milestones then).
- Feature 06: `--link06 car` (default) writes `nacu06-mode` = `link cluster nofile turns17`, `nacu06-cluster-video` (PICTURE of its config) and mounts its keys; `--link06 off` leaves it loaded but passive.
- `--climate` / `--climate-first` load the climate library of a `50_AA_Climate` feature found in `$NAC_FEATURES`, with its daemon. That feature is not published ([NAC_FEATURES](../README.md#optional-features-nac_features)); without it these options do not apply.
- `--live` writes the projected picture as it comes to `run/<label>/live.h264`; `--hold S` keeps the session open S seconds after the video (8); `--fps 1|2` asks for 60 or 30 frames a second (2); `--keep-server` does not restart the phone's head unit server. `--help` lists every option.

## The climate through Android Auto, end to end

With a `50_AA_Climate` feature in `$NAC_FEATURES` (not published: [NAC_FEATURES](../README.md#optional-features-nac_features)), `end_to_end.py` plays the whole chain without a car: a touch on the picture of the phone goes through the NAC's Android Auto service to the phone, back through the feature's library to its daemon, to the factory `SensorFramework`, out as frame `0x364` to the simulated car, whose answer comes back to the picture. `climd-chain.sh` is the `--climd` program it gives to `bench.py`: `SensorFramework`, the simulated car of [`../car`](../car/README.md) and the daemon. `demo.py` shows the same chain live in a window (`../data/venv-ui/bin/python demo.py`). Both need the virtual phone of [docs/ANDROID-AUTO.md](../docs/ANDROID-AUTO.md).

## Touch the screen

Commands, by `--do` (repeatable, played at each session) or through a pipe with `--interactive` (the session stays open until `quit`):

```sh
./bench.py --interactive --label try &
echo 'tap 60 257'  > run/try/ctl    # pixels of the NAC screen, so those of the PNG files
echo 'shot a.png'  > run/try/ctl    # current picture (run/try/a.png, 1920x1080)
# also: swipe x1 y1 x2 y2 · sleep S · climd LINE (stdin of the --climd program) · climd-kill · climd-start · quit
# fuel (sensor 6 in --sensors): fuel PERCENT KM WARNING, "-" = absent; the phone never subscribes to it,
# --env BENCH_SENSOR6=1 forces the subscription to see what it receives
```

The touch goes through the `wl_touch` down/up functions of the service itself (`0x7a5d8`/`0x7a7a8`, data `0xab828`, found with Ghidra, **valid for the binary of firmware 44.07.33.32 only**, checked before the call): video margins and the Cinemo dispatch are those of the NAC.

## What a run produces (`run/<label>/`)

| File | Content |
|---|---|
| `bench.log` | milestones: TCP, version, TLS, SDP (services per TLS session), channels opened, video |
| `service.log` | DLT logs of the service and of Cinemo (`--env BENCH_DLT_LEVEL=…`), `BENCH TOUCH`, `BENCH CRASH` (pc, lr, stack with module+offset) |
| `frames.log` | headers of every Android Auto frame between phone and transport (channel, flags, length) |
| `tmp/bench-tap.log` | each message in clear: direction, TLS session, caller, length, id (SDP answers in full) |
| `projection-N.png`, `video.h264` | screen at the end of cycle N, the H.264 of its session |
| `live.h264` | with `--live`: the H.264 as it comes, `[u32 length][access unit]` |
| `phone-N.png`, `logcat.txt` | screen of the phone, lines `GH.*` / `CAR.*` |
| `command.txt` | the exact `bwrap … qemu …` line |

In a long session (`--interactive`) the files of a session stop growing at `BENCH_KEEP_MB` (32 MB by default), each in its own way, which the comments of `bench.py` describe (`KEEP`); only `bench.log`, the lines of the console, keeps growing.

`BENCH_STRACE=1 ./bench.py …`: system calls of the service in `service.log`. `--env LIBUSB_DEBUG=4` and the like pass variables to the service.

## Real and simulated

Real: the service, libNmeSDK / libNmeAndroidAuto, OpenSSL 1.0, the factory certificates (read by the service itself in `/Data/mnt-wt/public/efs/androidauto/N/` of your dump, never copied), `libnacu02wl.so`, `libnacu06usb.so`, the phone.

Simulated (in `bench.py` / `stubs/`):
- **No HMI**: the bench makes its D-Bus calls (`setCertificateConfiguration`, vehicle, screen, video read in `/home/root/cfg` — 1080p, `heigthMargin=360`, 240 dpi —, sensors, activation, `connect`) and answers `newAudio/Video/NavigationFocusReq` (without `setVideoFocus` the phone sends no picture; without the navigation focus it asks for, it drops a route some twelve seconds after starting it).
- **GPU / VPU**: in a copy of `cinemo_classes.xml` made at run time, `NmeDeviceVIV` → `NmeDeviceNullVideo`, VPU decoder → software `NvdecSW` (both are Cinemo's). Without it: `wl_display_connect failed`, then `vpu_Init() failed`.
- **USB**: empty `/dev/bus/usb` and a dummy `usb1` hub in `/sys` (otherwise libusb does not see the "phone" transport 02 presents).
- **DLT**: replaced by `libbench-service.so`.
- **No NAC navigation**: with feature 06, the phone's manoeuvres go to the cluster's own navigation widget through `libnacu06nav.so`, which lives in the NAC's navigation program. The bench does not run that program. The link (`libnacu06usb.so`, real) still writes its command file, `run/<label>/tmp/nacu06-turns`, and the cockpit reads it for its simulated cluster (`cockpit/screens.py`, `phone_turns`). Assumed, not checked in a car: that the pictogram numbers in that file are those of the NAC's frames, and the rounding of its metres to the steps those frames can say. The lanes the phone gives are read but not drawn. The phone sends manoeuvres only from the navigation application Android Auto holds as the current one: with several installed on the phone, open the one that guides from the Android Auto launcher.
- The watcher `wireless-aa-run.sh` is not started: the bench writes `/tmp/nacu02-link` as it does. Decoder and display of the cluster (06) are not started. No Wi-Fi, no Bluetooth.

Limits: certificate `android_auto_0` chosen by default (`--cert N`; which one a car uses depends on its coding, unknown); vehicle strings and sensor list (1,2,3) invented; speeds and delays are those of qemu, not of the NAC.

## Seen with it (2026-12-22, Android Auto 18.1)

- 02 alone and 06+02: full session, channels 1-7 (1-10 with the 06 link), video, clean disconnection.
- With an extra service announced by a preloaded library: three cycles each without a crash in the orders `06+02+lib`, `02+lib`, `lib+06+02`.
