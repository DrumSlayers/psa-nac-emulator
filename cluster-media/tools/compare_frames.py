# SPDX-License-Identifier: GPL-3.0-or-later
"""The whole LVDS frames of one Android Auto track, kept in build/NAME-fb2/ to compare them.

    python3 tools/compare_frames.py factory
    NAC_EP=../data/rootfs-mods/usr/bin/ExportProtocol NAC_EC=../data/rootfs-mods/usr/bin/ExportController python3 tools/compare_frames.py v16

Result with nac_unchained 1.6: four frames, only one differs, by 3 bytes: the code of the source (14 -> 06) and its checksum.
"""
import sys, shutil, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import nac
nac.HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if not os.environ.get("NAC_SANDBOX"):
    os.execvpe("bwrap", ["bwrap", "--die-with-parent", "--dev-bind", "/", "/", "--tmpfs", "/tmp", "--bind", nac.HERE, nac.HERE,
        "--unshare-ipc", "--unshare-pid", "--proc", "/proc", sys.executable, os.path.abspath(__file__), *sys.argv[1:]], dict(os.environ, NAC_SANDBOX="1"))
import test
sys.path.insert(0, nac.HERE)
import lvds
os.makedirs("/tmp/fb2")
car = test.Car(False); car.env_extra = {"FB2_DIR": "/tmp/fb2"}
base = test.Car.cluster
def cluster(self, seconds):      # acknowledges each whole frame as recorded
    import time
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        names = sorted(n for n in os.listdir("/tmp/fb2") if n.isdigit())
        if names:
            k = open("/tmp/fb2/" + names[-1], "rb").read(8)[4]
            for c in {k, (k + 1) % 256}: self.car(f"can=31F:40{c:02x}0000"); time.sleep(.03)
        self.car("can=31F:0000000000"); time.sleep(.15)
test.Car.cluster = cluster
with car:
    car.aal(); car.cluster(2)
    car.play("Les Éclairés", "Des routes et des ponts", "Vent Léger"); car.cluster(4)
    out = f"{nac.HERE}/build/{sys.argv[1]}-fb2"; shutil.rmtree(out, ignore_errors=True); shutil.copytree("/tmp/fb2", out)
    print(sys.argv[1], sorted(os.listdir(out)))
