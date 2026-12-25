# SPDX-License-Identifier: GPL-3.0-or-later
"""TEST ONLY. The virtual BSI of ../car plus one command: "can=ID:HEX" puts a frame
on the bus, used to play the cluster (0x31F, acknowledgement of LVDS frames). The car's own copies of the
cluster's frames (0x217, 0x2D7, 0x31F of its profile) are taken out: here the test is the cluster."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../car"))
sys.dont_write_bytecode = True
import bsi

original, created = bsi.Bsi.command, bsi.Bsi.__init__


def create(self, args):
    created(self, args)
    self.vehicle.drop(0x217, 0x2D7, 0x31F)



def command(self, line):
    if not line.startswith("can="):
        return original(self, line)
    can_id, data = line[4:].split(":")
    data = bytes.fromhex(data)
    self.send(bytes((0x42, 0x01)) + int(can_id, 16).to_bytes(2, "big") + bytes((len(data),)) + data)
    self.log("rx " + line[4:])


bsi.Bsi.command, bsi.Bsi.__init__ = command, create
bsi.main()
