# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests of keys.py: bytes emitted, then a pass through the NAC's factory binaries under qemu.

    ../data/venv-ui/bin/python -m pytest keys_test.py -q

The last test needs qemu-arm-static, clang, lld and ../data/rootfs; it is skipped otherwise.
"""
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication

import keys

ROOTFS = Path(__file__).resolve().parent.parent / "data/rootfs"
app = QCoreApplication.instance() or QCoreApplication([])


class FakeBus:
    def __init__(self):
        self.sent, self.commands = [], []
        self.vehicle = {"turn_left": False, "turn_right": False}

    def send_key_raw(self, data, device="vuc_key"):
        self.sent.append((device, data.hex()))

    def car_command(self, line):
        self.commands.append(line)

    def set_vehicle(self, **kw):
        self.vehicle.update(kw)

    def hmi(self):
        return [data for device, data in self.sent if device == "vuc_key"]

    def audio(self):
        return [data for device, data in self.sent if device == "vuc_key2"]


def tap(key_id):
    bus = FakeBus()
    keys.press(bus, key_id)
    keys.release(bus, key_id)
    return bus


def hold(key_id, monkeypatch):
    monkeypatch.setattr(keys, "LONG_S", 0.01)
    bus = FakeBus()
    keys.press(bus, key_id)
    end = time.monotonic() + 1
    while len(bus.hmi()) < 2 and time.monotonic() < end:
        app.processEvents()
    keys.release(bus, key_id)
    return bus


# short press: what the HMI reads on /dev/vuc_key
TAPS = {
    "media": ["05010300", "05010305"],
    "climate": ["05010000", "05010005"],
    "nav": ["05010100", "05010105"],
    "vehicle": ["05010200", "05010205"],
    "phone": ["05010600", "05010605"],
    "apps": ["05010400", "05010405"],
    "amplify": ["05012000", "05012005"],
    "volume": ["05011d00", "05011d05"],
    "voice": ["05011e00", "05011e10"],
    "wheel_vol_up": ["05010c00", "05010c05"],
    "wheel_vol_down": ["05010d00", "05010d05"],
    "wheel_mute": ["05011b00", "05011b05"],
    "src": ["05011100", "05011105"],
    "wheel_phone": ["05011600", "05011605"],
    "wheel": ["05011000", "05011005"],
    "list": ["05010f00", "05010f05"],
    "seek_prev": ["05010b00", "05010b10", "05010b05"],
    "seek_next": ["05010a00", "05010a10", "05010a05"],
}
AUDIO = {"volume", "wheel_vol_up", "wheel_vol_down", "wheel_mute", "src"}


def test_every_nac_key_has_an_expected_tap():
    assert set(TAPS) == {k for k, v in keys.KEYS.items() if v["needs_nac"]}


@pytest.mark.parametrize("key_id", TAPS)
def test_tap(key_id):
    bus = tap(key_id)
    assert bus.hmi() == TAPS[key_id]
    assert bus.audio() == (TAPS[key_id] if key_id in AUDIO else [])


@pytest.mark.parametrize("key_id, expected", [
    ("seek_next", ["05010a00", "05010a02", "05010a0b"]),          # held, then released
    ("wheel_phone", ["05011600", "0501160d", "05011606"]),
    ("voice", ["05011e00", "05011e0f"]),
])
def test_long_press(key_id, expected, monkeypatch):
    assert hold(key_id, monkeypatch).hmi() == expected


@pytest.mark.parametrize("key_id, very_very_long, during, end", [
    ("media", 60, ["05010300", "0501030d", "05010307"], "05010309"),
    ("media", 0.03, ["05010300", "0501030d", "05010307", "05010308"], "05010309"),
    ("seek_next", 0.03, ["05010a00", "05010a02"], "05010a0b"),         # has no longer variant
])
def test_very_long_codes_leave_during_the_press(key_id, very_very_long, during, end, monkeypatch):
    for name, seconds in (("LONG_S", 0.01), ("VERY_LONG_S", 0.02), ("VERY_VERY_LONG_S", very_very_long)):
        monkeypatch.setattr(keys, name, seconds)
    bus = FakeBus()
    keys.press(bus, key_id)
    limit = time.monotonic() + 0.2
    while time.monotonic() < limit:
        app.processEvents()
    assert bus.hmi() == during
    keys.release(bus, key_id)
    assert bus.hmi() == [*during, end]


def test_second_press_and_stray_release_send_nothing():
    bus = FakeBus()
    keys.release(bus, "nav")
    keys.press(bus, "nav")
    keys.press(bus, "nav")
    assert bus.hmi() == ["05010100"]
    keys.release(bus, "nav")


@pytest.mark.parametrize("key_id, steps, expected", [
    ("volume", 2, "05020002"),      # louder
    ("volume", -1, "050200ff"),
    ("wheel", 1, "050201ff"),       # upwards = IPLUS = negative notches
    ("wheel", -1, "05020101"),
])
def test_turn(key_id, steps, expected):
    bus = FakeBus()
    keys.turn(bus, key_id, steps)
    assert bus.hmi() == [expected]
    assert bus.audio() == ([expected] if key_id == "volume" else [])


@pytest.mark.parametrize("key_id, command", [
    ("stop_start", "stop_start"), ("defrost_front", "defrost"), ("recirc", "recirc"),
    ("defrost_rear", "rear_defrost"), ("clim_off", "off"),
])
def test_car_keys_change_the_car_and_send_nothing_to_the_nac(key_id, command):
    bus = tap(key_id)
    assert bus.commands == [command]
    assert bus.sent == []


def test_hazard_toggles_both_indicators():
    bus = tap("hazard")
    assert bus.vehicle == {"turn_left": True, "turn_right": True}
    keys.press(bus, "hazard")
    assert bus.vehicle == {"turn_left": False, "turn_right": False}


def test_disabled_key_does_nothing():
    bus = tap("lock")
    assert keys.KEYS["lock"]["reason"]
    assert bus.sent == bus.commands == []


# ---------------------------------------------------------------- factory binaries under qemu

# (number, press type) that the NAC's launcher and applications subscribe to (read from their code)
REGISTRATIONS = [tuple(int(x, 16) for x in pair.split(":")) for pair in """
00:05 01:00 01:05 01:07 02:05 03:05 04:00 04:05 05:05 06:00 09:05 0a:02 0a:05 0a:0b 0a:10 0b:02 0b:05 0b:0b
0b:10 0e:00 0e:05 0e:06 0e:07 0e:08 0e:0d 0f:00 10:00 11:05 12:00 15:0f 15:10 16:00 16:05 16:06 16:07 16:08
16:0d 18:05 18:0d 1e:0f 1e:10 1f:00 20:05 21:05 22:05 23:05 24:05 25:00 25:01 26:00 26:01 27:00 27:05 27:06
27:07 27:08 27:0d 28:00 2a:05 2b:05 31:1a 31:1b 31:1c 31:1e 32:1c 32:1e
""".split()]

# factory CommandReader::readCommand and SSWFilter, called from a library preloaded into /bin/true
HARNESS = r"""
typedef __SIZE_TYPE__ size_t;
extern void *dlopen(const char *, int);
extern void *dlsym(void *, const char *);
extern char *dlerror(void);
extern int pipe(int *), write(int, const void *, size_t), printf(const char *, ...), fflush(void *);
extern int sscanf(const char *, const char *, ...);
extern char *fgets(char *, int, void *);
extern void *stdin;
extern void _exit(int);

static unsigned char got[5];
static void consume(void *self, const unsigned char *cmd) { for (int i = 0; i < 5; i++) got[i] = cmd[i]; }
static void *consumer_vtable[] = {0, 0, (void *)consume};
static void **consumer = consumer_vtable;

static void die(const char *why) { printf("%s\n", why); fflush(0); _exit(2); }
static void *need(void *lib, const char *name) {
    void *p = dlsym(lib, name);
    if (!p) die(name);
    return p;
}

__attribute__((constructor)) static void run(void) {
    const char *names[] = {"libQt5Core.so.5", "libHmiCommon.so.1", "libHMIMasterLib.so.1"};
    void *libs[3];
    for (int i = 0; i < 3; i++)
        if (!(libs[i] = dlopen(names[i], 0x101))) die(dlerror());
    void *qt = libs[0], *common = libs[1], *master = libs[2];
    void (*notifier_ctor)(void *, int, int, void *) = need(qt, "_ZN15QSocketNotifierC1EiNS_4TypeEP7QObject");
    void (*read_command)(void *, int) = need(master, "_ZN5uifwk7command13CommandReader11readCommandEi");
    void (*filter_ctor)(void *) = need(master, "_ZN11InputEvents9SSWFilterC1Ev");
    void (*set_input)(void *, int, int, int) = need(master, "_ZN11InputEvents9SSWFilter11setSSWInputEiii");
    int (*accept_input)(void *, void *, void *) =
        need(master, "_ZNK11InputEvents9SSWFilter11acceptInputERKNS_10SInputLineERKNS_11SOutputLineE");
    void (*line_ctor)(void *, int, int, int, int, int, void *, int) = need(common,
        "_ZN11InputEvents10SInputLineC1EN6MyEnum19ESteeringwheelTypesENS1_15EFaceplateTypesENS1_9EHnetFluxE"
        "NS1_10EPressTypeENS1_13EAudioContextE5QListI7QStringENS1_25EDisplayContextFilterTypeE");
    void *empty_list = need(qt, "_ZN9QListData11shared_nullE");

    static int notifier[8], filter[16], out[32], lines[256][32];
    int fd[2], count = 0;
    pipe(fd);
    notifier_ctor(notifier, fd[0], 0, 0);
    void *reader[4] = {0, 0, notifier, &consumer};
    filter_ctor(filter);

    char text[64];
    while (fgets(text, sizeof text, stdin)) {
        unsigned number, press, b[4];
        if (sscanf(text, "reg %u %u", &number, &press) == 2 && count < 256) {
            void *list = empty_list;
            line_ctor(lines[count++], 0xf, 0, number, press, 0, &list, 0);
        } else if (sscanf(text, "msg %2x%2x%2x%2x", &b[0], &b[1], &b[2], &b[3]) == 4) {
            unsigned char m[4] = {b[0], b[1], b[2], b[3]};
            write(fd[1], m, 4);
            read_command(reader, fd[0]);
            printf("cmd %02x%02x%02x%02x accept", got[0], got[1], got[2], got[3]);
            set_input(filter, got[1], got[2], (signed char)got[3]);
            for (int i = 0; i < count; i++)
                if (accept_input(filter, lines[i], out) & 0xff) printf(" %d", i);
            printf("\n");
        }
    }
    fflush(0);
    _exit(0);
}
"""
# symbols libHMIMasterLib expects from the executable that loads it
STUBS = ["_ZN11CBlackPanel20sgnBlackPanelRequestEbb", "_ZTV11CBlackPanel", "_ZN11CBlackPanel16staticMetaObjectE",
         "_ZN11CBlackPanel19sgnBacklightRequestEN10NSMWrapper14BacklightStateE",
         "_ZN20GenericServiceClient19sgnInterfaceChangedEv", "_ZN20GenericServiceClient16staticMetaObjectE"]


def factory_accepts(folder, messages):
    """{message: {(number, press type) accepted by the factory filter}}; also checks the bytes read back."""
    source = folder / "harness.c"
    source.write_text(HARNESS + "".join(f'void stub{i}(void) __asm__("{s}");\nvoid stub{i}(void) {{}}\n'
                                        for i, s in enumerate(STUBS)))
    library = folder / "harness.so"
    subprocess.run(["clang", "--target=armv7-linux-gnueabihf", "-mfloat-abi=hard", "-march=armv7-a", "-O1", "-fPIC",
                    "-shared", "-nostdlib", "-fuse-ld=lld", "-o", library, source,
                    ROOTFS / "lib/libdl.so.2", ROOTFS / "lib/libc.so.6"], check=True)
    paths = ["usr/lib", "lib", "usr/lib/ovip/UIFramework/HMIMasterLib", "usr/lib/ovip/AppFwk/Domains"]
    stdin = "".join(f"reg {n} {p}\n" for n, p in REGISTRATIONS) + "".join(f"msg {m}\n" for m in messages)
    out = subprocess.run(["qemu-arm-static", "-L", ROOTFS, "-E",
                          "LD_LIBRARY_PATH=" + ":".join(str(ROOTFS / p) for p in paths),
                          "-E", f"LD_PRELOAD={library}", ROOTFS / "bin/true"],
                         input=stdin, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stdout + out.stderr
    result = {}
    for line in out.stdout.splitlines():
        if line.startswith("cmd "):
            _, read_back, _, *indexes = line.split()
            result[read_back] = {REGISTRATIONS[int(i)] for i in indexes}
    assert set(result) == set(messages), out.stdout
    return result


@pytest.mark.skipif(not (shutil.which("qemu-arm-static") and shutil.which("clang") and shutil.which("ld.lld")
                         and os.path.exists(ROOTFS / "bin/true")), reason="qemu-arm-static, clang, lld or rootfs missing")
def test_factory_binaries_read_and_route_the_messages(tmp_path, monkeypatch):
    emitted = {key_id: tap(key_id).hmi() for key_id in TAPS}
    for key_id in ("seek_next", "wheel_phone", "voice"):
        emitted[key_id] += hold(key_id, monkeypatch).hmi()
    bus = FakeBus()
    keys.turn(bus, "wheel", 1)
    emitted["wheel_up"] = bus.hmi()

    accepted = factory_accepts(tmp_path, sorted({m for messages in emitted.values() for m in messages}))
    routed = {key_id: set().union(*(accepted[m] for m in messages)) for key_id, messages in emitted.items()}
    assert routed == {
        "media": {(0x03, 0x05)},
        "climate": {(0x00, 0x05)},
        "nav": {(0x01, 0x00), (0x01, 0x05)},
        "vehicle": {(0x02, 0x05)},
        "phone": {(0x06, 0x00)},
        "apps": {(0x04, 0x00), (0x04, 0x05)},
        "amplify": {(0x20, 0x05)},
        "volume": set(),            # standby, volume and mute: AudioSystemAdapter, not the HMI
        "wheel_vol_up": set(),
        "wheel_vol_down": set(),
        "wheel_mute": set(),
        "src": {(0x11, 0x05)},
        "voice": {(0x1E, 0x10), (0x1E, 0x0F)},
        "wheel_phone": {(0x16, 0x00), (0x16, 0x05), (0x16, 0x06), (0x16, 0x0D)},
        "wheel": {(0x10, 0x00)},
        "list": {(0x0F, 0x00)},
        "seek_prev": {(0x0B, 0x05), (0x0B, 0x10)},
        "seek_next": {(0x0A, 0x05), (0x0A, 0x10), (0x0A, 0x02), (0x0A, 0x0B)},
        "wheel_up": {(0x31, 0x1A), (0x31, 0x1E)},
    }
