#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Passes frames to the real ARM reader of the NAC, simulated with Unicorn.

Usage: frame_trial.py conn_AndroidAutoProjection.out   (taken from the dump, never in the repository)
The reader thread, CConsumer and CSensor are those of the binary. Only the final call into the
Android Auto library and the system functions are replaced.
"""
import hashlib
import struct
import sys

from elftools.elf.elffile import ELFFile
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM, Uc
from unicorn.arm_const import (UC_ARM_REG_C1_C0_2, UC_ARM_REG_FPEXC, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0,
                               UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP)

import frame

READER = 0x58FD4
CONSUMER_VTABLE = 0xA1D80
SENSOR_ENVIRONMENT = 0x4F6A4
SENSOR_TYPE_ENVIRONMENT = 1 << 10

BINARY_SHA256 = "a9d276efb4e23d63b680bebc998b1aa4aea84f41e57798b1c761599d457d873f"
ZERO, STUBS, HEAP, STACK = 0x10000000, 0x11000000, 0x12000000, 0x20000000
CONSUMER, SENSOR, SENSOR_VT, GAL, GAL_VT = (HEAP + i * 0x20000 for i in range(5))


def run(binary, chunks, sensor_mask=SENSOR_TYPE_ENVIRONMENT):
    """Returns the calls (temperature, pressure, rain) received by the Android Auto library."""
    found = hashlib.sha256(open(binary, "rb").read()).hexdigest()
    if found != BINARY_SHA256:                # the addresses below are those of this one binary
        sys.exit(f"{binary}: SHA-256 {found}, expected {BINARY_SHA256}: another firmware or a patched binary, "
                 "whose addresses are not known")
    elf = ELFFile(open(binary, "rb"))
    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    uc.mem_map(0x8000, 0xD8000)
    for base in (ZERO, STUBS):
        uc.mem_map(base, 0x10000)
    uc.mem_map(HEAP, 0x100000)
    uc.mem_map(STACK, 0x100000)
    for s in elf.iter_segments():
        if s["p_type"] == "PT_LOAD":
            uc.mem_write(s["p_vaddr"], s.data())
    word = lambda a, v: uc.mem_write(a, struct.pack("<I", v))
    peek = lambda a: struct.unpack("<I", uc.mem_read(a, 4))[0]

    symbols, stubs = elf.get_section_by_name(".dynsym"), {}
    for name in (".rel.dyn", ".rel.plt"):
        for r in elf.get_section_by_name(name).iter_relocations():
            sym = symbols.get_symbol(r["r_info_sym"])
            if r["r_info_type"] == 21:                          # GLOB_DAT
                word(r["r_offset"], sym["st_value"] or ZERO)
            elif r["r_info_type"] == 22:                        # JUMP_SLOT
                a = STUBS + 4 * len(stubs)
                stubs[a] = sym.name
                word(r["r_offset"], a)

    end, gal = STUBS + 0xFF00, STUBS + 0xFF10
    word(CONSUMER, CONSUMER_VTABLE)
    word(CONSUMER + 4, SENSOR)
    uc.mem_write(CONSUMER + 8, b"/tmp/AndroidAutoPipe\0")
    uc.mem_write(CONSUMER + 0x20A, b"\1")                       # Android Auto session open
    uc.mem_write(CONSUMER + 0x244, b"\1")                       # first sender not known yet
    word(SENSOR, SENSOR_VT)
    word(SENSOR_VT + 0x28, SENSOR_ENVIRONMENT)
    word(SENSOR + 8, GAL)
    uc.mem_write(SENSOR + 0x14, b"\1")
    word(SENSOR + 0x18, sensor_mask)
    word(GAL, GAL_VT)
    word(GAL_VT + 0x28, gal)

    calls, pending = [], list(chunks)
    reg = uc.reg_read

    def hook(uc, address, size, _):
        r0, r1, r2, r3 = (reg(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3))
        if address == end:
            uc.emu_stop()
            return
        ret = 0
        if address == gal:
            sp = reg(UC_ARM_REG_SP)
            i32 = lambda v: v - (1 << 32) if v >> 31 else v
            args = (r1 & 255, i32(r2), r3 & 255, i32(peek(sp)), peek(sp + 4) & 255, i32(peek(sp + 8)))
            calls.append(tuple(v if has else None for has, v in zip(args[::2], args[1::2])))
        else:
            name = stubs[address]
            if name in ("memcpy", "memmove"):
                uc.mem_write(r0, bytes(uc.mem_read(r1, r2)))
                ret = r0
            elif name == "memset":
                uc.mem_write(r0, bytes([r1 & 255]) * r2)
                ret = r0
            elif name in ("memcmp", "strncmp"):
                a, b = bytes(uc.mem_read(r0, r2)), bytes(uc.mem_read(r1, r2))
                if name == "strncmp":
                    a, b = a.split(b"\0")[0], b.split(b"\0")[0]
                ret = (a > b) - (a < b) & 0xFFFFFFFF
            elif name == "open":
                ret = 3
            elif name == "read":
                if not pending:
                    uc.emu_stop()
                    return
                data = pending.pop(0)
                assert len(data) <= r2
                uc.mem_write(r1, data)
                ret = len(data)
            elif name not in ("access", "prctl", "sem_post", "close", "usleep", "sleep"):
                raise RuntimeError("unexpected system function: " + name)
        uc.reg_write(UC_ARM_REG_R0, ret)
        uc.reg_write(UC_ARM_REG_PC, reg(UC_ARM_REG_LR))

    errors = []

    def guarded(*a):
        try:
            hook(*a)
        except Exception as e:                                  # Unicorn swallows the exceptions of hooks
            errors.append(e)
            uc.emu_stop()

    uc.hook_add(UC_HOOK_CODE, guarded, begin=STUBS, end=STUBS + 0xFFFF)
    uc.reg_write(UC_ARM_REG_C1_C0_2, reg(UC_ARM_REG_C1_C0_2) | 0xF << 20)
    uc.reg_write(UC_ARM_REG_FPEXC, 1 << 30)
    uc.reg_write(UC_ARM_REG_SP, STACK + 0xF0000)
    uc.reg_write(UC_ARM_REG_LR, end)
    uc.reg_write(UC_ARM_REG_R0, CONSUMER)
    uc.emu_start(READER, 0xFFFFFFFF, count=20_000_000)
    if errors:
        raise errors[0]
    assert not pending, "the reader did not read everything"
    return calls


def main():
    env = lambda c, n=1, p=None, **k: frame.frame(frame.ENVIRONMENT, frame.environment(c, p), n, **k)
    good = env(21.5)
    bad_sum = good[:-1] + bytes([good[-1] ^ 1])
    cases = [
        ("21.5 °C", [good], [(21500, None, None)]),
        ("-7.5 °C", [env(-7.5)], [(-7500, None, None)]),
        ("temperature and pressure", [env(3, p=101.3)], [(3000, 101300, None)]),
        ("no temperature", [env(None)], [(None, None, None)]),
        ("two frames stuck together", [env(1) + env(2, 2)], [(1000, None, None), (2000, None, None)]),
        ("frame split over two reads", [good[:50], good[50:]], [(21500, None, None)]),
        ("stray bytes before", [b"\0\x55\0" + good], [(21500, None, None)]),
        ("stray AA stuck before: frame lost", [b"\xaa" + good, env(4, 2)], [(4000, None, None)]),
        ("sequence number skipped", [env(1, 1) + env(2, 9)], [(1000, None, None), (2000, None, None)]),
        ("different sender afterwards", [env(1, 1) + env(2, 2, sender=b"other")],
         [(1000, None, None), (2000, None, None)]),
        ("bad checksum", [bad_sum], []),
        ("bad checksum then a good frame", [bad_sum + env(4, 2)], [(4000, None, None)]),
        ("content too short", [frame.frame(frame.ENVIRONMENT, bytes(68), 1)], []),
    ]
    failed = 0
    for name, chunks, expected in cases:
        got = run(sys.argv[1], chunks)
        failed += got != expected
        print("ok   " if got == expected else "FAIL ", name, "->", got)
    got = run(sys.argv[1], [good], sensor_mask=0)
    failed += got != []
    print("ok   " if not got else "FAIL ", "sensor not requested by the phone ->", got)
    sys.exit(bool(failed))


if __name__ == "__main__":
    main()
