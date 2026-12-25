#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# PID 1 of the virtual NAC after the initramfs: the hardware independent half of the
# stock early-init, the stubs standing for the missing hardware, then the stock systemd.
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t tmpfs -o mode=0755 tmpfs /run
mount -t tmpfs -o size=400M,mode=1777 tmpfs /tmp
mkdir -p /dev/pts /dev/shm
mount -t devpts -o gid=5,mode=620 devpts /dev/pts
mount -t tmpfs -o mode=1777 tmpfs /dev/shm
sh /qemu/early-init-qemu.sh
# /dev/galcore only has to exist (viv-output checks it, wayland.service waits for it)
mknod /dev/galcore c 1 3
# bench drop-ins (kept out of the image). As one archive, made by virtual-nac.sh: files of /qemu open by their
# path, but with the PC's folder on ext4 its directories list as empty here (32-bit programs, 64-bit offsets)
mkdir -p /run/systemd/system
tar -xf /qemu/units.tar -C /run/systemd/system
# emulation is several times slower than the car: long start timeouts and watchdog delays. The
# watchdog is not switched off: dlt-daemon then spins on a timer it never created.
for f in /etc/systemd/system/*.service; do
    d=/run/systemd/system/${f##*/}.d
    mkdir -p $d
    cp /qemu/slow.conf $d/zz-qemu-slow.conf     # after the stock restrict.conf
    if grep -qs '^WatchdogSec' $f $f.d/*; then echo WatchdogSec=1h >> $d/zz-qemu-slow.conf; fi
done
exec /bin/systemd
