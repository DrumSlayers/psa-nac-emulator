# Changelog

Versions follow [semantic versioning](https://semver.org); the number is in the file `VERSION` and `./nac-emu version` prints it. Before 1.0.0, commands, file names and the dump's format may still change between minor versions.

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
