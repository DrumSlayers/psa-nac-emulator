#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# The start of the system as systemd sees it, for the PC: RUN/out/services.log. Started by early-init-qemu.sh. Every
# 10 s it compares the jobs of systemd with those of the time before (faster would load the emulated processor). The
# names and the limits come from systemd, so it serves any firmware.
out=/tmp/out/services.log
jobs=/run/services-log.jobs
echo "Seen every 10 s: what starts and ends in between is not listed. Times since the start of the kernel." > $out
while sleep 10; do
    read -r up idle < /proc/uptime
    systemctl list-jobs --full --no-legend --no-pager > $jobs 2> /dev/null || continue      # systemd is not up yet
    echo "@jobs ${up%%.*}"
    cat $jobs                                                       # NUMBER UNIT start running|waiting
    echo "@failed"
    systemctl list-units --failed --all --full --no-legend --no-pager 2> /dev/null          # UNIT LOAD failed SUB ...
    echo "@end"
done | awk -v out=$out '
function say(text) { printf "[%5d s] %s\n", now, text >> out }
function seconds(span,    words, n, i, name, total) {        # "1min 30s", as systemd writes it
    n = split(span, words, " ")
    for (i = 1; i <= n; i++) {
        name = words[i]
        sub(/^[0-9.]+/, "", name)
        if (!(name in length_of))
            return span                     # "infinity"
        total += words[i] * length_of[name]
    }
    return total " s"
}
function limit(unit,    line) {             # how long systemd lets it start, asked once
    if (!(unit in limits)) {
        limits[unit] = ""
        command = "systemctl show -p TimeoutStartUSec \047" unit "\047 2> /dev/null"
        if ((command | getline line) > 0 && line ~ /=./)
            limits[unit] = ", limit: " seconds(substr(line, index(line, "=") + 1))
        close(command)
    }
    return limits[unit]
}
BEGIN { length_of["h"] = 3600; length_of["min"] = 60; length_of["s"] = 1; length_of["ms"] = 0.001 }
$1 == "@jobs" { now = $2; part = $1; split("", state); split("", failed); next }
$1 == "@failed" { part = $1; next }
part == "@jobs" && $1 ~ /^[0-9]+$/ && $3 ~ /start/ { state[$2] = $4; next }
part == "@failed" && $3 == "failed" { failed[$1] = 1; next }
$1 == "@end" {
    part = ""
    for (unit in state)
        if (state[unit] == "running" && !(unit in since)) {
            since[unit] = now
            say("starting  " unit)
        }
    for (unit in since)
        if (!(unit in state)) {
            if (unit in failed) {
                say("FAILED    " unit " after about " now - since[unit] " s")
                told[unit] = 1
            } else
                say("done      " unit " after about " now - since[unit] " s")
            delete since[unit]
        }
    for (unit in failed)
        if (!(unit in told)) {
            say("FAILED    " unit)
            told[unit] = 1
        }
    for (unit in told)
        if (!(unit in failed))
            delete told[unit]
    running = waiting = 0
    names = ""
    for (unit in state)
        if (state[unit] == "running")
            running++
        else {
            waiting++
            names = names " " unit
        }
    if (running + waiting == 0) {
        if (busy)
            say("---- nothing is starting any more")
        busy = 0
    } else {
        busy = 1
        if (now - summary >= 60) {          # who holds the start up, once a minute
            summary = now
            say("---- " running " starting, " waiting " waiting")
            for (unit in since)
                say("       starting (state: not ready since " now - since[unit] " s" limit(unit) "): " unit)
            if (waiting)
                say("       waiting for others:" names)
        }
    }
    close(out)
}'
