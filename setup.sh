#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Builds what the emulator runs on from a dump of your own NAC. The dump is checked, then only read.
#
#   setup.sh DUMP                 system, data partition, vehicle coding, compilers, factory screens
#   setup.sh --mods [FEATURE]...  data/rootfs-mods: a copy of the system with nac_unchained installed in it by
#                                 its own installer, then each FEATURE (a folder in nac_unchained's format)
#   setup.sh --check              only checks this PC: kernel, bubblewrap, user namespaces, tools, Python modules
#
# Run it again after an interruption: finished steps are kept. Redo a step: delete what it made, run again.
# For --mods: NACU_REF (commit or tag of nac_unchained, default 1.6), NACU_FEATURES (numbers given to its
# installer, default "01 02 03 05 06 07 10"), NACU_THEN (shell command run in the NAC, in the folder of the
# packages, after the installers), NAC_FEATURES (folder holding 51_Settings_App, for its page in hmi/), NACU_BASE
# (answer to feature 06's question about the car's cluster; its numbers are not those of the same cars in 1.6 and in
# 2.0. Default, none: the settings of the dump stay, else the installer's own).
# Guides: README.md, docs/DUMP.md, docs/MODDING.md
set -euo pipefail
E=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
D=$E/data
# bus addresses and sandboxes are built from this path; /tmp is replaced by a private one in the sandboxes
case $E in *[[:space:]]* | /tmp/*) echo "setup.sh: put the emulator in a path without spaces, outside /tmp" >&2; exit 1 ;; esac
NACU_URL=https://github.com/Omelnyk55/nac_unchained.git
NACU_REF=${NACU_REF:-df0ece61885b1922ed601d2cccdfe0b84ba8c7e10af9a10cda641c95480160c3}    # v1.6
NACU_FEATURES=${NACU_FEATURES:-01 02 03 05 06 07 10}    # not 08: its installer checks a screen of the data partition

say() { printf '\n== %s\n' "$*"; }
die() { echo "setup.sh: $*" >&2; exit 1; }

tools() {
    local missing=() later=() c
    for c in uv git rsync bsdtar bwrap gcc make debugfs dbus-daemon dbus-send setpriv nsenter unshare qemu-arm-static; do
        command -v "$c" > /dev/null || missing+=("$c")
    done
    for c in dbus PySide6; do /usr/bin/python3 -c "import $c" 2> /dev/null || missing+=("python:$c"); done
    [ -e /usr/include/wayland-server.h ] || missing+=(wayland-server.h)
    for c in qemu-system-arm dtc mke2fs depmod clang ld.lld ffmpeg adb; do
        command -v "$c" > /dev/null || later+=("$c")
    done
    /usr/bin/python3 -c "import gi" 2> /dev/null || later+=(python:gi)
    [ ${#later[@]} = 0 ] || echo "not needed now, missing for system/, android-auto/ or some tools: ${later[*]}"
    [ ${#missing[@]} = 0 ] || die "missing: ${missing[*]} (packages: docs/REQUIREMENTS.md)"
}

# version $1 is $2 or later
atleast() { [ "$(printf '%s\n%s\n' "$2" "$1" | sort -V | head -n 1)" = "$2" ]; }

# the limits of docs/REQUIREMENTS.md, "Check your PC": one line each, ok or missing with what to do
pc() {
    local bad=0 k b v m
    k=$(uname -r); k=${k%%[-+_]*}
    if atleast "$k" 6.7; then echo "ok       Linux $k"
    else echo "missing  Linux 6.7 or later (this one: $k): install a newer kernel"; bad=1; fi
    b=$(command -v bwrap || true)
    if [ -z "$b" ]; then echo "missing  bwrap: install bubblewrap 0.10 or later"; bad=1
    else
        v=$(bwrap --version | awk '{ print $NF }')
        if ! atleast "$v" 0.10; then echo "missing  bubblewrap 0.10 or later (this one: $v): install a newer one"; bad=1
        elif [ -u "$b" ]; then echo "missing  a bubblewrap that is not setuid ($b is): install one without the setuid bit"; bad=1
        else echo "ok       bubblewrap $v, not setuid"; fi
    fi
    if unshare -Ur true 2> /dev/null; then echo "ok       unprivileged user namespaces"
    else echo "missing  unprivileged user namespaces (unshare -Ur true failed): allow them for your user"; bad=1; fi
    for m in PySide6 dbus PIL; do
        if /usr/bin/python3 -c "import $m" 2> /dev/null; then echo "ok       python: $m"
        else echo "missing  python: $m for /usr/bin/python3: install it from your distribution's packages"; bad=1; fi
    done
    return $bad
}

# step PATH FUNCTION: runs FUNCTION only if PATH is missing; it works in $T, renamed once it succeeded
step() {
    local goal=$E/$1
    [ ! -e "$goal" ] || return 0
    say "$1"
    T=$goal.partial
    [ ! -e "$T" ] || { chmod -R u+rwX "$T"; rm -rf "$T"; }
    mkdir -p "$(dirname "$goal")"
    $2
    mv "$T" "$goal"
}

dump() {
    local f coding=mtd0.part0000
    # a NAC without NAND (its system is on mmcblk1p6) keeps the coding in mmcblk1boot0
    [ -f "$DUMP/$coding" ] || [ ! -f "$DUMP/mmcblk1p6.part0000" ] || coding=mmcblk1boot0.part0000
    for f in MD5SUMS system.tar mmcblk1p1.part0000 mmcblk1p2.part0000 $coding; do
        [ -f "$DUMP/$f" ] || die "not a NAC dump, $f is missing in $DUMP. setup needs MD5SUMS, system.tar, mmcblk1p1.part0000, mmcblk1p2.part0000 and $coding, under these names and with these names in MD5SUMS (docs/DUMP.md)"
    done
    [ -f "$DUMP/mmcblk1p3.part0000" ] || echo "mmcblk1p3 is not in the dump: everything but system/ will work"
    [ $coding = mtd0.part0000 ] || echo "a NAC without NAND: system/ does not support it yet"
    if [ "$(readlink "$D/dump" 2> /dev/null)" != "$DUMP" ]; then
        say "checking the dump (a few minutes)"
        (cd "$DUMP" && md5sum -c --quiet MD5SUMS) ||
            die "the dump does not match its MD5SUMS (lines above): a file is damaged, missing, or was renamed without its line in MD5SUMS. Copy it again from the stick, or correct the name; nothing was built"
        ln -sfn "$DUMP" "$D/dump"
    fi
}

# a Python environment keeps its path: it is created in place
zig() { rm -rf "$D/venv-zig"; uv venv -q "$D/venv-zig"; VIRTUAL_ENV=$D/venv-zig uv pip install -q ziglang==0.17.1; : > "$T"; }
ui() {
    rm -rf "$D/venv-ui"; uv venv -q --system-site-packages --python /usr/bin/python3 "$D/venv-ui"
    VIRTUAL_ENV=$D/venv-ui uv pip install -q av==19.1.0; : > "$T"
}
rootfs() {      # some folders of the NAC are not readable by their owner
    mkdir -p "$T"; tar -xf "$DUMP/system.tar" -C "$T" --no-same-owner
    chmod -R u+rwX "$T"; mkdir -p "$T"/{dev,proc,run,tmp}
}
partition2() { cat "$DUMP"/mmcblk1p2.part* > "$T"; }
coding() { /usr/bin/python3 "$E/cluster-media/erg/extract.py" "$DUMP" "$T"; }
screens() {
    make -s -C "$E/cluster-media" erg tools
    make -s -C "$E/system"
    /usr/bin/python3 "$E/hmi/src/sysroot.py" sysroot p2 tools
    : > "$T"
}

upstream() {
    git clone -q "$NACU_URL" "$T"
    git -C "$T" -c advice.detachedHead=false checkout -q "$NACU_REF"
}
rootfs_mods() {
    local p=$T/var/temp/NAC_UNCHAINED numbers=$NACU_FEATURES f
    cp -a --reflink=auto "$D/rootfs" "$T"
    rm -rf "$p"; mkdir -p "$p"
    cp -r "$D"/nac_unchained/{_framework,install-all.sh,uninstall-all.sh} "$D"/nac_unchained/[0-9][0-9]_* "$p/"
    for f in "${FEATURES[@]}"; do
        rsync -a --exclude src "$f" "$p/"
        numbers+=" $(basename "$f" | cut -c1-2)"
    done
    "$E/tools/nac-shell.sh" "$T" "cd /var/temp/NAC_UNCHAINED &&
        printf 'y\n%s\n' '${NACU_BASE:-}' | NACU_ASK_FEATURES=1 sh install-all.sh $numbers &&
        { ${NACU_THEN:-:}; } &&
        { [ ! -e /opt/nac-unchained/boot-apply.sh ] || sh /opt/nac-unchained/boot-apply.sh; }" \
        > "$D/rootfs-mods.log" 2>&1 || die "installation in data/rootfs-mods failed: see data/rootfs-mods.log"
    ! grep "not one of the answers" "$D/rootfs-mods.log" >&2 || die "NACU_BASE: see the question in data/rootfs-mods.log"
}

case ${1:-} in
    --check)
        status=0
        pc || status=1
        tools
        [ $status = 0 ] || die "missing: see the lines above (docs/REQUIREMENTS.md)"
        echo "nothing missing for setup, cockpit, hmi and car"
        exit ;;
    --mods)
        shift
        FEATURES=()
        for f in "$@"; do
            [[ $(basename "$f") =~ ^[0-9][0-9]_ ]] && [ -e "$f/install.sh" ] || die "not a feature folder (NN_Name/install.sh): $f"
            FEATURES+=("$(realpath "$f")")
        done
        [ -d "$D/rootfs" ] || die "data/rootfs is missing: run setup.sh DUMP first"
        [ ${#FEATURES[@]} = 0 ] || [ ! -e "$D/rootfs-mods" ] || die "data/rootfs-mods exists: delete it to build it again with your features"
        tools
        step data/nac_unchained upstream
        step data/rootfs-mods rootfs_mods
        if [ -d "${NAC_FEATURES:-$E/features}/51_Settings_App" ] && [ -e "$E/hmi/build/.done" ] && [ ! -e "$E/hmi/build/nac" ]; then
            say "hmi/build/nac"
            /usr/bin/python3 "$E/hmi/src/sysroot.py" nac
        fi
        say "ready: data/rootfs-mods (installer's output: data/rootfs-mods.log)"
        exit ;;
    '' | -*) sed -n '3,16p' "$0"; exit 2 ;;
esac

DUMP=$(realpath "$1")
tools
mkdir -p "$D"
dump
free=$(df -Pk "$D" | awk 'NR == 2 { print int($4 / 1048576) }')
[ -e "$E/hmi/build/.done" ] || [ "$free" -ge 9 ] || echo "only $free GB free here: a full setup takes about 8 GB"
step data/venv-zig/.ziglang-0.17.1 zig
step data/venv-ui/.av-19.1.0 ui
step data/rootfs rootfs
step data/p2.img partition2
step cluster-media/erg/images coding
step hmi/build/.done screens
say "ready: ./nac-emu cockpit --no-phone        (nac_unchained and Android Auto: ./setup.sh --mods, docs/ANDROID-AUTO.md)"
