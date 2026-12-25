#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# "Climate daemon" for bench.py --climd: the real SensorFramework, the simulated car (../car) and the real
# nacu50-climd. All of it lives under the service's /tmp, so that the socket is seen there through a relative link.
sock=$1; tmp=$(dirname "$sock"); run=$tmp/climate
rm -f "$sock"
( for _ in $(seq 300); do [ -S "$run/climate.sock" ] && ln -sfn climate/climate.sock "$sock" && exit; sleep 0.1; done ) &
exec "$(dirname "$0")/../car/virtual-sf.sh" "$tmp/climate.link" --run-dir "$run"
