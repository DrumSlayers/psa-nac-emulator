#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# usage: run.sh CMD... : CMD (ARM) under qemu with the car's persistence images (IIO_DIR=images)
here=$(cd "$(dirname "$0")" && pwd)
R=$here/../../data/rootfs
exec env DLT_LOCAL_PRINT_MODE=FORCE_ON qemu-arm-static -L "$R" -cpu cortex-a9 -E LC_ALL=C \
    -E LD_PRELOAD="$here/iio_shim.so" -E IIO_DIR="$here/images" "$@"
