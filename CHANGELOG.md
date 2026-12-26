# Changelog

Versions follow [semantic versioning](https://semver.org); the number is in the file `VERSION` and `./nac-emu version` prints it. Before 1.0.0, commands, file names and the dump's format may still change between minor versions.

## Unreleased

- Cluster: figures and words in typefaces read from the dump at run time (none is in this repository); the navigation view draws its two dials as drums; the dials view no longer shows guidance nor track, as in the car.
- Cockpit: pictures of an Android Auto session in both READMEs.
- `car/virtual-sf.sh`: `CLIMD_READ_ONLY=1` starts the climate daemon without `--commands`.
- `system`: the image of a tree is made again when the tree was made again (`setup --mods` after deleting `data/rootfs-mods`), or when another folder of the same name is given; before, the system silently started what the old image held.
- `android-auto/bench.py`: the stand-in climate daemon is looked for under its present name.
- `.gitignore` also ignores `data` when it is a link.

Run again on 2026-12-25 and 2026-12-26, from a clone and a dump: `setup` and `setup --mods` (with a feature folder), `./nac-emu test`, the factory screens alone (`hmi`, and `hmi --gpu`), the cockpit with its music box and its Reboot NAC button, the simulated car (`car`), the Android Auto bench against an Android emulator (`android-auto/end_to_end.py`, which needs the unpublished climate feature: 28 checks) and through the cockpit, the whole system (`system --mods`: start, commands in the guest, car commands, a daemon installed as a feature), `cluster-media` (`test.py today`), `sensors`, both examples, and the dump script against a stand-in for the NAC. **Not run again**: `system --light`, `--gpu` and `--net`, `android-auto/demo.py`, the `fix` and `carplay` cases of `cluster-media` (they need an unpublished feature), and the recipes of `docs/MODDING.md` as written.

## 0.1.0

First public version. Everything is built on the user's PC from a dump of their own NAC; no firmware file is included.

What works:

- `setup`: builds the emulator's data from a dump (`docs/DUMP.md`).
- `hmi`: the factory screens alone under qemu-user, driven through sockets (`hmi-ctl`).
- `cockpit`: the window with the NAC's screen, the dashboard keys, the simulated CIROCCO cluster, the simulated car and BSI, and the CAN bus panel.
- `system`: the whole firmware under qemu-system-arm (slow; `--light`, `--mods`; `--gpu` experimental).
- `android-auto`: the NAC's Android Auto service against an Android emulator, with nac_unchained in the emulated system.
- `cluster-media`: what the NAC sends to the cluster for a track.
- `examples/menu-app`, `examples/qt-app`, and the recipes of `docs/MODDING.md`.

Run for 0.1.0, from a fresh clone and a dump: `setup`, `./nac-emu test`, the factory screens alone (`hmi`), the cockpit, the simulated car (`car`), both examples, and the dump script against a stand-in for the NAC. **Not re-run for 0.1.0** (last tried on 2026-12-24 and 2026-12-25, before the last changes): the Android Auto bench (`android-auto`), the whole system (`system`), `setup --mods`, `hmi --gpu`, `cluster-media`, `sensors` and the music box of the cockpit.

`./nac-emu test` (about a minute, no phone) covers the simulated car, the cockpit, the cluster, the keys and the start of the factory screens. The documentation has no picture of the Android Auto tab of the cockpit yet.

Limits: each folder's `README.md` has a section on what is assumed, deduced or not emulated. The dump the emulator was built with was made by an earlier form of the dump script; the present form was run against a stand-in for the NAC, not yet on a real one (`docs/DUMP.md`).
