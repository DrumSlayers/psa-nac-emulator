# SPDX-License-Identifier: GPL-3.0-or-later
"""TEST ONLY. The virtual BSI of ../car without its own copies of the cluster's frames (0x217, 0x2D7, 0x31F of its
profile): here the test is the cluster, with the command can=ID:HEX (0x31F, acknowledgement of LVDS frames)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../car"))
sys.dont_write_bytecode = True
import bsi

created = bsi.Bsi.__init__


def create(self, args):
    created(self, args)
    self.vehicle.drop(0x217, 0x2D7, 0x31F)


bsi.Bsi.__init__ = create
bsi.main()
