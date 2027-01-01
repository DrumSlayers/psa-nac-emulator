# The dump of your NAC

The emulator runs the software of **your own** head unit. `setup.sh` reads it from a folder of files, the dump, which you make once in the car.

> [!WARNING]
> A dump holds the manufacturer's software and your personal data: contacts, addresses, Wi-Fi keys, phone pairings, the identity and coding of your car, the Android Auto certificates of the unit. **Never publish it, never send it to anyone, never commit it.** The emulator only reads it, on your PC.

## What the emulator reads

| File | What it is | Used for |
|---|---|---|
| `MD5SUMS` | checksum of every file below | checked once by `setup.sh` |
| `system.tar` | the files of the system: `/bin /boot /etc /home /lib /root /sbin /usr /var /Data/mnt-wt /opt/*` (and a log of nac_unchained's feature 06, if there is one) | `data/rootfs`: every part |
| `mmcblk1p2.part0000`, `…0001`, … | eMMC partition 2 (data of the applications: QML, pictures), in pieces of 256 MiB | `data/p2.img`: the factory screens, the full system |
| `mmcblk1p1.part0000` | eMMC partition 1 (raw persistence containers) | the coding of your car, the full system |
| `mtd0.part0000` | NAND partition `mtd0` (persistence) | the coding of your car, the full system |
| `mmcblk1p3.part0000`, … | eMMC partition 3 (writable data) | the full system only |

The other files of a dump of a NAC with a NAND (`mmcblk1boot0`, `mmcblk1boot1`, `mtd1`, `mtd2`, the first 16 MiB of the eMMC, `report.txt`, `log.txt`) are not read by the emulator. Keep them: together they are a backup of your unit.

The table above describes a NAC with a NAND. Newer units (seen on a Corsa F) have no NAND: everything is on the eMMC, in eight partitions. The dump script tells the two apart by itself (is there an `mtd0`?) and copies:

| | NAC with a NAND | NAC with an eMMC only |
|---|---|---|
| always | `mmcblk1boot0`, `mmcblk1boot1`, `mtd0` to `mtd2`, `mmcblk1p1` to `mmcblk1p3` | `mmcblk1boot0`, `mmcblk1boot1`, `mmcblk1p1` to `mmcblk1p7` (`p4`: settings, `/Data/mnt-wt`; `p6`: the system, `/`; use of `p5` and `p7` not known) |
| with `maps` | `mmcblk1p4` | `mmcblk1p8` |

On a NAC with an eMMC only, the coding of your car is in `mmcblk1boot0` instead of `mtd0`, and `setup.sh` and the full system (`system/`) read it there.

A piece is the raw content of the device, cut every 256 MiB: `cat mmcblk1p2.part* > p2.img` gives the partition back.

## Make it

You need a **root shell over SSH** on your NAC. Getting one is outside this project; [open-my-nac](https://github.com/ludwig-v/open-my-nac) is one way. Then, in the car:

1. A FAT32 USB stick of 16 GB or more, alone, in a **data** USB port of the car. The NAC and your PC on the same network (the hotspot of a phone, for instance). With a phone's hotspot, NAC_IP is listed among the devices connected to it. You can also reuse the hotspot of the `open-my-nac` ESP32 if you still have it and connect both your PC and NAC to it.
2. The NAC must stay on during the dump (Ignition on) and the dump takes some time. The dump can take up to an hour and a half without the maps (7.1 GB, took 1 h 22 min). Be aware that the NAC can turn itself off on low 12 V battery voltage if the engine is off. Also be aware that an EV engine also can turn itself off automatically. You need to stay in the car for that time. **With a combustion engine, keep it running, and never in a closed garage** (exhaust gas kills); do not look after the dump while you drive.
3. From the PC:

   ```sh
   ssh root@NAC_IP true                      # the link works
   tools/nac-dump-usb.sh root@NAC_IP         # about 8 GB; add "maps" for the maps partition too (about 33 GB)
   ```

4. Wait for `DONE … the stick can be removed` before you remove the stick or switch the ignition off.
5. On the PC: `cd STICK/nac-dump && md5sum -c MD5SUMS`, everything must say `OK`. Copy the folder to a disk; that copy is what you give to `setup.sh`. Keep that folder where it is: `system/` reads it again through `data/dump` when it builds its images (if you move it, set `NAC_DUMP=/new/path`).

What the script does: the storage of the NAC is only read. The stick, which the NAC mounts read-only, is switched to read-write for the time of the dump, then back. The dump runs on the NAC itself: if the Wi-Fi drops, running the same command again resumes the follow-up, or the dump at the missing piece.

| Message | What to do |
|---|---|
| `exactly one FAT32 stick must be plugged in…` | use a data port, one stick only. `ssh root@NAC_IP mount` shows what the NAC sees. |
| `FAILED storage error` | **Stop**, do not run it again; read `dmesg` and `nac-dump/log.txt`. |
| `FAILED read-back differs` | run the same command once more, only the bad pieces are copied again. |
| `FAILED incomplete, missing: X` | X could not be copied, the rest is good. |
| `FAILED stick too small` | take a bigger stick. |
| `FAILED unknown storage` | the script does not know the partitions of this NAC, no partition was copied. Compare `report.txt` on the stick (`/proc/partitions` and `/proc/mtd` of your NAC) with the table above. |
| `the dump stopped without a result` | stick removed or NAC restarted: put the stick back, run it again, finished pieces are kept. |
| `DONE N files copied and read back…` | the stick can be removed. |

## How far this was tried

- One real dump was made on 2026-12-22 on a Peugeot 508 II (firmware 44.07.33.32), with an earlier form of this script that wrote the same files: 31 files, 7.1 GB, 1 h 22 min. It is the dump this emulator was built and tested with.
- The script never reads a device with `dd skip=`: the NAC's busybox gets it wrong beyond 4 GiB, copying other data without any error. It opens each device once and reads it in sequence.
- The current version was run on 2026-12-25 against a stand-in on a PC: the busybox of that dump (1.21.1) under qemu, files in place of the devices, a folder in place of the stick. A complete dump of 13 files with partitions in two and three pieces, compared byte for byte with the devices and the files; a second run, which copied nothing again; a damaged piece, reported by the read-back then copied again alone; a removed piece, copied again alone; a stick too small, refused before anything was written; no stick and two sticks; the SSH link cut for a while; a storage error in the kernel log; two commands at once; the dump killed half-way, then resumed. **The current version has not yet been run on a real NAC.** Watch the first minutes, and check `MD5SUMS` on the PC.
- NAC with an eMMC only: one real dump was made on 2026-12-31 on a Corsa F, with a form of this script whose list of partitions was fixed to that unit: 34 files, 8 GB, 31 min. The detection of the storage was added afterwards and only run against a stand-in on a PC (busybox 1.37), for both kinds of NAC, with and without `maps`: every image was identical to its device, and the checksums for a NAC with a NAND were those of the script before the change.
- A NAC of another generation or firmware may name its partitions differently: `ssh root@NAC_IP cat /proc/partitions /proc/mtd` before you start, and compare with the table above.
