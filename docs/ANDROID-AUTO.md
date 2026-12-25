# Android Auto: the phone side

The bench of [`android-auto/`](../android-auto/README.md) connects the NAC's real Android Auto service to the real Android Auto application, running in an Android emulator on the same PC. Two things must be in place.

> [!NOTE]
> Not re-run for 0.1.0: what this page reports as tried was last tried on 2026-12-24 and 2026-12-25, before the last changes to the project. If a command fails, please report it.

## 1. nac_unchained in the emulated system

The service reaches the phone through the transport of feature 02 of [nac_unchained](https://github.com/Omelnyk55/nac_unchained), in place of the USB port. If the NAC you dumped did not have it:

```sh
./nac-emu setup --mods        # data/rootfs-mods: a copy of your system where nac_unchained's own installer ran
```

It downloads nac_unchained (a pinned commit of version 1.6) from its repository, under its own licence, PolyForm Noncommercial: read it, this project does not redistribute it. The installers run in the copy, through `tools/nac-shell.sh`; their output is in `data/rootfs-mods.log`. `NACU_REF` and `NACU_FEATURES` choose another version or other features (`setup.sh` header).

Check without a phone: `./nac-emu android-auto --no-phone --timeout 8` must say `after disconnect: service alive` (its exit code is 1: no video came).

## 2. A virtual phone

Tried with: Android emulator, system image `android-36` `google_apis_playstore` `x86_64`, Android Auto 18.1.

`sdkmanager`, `avdmanager`, `emulator` and `adb` come with the Android SDK. Install Google's command-line tools as `~/Android/Sdk/cmdline-tools/latest`, then:

```sh
export ANDROID_HOME=~/Android/Sdk
export PATH=$ANDROID_HOME/cmdline-tools/latest/bin:$ANDROID_HOME/platform-tools:$ANDROID_HOME/emulator:$PATH
```

The bench and the cockpit find `adb` in `PATH`, or else in `$ANDROID_HOME/platform-tools` (`~/Android/Sdk` when `ANDROID_HOME` is not set).

```sh
sdkmanager emulator platform-tools "system-images;android-36;google_apis_playstore;x86_64"
avdmanager create avd -n aa-bench -d pixel_7 -k "system-images;android-36;google_apis_playstore;x86_64"
emulator -avd aa-bench -port 5580 -no-audio -no-boot-anim -gpu swiftshader_indirect
```

Then, in the phone (these steps were done once by hand, not replayed from scratch):

1. Give it 4 GB of memory and 10 GB of data in the `config.ini` of the AVD: `hw.ramSize=4096`, `disk.dataPartition.size=10G`.
2. Sign in to a Google account and install or update Android Auto and Google Maps from the Play Store.
3. Android Auto settings: tap the version ten times (developer mode), then in the menu, "Start head unit server".
4. First start of the emulator: `adb devices` may say `unauthorized`; run it once with its window and accept "Always allow from this computer".
5. First connection to this "car": `./nac-emu android-auto --consent` taps through the authorisation screens.

Later starts can be headless: add `-no-window -no-snapshot-save`.

The bench talks to `emulator-5580` (`BENCH_SERIAL` for another one), restarts the head unit server itself and does the `adb forward tcp:5277`. A real phone over `adb` should work the same way; not tried.

## Run

```sh
./nac-emu android-auto                 # one session: discovery, video, clean disconnection; exit code 0 if all came
./nac-emu cockpit                      # the window plugs the phone by itself when the emulator is up
```

One bench at a time: there is one phone and one port 5277.
