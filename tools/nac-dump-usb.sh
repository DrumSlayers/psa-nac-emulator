#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# nac-dump-usb.sh: backup of the NAC on a FAT32 USB stick plugged in the car, driven over SSH.
#
#   nac-dump-usb.sh root@IP          system and settings, without the GPS maps (~8 GB)
#   nac-dump-usb.sh root@IP maps     the same + the maps partition (~33 GB: a 64 GB stick)
#
# Two kinds of NAC are known, and the script finds out by itself which one it runs on: the older one has a NAND
# (mtd0-2) next to its eMMC, the newer one has everything on the eMMC, in eight partitions.
# The NAC's storage is only read. The stick, which the NAC mounts read-only, is switched to read-write
# for the time of the dump, then back to read-only.
# The dump runs on the NAC: a Wi-Fi cut does not stop it. Running the same command again resumes the
# follow-up, or the dump at the missing piece. Result: folder nac-dump/ of the stick.
# Never "dd skip=": the NAC's busybox has no large file support. Beyond 2 GiB it reads everything again
# from the start, beyond 4 GiB it copies other data without any error (and the MD5 matches). Each device
# is opened once and read in sequence.
#   check: md5sum -c MD5SUMS     image: cat mtd2.part* > mtd2.img
set -u -o pipefail
USAGE='usage: nac-dump-usb.sh root@IP [maps]'
NAC=${1:?$USAGE}
MAPS=${2:-}
[ -z "$MAPS" ] || [ "$MAPS" = maps ] || { echo "$USAGE" >&2; exit 1; }
SSH=(ssh -o ConnectTimeout=10 -o ServerAliveInterval=5 -o ServerAliveCountMax=3
     -o StrictHostKeyChecking=accept-new
     -o ControlMaster=auto -o "ControlPath=${XDG_RUNTIME_DIR:-/tmp}/nac-ssh-%C" -o ControlPersist=120 "$NAC")

# Run by the sh of the NAC (busybox 1.21: no split, no stat).
read -r -d '' DUMP <<'EOF'
DEV=$1 M=$2 MAPS=${3:-}
E=/tmp/nac-dump-usb.state
MIB=1048576 PART=256
ERR='mmc1[: ].*(error|timeout|fail)|mmcblk1.*error|I/O error|uncorrectable|FAT-fs.*error'
cd "$M/nac-dump" || exit 1
touch MD5SUMS
N='nice -n 19'; which ionice >/dev/null 2>&1 && N="$N ionice -c3"

say() { echo "$(date +%T) $*" >> log.txt; echo "$*" > $E; }
finish() {
    say "$*"; cd /; sync
    mount -o remount,ro,nodev,nosuid,noexec "$DEV" "$M" || echo "$* (the stick is still read-write: wait 10 s before removing it)" > $E
    exit
}
size() { ls -ln "$1" 2>/dev/null | awk '{print $5}'; }
bytes() {
    case $1 in
        mtd*) cat /sys/class/mtd/$1/size ;;
        *) s=$(cat /sys/class/block/$1/size) && awk "BEGIN{printf \"%.0f\", $s*512}" ;;
    esac
}
check() {    # storage errors that appeared since time $1
    e=$(dmesg | awk -v t="$1" -F'[][]' '$2+0 >= t+0' | grep -iE "$ERR" | tail -3)
    [ -z "$e" ] || { echo "$e" >> log.txt; finish "FAILED storage error during $2: $e"; }
}

archive() {
    grep -q '  system.tar$' MD5SUMS && return
    say "system.tar: files of the system and settings"
    read -r t0 _ < /proc/uptime
    l=
    for d in /bin /boot /etc /home /lib /root /sbin /usr /var /Data/mnt-wt /opt/* /opt/oip/* /tmp/nacu06-usb.log; do
        case $d in /opt/oip | /opt/oip/speech) continue ;; esac    # speech = mmcblk1p2, already in the image
        [ -e "$d" ] && l="$l ${d#/}"
    done
    m=$($N tar -cf - -C / $l 2>/dev/null | tee system.tar | md5sum)
    sync; check "$t0" system.tar
    # A finished archive ends with 1024 zero bytes; tar also reports files changed on the way.
    if [ "$(tail -c 1024 system.tar | tr -d '\000' | wc -c)" = 0 ] && [ "$(size system.tar)" -gt 1024 ]; then
        echo "${m%% *}  system.tar" >> MD5SUMS
    else missing="$missing system.tar"; fi
}

image() {    # device, optional limit in MiB
    total=$(bytes $1); name=$1
    [ "${total:-0}" != 0 ] || { missing="$missing $1"; return; }    # not -gt: limited to 2^31 on the NAC
    [ -z "${2:-}" ] || { total=$(($2 * MIB)); name=$1-$2M; }
    n=$(((total / MIB + PART - 1) / PART)); i=0
    got=    # MiB already read on descriptor 3; empty: not opened yet
    while [ $i -lt $n ]; do
        f=$(printf '%s.part%04d' $name $i)
        c=$((total / MIB - i * PART)); [ $c -le $PART ] || c=$PART
        if ! { grep -q "  $f\$" MD5SUMS && [ "$(size $f)" = $((c * MIB)) ]; }; then
            [ -n "$got" ] || { exec 3< /dev/$1; got=0; }
            read -r t0 _ < /proc/uptime
            a=$((i * PART - got))    # pieces already done: read and thrown away, never seeking
            if [ $a != 0 ]; then
                say "$name: reading up to piece $((i + 1))/$n"
                r=$($N dd bs=$MIB count=$a of=/dev/null <&3 2>&1)
                # a short read would shift what follows: the count must be exact
                echo "$r" | grep -q "^$a+0 records in\$" ||    # the NAC's grep ignores -x without -F
                    { echo "short read: $r" >> log.txt; check "$t0" $f; missing="$missing $name"; break; }
            fi
            say "$name: piece $((i + 1))/$n"
            m=$($N dd bs=$MIB count=$c <&3 2>/dev/null | tee $f | md5sum)
            sync; check "$t0" $f
            [ "$(size $f)" = $((c * MIB)) ] || { rm -f $f; missing="$missing $name"; break; }
            got=$((i * PART + c))
            grep -v "  $f\$" MD5SUMS > MD5SUMS.tmp; echo "${m%% *}  $f" >> MD5SUMS.tmp; mv MD5SUMS.tmp MD5SUMS
        fi
        i=$((i + 1))
    done
    exec 3<&-
}

missing=
# The maps are on p4 when there is a NAND, but on p8 when there is none: p4 then holds settings.
if [ -e /sys/class/mtd/mtd0 ]; then
    say "storage: NAND and eMMC"
    LIST="mmcblk1boot0 mmcblk1boot1 mtd0 mtd1 mtd2 mmcblk1p1 mmcblk1p3 mmcblk1p2${MAPS:+ mmcblk1p4}"
elif [ -e /sys/class/block/mmcblk1p8 ]; then
    say "storage: eMMC only"
    LIST="mmcblk1boot0 mmcblk1boot1"
    for p in 1 2 3 4 5 6 7${MAPS:+ 8}; do LIST="$LIST mmcblk1p$p"; done
else finish "FAILED unknown storage: neither mtd0 nor mmcblk1p8 on this NAC"; fi
needed=1200    # MiB, archive and partition table included
for d in $LIST; do b=$(bytes $d); needed=$((needed + ${b:-0} / MIB)); done    # empty: image() reports it missing
free=$(df -k "$M" | tail -1 | awk '{print int($(NF-2)/1024)}'); have=$(du -sk . | awk '{print int($1/1024)}')
[ $((free + have)) -ge $needed ] || finish "FAILED stick too small: $needed MiB needed, $((free + have)) available"

[ -s report.txt ] || { cat /proc/version /proc/partitions /proc/mtd; mount; df -k; ps; } > report.txt 2>&1
archive
image mmcblk1 16
for d in $LIST; do image $d; done
sync
say "reading the stick back to check it"
bad=$($N md5sum -c MD5SUMS 2>/dev/null | grep -v ': OK$')
if [ -n "$bad" ]; then    # dropped from the checksums, so copied again at the next run
    for f in $(echo "$bad" | cut -d: -f1); do grep -v "  $f\$" MD5SUMS > MD5SUMS.tmp; mv MD5SUMS.tmp MD5SUMS; done
    finish "FAILED read-back differs, run the same command again:" $bad
fi
[ -z "$missing" ] || finish "FAILED incomplete, missing:$missing"
finish "DONE $(grep -c . MD5SUMS) files copied and read back, the stick can be removed"
EOF

stick=$("${SSH[@]}" 'sh -s' <<'EOF'
p=$(cat /tmp/nac-dump-usb.pid 2>/dev/null) && kill -0 "$p" 2>/dev/null && { echo running; exit; }
ls /media >/dev/null 2>&1
set -- $(mount | awk '$1 ~ /^\/dev\/sd[a-z]/ && $5 == "vfat" {print $1, $3}')
[ $# = 2 ] || { echo "!! exactly one FAT32 stick must be plugged in, the NAC sees $(($# / 2))" >&2; exit 1; }
mount -o remount,rw,nodev,nosuid,noexec "$1" "$2" && mkdir -p "$2/nac-dump" && touch "$2/nac-dump/log.txt" ||
    { echo "!! cannot switch stick $1 to read-write" >&2; exit 1; }
echo "$1 $2"
EOF
) || exit 1

if [ "$stick" = running ]; then
    echo "== a dump is already running, following it"
else
    read -r dev point <<<"$stick"
    echo "== stick $dev ($point)"
    printf '%s\n' "$DUMP" | "${SSH[@]}" "cat > '$point/nac-dump/dump.sh' && echo preparing > /tmp/nac-dump-usb.state &&
        { nohup sh '$point/nac-dump/dump.sh' '$dev' '$point' $MAPS </dev/null >/dev/null 2>&1 & echo \$! > /tmp/nac-dump-usb.pid; }" ||
        { echo "!! could not start" >&2; exit 1; }
fi

before=
while :; do
    state=$("${SSH[@]}" 'v=0; kill -0 $(cat /tmp/nac-dump-usb.pid) 2>/dev/null && v=1; cat /tmp/nac-dump-usb.state; echo $v')
    if [ $? = 255 ]; then state="SSH link cut: the dump goes on on the NAC, trying again"$'\n'1; fi
    alive=${state##*$'\n'} state=${state%$'\n'*}
    [ "$state" = "$before" ] || echo "$(date +%T) $state"
    before=$state
    if [ "$alive" = 0 ]; then
        case $state in
            DONE*) exit 0 ;;
            FAILED*) exit 1 ;;
            *) echo "!! the dump stopped without a result (stick removed?): run the same command again" >&2; exit 1 ;;
        esac
    fi
    sleep "${STEP:-10}"
done
