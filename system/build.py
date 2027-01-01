#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Build the QEMU images of the virtual NAC from the dump (read only) and Debian armhf packages.

  img/initrd.gz   busybox + kernel modules (Debian bullseye 5.10 armmp)
  img/NAME.img    system.tar of the car + Debian glibc 2.31 and Mesa (in place of Vivante), plus what the
                  tree NAC_ROOTFS adds, changes and removes; NAME is the name of that folder: rootfs.img for
                  ../data/rootfs (the dump as it is), rootfs-mods.img for ../data/rootfs-mods
  img/p3.img      mmcblk1p3 (the NAC's writable eMMC partition), from the dump
usage: build.py [initrd|rootfs|p3|nba|boot0|dtb|p1]...   (default: whatever is missing)
A step stopped halfway leaves img/NAME.partial, made again at the next start.
An image is not rebuilt when its tree changes: delete it. The build stops if the tree changes a file that the
emulation replaces (glibc, graphics libraries).
"""
import contextlib, fcntl, glob, gzip, io, os, shutil, subprocess, sys, tarfile

HERE = os.path.dirname(os.path.abspath(__file__))
IMG, DEB = f"{HERE}/img", f"{HERE}/deb"
DATA = os.path.normpath(f"{HERE}/../data")
DUMP = os.environ.get("NAC_DUMP") or os.path.realpath(f"{DATA}/dump")        # link made by setup.sh
ROOTFS = os.path.realpath(os.environ.get("NAC_ROOTFS") or f"{DATA}/rootfs")
ROOT_IMAGE = os.path.basename(ROOTFS) + ".img"
KVER = "5.10.0-32-armmp"
MODULES = ["virtio_pci", "virtio_blk", "ext4", "crc32c_generic", "virtio_console", "9pnet_virtio", "9p",
           "virtio_gpu", "virtio_input", "uinput", "evdev", "autofs4", "nandsim", "virtio_net"]
TRIPLET = "arm-linux-gnueabihf"
# persistence of the car without Continental's kernel: images extracted from the dump and the preload
# that serves them in place of /proc/oip/ssw/shm_access (see its extract.py and iio_shim.c)
ERG = f"{HERE}/../cluster-media/erg"


def put(name, write):
    """img/NAME made by write(path) on NAME.partial, then renamed. A step stopped halfway (Ctrl-C, the cockpit's
    stop) leaves only the .partial, made again at the next start: the half-written NAME it used to leave was taken
    as complete by every later start. The rename also puts a file in place of a link (images shared with another
    copy of the emulator), where opening NAME for writing wrote through it."""
    part = f"{IMG}/{name}.partial"
    with contextlib.suppress(FileNotFoundError):
        os.remove(part)
    write(part)
    os.replace(part, f"{IMG}/{name}")


def copy(name, sources):
    """img/NAME: the files `sources` of the dump, one after the other."""
    def write(path):
        with open(path, "wb") as dst:
            for source in sources:
                with open(source, "rb") as src:
                    shutil.copyfileobj(src, dst, 1 << 22)
    put(name, write)


def fetch(dest, *pkgs):
    if not os.path.isdir(dest):
        subprocess.check_call([sys.executable, f"{DEB}/fetch.py", dest, *pkgs])


def initrd():
    fetch(f"{DEB}/kernel", f"=linux-image-{KVER}", "=busybox-static")
    moddir = f"{DEB}/kernel/lib/modules/{KVER}"
    if not os.path.exists(f"{moddir}/modules.dep"):
        subprocess.check_call(["depmod", "-b", f"{DEB}/kernel", KVER])
    dep = {}
    for line in open(f"{moddir}/modules.dep"):
        mod, _, deps = line.partition(":")
        dep[os.path.basename(mod).split(".")[0].replace("-", "_")] = (mod, deps.split())
    order = []
    def add(path):
        name = os.path.basename(path).split(".")[0].replace("-", "_")
        for d in reversed(dep[name][1]):
            add(d)
        if path not in order:
            order.append(path)
    for m in MODULES:
        add(dep[m][0])
    root = f"{IMG}/initrd.d"
    shutil.rmtree(root, ignore_errors=True)
    for d in ("bin", "mod", "dev", "proc", "sys", "root"):
        os.makedirs(f"{root}/{d}")
    shutil.copy(f"{DEB}/kernel/bin/busybox", f"{root}/bin/busybox")
    for i, path in enumerate(order):
        shutil.copy(f"{moddir}/{path}", f"{root}/mod/{i:02d}-{os.path.basename(path)}")
    shutil.copy(f"{HERE}/src/initrd-init.sh", f"{root}/init")
    os.chmod(f"{root}/init", 0o755)
    cpio = subprocess.check_output(["bsdtar", "-cf", "-", "--format=newc", "--uid", "0", "--gid", "0", "-C", root, "."])

    def write(path):
        with gzip.open(path, "wb", compresslevel=1) as f:
            f.write(cpio)
    put("vmlinuz", lambda path: shutil.copy(f"{DEB}/kernel/boot/vmlinuz-{KVER}", path))
    put("initrd.gz", write)                 # last: it says that the step is done
    put("initrd.modules", lambda path: open(path, "w").write(" ".join(MODULES) + "\n"))
    shutil.rmtree(root)


def patched_loader(src):
    """Debian's ld.so, tolerating the prelinked libraries of the NAC: their data segment starts in the last
    page of the text segment, so the "hole" glibc 2.31 wants to protect has a negative size (mprotect
    fails, "cannot change memory protections"). __mprotect of ld.so now reports success for those."""
    with open(src, "rb") as f:
        data = bytearray(f.read())
    old = bytes.fromhex("80b4 4ff07d07 00df 80bc 10f5805f 38bf 7047 ffe7".replace(" ", ""))
    # push {r7}; movs r7,#125; svc 0; pop {r7}; bic.w r0,r0,r1,asr #31; cmn.w r0,#4096; it lo; bxlo lr
    new = bytes.fromhex("80b4 7d27 00df 80bc 20eae170 10f5805f 38bf 7047".replace(" ", ""))
    assert data.count(old) == 1 and len(old) == len(new), "ld.so: __mprotect not found"

    def write(path):
        with open(path, "wb") as f:
            f.write(data.replace(old, new))
    put("ld-patched.so", write)
    return f"{IMG}/ld-patched.so"


def overlay():
    """path in the image -> host file (content replaced, stock mode kept) for Debian glibc/Mesa."""
    sysd = f"{DEB}/sys"
    fetch(sysd, "libc6", "libstdc++6", "libgcc-s1", "libegl1", "libegl-mesa0", "libgles2", "libgbm1",
          "libgl1-mesa-dri", "libwayland-client0", "libwayland-egl1", "libwayland-cursor0", "libwayland-server0")
    over, links, extra = {}, {}, {}

    def stock(path):  # follow symlinks inside the stock rootfs
        for _ in range(16):
            host = ROOTFS + path
            if not os.path.islink(host):
                return path if os.path.exists(host) else None
            t = os.readlink(host)
            path = os.path.normpath(t if t.startswith("/") else os.path.join(os.path.dirname(path), t))
        return None

    # glibc: same file names as the stock 2.18 ones
    for f in glob.glob(f"{sysd}/lib/{TRIPLET}/*-2.31.so"):
        name = os.path.basename(f).replace("-2.31.so", "-2.18.so")
        if os.path.exists(f"{ROOTFS}/lib/{name}"):
            over[f"/lib/{name}"] = f
    over["/lib/ld-2.18.so"] = patched_loader(over["/lib/ld-2.18.so"])
    over["/lib/libthread_db-1.0.so"] = f"{sysd}/lib/{TRIPLET}/libthread_db-1.0.so"
    # everything else that exists under the same soname in the stock image gets the Debian file
    # (all newer, backward compatible); the rest is added to the Debian multiarch directory
    for d in (f"lib/{TRIPLET}", f"usr/lib/{TRIPLET}"):
        for base, _, files in os.walk(f"{sysd}/{d}"):
            for n in files:
                host = os.path.join(base, n)
                rel = os.path.relpath(host, sysd)
                real = os.path.realpath(host)
                if os.path.islink(host) and not real.startswith(os.path.realpath(sysd)):
                    continue
                if n.endswith("-2.31.so") or n.startswith("ld-"):
                    continue
                target = None
                if ".so." in n:
                    for p in (f"/lib/{n}", f"/usr/lib/{n}"):
                        target = target or stock(p)
                if target and n != "libffi.so.7":
                    over[target] = real
                elif os.path.islink(host):
                    links["/" + rel] = os.readlink(host)
                else:
                    extra["/" + rel] = host
    for f in glob.glob(f"{sysd}/usr/share/glvnd/egl_vendor.d/*") + glob.glob(f"{sysd}/usr/share/drirc.d/*"):
        extra["/" + os.path.relpath(f, sysd)] = f
    # Vivante's libEGL also is libwayland-egl (Qt links wl_egl_window_* from it): preload Mesa's
    # the car's coding: the persistence images as files, and the applications' key reads answered from them
    # (the factory daemons run, but answer "key not found" for part of the coding here)
    def write(path):            # whole or absent: the start checks its content (__main__)
        with open(path, "w") as f:
            f.write(f"/usr/lib/{TRIPLET}/libwayland-egl.so.1\n/qemu/lib/libvucshim.so\n/qemu/lib/libpclerg.so\n")
    put("ld.so.preload", write)
    extra["/etc/ld.so.preload"] = f"{IMG}/ld.so.preload"      # libpclerg.so itself: copied by virtual-nac.sh
    iio = f"{IMG}/nac-iio"                      # vehicle data: stays in img/
    if os.path.islink(iio):                     # shared with another copy: rmtree refuses a link, and the
        os.remove(iio)                          # extraction then wrote through it
    shutil.rmtree(iio, ignore_errors=True)
    subprocess.check_call([sys.executable, f"{ERG}/extract.py", DUMP, iio], stdout=subprocess.DEVNULL)
    for n in os.listdir(iio):
        extra[f"/var/lib/nac-iio/{n}"] = f"{iio}/{n}"
    return over, links, extra


def tree_delta(tar):
    """What ROOTFS (the dump's system plus an install, a non-root copy: owners and modes of untouched
    files are meaningless) adds, changes and removes compared with system.tar."""
    changed, links, new, gone, seen = {}, {}, {}, set(), set()
    skip = ("stubs", "proc", "dev", "sys", "tmp", "run", "var/temp/NAC_UNCHAINED")
    skipped = lambda n: any(n == p or n.startswith(p + "/") for p in skip)
    with tarfile.open(tar) as src:
        for m in src:
            name = m.name.lstrip("./").rstrip("/")
            if not name or skipped(name):
                continue
            seen.add(name)
            host = f"{ROOTFS}/{name}"
            if not os.path.lexists(host):
                if name != "var/run":
                    gone.add(name)
            elif m.issym():
                if os.path.islink(host) and os.readlink(host) != m.linkname:
                    links["/" + name] = os.readlink(host)
                    gone.add(name)
            elif m.isreg() and os.path.isfile(host) and not os.path.islink(host):
                with open(host, "rb") as f:
                    if os.path.getsize(host) != m.size or f.read() != src.extractfile(m).read():
                        changed["/" + name] = host
    for base, dirs, files in os.walk(ROOTFS):
        for n in dirs + files:
            host = os.path.join(base, n)
            name = os.path.relpath(host, ROOTFS)
            if name in seen or skipped(name):
                continue
            if os.path.islink(host):
                links["/" + name] = os.readlink(host)
            elif os.path.isfile(host):
                new["/" + name] = host
    print(f"build: {ROOTFS}: {len(changed)} changed, {len(new)} new, {len(links)} links, {len(gone)} removed")
    return changed, links, new, gone


def rootfs():
    over, links, extra = overlay()
    changed, tlinks, new, gone = tree_delta(f"{DUMP}/system.tar")
    both = sorted(set(changed) & set(over))
    if both:
        sys.exit(f"build: {ROOTFS} changes files that the emulation replaces: {', '.join(both[:5])}")
    over.update(changed)
    links.update(tlinks)
    extra.update(new)
    out = f"{IMG}/{ROOT_IMAGE[:-4]}.tar"     # one per image: rootfs and rootfs-mods shared one
    mounts = ["dev", "proc", "sys", "run", "tmp", "mnt", "mnt/mmc_ovip", "mnt/mmc_ovip_rw", "mnt/oip_rw_data",
              "media", "Data/mnt-rd", "Data/mnt-c", "qemu"]
    seen = set()
    with tarfile.open(f"{DUMP}/system.tar") as src, tarfile.open(out, "w", format=tarfile.GNU_FORMAT) as dst:
        def parents(path):
            d = os.path.dirname(path)
            if d and d not in seen:
                parents(d)
                add_dir(d)

        def add_dir(name, mode=0o755):
            if name not in seen:
                seen.add(name)
                ti = tarfile.TarInfo(name)
                ti.type, ti.mode = tarfile.DIRTYPE, mode
                dst.addfile(ti)

        for m in src:
            name = m.name.lstrip("./").rstrip("/")
            if not name or name.startswith("var/temp/NAC_UNCHAINED") or name in gone or (m.isdir() and name in seen):
                continue
            parents(name)
            seen.add(name)
            data = src.extractfile(m) if m.isreg() else None
            host = over.pop("/" + name, None)
            if host:
                m.type, m.linkname, m.size = tarfile.REGTYPE, "", os.path.getsize(host)
                data = open(host, "rb")
            dst.addfile(m, data)

        for d in mounts:
            parents(d)
            add_dir(d, 0o1777 if d == "tmp" else 0o755)
        for path, host in {**over, **extra}.items():
            name = path[1:]
            if name in seen:
                sys.exit(f"build: overlay file {path} appears twice")
            parents(name)
            seen.add(name)
            ti = tarfile.TarInfo(name)
            ti.mode = (os.stat(host).st_mode & 0o7777 if path in new
                       else 0o666 if name.startswith("var/lib/nac-iio/") else 0o755)
            ti.size = os.path.getsize(host)
            with open(host, "rb") as f:
                dst.addfile(ti, f)
        for path, target in links.items():
            name = path[1:]
            if name in seen:
                continue
            parents(name)
            seen.add(name)
            ti = tarfile.TarInfo(name)
            ti.type, ti.linkname, ti.mode = tarfile.SYMTYPE, target, 0o777
            dst.addfile(ti)

    def write(path):
        subprocess.check_call(["truncate", "-s", "1600M", path])
        subprocess.check_call(["mke2fs", "-q", "-t", "ext4", "-L", "nacroot", "-d", out, path])
    put(ROOT_IMAGE, write)
    os.remove(out)


NBA_NODE = """
/ { soc { gpmi-nand@00112000 {
    partition@0 { label = "nba"; reg = <0x0 0x1800000>;
                  volume = <0x1 0x1000000 0x8000000 0x58000000 0x0 0x3c000000 0x0 0x0 0x0 0x0>; };
    partition@1 { label = "oops"; reg = <0x1800000 0x800000>; };
    partition@2 { label = "ubi"; reg = <0x2000000 0x3e000000>; };
}; }; };
"""


def dtb():
    """QEMU's device tree plus the NAND partition node of the car's (/proc/device-tree is read by the
    persistence daemons)."""
    raw = f"{IMG}/virt.dtb"
    subprocess.check_call(["qemu-system-arm", "-M", f"virt,highmem=off,dumpdtb={raw}", "-cpu", "cortex-a15",
                           "-smp", "8", "-m", "2048", "-display", "none"], stderr=subprocess.DEVNULL)
    dts = subprocess.check_output(["dtc", "-q", "-I", "dtb", "-O", "dts", raw], text=True)
    put("nac.dtb", lambda path: subprocess.run(["dtc", "-q", "-I", "dts", "-O", "dtb", "-o", path, "-"],
                                               input=dts + NBA_NODE, text=True, check=True))
    os.remove(raw)


def nba():
    """mtd0 of the car (persistence raw partition: vehicle coding), loaded into a simulated NAND."""
    copy("nba.img", [f"{DUMP}/mtd0.part0000"])


def boot0():
    """mmcblk1boot0 of a NAC without NAND, which keeps there what the others have in mtd0."""
    copy("boot0.img", [f"{DUMP}/mmcblk1boot0.part0000"])


def p3():
    copy("p3.img", sorted(glob.glob(f"{DUMP}/mmcblk1p3.part*")))


def p1():
    """mmcblk1p1: raw partition of the persistence "ImageIO" containers."""
    copy("p1.img", [f"{DUMP}/mmcblk1p1.part0000"])


if __name__ == "__main__":
    steps = {"initrd": (initrd, "initrd.gz"), "rootfs": (rootfs, ROOT_IMAGE), "p3": (p3, "p3.img"),
             "nba": (nba, "nba.img"), "boot0": (boot0, "boot0.img"), "dtb": (dtb, "nac.dtb"), "p1": (p1, "p1.img")}
    # every dump has mmcblk1boot0, only that of a NAC without NAND has mmcblk1p6 (as setup.sh tells them apart)
    emmc_only = os.path.exists(f"{IMG}/boot0.img") or (not os.path.exists(f"{DUMP}/mtd0.part0000")
                                                       and os.path.exists(f"{DUMP}/mmcblk1p6.part0000"))
    del steps["nba" if emmc_only else "boot0"]
    os.makedirs(IMG, exist_ok=True)
    # two systems started at once: the second waits, then finds the images made (their .partial names are fixed)
    lock = open(f"{IMG}/build.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("build: waiting for another start that builds the images", flush=True)
        fcntl.flock(lock, fcntl.LOCK_EX)
    preload = f"{IMG}/ld.so.preload"
    if os.path.exists(preload) and "libpclerg" not in open(preload).read():
        sys.exit("build: the system images of img/ were made by an older version of the emulator, whose programs do "
                 "not read the car's coding: delete img/rootfs*.img and img/ld.so.preload, then start again")
    todo = sys.argv[1:] or [k for k, (_, f) in steps.items() if not os.path.exists(f"{IMG}/{f}")]
    # an initramfs made with another list of modules (an older version of this file) or another script is made again
    stamp = f"{IMG}/initrd.modules"
    if "initrd" not in todo and (not os.path.exists(stamp) or open(stamp).read().split() != MODULES
                                 or os.path.getmtime(f"{HERE}/src/initrd-init.sh") > os.path.getmtime(stamp)):
        todo.insert(0, "initrd")
    # the image of a tree that was made again since (setup.sh --mods after deleting data/rootfs-mods), or of another
    # folder of the same name, is made again: else the system would start what the image held before
    tree = os.stat(ROOTFS)
    tree = f"{os.path.realpath(ROOTFS)} {tree.st_ino} {tree.st_ctime_ns}"
    tree_stamp = f"{IMG}/{ROOT_IMAGE}.tree"
    if "rootfs" not in todo and (not os.path.exists(tree_stamp) or open(tree_stamp).read() != tree):
        print(f"build: {ROOT_IMAGE} was made from another state of {ROOTFS}", flush=True)
        todo.append("rootfs")
    for k in todo:
        print("build:", k, flush=True)
        steps[k][0]()
        if k == "rootfs":
            open(tree_stamp, "w").write(tree)
