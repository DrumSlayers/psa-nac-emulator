# Virtual NAC: interface for other programs

`RUN` is `system/run`, or the directory given with `--run-dir`. Sockets are unix sockets.

## Start, stop, ready
- `system/virtual-nac.sh [--headless] [--mods] [--gpu] [--net] [--coding FILE] [--run-dir DIR]`; without `--headless` it opens a QEMU window.
- `NAC_BSI=path` replaces `../car/bsi.py` (same options: `--socket --control --log`).
- `--net`: TCP ports `NAC_NET_PORTS` (default `5288`; `PC_PORT:NAC_PORT` allowed) of `127.0.0.1` lead to the NAC, which is `172.31.254.1` on its card `unifi1` and reaches nothing itself.
- `NAC_P2=path` replaces `../data/p2.img` (the data partition); `NAC_SNAPSHOT=off` keeps the guest's writes in the images.
- Stop: SIGTERM to that script; it returns once QEMU and the car have ended. It also stops by itself when `car.py` or
  `gpu.py` ends (message on its standard error).
- `RUN/ready` is created when the HMI has drawn its left side panel (4 min 30 s measured on an idle laptop; the first page comes after 6 to 9 min, twice that
  or more on a loaded one). Applications may still be on "LOADING". It is removed at the start and at the stop.
- Several instances can run with different `--run-dir` (disk images are opened as throwaway snapshots); a start with
  the `--run-dir` of a running instance is refused (exit status 1, lock file `RUN.lock`).

## Screen and touch (1920x720)
- `RUN/vnc.sock`: VNC (RFB over unix socket), incremental updates; pointer button 1 = finger. Only the RFB
  greeting was checked.
- `RUN/qmp.sock`: QMP, one client at a time. `screendump {filename, format: png}`; `input-send-event` with
  `abs` x/y in 0..32767 and `btn` `left`. `guest.py shot FILE` / `guest.py tap X Y` do this.
  (`qmp-ready.sock` is the launcher's own.)
- Root shell: `guest.py sh 'command'` (`RUN/sh.sock`, one client at a time).

## CAN, keys and the car
- Path: stock programs -> `/dev/vuc_can` (preload shim) -> `vucd` -> virtio serial -> `car.py` -> `bsi.py`,
  which is what speaks the frames (see `../car/README.md`).
- Car-side commands: write lines to the FIFO `RUN/control` (`fan=6`, `temp_l=12`, `auto`, `off`, ...).
- `RUN/can.sock` (stream, several clients). Each new client receives `caps rx key`.
  - out: `tx ID DATA` (sent by the head unit), `rx ID DATA` (sent to it), hex. A frame the real VuC would not put on
    the bus is not published; `RUN/bsi.log` has it as `refused` (`../car/vuc.py`).
    `rx` is what the VuC passes on: most frames only when they change, so a new client sees the others at their next change.
    A frame the car has stopped sending is there once with its default value.
    After the command `vuc=open` (permissive mode, `../car/README.md`), and until `vuc=strict`, every frame of both
    sides is there. `car.py` learns the mode from the virtual car, also with a `NAC_BSI`: it writes `vuc?` on the car's
    socket, which answers `vuc=strict` or `vuc=open`, then writes the same at each change.
    A `tx` frame has at least 8 bytes, zeros added as on the bus. The messages of a `NAC_BSI` to the head unit must begin
    with `02` (`../car/README.md`): those of an older one, which begin with `42`, give no `rx` line.
  - in: `rx ID DATA` puts a frame on the car's bus, once (command `can=` of bsi.py, which a `NAC_BSI` must have too;
    bsi.py keeps sending its own state frames). The VuC passes it on to the head unit if it is one the NAC receives.
  - in: `key NAME down|up`, NAME = `climate nav car media apps config phone volume+ volume-`
    (held 0.8 s or more = long press, 5 s = very long, 10 s = very very long, both sent while still held, on a connection that stays
    open;
    volume: one step on `down`).
  - in: `vuckey HEX` / `vuckey2 HEX`: these bytes as one `read()` of `/dev/vuc_key` / `/dev/vuc_key2`.
  - Front panel keys open their pages (climate, car, apps, config, media, phone, seen on 2026-12-24, `README.md`);
    volume keys not verified.
- Logs: `RUN/bsi.log` (frames), `RUN/car.log` (microcontroller channels), `RUN/serial.log` (console),
  `RUN/out/services.log` (units that systemd is starting, for how long, which ones wait for others, which failed).

## Android Auto
The stock receiver starts in the guest, but no phone can be connected (no USB passthrough, no TCP transport). Android Auto sessions are run on the bench (`../android-auto`), which shares the simulated car with the cockpit.
