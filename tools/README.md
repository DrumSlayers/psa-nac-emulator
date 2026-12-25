# tools/ — helpers for mods and for your car

| File | What it does | Guide |
|---|---|---|
| `nac-shell.sh ROOTFS 'COMMAND'` (`./nac-emu shell`) | a root shell command of the NAC inside the folder ROOTFS, its ARM programs through qemu. It changes that folder and adds `stubs/`, `proc/`, `dev/` and `tmp/` to it: give it a copy | [docs/MODDING.md](../docs/MODDING.md), recipe 2 |
| `zig` (`./nac-emu zig`) | the C compiler set for the NAC (ARM, glibc 2.18), from `data/venv-zig` | [docs/MODDING.md](../docs/MODDING.md), recipe 1 |
| `nac-dump-usb.sh root@IP [maps]` | the dump of your NAC on a USB stick, driven over SSH | [docs/DUMP.md](../docs/DUMP.md) |
| `signal-recorder.py NAC_IP FILE [SECONDS]` | records every CAN signal of a real NAC, read only | [docs/MODDING.md](../docs/MODDING.md), recipe 5 |
| `profile-from-recording.py [--anonymous] RECORDING HH:MM:SS` | the state of your car for the simulated car, out of a recording | [car/README.md](../car/README.md) |
| `test.sh [cockpit\|hmi]` (`./nac-emu test`) | the self-tests that need no phone | |
| `check-tree.sh` | refuses a tree that holds a font, a compiled file, an archive, a disk image, a key or a file over 1 MB outside `docs/img`; run by the CI | |
