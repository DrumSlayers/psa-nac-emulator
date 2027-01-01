#!/bin/busybox sh
# SPDX-License-Identifier: GPL-3.0-or-later
# initramfs of the virtual NAC: load the virtio modules, mount the disks, hand over to /qemu/init.sh
b=/bin/busybox
$b mount -t proc proc /proc
$b mount -t sysfs sys /sys
$b mount -t devtmpfs dev /dev
case " $($b cat /proc/cmdline) " in
    *" nac.nand=0 "*) nand= ;;          # the programs take the NAND as soon as there is a /dev/mtd0
    *) nand=1 ;;
esac
for m in /mod/*.ko; do
    case $m in
        *drm_kms_helper.ko) a=drm_fbdev_overalloc=200 ;;   # the compositor flips between two screens
        # NAND like the car's: 4 KiB pages + 224 bytes spare, 256 KiB blocks, partitions "nba"
        # 24 MiB and "oops" 8 MiB. Only the Hynix ID decoding of Linux yields 224 bytes, and
        # such a spare area needs the BCH code.
        *nandsim.ko)
            [ -n "$nand" ] || continue
            a="id_bytes=0xad,0xd3,0x94,0x15,0x44,0x41 parts=96,32 bch=8" ;;
        *) a= ;;
    esac
    $b insmod "$m" $a || echo "initrd: insmod $m failed"
done
disk() {    # block device with virtio serial $1
    for i in 1 2 3 4 5 6 7 8 9 10; do
        for d in /sys/block/vd*; do
            [ "$($b cat $d/serial)" = "$1" ] && { echo /dev/${d##*/}; return; }
        done
        $b sleep 1
    done
}
$b mount -t ext4 "$(disk root)" /root || { echo "initrd: no root disk"; exec $b sh; }
$b mount -t 9p -o trans=virtio,version=9p2000.L,msize=262144 qemu /root/qemu || echo "initrd: no 9p share"
if [ -n "$nand" ]; then
    # guest only: load the car's mtd0 image into the simulated (RAM) NAND, lost at power off
    $b dd if="$(disk nba)" of=/dev/mtd0 bs=4096 2>/dev/null || echo "initrd: could not fill mtd0"
else
    $b ln -s "$(disk boot0)" /dev/mmcblk1boot0
fi
$b ln -s "$(disk emmc1)" /dev/mmcblk1p1
$b ln -s "$(disk emmc2)" /dev/mmcblk1p2
$b ln -s "$(disk emmc3)" /dev/mmcblk1p3
$b mount --move /dev /root/dev
$b umount /proc /sys
exec $b switch_root /root /qemu/init.sh
