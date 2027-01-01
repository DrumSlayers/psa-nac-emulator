#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Self-tests that need no phone and no window: the simulated car's answers, the cockpit (frames, relay, plugging
# with a fake bench, cluster, keys), then the factory screens: an application page must come up and the screen must not be blank.
# usage: test.sh [cockpit|hmi]...   (default: both; the factory screens take about a minute)
set -u
E=$(dirname "$(dirname "$(readlink -f "$0")")")
python=$E/data/venv-ui/bin/python
[ -x "$python" ] || { echo "test.sh: $python is missing, run setup.sh" >&2; exit 1; }
failed=
trap 'exit 130' INT         # after the test under way has stopped what it started

cockpit() {
    (cd "$E/car" && /usr/bin/python3 -B vehicle_test.py && /usr/bin/python3 -B vuc_test.py && /usr/bin/python3 -B models_test.py) || return 1
    cd "$E/cockpit" || return 1
    "$python" -B cockpit_test.py && "$python" -B cirocco_test.py && "$python" -B -m pytest -q -p no:cacheprovider keys_test.py
}

hmi() {
    local run pid status=1
    run=$(mktemp -d "${XDG_RUNTIME_DIR:-/tmp}/nac-emu-test.XXXXXX") || return 1
    /usr/bin/python3 "$E/hmi/factory.py" --run-dir "$run" > "$run.log" 2>&1 &
    pid=$!
    # started in the background, factory.py ignores SIGINT: on Ctrl-C (or a stop), stop it here, else its programs stay
    trap 'kill $pid 2> /dev/null; wait $pid 2> /dev/null; exit 130' INT TERM HUP
    for _ in $(seq 300); do         # ready: the programs have finished starting, 120 s after the last at most
        [ -e "$run/ready" ] && break
        kill -0 $pid 2> /dev/null || break
        sleep 1
    done
    if [ -e "$run/ready" ]; then
        /usr/bin/python3 - "$run" <<'PY' && status=0
import struct, sys, time
end = time.monotonic() + 30
while True:
    with open(sys.argv[1] + "/screen/frame", "rb") as f:
        _, w, h, *_ = struct.unpack("<4s5I", f.read(24))
        data = f.read(w * h * 4)
    colours = len(set(data[i:i + 4] for i in range(0, len(data), 4 * 13)))
    if colours >= 8 or time.monotonic() > end:
        break
    time.sleep(1)
print(f"factory screens: ready after {open(sys.argv[1] + '/ready').read().strip()} s, {w}x{h}, {colours} colours sampled")
sys.exit(colours < 8)
PY
    else
        echo "factory screens: not ready after 300 s, see $run.log and $run/log" >&2
    fi
    kill $pid 2> /dev/null; wait $pid 2> /dev/null
    [ $status != 0 ] || rm -rf "$run" "$run.log" "$run.lock"
    return $status
}

for t in ${*:-cockpit hmi}; do
    case $t in cockpit | hmi) ;; *) echo "test.sh: unknown test $t" >&2; exit 2 ;; esac
    echo "== $t"
    ( $t ) || failed="$failed $t"
done
[ -z "$failed" ] || { echo "FAILED:$failed" >&2; exit 1; }
echo "all passed"
