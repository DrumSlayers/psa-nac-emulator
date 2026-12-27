#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# One root shell command of the NAC in a copy of its system: nac-shell.sh ROOTFS 'COMMAND'
# mount, systemctl, sync and reboot do nothing there: their calls are listed in ROOTFS/stubs/calls.
[ $# = 2 ] && [ -d "$1" ] || { echo "usage: nac-shell.sh ROOTFS 'COMMAND'   (ROOTFS: a copy of the NAC's system; it is changed)" >&2; exit 2; }
N=$(realpath "$1")
[ "$N" != "$(realpath -m "$(dirname "$(dirname "$(readlink -f "$0")")")/data/rootfs")" ] ||
    { echo "nac-shell.sh: $N is the emulator's own copy of the dump, which must stay as it is: give a copy (cp -a --reflink=auto)" >&2; exit 2; }
mkdir -p "$N/stubs" "$N/proc" "$N/dev" "$N/tmp"
for c in mount systemctl sync reboot; do printf '#!/bin/sh\necho "%s $*" >> /stubs/calls\nexit 0\n' $c > "$N/stubs/$c"; done; chmod 755 "$N"/stubs/*
exec unshare -Urmpf --kill-child --mount-proc="$N/proc" bash -c '
    b=$2/proc/sys/fs/binfmt_misc; mount -t binfmt_misc binfmt "$b"
    printf "%s" ":arm:M::\x7fELF\x01\x01\x01\x00\x00\x00\x00\x00\x00\x00\x00\x00\x02\x00\x28\x00:\xff\xff\xff\xff\xff\xff\xff\x00\xff\xff\xff\xff\xff\xff\xff\xff\xfe\xff\xff\xff:$1:F" > "$b/register"
    for d in null random urandom; do touch "$2/dev/$d"; mount --bind /dev/$d "$2/dev/$d"; done   # openssl makes keys
    mount --rbind "$2" "$2"     # the root must be a mount point: installers read the free space with df
    PATH=/stubs:/bin:/sbin:/usr/bin:/usr/sbin exec chroot "$2" /bin/sh -c "$3"' _ "$(command -v qemu-arm-static)" "$N" "$2"
