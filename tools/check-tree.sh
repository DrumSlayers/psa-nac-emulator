#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Refuses a tree that holds something this repository must never hold: a font, a program or library, an archive,
# a disk image, or any file over 1 MB outside docs/img. Run by the CI and before a release.
# usage: check-tree.sh    (in a clone; looks at the files git tracks)
set -u
cd "$(dirname "$(dirname "$(readlink -f "$0")")")" || exit 1
bad=0
refuse() { echo "check-tree: $1: $2" >&2; bad=1; }
while IFS= read -r -d '' f; do
    [ -f "$f" ] || continue
    case ${f,,} in
        *.ttf | *.otf | *.woff | *.woff2 | *.eot) refuse "$f" "font file" ;;
        *.tar | *.tgz | *.gz | *.xz | *.bz2 | *.zst | *.zip | *.7z | *.rar | *.cpio | *.deb | *.rpm | *.apk) refuse "$f" "archive" ;;
        *.img | *.iso | *.qcow2 | *.ext4 | *.squashfs | *.ubi | *.bin | *.part[0-9]*) refuse "$f" "disk image or binary dump" ;;
        *.so | *.so.* | *.o | *.a | *.ko | *.elf | *.exe | *.dll | *.pyc | *.qm) refuse "$f" "compiled file" ;;
        *.pem | *.key | *.crt | *.cer | *.der | *.p12 | *.pfx) refuse "$f" "key or certificate" ;;
    esac
    case $(head -c 4 "$f" | od -An -tx1 | tr -d ' \n') in
        7f454c46) refuse "$f" "ELF program or library" ;;
        1f8b*) refuse "$f" "gzip data" ;;
        504b0304) refuse "$f" "zip data" ;;
        fd377a58) refuse "$f" "xz data" ;;
        00010000 | 4f54544f | 774f4646 | 774f4632) refuse "$f" "font data" ;;
    esac
    size=$(stat -c %s "$f")
    case $f in docs/img/*) ;; *) [ "$size" -le 1048576 ] || refuse "$f" "$size bytes, over 1 MB outside docs/img" ;; esac
done < <(git ls-files -z)
[ $bad = 0 ] && echo "check-tree: $(git ls-files | wc -l) files, nothing refused"
exit $bad
