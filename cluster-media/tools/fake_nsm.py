# SPDX-License-Identifier: GPL-3.0-or-later
"""TEST ONLY. The part of org.genivi.NodeStateManager ExportController needs before it
starts its CAN export thread: session states "running / HMI shown"."""
from gi.repository import Gio, GLib

XML = """<node><interface name="org.genivi.NodeStateManager.Consumer">
<method name="GetSessionState"><arg type="s" direction="in"/><arg type="i" direction="in"/>
<arg type="i" direction="out"/><arg type="i" direction="out"/></method>
<method name="RegisterShutdownClient"><arg type="s" direction="in"/><arg type="s" direction="in"/>
<arg type="u" direction="in"/><arg type="u" direction="in"/><arg type="i" direction="out"/></method>
</interface></node>"""
STATES = {"HmiSessionState": 2, "ProductLcSession": 0x20}


def call(conn, sender, path, iface, method, params, invocation):
    print(method, params.unpack(), flush=True)
    if method == "GetSessionState":
        invocation.return_value(GLib.Variant("(ii)", (STATES.get(params[0], 0), 1)))
    else:
        invocation.return_value(GLib.Variant("(i)", (1,)))


def acquired(conn, name):
    conn.register_object("/org/genivi/NodeStateManager/Consumer",
                         Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0], call, None, None)


Gio.bus_own_name(Gio.BusType.SYSTEM, "org.genivi.NodeStateManager", 0, acquired, None, None)
GLib.MainLoop().run()
