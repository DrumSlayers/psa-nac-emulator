#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""build/sysroot: the NAC's root filesystem with Debian armhf glibc + Mesa (software GL) in place of
Vivante, and build/p2: the applications' data partition. Same overlay as ../system/build.py, whose
function is reused (its output paths are redirected here); build/screend and build/lib (preloads).
build/nac, only with the 51_Settings_App feature (NAC_FEATURES) and ../data/rootfs-mods: a NAC where its own
installer has put it; its settings daemon runs there and its applications menu is shown.
usage: sysroot.py [sysroot|p2|tools|nac]..."""
import os, shutil, subprocess, sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.dont_write_bytecode = True
sys.path.insert(0, f"{HERE}/../system")
import build

BUILD = f"{HERE}/build"
ROOT, P2 = f"{BUILD}/sysroot", f"{BUILD}/p2"
MODS = f"{HERE}/../data/rootfs-mods"
FEATURE = os.environ.get("NAC_FEATURES", f"{HERE}/../features") + "/51_Settings_App"


def sysroot():
    build.IMG, build.HERE = f"{BUILD}/overlay", BUILD
    os.makedirs(build.IMG, exist_ok=True)
    over, links, extra = build.overlay()
    extra.pop("/etc/ld.so.preload")          # preloads are given per process, by LD_PRELOAD
    shutil.rmtree(ROOT, ignore_errors=True)
    subprocess.check_call(["cp", "-a", "--reflink=auto", build.ROOTFS, ROOT])
    for path, host in {**over, **{k: v for k, v in extra.items() if not k.startswith("/var/lib/nac-iio/")}}.items():
        dst = ROOT + path
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if os.path.lexists(dst):
            os.remove(dst)
        shutil.copy(host, dst)
        os.chmod(dst, 0o755)
    for path, target in links.items():
        dst = ROOT + path
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if not os.path.lexists(dst):
            os.symlink(target, dst)
    for d in ("dev", "proc", "sys", "run", "tmp", "mnt/mmc_ovip", "mnt/mmc_ovip_rw", "host"):
        os.makedirs(f"{ROOT}/{d}", exist_ok=True)


def p2():
    os.makedirs(P2, exist_ok=True)
    for d in ("opt", "ovip", "media/datastore/ui"):
        dst = f"{P2}/{os.path.dirname(d)}"
        shutil.rmtree(f"{P2}/{d}", ignore_errors=True)
        os.makedirs(dst, exist_ok=True)
        subprocess.check_call(["debugfs", "-R", f'rdump /{d} "{dst}"', f"{HERE}/../data/p2.img"], stderr=subprocess.DEVNULL)


def tools():
    os.makedirs(f"{BUILD}/lib", exist_ok=True)
    subprocess.check_call(["gcc", "-O2", "-Wall", "-Wno-unused-parameter", "-Wno-cast-function-type",
                           "-o", f"{BUILD}/screend", f"{HERE}/src/screend.c", "-lwayland-server"])
    subprocess.check_call([f"{HERE}/../tools/zig", "cc", "-target",
                           "arm-linux-gnueabihf.2.18", "-mcpu=cortex_a9", "-O1", "-shared", "-fPIC",
                           "-fno-sanitize=all", "-Wall", "-Wextra", "-s", "-Wl,-z,lazy",
                           "-o", f"{BUILD}/lib/libluc.so", f"{HERE}/src/luc.c", "-ldl"])
    # /dev/vuc_* as sockets (../system); the vehicle coding preload stays in ../cluster-media/erg (factory.py)
    shutil.copy(f"{HERE}/../system/guest/lib/libvucshim.so", f"{BUILD}/lib/")


def nac():
    # built aside: build/nac exists only once the installer succeeded
    root, qml = f"{BUILD}/nac.partial", "mnt/mmc_ovip/media/datastore/ui/HMIApplications/Conn/Internet/qml/InternetHMILib"
    packages = f"{root}/var/temp/NAC_UNCHAINED"
    for old in (root, f"{BUILD}/nac"):
        subprocess.run(["chmod", "-R", "u+rwX", old], stderr=subprocess.DEVNULL)
        shutil.rmtree(old, ignore_errors=True)
    subprocess.check_call(["cp", "-a", "--reflink=auto", MODS, root])
    # the installer makes our menu from the NAC's own, on the data partition
    os.makedirs(f"{root}/{qml}")
    shutil.copy(f"{P2}/{qml.removeprefix('mnt/mmc_ovip/')}/INTERNET_0006SkinLogic.qml", f"{root}/{qml}/")
    name = os.path.basename(FEATURE)
    shutil.copytree(FEATURE, f"{packages}/{name}", ignore=shutil.ignore_patterns("src"), dirs_exist_ok=True)
    out = subprocess.run([f"{HERE}/../tools/nac-shell.sh", root,
                          "cd /var/temp/NAC_UNCHAINED && echo y | sh install-all.sh 51"],
                         capture_output=True, text=True)
    if out.returncode or not os.path.exists(f"{root}/opt/nac-unchained/features/51-settings-app/menu.qml"):
        sys.exit(f"feature 51 did not install:\n{out.stdout}{out.stderr}")
    os.rename(root, f"{BUILD}/nac")


if __name__ == "__main__":
    with_nac = os.path.isdir(FEATURE) and os.path.isdir(MODS)
    for step in sys.argv[1:] or ["sysroot", "p2", "tools"] + ["nac"] * with_nac:
        globals()[step]()
