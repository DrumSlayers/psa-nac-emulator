#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# "Climate daemon" for bench.py --climd: the real SensorFramework and the climate daemon, with the cockpit's car.
# virtual-sf.sh starts the bsi.py next to it: it gets a folder where that is relay.py.
sock=$1; tmp=$(dirname "$sock"); run=$tmp/climate
here=$(cd "$(dirname "$0")" && pwd) || exit 1
emu=$(dirname "$here")
chain=$here/run/chain
mkdir -p "$chain" || exit 1
ln -sfn "$emu/car/virtual-sf.sh" "$chain/virtual-sf.sh"
ln -sfn "$here/relay.py" "$chain/bsi.py"
export CLIMD=${CLIMD:-${NAC_FEATURES:-$emu/features}/50_AA_Climate/bin/nacu50-climd}
rm -f "$sock"
( for _ in $(seq 300); do [ -S "$run/climate.sock" ] && ln -sfn climate/climate.sock "$sock" && exit; sleep 0.1; done ) &
exec "$chain/virtual-sf.sh" "$tmp/climate.link" --run-dir "$run"
