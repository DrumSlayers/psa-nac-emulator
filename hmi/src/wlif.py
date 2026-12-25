#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Print the wayland protocols compiled into ARM libraries (their exported *_interface tables).
usage: wlif.py LIB..."""
import struct, sys


def elf(path):
    d = open(path, "rb").read()
    shoff, = struct.unpack_from("<I", d, 32)
    esize, n, _ = struct.unpack_from("<HHH", d, 46)
    secs = [struct.unpack_from("<10I", d, shoff + i * esize) for i in range(n)]
    loads = [(s[3], s[4], s[5]) for s in secs if s[3] and s[1] != 8]
    syms, relocs = {}, {}
    for s in secs:
        if s[1] == 11:  # dynsym
            st = secs[s[6]]
            names = d[st[4]:st[4] + st[5]]
            table = []
            for o in range(s[4], s[4] + s[5], 16):
                nm, val, size, info, _, shndx = struct.unpack_from("<IIIBBH", d, o)
                name = names[nm:names.index(b"\0", nm)].decode()
                table.append((name, val, shndx))
                if shndx and name.endswith("_interface"):
                    syms[name] = val
    for s in secs:
        if s[1] == 9:  # rel
            for o in range(s[4], s[4] + s[5], 8):
                off, info = struct.unpack_from("<II", d, o)
                sym, typ = info >> 8, info & 255
                if typ == 2 and sym:  # R_ARM_ABS32
                    relocs[off] = table[sym]

    def at(addr):
        for va, off, size in loads:
            if va <= addr < va + size:
                return off + addr - va
        return None

    def word(addr):
        o = at(addr)
        return struct.unpack_from("<I", d, o)[0] if o is not None else 0

    def string(addr):
        o = at(addr)
        return d[o:d.index(b"\0", o)].decode()

    def ptr(addr):
        """value of a relocated pointer: ('sym', name) or address"""
        if addr in relocs:
            name, val, shndx = relocs[addr]
            if not shndx:
                return name
            return val + word(addr) if not name else name if name.endswith("_interface") else val
        return word(addr)

    byaddr = {v: k for k, v in syms.items()}
    for name, a in sorted(syms.items(), key=lambda x: x[1]):
        iname = string(ptr(a))
        print(f"interface {iname} v{word(a + 4)}")
        for kind, c, p in (("request", word(a + 8), ptr(a + 12)), ("event", word(a + 16), ptr(a + 20))):
            for i in range(c):
                m = p + i * 12
                sig = string(ptr(m + 4))
                types = ptr(m + 8)
                nargs = sum(ch in "iufsonah" for ch in sig)
                tn = []
                for j in range(nargs):
                    t = ptr(types + 4 * j)
                    if isinstance(t, int):
                        t = byaddr.get(t) or (string(ptr(t)) + "_interface" if t else "-")
                    tn.append(t.removesuffix("_interface"))
                print(f"  {kind} {i} {string(ptr(m))} {sig} {' '.join(tn)}")


for p in sys.argv[1:]:
    print("##", p.rsplit("/", 1)[-1])
    elf(p)
