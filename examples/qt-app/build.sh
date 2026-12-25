#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Builds the example against the Qt 5.5 libraries of your dump. Qt's headers are not in a NAC: they are
# downloaded from Ubuntu 16.04 armhf (Qt 5.5.1, LGPL), checked, and kept in data/qt55-headers.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
E=$here/../..
R=$E/data/rootfs
H=$E/data/qt55-headers
if [ ! -d "$H" ]; then
    T=$H.partial; rm -rf "$T"; mkdir -p "$T"
    while read -r sum path; do
        curl -fsSL -o "$T/pkg.deb" "http://ports.ubuntu.com/$path"
        echo "$sum  $T/pkg.deb" | sha256sum -c --quiet
        bsdtar -xOf "$T/pkg.deb" 'data.tar*' | bsdtar -xf - -C "$T" './usr/include'
    done <<'LIST'
28f746c958ace466a4e06eaef110f774581c48fba33847d72fe25ce5b434510a pool/main/q/qtbase-opensource-src/qtbase5-dev_5.5.1+dfsg-16ubuntu7.7_armhf.deb
10e7cfa372ff7fc57ca31b4f9866885f35abd03e533b0313c3181dce4dcee6f2 pool/main/q/qtdeclarative-opensource-src/qtdeclarative5-dev_5.5.1-2ubuntu6_armhf.deb
LIST
    rm "$T/pkg.deb"
    # Qt 5.5 asks "is this enum unsigned?" by casting -1 to it, which today's compilers refuse in a constant:
    # ask its underlying type instead
    sed -i -e 's|^// Checks whether a type is unsigned (T must be convertible to unsigned int):$|template <typename T, bool = __is_enum(T)> struct nac_unsigned { enum { value = (T(0) < T(-1)) }; };\ntemplate <typename T> struct nac_unsigned<T, true> { enum { value = (static_cast<__underlying_type(T)>(0) < static_cast<__underlying_type(T)>(-1)) }; };|' \
        -e 's|: integral_constant<bool, (T(0) < T(-1))> {};|: integral_constant<bool, bool(nac_unsigned<T>::value)> {};|' \
        "$T"/usr/include/*/qt5/QtCore/qtypetraits.h
    grep -q nac_unsigned "$T"/usr/include/*/qt5/QtCore/qtypetraits.h
    # OpenGL ES headers, the same for every machine: those of the PC (libglvnd)
    mkdir "$T/gl"; for d in GLES2 GLES3 KHR; do ln -s "/usr/include/$d" "$T/gl/$d"; done
    mv "$T" "$H"
fi
Q=$(echo "$H"/usr/include/*/qt5)
mkdir -p "$here/build"
# the NAC's C++ library is GNU libstdc++: compiled with zig's headers, linked as C so that zig's own (libc++) stays out
Z=(-target arm-linux-gnueabihf.2.18 -mcpu=cortex_a9)
"$E/tools/zig" c++ "${Z[@]}" -std=c++11 -O1 -fPIC -fno-exceptions -fno-rtti -w -DQT_NO_DEBUG \
    -I"$H/gl" -I"$Q" -I"$Q/QtCore" -I"$Q/QtGui" -I"$Q/QtQml" -I"$Q/QtQuick" -c -o "$here/build/main.o" "$here/main.cpp"
"$E/tools/zig" cc "${Z[@]}" -Wl,-z,lazy -Wl,--allow-shlib-undefined -o "$here/build/nac-emu-example" "$here/build/main.o" \
    "$R/usr/lib/libQt5Quick.so.5" "$R/usr/lib/libQt5Qml.so.5" "$R/usr/lib/libQt5Gui.so.5" "$R/usr/lib/libQt5Core.so.5" \
    "$R/lib/libstdc++.so.6"
echo "built: $here/build/nac-emu-example"
