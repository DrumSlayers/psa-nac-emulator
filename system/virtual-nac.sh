#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# The virtual NAC: the head unit of the dump booted under qemu-system-arm, with a simulated car.
# usage: virtual-nac.sh [--headless] [--mods] [--gpu] [--net] [--light] [--car CHOICE] [--coding FILE] [--run-dir DIR]
#                       [qemu args...]
#   --car CHOICE    another car, BRAND/MODEL/POWERTRAIN (nac-emu cars; default NAC_CAR), as for the factory screens
#   --mods   a modified system: the tree of NAC_ROOTFS, else ../data/rootfs-mods (setup.sh --mods), with the
#            NAC UNCHAINED services left running (but its touch relay: guest/units/nacu-touchd.service.d)
#   --coding FILE   lines NAME=HEX: keys of the car's coding with other values for this run (../hmi/README.md)
#   --gpu    the programs draw with the PC's graphics card (needs virgl_test_server; gpu.py, README.md)
#   --net    a network card named unifi1 at 172.31.254.1, as the car's Wi-Fi hotspot. NAC_NET_PORTS (5288): TCP
#            ports of the PC that lead to the NAC, as PORT or PC_PORT:NAC_PORT; the NAC itself reaches nothing
#   --light  without four factory services that only cost here (guest/units-light: the application installer,
#            navigation, screen mirroring) and without the log daemon's copy of every message in /tmp: what they
#            do cannot be tried then (README.md, "A lighter system")
# NAC_ROOTFS: another tree of the system; its image is img/<name of the folder>.img, built once and made again
#   when the folder was made again (a file changed inside the folder is not seen: delete the image).
# Several systems can run at once, each with its --run-dir. NAC_SMP (8) and NAC_MEM (2048, in MiB): processors
# and memory of the virtual machine. A run directory in use by another system is refused (lock: DIR.lock next to it).
# NAC_LOCK=FILE: wait until no other system started with the same FILE runs.
# The system stops when the virtual machine stops, and also when car.py (or gpu.py) ends: see DIR/car.err (gpu.err).
here=$(cd "$(dirname "$0")" && pwd) || exit 1
run=$here/run display="-display gtk,zoom-to-fit=on,show-menubar=off,window-close=on" masks= coding= gpu= net= light=
choice=${NAC_CAR:-}
while :; do
    case $1 in
        --headless) display="-display none"; shift ;;
        --mods) export NAC_ROOTFS=${NAC_ROOTFS:-$here/../data/rootfs-mods} masks="--exclude=./nac*"; shift ;;
        --car) choice=$2; shift 2 ;;
        --coding) coding=$2; shift 2 ;;
        --gpu) gpu=1; shift ;;
        --net) net=1; shift ;;
        --light) light=1; shift ;;
        --run-dir) run=$2; shift 2 ;;
        -h|--help) sed -n '3,20p' "$0"; exit 0 ;;
        *) break ;;
    esac
done
export NAC_CAR=$choice                          # read by the simulated car (../car/vehicle.py)
[ -z "$choice" ] || python3 "$here/../car/models.py" coding "$choice" > /dev/null || exit 1      # before the build
mkdir -p "$run/out" && run=$(cd "$run" && pwd) || exit 1
# held by this script and what it starts: a second start in the same directory removed the guest copy and the
# sockets of the running one under it
exec 8>> "$run.lock" && flock -n 8 ||
    { echo "virtual-nac: $run is in use by another system ($(cat "$run.lock")); give another --run-dir" >&2; exit 1; }
echo "since $(date +%T), pid $$" > "$run.lock"
# a script waiting for RUN/ready must not see the one of a previous run
rm -f "$run/ready"
# (the last line of NAC_LOCK tells who holds it: once nothing of this system runs, it says so)
trap 'kill $car $vm $ready $link 2>/dev/null; wait; rm -f "$run/ready"
      [ -z "$NAC_LOCK" ] || echo "free since $(date +%T)" > "$NAC_LOCK"' EXIT
trap 'exit 0' INT TERM HUP
if [ -n "$NAC_LOCK" ]; then                 # held by this script and what it starts, until all have stopped
    exec 9>> "$NAC_LOCK" || exit 1
    flock -n 9 || { echo "waiting for the system that holds $NAC_LOCK: $(tail -n 1 "$NAC_LOCK")"; flock 9 || exit 1; }
    echo "since $(date +%T): $run (pid $$)" > "$NAC_LOCK"
fi
make -s -C "$here" || exit 1
# the coding preload as built now: the images only hold its path, /qemu/lib/libpclerg.so
# (copied under another name, then renamed: a start at the same moment copies whole files only)
make -s -C "$here/../cluster-media" erg && mkdir -p "$here/guest/lib" &&
    cp "$here/../cluster-media/erg/pcl_erg.so" "$here/guest/lib/libpclerg.so.$$" &&
    mv -f "$here/guest/lib/libpclerg.so.$$" "$here/guest/lib/libpclerg.so" || exit 1
python3 "$here/build.py" || exit 1
# what this NAC sees at /qemu: its own copy of guest/, so that several systems can run at once
rm -rf "$run/guest" && cp -a "$here/guest" "$run/guest" || exit 1
rm -f "$run/guest/units.tar" "$run/guest/coding.txt"
tar -cf "$run/guest/units.tar" $masks -C "$here/guest/units" . || exit 1       # see guest/init.sh
[ -z "$masks" ] || tar -rf "$run/guest/units.tar" -C "$here/guest/units" ./nacu-touchd.service.d || exit 1
[ -z "$coding" ] || cp "$coding" "$run/guest/coding.txt" || exit 1              # read by guest/lib/libpclerg.so
# the user's values, then the car's
[ -z "$choice" ] || python3 "$here/../car/models.py" coding "$choice" "$coding" > "$run/guest/coding.txt" || exit 1
if [ -n "$light" ]; then                    # $run/guest/light is read by guest/early-init-qemu.sh
    tar -rf "$run/guest/units.tar" -C "$here/guest/units-light" . && : > "$run/guest/light" || exit 1
    echo "virtual-nac: --light, NOT the whole factory system: the application installer, navigation, screen" \
         "mirroring and the log files of /tmp/dltoffline are off"
fi
rm -f "$run"/{sh.sock,vuc-link.sock,gpu-link.sock,qmp.sock,qmp-ready.sock,vnc.sock,bsi.sock,can.sock,control,ready.ppm,out/services.log}
python3 "$here/car.py" "$run" > "$run/car.err" 2>&1 &
car=$!
[ -z "$net" ] || : > "$run/guest/net"      # read by vm.sh, and in the NAC by early-init-qemu.sh
if [ -n "$gpu" ]; then
    : > "$run/guest/gpu"                    # read in the NAC by early-init-qemu.sh and libvucshim.so
    python3 "$here/gpu.py" "$run" > "$run/gpu.err" 2>&1 &
    link=$!
fi
"$here/vm.sh" "$run" $display "$@" &
vm=$!
python3 "$here/guest.py" -d "$run" wait-ready > "$run/ready.log" 2>&1 &
ready=$!
# a NAC without its car (or its graphics server) is of no use: stop the whole system and say why
wait -n -p ended $vm $car $link
if [ "$ended" != "$vm" ] && kill -0 $vm 2>/dev/null; then
    name=car.py; [ "$ended" = "$car" ] || name=gpu.py
    echo "virtual-nac: $name ended, see $run/${name%.py}.err; stopping the virtual NAC" >&2
fi
