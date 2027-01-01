#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Does what the hardware independent half of the stock /usr/bin/early-init.sh (with early-init-sub1.sh
# and early-init-storage.sh, firmware 44.07.33.32) does on the car; written for this emulator.
echo "early-init-qemu: start"
mkdir -p /run/dbus /run/audio /tmp/volatile
ln -sfn /tmp/volatile /run/volatile
chown audmgr:audmgr /run/audio 2>/dev/null; chmod 02775 /run/audio
hostname nac
mkdir -p /tmp/out && mount -t 9p -o trans=virtio,version=9p2000.L,msize=262144 out /tmp/out

mount -o ro,noatime,nodiratime -t ext4 /dev/mmcblk1p2 /mnt/mmc_ovip && touch /run/emmc_available /run/emmc_mounted_ro
mount -o rw,noatime,nodiratime -t ext4 /dev/mmcblk1p3 /mnt/mmc_ovip_rw && touch /run/emmc_mounted_rw
touch /run/nand_mounted_rw /run/data_mnt_wt_mounted /tmp/block-panel-caching

# a NAC without NAND: its persistence library looks for /dev/emmc, then reads /dev/emmcboot0 and /dev/emmcp1. In the
# car udev and iio-starter.service make these links; that unit also changes files of sysfs that only a real eMMC has,
# and failed on them
if [ -e /dev/mmcblk1boot0 ]; then
    ln -s mmcblk1p1 /dev/mmcblk1                # the whole eMMC is not there: it only has to open
    ln -s mmcblk1 /dev/emmc
    ln -s mmcblk1p1 /dev/emmcp1
    ln -s mmcblk1boot0 /dev/emmcboot0
    echo 1 > /run/emmcboot0.force_ro            # written before each write to the boot partition, see src/vucshim.c
    mkdir -p /run/systemd/system/iio-starter.service.d
    printf '[Service]\nExecStartPre=\n' > /run/systemd/system/iio-starter.service.d/qemu.conf
fi

# vehicle microcontroller: vucd (car.py on the host answers), the device nodes some programs
# check before opening them, and /dev/gyro, which SensorFramework's unit waits for
: > /run/pcl-erg-daemons          # libpclerg.so: the persistence daemons run here, writes go to them
printf 1 > /run/vuc.sync_state
/qemu/bin/vucd
# --light: the log daemon keeps no copy of every message in /tmp/dltoffline (the messages are still there to read
# live: dlt-receive -a localhost)
[ ! -e /qemu/light ] || { grep -v "^OfflineTrace" /etc/dlt.conf > /run/dlt.conf && mount --bind /run/dlt.conf /etc/dlt.conf; }
# --net: the card takes the name and the address of the car's Wi-Fi hotspot interface
if [ -e /qemu/net ]; then
    ip link set eth0 name unifi1 && ip addr add 172.31.254.1/24 dev unifi1 && ip link set unifi1 up ||
        echo "early-init-qemu: no network card"
fi
# --gpu: the way to the PC's graphics server, see src/virgld.c
[ ! -e /qemu/gpu ] || /qemu/bin/virgld
# the car's touch devices (the compositor opens them once, when it starts)
/qemu/bin/touchbridge
# (mknod: under the preload a shell redirection to /dev/vuc_NAME is a connection to vucd, and makes no file;
# without the node AudioSystemAdapter looks for /dev/vuc_key2 four times a second for ever)
for d in can sys key key2 pers swl aud dia rad spy canspy engsnd tra rtp test; do mknod /dev/vuc_$d c 1 3; done
# a gyro that never reports (a regular file makes SensorFramework spin)
mkfifo /dev/gyro && setsid sh -c 'exec sleep 2000000000 3<>/dev/gyro' &
# the CPU boost scripts (luc-nsc.sh) poll systemd every 200 ms until this exists, which
# saturates the emulated CPU; boosting has no use here
: > /run/luc_startup_finished

# the VLow persistence daemon needs /dev/vlow, a driver of the car, and never starts: each read of one of its
# keys would wait 12 s for it. This plugin answers "no data" at once; the programs then use the default value
mount --bind /qemu/lib/libvlowstub.so /usr/lib/libssw_vlow_plugin.so.1.0.0

# no watchdog, no reboot: a failing service must not restart the machine
mount --bind /qemu/recovery.sh /usr/bin/recovery
mount --bind /qemu/exceptionh.sh /usr/bin/exceptionh.sh

# engineering menu: its application waits for unfocussed.target, that is for some fifty units of which several never get
# ready here and have 900 s to do so (slow.conf). A drop-in cannot take an After= away: a copy of the unit without it
sem=/etc/systemd/system/ovip-sys-spy-semapplication.service
if [ -e $sem ]; then
    sed '/^After=unfocussed.target/d' $sem > /run/semapplication.service
    mount --bind /run/semapplication.service $sem
fi

# keep the whole journal (bench only). The applications log to DLT:
# guest.py sh 'dlt-receive -a localhost'
mount --bind /qemu/journald.conf /etc/systemd/journald.conf

# root shell for the bench on the virtio console
setsid sh -c 'while :; do sh </dev/hvc0 >/dev/hvc0 2>&1; sleep 1; done' &
# what systemd is starting and waiting for, in RUN/out/services.log
setsid sh /qemu/services-log.sh > /dev/null 2>&1 &

/usr/bin/dbus-daemon --system --address=unix:path=/run/dbus/system_bus_socket --systemd-activation --fork
# as the stock early-init: dbus.service only waits for this file. Without it the unit stays "activating", every
# unit ordered after it waits, and when it times out the lifecycle asks for a restart ("Application Failure")
cp /tmp/system_bus-tmp.pid /tmp/system_bus.pid
[ -x /qemu/start.sh ] && /qemu/start.sh
echo "early-init-qemu: done"
