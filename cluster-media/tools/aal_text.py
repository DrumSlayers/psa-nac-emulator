# SPDX-License-Identifier: GPL-3.0-or-later
"""TEST ONLY. Plays AndroidAutoApp at a source change: SendSignals of source 24,
signal 8 "Android Auto" and signal 17 = 7 (createSignalList, 44.07.33.32)."""
import dbus

o = dbus.SystemBus().get_object("com.contiautomotive.export", "/com/contiautomotive/export", introspect=False)
dbus.Interface(o, "com.contiautomotive.export.IExportComponent").SendSignals(
    dbus.Int32(24), dbus.Array([(dbus.Int32(8), dbus.ByteArray(b"Android Auto")),
                                (dbus.Int32(17), dbus.ByteArray(bytes([7])))], signature="(iay)"))
