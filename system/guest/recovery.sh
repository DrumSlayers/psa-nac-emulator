#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# The stock script would reboot or reset things. Only restart a failed HMI application, at most
# three times each.
echo "recovery requested: $*" > /dev/kmsg
unit=${1%%:*}
case $unit in
    ovip-sys-hmi-*|ovip-sys-veh-*)
        n=$(cat /run/recovery.$unit 2>/dev/null || echo 0)
        if [ $n -lt 3 ]; then
            echo $((n + 1)) > /run/recovery.$unit
            systemctl reset-failed $unit.service
            systemctl start --no-block $unit.service
        fi ;;
esac
