#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Records every CAN signal SensorFramework knows, from the PC, read only.

usage: signal-recorder.py NAC_IP FILE [SECONDS]

Nothing is copied or written on the NAC: two D-Bus sockets forwarded by ssh, one subscription per signal
(registerFor), never setSignals. One line per change: time, number, value in hexadecimal.
"""
import os
import re
import subprocess
import sys
import tempfile
import threading
import time

FIRST, LAST = 331, 926
SERVER = ("/com/contiautomotive/sensorserver", "com.contiautomotive.sensor.ISensorServer")

# With no line from the PC for NAC_SILENCE seconds (Wi-Fi lost, PC crashed), or on closing, the NAC's shell ends
# its own sshd session: otherwise sshd keeps it, with its subscriptions. Shell builtins only, nothing is started.
BEAT, NAC_SILENCE = 5, 25      # seconds
END_SESSION = "read -r n </proc/$PPID/comm && case $n in sshd*) kill $PPID;; esac"
WATCH = f"while read -r -t {NAC_SILENCE} _; do :; done\n{END_SESSION}\n"


def forward(ip, here, there):
    p = subprocess.Popen(["ssh", "-oBatchMode=yes", "-oConnectTimeout=8", "-oServerAliveInterval=5",
                          "-oExitOnForwardFailure=yes", "-T", "-L", f"{here}:{there}", f"root@{ip}", WATCH],
                         stdin=subprocess.PIPE)
    for _ in range(100):
        if os.path.exists(here):
            return p
        if p.poll() is not None:
            break
        time.sleep(0.1)
    p.terminate()
    sys.exit(f"no link to {there}")


def beat(links):
    """One line to each session every BEAT seconds, so that the NAC knows it is alive."""
    while True:
        time.sleep(BEAT)
        for p in list(links):
            try:
                os.write(p.stdin.fileno(), b"\n")
            except (OSError, ValueError):       # session over
                pass


def record(sock, out, seconds):
    from gi.repository import Gio, GLib
    log, loop, last, refused, count = open(out, "a", buffering=1), GLib.MainLoop(), {}, [], 0
    bus = Gio.DBusConnection.new_for_address_sync(
        f"unix:path={sock}", Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT, None, None)

    def changed(_bus, _sender, _path, _iface, _name, args):
        nonlocal count
        now = time.time()
        stamp = time.strftime("%H:%M:%S", time.localtime(now)) + f".{int(now % 1 * 1000):03d}"
        for number, _, data in args[0]:
            value = bytes(data).hex()
            if last.get(number) != value:
                last[number] = value
                count += 1
                log.write(f"{stamp}\t{number}\t{value}\n")

    bus.signal_subscribe(None, SERVER[1], "newSignalNotification", SERVER[0], None,
                         Gio.DBusSignalFlags.NO_MATCH_RULE, changed)
    bus.connect("closed", lambda *_: (print("link lost", flush=True), loop.quit()))

    def registered(conn, result, number):
        try:
            conn.call_finish(result)
        except GLib.Error:
            refused.append(number)
        if number == LAST:
            print(f"{LAST - FIRST + 1 - len(refused)} signals followed, {len(refused)} refused; listening", flush=True)

    for number in range(FIRST, LAST + 1):       # one by one: a single unknown number would get the whole list refused
        bus.call(None, *SERVER, "registerFor", GLib.Variant("(ai)", ([number],)), None, 0, 20000, None,
                 registered, number)
    if seconds:
        GLib.timeout_add(int(seconds * 1000), loop.quit)
    try:
        loop.run()
    except KeyboardInterrupt:
        pass
    print(f"{count} lines, {len(last)} signals with a value: {out}")


def main():
    ip, out = sys.argv[1:3]
    seconds = sys.argv[3] if len(sys.argv) > 3 else "0"
    links = []
    threading.Thread(target=beat, args=(links,), daemon=True).start()
    with tempfile.TemporaryDirectory(dir=os.environ.get("XDG_RUNTIME_DIR")) as d:
        try:
            links.append(forward(ip, d + "/bus", "/run/dbus/system_bus_socket"))
            # unshare -Ur: the NAC's sockets expect uid 0; dbus-send and not gdbus, which first asks for introspection
            answer = subprocess.run(
                ["unshare", "-Ur", "dbus-send", f"--bus=unix:path={d}/bus", "--print-reply=literal", "--reply-timeout=15000",
                 "--dest=com.contiautomotive.sensor", "/com/contiautomotive/sensor",
                 "com.contiautomotive.sensor.ISensorConnection.getSockAddress"],
                capture_output=True, text=True, timeout=20)
            found = re.search(r"unix:path=(/tmp/ovip-SensorServer\d+)", answer.stdout)
            if not found:
                sys.exit("SensorFramework does not answer: " + answer.stdout + answer.stderr)
            links.append(forward(ip, d + "/signals", found[1]))
            subprocess.run(["unshare", "-Ur", sys.executable, __file__, "--here", d + "/signals", out, seconds])
        except KeyboardInterrupt:
            pass
        finally:
            for p in links:
                p.terminate()


if __name__ == "__main__":
    if sys.argv[1:2] == ["--here"]:
        record(sys.argv[2], sys.argv[3], float(sys.argv[4]))
    else:
        main()
