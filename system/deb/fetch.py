#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Fetch Debian bullseye armhf packages (with dependencies) and unpack them.
usage: fetch.py DEST pkg... ; a pkg prefixed with '=' is fetched without dependencies."""
import hashlib, lzma, os, re, subprocess, sys, urllib.request
BASE = "https://snapshot.debian.org/archive/debian/20261222T000000Z"    # frozen: same versions forever
here = os.path.dirname(os.path.abspath(__file__))
idx = os.path.join(here, "Packages.xz")
if not os.path.exists(idx):
    urllib.request.urlretrieve(f"{BASE}/dists/bullseye/main/binary-armhf/Packages.xz", idx + ".part")
    os.rename(idx + ".part", idx)
pk, prov = {}, {}
for block in lzma.open(idx, "rt").read().split("\n\n"):
    f = dict(re.findall(r"^([A-Za-z0-9-]+): (.*)$", block, re.M))
    if "Package" not in f:
        continue
    pk[f["Package"]] = f
    for p in f.get("Provides", "").split(","):
        if p.strip():
            prov.setdefault(p.split()[0], f["Package"])
skip = {"debconf", "initramfs-tools", "linux-base", "kmod", "dpkg", "perl", "perl-base", "debianutils"}
final, todo = sys.argv[1], []
dest = final + ".partial"         # DEST exists only once everything is in it
subprocess.run(["rm", "-rf", dest], check=True)
done = set()
for a in sys.argv[2:]:
    todo.append((a.lstrip("="), not a.startswith("=")))
os.makedirs(dest, exist_ok=True)
while todo:
    name, deps = todo.pop()
    if name not in pk:
        name = prov.get(name, name)
    if name in done or name in skip:
        continue
    done.add(name)
    f = pk[name]
    if deps:
        for alt in (f.get("Pre-Depends", "") + "," + f.get("Depends", "")).split(","):
            if alt.strip():
                todo.append((alt.split("|")[0].split()[0].split(":")[0], True))
    path = os.path.join(here, os.path.basename(f["Filename"]))
    if not os.path.exists(path):
        urllib.request.urlretrieve(f"{BASE}/{f['Filename']}", path + ".part")
        with open(path + ".part", "rb") as part:
            if hashlib.sha256(part.read()).hexdigest() != f["SHA256"]:
                sys.exit(f"fetch: {f['Filename']} does not have the checksum of the index")
        os.rename(path + ".part", path)
    members = subprocess.check_output(["bsdtar", "-tf", path], text=True).split()
    data = next(m for m in members if m.startswith("data.tar"))
    subprocess.run(f"bsdtar -xOf '{path}' {data} | bsdtar -xf - -C '{dest}'", shell=True, check=True)
    print(name, f["Version"])
os.rename(dest, final)
