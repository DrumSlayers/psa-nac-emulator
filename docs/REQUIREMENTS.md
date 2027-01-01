# Requirements

A Linux PC, x86_64, with unprivileged user namespaces (bubblewrap and `unshare` use them; some distributions restrict them). No root is needed after the packages are installed. About 8 GB of disk for the base, 1 GB more with `setup.sh --mods`, 3 GB more for `system/`.

`./nac-emu setup --check` runs the checks below, one line each, then lists missing commands and Python modules.

- **Linux 6.7 or later**: `tools/nac-shell.sh` registers qemu for ARM programs inside a user namespace.
- **bubblewrap 0.10 or later**, not setuid: the factory screens use its overlay options.
- **PySide6, dbus and Pillow** importable by `/usr/bin/python3`: the window's Python environment uses the system's packages.
- Clone the emulator in a path **without spaces and outside `/tmp`**: the sandboxes replace `/tmp` by a private one.

## Check your PC

```sh
uname -r                                          # 6.7 or more
bwrap --version                                   # 0.10 or more
[ ! -u "$(command -v bwrap)" ] && echo "bwrap not setuid"
unshare -Ur true && echo "userns ok"
/usr/bin/python3 -c 'import PySide6, dbus, PIL' && echo "python ok"
```

If one fails, fix it before `setup`: install a newer kernel or bubblewrap, a bubblewrap without the setuid bit, allow unprivileged user namespaces for your user, or install the missing Python package of your distribution.

## Arch Linux, CachyOS (tested)

```sh
# cockpit, hmi, car, tests
sudo pacman -S --needed qemu-user-static bubblewrap gcc make e2fsprogs libarchive rsync git wayland dbus \
    python-dbus python-gobject python-pillow python-pytest pyside6 uv ffmpeg clang lld
# optional: the factory screens draw with the graphics card of the PC
sudo pacman -S --needed virglrenderer
# system/ (the whole firmware)
sudo pacman -S --needed qemu-system-arm qemu-ui-gtk qemu-hw-display-virtio-gpu qemu-hw-display-virtio-gpu-pci dtc kmod
# android-auto/: the Android SDK tools and an Android emulator, see ANDROID-AUTO.md
```

Versions used: QEMU 11.1 and 11.2, uv 0.13, Python 3.14, PySide6 from the distribution.

## Other distributions (not tested)

What `setup.sh` looks for, by command: `uv git rsync bsdtar bwrap gcc make debugfs dbus-daemon dbus-send setpriv nsenter unshare qemu-arm-static`, the header `wayland-server.h`, and the Python modules `dbus` and `PySide6` for `/usr/bin/python3`. For `system/`: `qemu-system-arm dtc mke2fs depmod`. For `android-auto/`: `clang ld.lld ffmpeg adb`. For `./nac-emu test`: `pytest`, and `ffmpeg` with libx264. For `hmi-ctl` and `examples/menu-app`: Pillow. Optional, to draw the factory screens and the whole system with the PC's graphics card: `virgl_test_server` (package `virglrenderer` on Arch, `virgl-server` on Debian). For `examples/qt-app`: `curl`, and the OpenGL ES headers of the PC (`/usr/include/GLES2`, `GLES3`, `KHR`: package `libglvnd` on Arch). For the music panel of the cockpit and `tools/signal-recorder.py`: PyGObject (`gi`).

`qemu-arm-static` must be at `/usr/bin/qemu-arm-static` (the factory screens bind it into their sandbox).

## What setup.sh downloads

None of these downloads is proprietary or comes from the manufacturer.

| What | From | Where it goes |
|---|---|---|
| `ziglang` 0.17.1 (C compiler set for ARM and glibc 2.18) | PyPI | `data/venv-zig` |
| `av` 19.1.0 (video decoding for the window) | PyPI | `data/venv-ui` |
| Debian 11 armhf: glibc 2.31, Mesa, libwayland | snapshot.debian.org, a frozen date, each package checked against the index | `system/deb` |
| Debian 5.10 kernel and busybox: not by `setup.sh` but at the first start of `system/` | the same | `system/deb/kernel` |
| nac_unchained, a pinned commit, only with `setup.sh --mods` | its GitHub repository, under its own licence (PolyForm Noncommercial) | `data/nac_unchained` |

Debian's glibc and Mesa replace the NAC's glibc 2.18 and its Vivante graphics libraries, which need the real chip. Debian's `ld.so` is patched on your PC (`system/build.py`, `patched_loader`) to accept the prelinked libraries of the NAC.

## Building for the NAC

`tools/zig cc -target arm-linux-gnueabihf.2.18 -mcpu=cortex_a9 … -Wl,-z,lazy`. Without `-Wl,-z,lazy`, some files make the NAC's loader (glibc 2.18) crash; seen under qemu.

What `setup.sh` downloads, and how it is checked: the Debian packages come from a frozen snapshot (`snapshot.debian.org`) and each one is checked against the SHA-256 of that snapshot's package index; the index itself, the two Python packages (`ziglang==0.17.1`, `av==19.1.0`, fixed versions without hashes) and nac_unchained (a fixed tag) are only protected by HTTPS.
