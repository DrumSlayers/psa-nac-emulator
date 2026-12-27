# Android Auto: the phone side

The bench of [`android-auto/`](../android-auto/README.md) connects the NAC's real Android Auto service to the real Android Auto application, running in an Android emulator on the same PC. Two things must be in place.

## 1. nac_unchained in the emulated system

The service reaches the phone through the transport of feature 02 of [nac_unchained](https://github.com/Omelnyk55/nac_unchained), in place of the USB port. If the NAC you dumped did not have it:

```sh
./nac-emu setup --mods        # data/rootfs-mods: a copy of your system where nac_unchained's own installer ran
```

It downloads nac_unchained (a pinned commit of version 1.6) from its repository, under its own licence, PolyForm Noncommercial: read it, this project does not redistribute it. The installers run in the copy, through `tools/nac-shell.sh`; their output is in `data/rootfs-mods.log`. `NACU_REF` and `NACU_FEATURES` choose another version or other features (`setup.sh` header).

Feature 06 asks which cluster the car has. By default `setup` gives no answer: the settings of the dump stay, or the installer's own when it had none. `NACU_BASE=NUMBER` answers. The numbers changed: 2 is Visteon in 1.6 and a 3008 since 2020 in 2.0, where 3 is the 508; the question and its list are in `data/rootfs-mods.log`.

**nac_unchained 2.0** can be asked for. Its files are packed and opened by its own installer, in the copy and on a firmware it knows; nothing here reads the packs. Both folders must go first, else the version already there is used again:

```sh
rm -rf data/nac_unchained data/rootfs-mods
NACU_REF=Nac_Unchained_v2.0 NACU_BASE=3 ./nac-emu setup --mods
```

Tried with 2.0 on 2026-12-27, firmware 44.07.33.32: the installation, the check below, the music frames of `cluster-media` (same as with 1.6). Not tried: a session with a phone, `system --mods`. Its author advises against mixing versions: a feature of the dump that is not in `NACU_FEATURES`, like 08, stays at its old one.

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

### A route, and its manoeuvres on the cluster

With feature 06, the cockpit's cluster shows the next manoeuvre of a route guided by the phone. What is needed on the phone's side:

- a position: `adb -s emulator-5580 emu geo fix LONGITUDE LATITUDE` (and again along the way to move);
- one navigation application that Android Auto holds as the current one. The phone sends its manoeuvres and its cluster map only from that one: if another is installed (Waze, a second Maps), open the one that guides from the Android Auto launcher, or disable the others on the virtual phone (`adb shell pm disable-user --user 0 PACKAGE`);
- a route: started on the phone before plugging (`adb shell am start -a android.intent.action.VIEW -d 'google.navigation:q=LAT,LONG'`, then the phone's own first-use screens), it goes on on the NAC's screen.

## Run

```sh
./nac-emu android-auto                 # one session: discovery, video, clean disconnection; exit code 0 if all came
./nac-emu cockpit                      # the window plugs the phone by itself when the emulator is up
```

One bench at a time: there is one phone and one port 5277.
