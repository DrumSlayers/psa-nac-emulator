#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# The factory SensorFramework with its factory CAN plugin and a virtual BSI (bsi.py), under qemu
# on a private system bus and a private /tmp. Optionally a daemon of yours next to them.
#
# usage: virtual-sf.sh DAEMON_SOCKET [--run-dir DIR] [--delay MS]
#   DAEMON_SOCKET   where the daemon's protocol is served (a link into the run directory)
#   --run-dir       keeps the logs there (bsi.log sf.log climd.log), car commands go
#                   to DIR/control; default: a temporary directory removed on exit
#   --delay         reaction time of the virtual BSI (default 120)
# Car commands can also be typed on stdin. SIGINT/SIGTERM stop everything.
# SIGUSR1 stops SensorFramework alone, SIGUSR2 starts it again.
# DIR/ready is created once SensorFramework transmits (and the daemon, if any, is started).
# Environment: ROOTFS (extracted NAC rootfs), CLIMD (an ARM daemon started as
#   CLIMD --commands --socket DIR/climate.sock --log DIR/climd.log; default: nacu50-climd of the
#   50_AA_Climate feature in NAC_FEATURES, when it is there; none otherwise), CLIMD_READ_ONLY (not empty: the
#   daemon is started without --commands, it shows the climate and sends nothing).
here=$(cd "$(dirname "$0")" && pwd) || exit 1
home=$(dirname "$(readlink -f "$0")")/..        # the emulator, also when this script is run through a link
rootfs=${ROOTFS:-$home/data/rootfs}
shim=$home/car/vuc_shim
climd=${CLIMD-${NAC_FEATURES:-$home/features}/50_AA_Climate/bin/nacu50-climd}
[ -e "$climd" ] || [ -n "${CLIMD:-}" ] || climd=

usage() { sed -n '/^# usage:/,/^# Environment/p' "$0" >&2; exit 64; }

if [ "$1" != --inside ]; then
    sock= run= delay=120
    while [ $# -gt 0 ]; do
        case $1 in
            --run-dir) run=$2; shift 2 || usage ;;
            --delay) delay=$2; shift 2 || usage ;;
            -*) usage ;;
            *) [ -z "$sock" ] || usage; sock=$1; shift ;;
        esac
    done
    [ -n "$sock" ] || usage
    for f in ${climd:+"$climd"} "$rootfs/usr/bin/SensorFramework" "$rootfs/usr/lib/libCanPlugIn.so"; do
        [ -e "$f" ] || { echo "virtual-sf: missing $f" >&2; exit 1; }
    done
    if [ ! "$shim.so" -nt "$shim.c" ]; then
        "$home/tools/zig" cc -target arm-linux-gnueabihf.2.18 -mcpu=cortex_a9 \
            -O1 -shared -fPIC -fno-sanitize=all -Wall -Wextra -s -Wl,-z,lazy -o "$shim.so.$$" \
            "$shim.c" -ldl -lpthread && mv "$shim.so.$$" "$shim.so" || exit 1
    fi
    temporary=
    if [ -z "$run" ]; then run=$(mktemp -d /tmp/virtual-sf.XXXXXX) || exit 1; temporary=1; fi
    mkdir -p "$run" && run=$(cd "$run" && pwd) || exit 1
    rm -f "$run"/{sysbus,vuc.sock,control,climate.sock,inner.pid,sf.pid,climd.pid,bsi.pid,ready} "$run"/{bsi,sf,climd}.log
    case $sock in /*) ;; *) sock=$PWD/$sock ;; esac
    if [ -e "$sock" ] && [ ! -L "$sock" ]; then echo "virtual-sf: $sock exists" >&2; exit 1; fi
    ln -sfn "$run/climate.sock" "$sock" || exit 1

    exec 3<&0
    # own session: Ctrl-C reaches this shell only, so the stack is stopped in order
    setsid bwrap --die-with-parent --dev-bind / / --tmpfs /tmp --bind "$run" "$run" \
        -- "$here/virtual-sf.sh" --inside "$run" "$delay" <&3 &
    outer=$!
    forward() { [ -s "$run/inner.pid" ] && kill "-$1" "$(cat "$run/inner.pid")" 2>/dev/null; }
    trap 'forward TERM' INT TERM HUP
    trap 'forward USR1' USR1
    trap 'forward USR2' USR2
    # a trapped signal interrupts wait; once bwrap is gone, wait gives its own status
    while kill -0 $outer 2>/dev/null; do wait $outer; done
    wait $outer
    status=$?
    rm -f "$sock"
    [ -n "$temporary" ] && rm -rf "$run"
    exit "$status"
fi

# ---------------------------------------------------------------- inside bwrap
run=$2 delay=$3
exec 3<&0
stopping= sf= bsi= bus= daemon=
echo $$ > "$run/inner.pid"
# killed outright, this shell cannot stop its children: the kernel does
tied="setpriv --pdeathsig KILL"

cat > "$run/bus.conf" <<CONF
<busconfig><type>custom</type><listen>unix:path=$run/sysbus</listen><auth>EXTERNAL</auth>
<policy context="default"><allow user="*"/><allow own="*"/><allow send_destination="*" eavesdrop="true"/><allow eavesdrop="true"/></policy></busconfig>
CONF
export DBUS_SYSTEM_BUS_ADDRESS="unix:path=$run/sysbus"

start_sf() {
    $tied qemu-arm-static -L "$rootfs" -cpu cortex-a9 -E LD_PRELOAD="$shim.so" -E VUC_SOCKET="$run/vuc.sock" \
        "$rootfs/usr/bin/SensorFramework" >> "$run/sf.log" 2>&1 &
    sf=$!
    echo $sf > "$run/sf.pid"
}

# It owns its bus name long before it transmits: setSignals waits for the SensorDataTx
# thread, created once every plugin has started (about 3 s here, the gyro has no driver).
transmitting() { grep -qxs SensorDataTx /proc/$sf/task/*/comm; }

# TERM, then KILL after 5 s
stop() {
    [ -n "$1" ] || return 0
    kill "$1" 2>/dev/null || return 0
    for _ in {1..100}; do kill -0 "$1" 2>/dev/null || break; sleep 0.05; done
    kill -9 "$1" 2>/dev/null
    wait "$1" 2>/dev/null
}

finish() {
    # the daemon first, and time for SensorFramework to send the releases it asks for
    if [ -n "$daemon" ] && kill -0 $daemon 2>/dev/null; then stop $daemon; fi
    [ -n "$sf" ] && sleep 0.3
    stop "$sf"
    stop "$bsi"
    stop "$bus"
    exit "$1"
}

trap 'stopping=1' INT TERM HUP
trap 'stop "$sf"; sf=' USR1
trap '[ -n "$sf" ] || start_sf' USR2      # the daemon finds it again by itself

$tied dbus-daemon --config-file="$run/bus.conf" --nofork --nopidfile > /dev/null 2>&1 &
bus=$!
$tied /usr/bin/python3 "$here/bsi.py" --socket "$run/vuc.sock" --control "$run/control" --log "$run/bsi.log" \
    --delay "$delay" <&3 &
bsi=$!
echo $bsi > "$run/bsi.pid"

wait_up() {
    for _ in {1..600}; do                       # 30 s: on a loaded PC SensorFramework took more than 10
        eval "$1" && return 0
        [ -z "$stopping" ] || finish 0
        sleep 0.05
    done
    echo "virtual-sf: $2 did not start, see $run/*.log" >&2
    finish 1
}
wait_up '[ -S "$run/sysbus" ] && [ -S "$run/vuc.sock" ]' "bus and virtual BSI"
start_sf
wait_up 'dbus-send --bus="$DBUS_SYSTEM_BUS_ADDRESS" --print-reply --dest=org.freedesktop.DBus /org/freedesktop/DBus \
    org.freedesktop.DBus.NameHasOwner string:com.contiautomotive.sensor 2>/dev/null | grep -q "boolean true"' \
    SensorFramework
wait_up transmitting "SensorFramework's transmit thread"

if [ -n "$climd" ]; then
    commands=--commands; [ -z "${CLIMD_READ_ONLY:-}" ] || commands=
    $tied qemu-arm-static -L "$rootfs" -cpu cortex-a9 "$climd" $commands --socket "$run/climate.sock" --log "$run/climd.log" &
    daemon=$!
    echo $daemon > "$run/climd.pid"
fi
: > "$run/ready"

while [ -z "$stopping" ]; do
    wait -n 2>/dev/null
    [ -z "$stopping" ] || break
    for p in $bus $bsi $daemon $sf; do
        kill -0 $p 2>/dev/null && continue
        # the daemon ending on a signal of its own is a normal end; anything else dying is not
        if [ "$p" = "$daemon" ]; then wait $daemon; finish $?; fi
        echo "virtual-sf: a process died, see $run/*.log" >&2
        finish 1
    done
done
finish 0
