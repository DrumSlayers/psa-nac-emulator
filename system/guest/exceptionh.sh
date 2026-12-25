#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# core_pattern handler: the stock one compresses reports (too slow here). Log the crash; with
# /qemu/cores present (guest/cores on the PC), keep the first core of each program in the bench output
# share; with program names in that file, one per line, only theirs.
exe=$(readlink /proc/$1/exe)
echo "crash: pid=$1 signal=$2 $exe $(cat /proc/$1/cmdline 2>/dev/null | tr '\0' ' ')" > /dev/kmsg
out=/tmp/out/core.${exe##*/}
wanted() {      # read by the shell: the NAC's grep finds nothing in a file of /qemu
    [ -s /qemu/cores ] || return 0
    while read -r name; do [ "$name" = "${exe##*/}" ] && return 0; done < /qemu/cores
    return 1
}
if [ -f /qemu/cores ] && [ -d /tmp/out ] && [ ! -e $out ] && wanted; then
    cat > $out
else
    cat > /dev/null
fi
