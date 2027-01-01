#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# The QEMU command line of the virtual NAC. usage: vm.sh RUNDIR [extra qemu args...]
here=$(cd "$(dirname "$0")" && pwd)
run=$1; shift
mkdir -p "$run/out"
p2=${NAC_P2:-$here/../data/p2.img}
root=$here/img/$(basename "$(realpath "${NAC_ROOTFS:-$here/../data/rootfs}")").img
guest=$run/guest; [ -d "$guest" ] || guest=$here/guest       # virtual-nac.sh gives each run its own copy
# --gpu: the port of the guest's relay to gpu.py
[ ! -e "$guest/gpu" ] || set -- -chardev "socket,id=gpu,path=$run/gpu-link.sock,server=on,wait=off" \
    -device virtserialport,chardev=gpu,name=nac.gpu "$@"
# --net: a network card that reaches nothing outside. NAC_NET_PORTS: TCP ports of the PC (127.0.0.1) that lead to
# the NAC, as PORT or PC_PORT:NAC_PORT; early-init gives the NAC the address of the car's Wi-Fi hotspot
nic="-nic none"
if [ -e "$guest/net" ]; then
    nic="-nic user,model=virtio-net-pci,restrict=on,net=172.31.254.0/24,host=172.31.254.2,dhcpstart=172.31.254.15"
    for port in ${NAC_NET_PORTS:-5288}; do nic="$nic,hostfwd=tcp:127.0.0.1:${port%%:*}-172.31.254.1:${port##*:}"; done
fi
# NAC_SNAPSHOT=off keeps the guest's writes in the images (only with your own copy of this directory)
drive() { echo "-drive if=none,id=$1,file=$2,format=raw,snapshot=${NAC_SNAPSHOT:-on} -device virtio-blk-pci,drive=$1,serial=$1"; }
# the persistence of the car: in a NAND, or on a NAC without NAND in mmcblk1boot0 (src/initrd-init.sh reads nac.nand)
if [ -e "$here/img/boot0.img" ]; then
    persistence=$(drive boot0 "$here/img/boot0.img") nand=nac.nand=0
else
    persistence=$(drive nba "$here/img/nba.img") nand=
fi
exec nice -n 10 qemu-system-arm -M virt,highmem=off -cpu cortex-a15 -smp "${NAC_SMP:-8}" -m "${NAC_MEM:-2048}" -accel tcg,thread=multi $nic -no-reboot \
    -kernel "$here/img/vmlinuz" -initrd "$here/img/initrd.gz" -dtb "$here/img/nac.dtb" \
    -append "console=ttyAMA0 loglevel=5 panic=5 net.ifnames=0 fbcon=map:9 vt.global_cursor_default=0 video=Virtual-1:1920x720 $nand ${NAC_APPEND:-}" \
    $(drive root "$root") $(drive emmc1 "$here/img/p1.img") $(drive emmc2 "$p2") $(drive emmc3 "$here/img/p3.img") $persistence \
    -fsdev local,id=qemu,path="$guest",security_model=none,readonly=on -device virtio-9p-pci,fsdev=qemu,mount_tag=qemu \
    -fsdev local,id=out,path="$run/out",security_model=none -device virtio-9p-pci,fsdev=out,mount_tag=out \
    -device virtio-gpu-pci,xres=1920,yres=720 -device virtio-tablet-pci -device virtio-keyboard-pci \
    -device virtio-serial-pci \
    -chardev socket,id=sh,path="$run/sh.sock",server=on,wait=off -device virtconsole,chardev=sh \
    -chardev socket,id=vuc,path="$run/vuc-link.sock",server=on,wait=off -device virtserialport,chardev=vuc,name=nac.vuc \
    -qmp unix:"$run/qmp.sock",server=on,wait=off -serial file:"$run/serial.log" -monitor none -vnc unix:"$run/vnc.sock" \
    -qmp unix:"$run/qmp-ready.sock",server=on,wait=off "$@"
