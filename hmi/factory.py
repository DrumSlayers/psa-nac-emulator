#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""The factory HMI programs of the NAC under qemu-arm (user mode), one screen, one virtual car.

usage: factory.py [--run-dir DIR] [--page PAGE] [--stock] [--gpu] [--bind HOST:NAC]... [--preload [PROGRAM=]LIB]...
                [--run CMD]... [--car CHOICE] [--coding NAME=HEX]... [PROGRAM...]  (foreground; SIGTERM stops everything)

Runs: the factory SensorFramework with the virtual car (../car/virtual-sf.sh), the native Wayland
compositor screend, a stand-in for the vehicle microcontroller (/dev/vuc_*) and each PROGRAM (names
of PROGRAMS, default DEFAULT) in a bubblewrap sandbox whose root is build/sysroot.
Those of LATER start one by one once the first page is on screen; until one is up, its key shows the
NAC's "loading" box.

RUN (default $XDG_RUNTIME_DIR/nac-emu-hmi):
  screen/frame screen/ctl   picture and touch (see src/screend.c)
  keys.sock                 lines "key NAME down|up", "vuckey HEX", "car COMMAND"
  car/bsi.log car/control   the virtual car (../car/README.md)
  log/NAME.log              one per program
Your own changes, without touching build/: --bind puts a file or directory of the PC at a path of the NAC (a QML
file over the factory one, a library, a program), --preload adds a library of the NAC to LD_PRELOAD of one PROGRAM
or of all, --run starts an ARM command line in the NAC once its sandbox is up (log/run-N.log).
--coding gives one key of the car's coding another value for this run (names: the registry of the NAC,
/usr/share/ovip/Si/*EmbRegistryIDs.csv of your dump): the options and applications a car does not have.
RUN/coding.txt, one NAME=HEX per line, is kept between runs and read at each start.
--car BRAND/MODEL/POWERTRAIN puts the NAC in another car (nac-emu cars lists them; default NAC_CAR): its coding and
the simulated car follow (../car/models.py). Kept in RUN/car-choice.txt; --car dump forgets it. The values of
RUN/coding.txt win over the car's.
Feature 51 (applications menu, settings page), when build/nac exists, is the one installed there, where its daemon
runs: what the page changes stays there. --stock shows the factory menu.
  ready                     written once the page's window is there and the programs have finished starting
                            (seconds since start; log/ready.log tells how that was decided)
At the stop, the screen, the sockets and ready are removed; log/, car/*.log and coding.txt stay.
The programs draw with the PC's graphics card when it can be used (graphics_card() below), else in software.
Environment: NAC_BSI, a script that replaces ../car/bsi.py (same options); it runs with a private /tmp.
NAC_GPU=0: always in software; NAC_GPU=1, as --gpu: with virgl_test_server, without asking it what it draws with.
"""
import argparse, contextlib, fcntl, json, os, resource, selectors, shutil, signal, socket, struct, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
BUILD = f"{HERE}/build"
BSI = f"{HERE}/../car/virtual-sf.sh"
ERG = f"{HERE}/../cluster-media/erg"
sys.path.insert(0, f"{HERE}/../car")
import models  # noqa: E402

SETTINGS = "/opt/nac-unchained/features/51-settings-app"
MENU = "/mnt/mmc_ovip/media/datastore/ui/HMIApplications/Conn/Internet/qml/InternetHMILib/INTERNET_0006SkinLogic.qml"

APP = "/usr/bin/ovip"
WAYLAND = ["-platform", "wayland"]
# name -> program (ARM, path in the NAC), in start order. The applications of the Wave1 QML set have
# their own import path, as in their systemd units.
PROGRAMS = {
    "nsm": ["/usr/bin/NodeStateManager"],
    "core": [f"{APP}/AppFwk/ApplicationFwkCore"],
    "zones": [f"{APP}/UIFramework/ZoneManagement/SurfaceManager"],
    "master": [f"{APP}/UIFwkMasterProcess/UIFwkMasterProcess", *WAYLAND],
    "hmi": [f"{APP}/HMIInternalApplication/HMIInternalApplication", *WAYLAND],
    "climate": [f"{APP}/Vehicle/ClimateApplication/ClimateApplication", *WAYLAND],
    "apps": [f"{APP}/Conn/InternetApplication", *WAYLAND],
    "settings": [f"{APP}/Settings/SettingsApp", *WAYLAND],
    "drive": [f"{APP}/Vehicle/DriveApplication/DriveApplication", *WAYLAND],
    "radio": [f"{APP}/Radio/RadioApp", *WAYLAND],
    # the GENIVI daemon of the car, without audio hardware: the sources menu of the radio page stays shut
    # until its bus name is owned; the menu itself and the audio settings belong to AudioApp
    "audiomanager": ["/usr/bin/AudioManager", "-c/usr/lib/libpluginController.so", "-r/usr/lib/audiomanager/routing",
                     "-l/usr/lib/audiomanager/command"],
    "audio": [f"{APP}/Audio/AudioApp", *WAYLAND],
    "phone": [f"{APP}/Conn/PhoneApplication", *WAYLAND],
    "system": [f"{APP}/SSWHmi/HMISystemApplication", *WAYLAND],
    # engineering menu, opened by a very long press of a key: the application asks the daemon whether the menu is
    # enabled before it shows anything. In the car systemd starts the application on a file the daemon creates
    "semd": ["/usr/bin/sem_dm_server"],
    "sem": ["/usr/share/ovip/SEMApplication/SEMApplication", *WAYLAND],
}
WAVE1 = {"apps", "settings", "system", "phone", "sem"}
# started one by one once the first page is on screen, to show that page sooner
LATER = ["drive", "radio", "audiomanager", "audio", "phone", "settings", "semd", "sem"]
QUIET, SETTLE = 3, 120      # seconds: see start(), where "ready" is written
DEFAULT = ["nsm", "core", "zones", "master", "hmi", "climate", "apps", *LATER]

# first page -> its program in PROGRAMS, systemd unit of its application
PAGES = {"apps": ("apps", "ovip-sys-conn-internet-app"), "climate": ("climate", "ovip-sys-veh-climate"),
         "config": ("settings", "ovip-sys-hmi-settings")}

# /dev/vuc_NAME (driver ntw.ko of the car): SOCK_SEQPACKET, one message per read and write
VUC = "can sys key key2 pers swl aud dia rad spy canspy engsnd tra rtp test".split()
KEYS = {name: number for number, name in enumerate("climate nav car media apps config phone".split())}
PRESS, SHORT, LONG, VERY_LONG, VERY_VERY_LONG, RELEASE = 0, 5, 6, 7, 8, 9
# (seconds held, press type) sent during the press. ASSUMED: the real thresholds are in the VuC's firmware
VERY_LONG_TYPES = (5, VERY_LONG), (10, VERY_VERY_LONG)
GONE = object()          # owner of a key that is down, once its client has left
USER_ON = bytes([0xC1, 0x02, 0x02])      # answer to the lifecycle reader of libNodeStateMachine

ENV = {
    "HOME": "/home/root",
    "XDG_RUNTIME_DIR": "/run/nac/screen",
    "WAYLAND_DISPLAY": "wayland",
    "DBUS_SYSTEM_BUS_ADDRESS": "unix:path=/run/nac/car/sysbus",
    "DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/nac/car/sysbus",
    "QT_PLUGIN_PATH": "/usr/lib/ovip/AppFwk/Core:/usr/lib/ovip/AppFwk/Domains:/usr/lib/ovip/UIFramework:/usr/lib/qt5/plugins",
    "QML2_IMPORT_PATH": "/usr/lib/qt5/qml/Wave2",
    "OVIP_UIFWK_WELCOME_ANIMATION": "0",
    "LIBGL_ALWAYS_SOFTWARE": "1",
    "IIO_DIR": "/run/erg/images",
    "DLT_LOCAL_PRINT_MODE": "FORCE_ON",
    "LC_ALL": "C",
    "LD_PRELOAD": "/usr/lib/arm-linux-gnueabihf/libwayland-egl.so.1 /run/lib/libvucshim.so /run/erg/pcl_erg.so",
}


def sandbox(run, car_pid, settings, binds=()):
    """bwrap command of the NAC's sandbox: build/sysroot as root, in the car's namespaces so that /tmp,
    where SensorFramework listens, is the same. Writes to the root are discarded. Every program then
    joins this one sandbox, as on the car (they look at each other in /proc)."""
    cmd = ["nsenter", "-t", str(car_pid), "--user", "--mount", "--preserve-credentials", "--",
           "bwrap", "--die-with-parent", "--overlay-src", f"{BUILD}/sysroot", "--tmp-overlay", "/",
           "--dev", "/dev", "--bind", f"{run}/shm", "/dev/shm", "--bind", "/proc", "/proc", "--bind", "/tmp", "/tmp",
           "--bind", f"{run}/nac-run", "/run",
           "--bind", run, "/run/nac", "--bind", f"{run}/vuc", "/run/vuc", "--ro-bind", f"{BUILD}/lib", "/run/lib",
           "--ro-bind", ERG, "/run/erg", "--ro-bind", f"{BUILD}/p2", "/mnt/mmc_ovip",
           # as media-datastore.service: one tree, so that a file mounted over the first path shows in the second
           "--tmpfs", "/media", "--symlink", "/mnt/mmc_ovip/media/datastore", "/media/datastore",
           "--ro-bind", "/usr/bin/qemu-arm-static", "/host/qemu"]
    if settings:        # as hmi-boot.sh does at boot
        cmd += ["--ro-bind", f"{BUILD}/nac{SETTINGS}", SETTINGS, "--ro-bind", f"{BUILD}/nac{SETTINGS}/menu.qml", MENU]
    for host, path in binds:
        cmd += ["--ro-bind", host, path]
    # some programs check that the device nodes exist before opening them
    for name in [f"vuc_{n}" for n in VUC] + ["galcore"]:
        cmd += ["--dev-bind", "/dev/null", f"/dev/{name}"]
    return cmd


def graphics_card(path):
    """(whether the PC can draw for the programs, a line that says with what or why not). The server opens its socket
    even where OpenGL does not work, and Mesa also offers OpenGL without a card, in software. So a server is started
    for a moment on the socket `path` and asked for its capabilities, which hold the name of what it draws with."""
    create_renderer, get_caps2 = 8, 9           # requests of the server's protocol (vtest): length, number, data
    name_at, name_size = 696, 64                # `renderer` in struct virgl_caps_v2, which only ever grew at its end
    if not shutil.which("virgl_test_server"):
        return False, "virgl_test_server (virglrenderer) is not installed"
    server = subprocess.Popen(["setpriv", "--pdeathsig", "KILL", "--", "virgl_test_server", "--use-egl-surfaceless",
                               "--socket-path", path], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, start_new_session=True)
    reply = b""
    try:
        end = time.monotonic() + 5
        while not os.path.exists(path) and server.poll() is None and time.monotonic() < end:
            time.sleep(0.01)
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(5)
            s.connect(path)
            s.sendall(struct.pack("<2I", 4, create_renderer) + b"nac\0" + struct.pack("<2I", 0, get_caps2))
            while len(reply) < 8 + name_at + name_size:         # 8: length and number of the answer
                chunk = s.recv(65536)
                if not chunk:
                    break
                reply += chunk
    except OSError:
        pass                        # no OpenGL: the server hangs up (or has ended, or does not answer)
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(server.pid, signal.SIGKILL)
        server.wait()
        with contextlib.suppress(FileNotFoundError):
            os.unlink(path)
    if not reply:
        return False, "virgl_test_server finds no usable OpenGL on this PC"
    name = reply[8 + name_at:8 + name_at + name_size].partition(b"\0")[0].decode(errors="replace")
    if not name:
        return False, "virgl_test_server does not tell what it draws with"
    if any(word in name.lower() for word in ("llvmpipe", "softpipe", "swrast", "swiftshader", "software")):
        return False, f"the OpenGL of this PC has no graphics card ({name})"
    return True, name


def built(name, *options):
    """build/NAME.so of src/NAME.c, built when its source changed"""
    lib, source = f"{BUILD}/{name}.so", f"{HERE}/src/{os.path.basename(name).removeprefix('lib')}.c"
    if not os.path.exists(lib) or os.path.getmtime(lib) < os.path.getmtime(source):
        subprocess.run([f"{HERE}/../tools/zig", "cc", *options, "-O2", "-shared", "-fPIC", "-o", lib, source, "-ldl"],
                       check=True)
    return lib


def virgl_caps():
    """The preload of the PC's graphics server (a library of the PC, not of the NAC)."""
    if not shutil.which("virgl_test_server"):
        sys.exit("--gpu needs virgl_test_server, which comes with virglrenderer (Debian: package virgl-server)")
    return built("libvirglcaps")


def inside(holder, argv, env=ENV):
    """ARM command line `argv` in the sandbox of process `holder`"""
    env = [word for item in env.items() for word in ("-E", "=".join(item))]
    return ["nsenter", "-t", str(holder), "--user", "--mount", "--preserve-credentials", "--root", "--wd", "--",
            "/host/qemu", "-cpu", "cortex-a9", *env, *argv]


def program(holder, name, unit, preloads=()):
    """PROGRAMS[name] in the sandbox of process `holder`; preloads: (program or None for all, library)"""
    env = {**ENV, "QML2_IMPORT_PATH": "/usr/lib/qt5/qml/Wave1"} if name in WAVE1 else dict(ENV)
    if name in ("master", "settings"):
        env.update(LUC_UNIT=unit, LD_PRELOAD=f"/run/lib/libluc.so {env['LD_PRELOAD']}")
    if name == "drive":
        env["LD_PRELOAD"] = f"/run/lib/libsprites.so {env['LD_PRELOAD']}"
    for target, lib in preloads:
        if target in (None, name):
            env["LD_PRELOAD"] = f"{lib} {env['LD_PRELOAD']}"
    return inside(holder, PROGRAMS[name], env)


class Factory:
    def __init__(self, run):
        self.run = run
        self.procs = {}
        self.sel = selectors.DefaultSelector()
        self.vuc = {}            # channel -> connected sockets
        self.pending = []        # (time, channel, message)
        self.held = {}           # front panel key -> (time it went down, client)
        self.partial = {}        # keys client -> line not yet ended

    def spawn(self, name, argv, **kw):
        """In its own session (a Ctrl-C reaches this script only, which stops everything in order), and killed by
        the kernel if this script dies without stopping it: SIGKILL and OOM left programs running for hours."""
        log = open(f"{self.run}/log/{name}.log", "wb")
        self.procs[name] = subprocess.Popen(["setpriv", "--pdeathsig", "KILL", "--", *argv], stdin=subprocess.DEVNULL,
                                            stdout=log, stderr=log, start_new_session=True, **kw)
        return self.procs[name]

    def wait_for(self, what, test, timeout=30.0):
        end = time.monotonic() + timeout
        while not test():
            dead = [n for n, p in self.procs.items() if p.poll() is not None and not n.startswith("run-")]
            if dead or time.monotonic() > end:
                raise RuntimeError(f"{what}: {'died: ' + ', '.join(dead) if dead else 'timeout'}, see {self.run}/log")
            self.serve(0.05)

    def bus_names(self):
        out = subprocess.run(["dbus-send", f"--bus=unix:path={self.run}/car/sysbus", "--print-reply",
                              "--dest=org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus.ListNames"],
                             capture_output=True, text=True).stdout
        return out

    # ------------------------------------------------------------------ microcontroller
    def listen(self, path, kind, tag):
        s = socket.socket(socket.AF_UNIX, kind)
        s.bind(path)
        s.listen(32)
        self.sel.register(s, selectors.EVENT_READ, ("accept", tag))

    def send(self, channel, message):
        for s in self.vuc.get(channel, []):
            try:
                s.send(message, socket.MSG_DONTWAIT | socket.MSG_NOSIGNAL)
            except OSError:
                pass

    def car_command(self, line):
        """A line for the car's FIFO. Opened without waiting: with the car's reader gone, a plain open blocked forever."""
        try:
            fd = os.open(f"{self.run}/car/control", os.O_WRONLY | os.O_NONBLOCK)
        except OSError as e:
            print(f"car command {line!r} lost: {e}", flush=True)
            return
        with os.fdopen(fd, "w") as f:
            f.write(line + "\n")

    def cancel(self, number):
        """Takes what a key still had to send out of pending; returns how many messages."""
        waiting = [p for p in self.pending if p[1] == "key" and p[2][2] == number]
        for item in waiting:
            self.pending.remove(item)
        return len(waiting)

    def let_go(self, client):
        """A client that leaves with a key down: no very long press leaves without it (Ctrl-C during "key car 12"
        opened the engineering menu), and one that has begun ends. Before that the key waits for its "up", which may
        come from another connection."""
        for name in [n for n, (_, owner) in self.held.items() if owner is client]:
            if self.cancel(KEYS[name]) == len(VERY_LONG_TYPES):
                self.held[name] = self.held[name][0], GONE
            else:
                del self.held[name]
                self.send("key", bytes([5, 1, KEYS[name], RELEASE]))

    def key_line(self, line, client=None):
        words = line.split()
        if not words:
            return
        if words[0] == "car":
            self.car_command(" ".join(words[1:]))
        elif words[0] in ("vuckey", "vuckey2") and len(words) == 2:
            message = bytes.fromhex(words[1])
            if words[0] == "vuckey" and message[:2] == b"\x05\x01" and message[3:4] in (b"\x05", b"\x06", b"\x09"):
                self.cancel(message[2])             # released, in raw bytes
                for name in [n for n in self.held if KEYS[n] == message[2]]:
                    del self.held[name]
            self.send("key" if words[0] == "vuckey" else "key2", message)
        elif words[0] == "key" and len(words) == 3:
            name, down = words[1], words[2] == "down"
            if name in ("volume+", "volume-"):
                if down:
                    self.send("key2", bytes([5, 2, 0, 1 if name == "volume+" else 0xFF]))
            elif name in KEYS:
                now = time.monotonic()
                waiting = self.cancel(KEYS[name])
                if down:
                    self.held[name] = now, client
                    self.pending += [(now + s, "key", bytes([5, 1, KEYS[name], t])) for s, t in VERY_LONG_TYPES]
                    self.send("key", bytes([5, 1, KEYS[name], PRESS]))
                elif name in self.held:
                    since, owner = self.held.pop(name)
                    press = LONG if now - since >= 0.8 else SHORT
                    if waiting == len(VERY_LONG_TYPES) or owner is GONE:    # else a very long type has left already
                        self.send("key", bytes([5, 1, KEYS[name], press]))
                    self.send("key", bytes([5, 1, KEYS[name], RELEASE]))

    def serve(self, timeout):
        now = time.monotonic()
        for item in [p for p in self.pending if p[0] <= now]:
            self.pending.remove(item)
            self.send(item[1], item[2])
        for key, _ in self.sel.select(timeout):
            kind, tag = key.data
            if kind == "accept":
                s = key.fileobj.accept()[0]
                self.sel.register(s, selectors.EVENT_READ, ("vuc" if tag != "keys" else "keys", tag))
                if tag != "keys":
                    self.vuc.setdefault(tag, []).append(s)
                continue
            try:
                data = key.fileobj.recv(4096)
            except OSError:
                data = b""
            if not data:
                self.sel.unregister(key.fileobj)
                if kind == "vuc":
                    self.vuc[tag].remove(key.fileobj)
                self.partial.pop(key.fileobj, None)
                self.let_go(key.fileobj)
                key.fileobj.close()
            elif kind == "keys":
                *lines, self.partial[key.fileobj] = (self.partial.get(key.fileobj, b"") + data).split(b"\n")
                for line in lines:
                    self.key_line(line.decode(errors="replace"), key.fileobj)
            else:
                print(f"{time.monotonic():.3f} vuc {tag} rx {data.hex()}", file=self.vuclog)
                if tag == "sys" and data[:1] == b"\xc1" and not any(data[1:]):
                    self.pending += [(now + d, "sys", USER_ON) for d in (0.5, 5.0, 20.0)]

    # ------------------------------------------------------------------ run
    def start(self, programs, page, settings, binds=(), preloads=(), commands=(), coding=(), gpu=None, car=None):
        """gpu: whether the PC's graphics card draws; None: when it can"""
        run = self.run
        started = time.monotonic()
        # first: a script waiting for RUN/ready must not see the one of a previous run
        with contextlib.suppress(FileNotFoundError):
            os.unlink(f"{run}/ready")
        # the coding preload is used where it is built: a copy made at setup would miss its later changes
        subprocess.run(["make", "-s", "-C", os.path.dirname(ERG), "erg"], check=True)
        for name in ("log", "car"):
            shutil.rmtree(f"{run}/{name}", ignore_errors=True)
        self.clean()
        for d in ("log", "car", "screen", "vuc", "shm", "nac-run/nac", "nac-run/vuc", "nac-run/lib", "nac-run/erg"):
            os.makedirs(f"{run}/{d}")
        with open(f"{run}/nac-run/vuc.sync_state", "w") as f:
            f.write("1")
        if coding:      # read by the preload of the car's coding (../cluster-media/erg/pcl_erg.c)
            kept = {}
            with contextlib.suppress(FileNotFoundError), open(f"{run}/coding.txt") as f:
                kept = dict(line.strip().split("=", 1) for line in f if "=" in line)
            kept.update(item.split("=", 1) for item in coding)
            with open(f"{run}/coding.txt", "w") as f:
                f.writelines(f"{name}={value}\n" for name, value in kept.items() if value)
        # another car: the preload reads the user's values and then the car's, and the simulated car reads NAC_CAR
        choice = models.kept(run, car)
        os.environ["NAC_CAR"] = choice
        if choice:
            user = ""
            with contextlib.suppress(FileNotFoundError), open(f"{run}/coding.txt") as f:
                user = f.read()
            with open(f"{run}/coding.car.txt", "w") as f:
                f.write(models.layered(user, choice))
            binds = [*binds, (f"{run}/coding.car.txt", "/run/nac/coding.txt")]
            print(f"car: {models.describe(choice)}", flush=True)
        self.vuclog = open(f"{run}/log/vuc.log", "w", buffering=1)
        for name in VUC:
            self.listen(f"{run}/vuc/{name}", socket.SOCK_SEQPACKET, name)
        self.listen(f"{run}/keys.sock", socket.SOCK_STREAM, "keys")
        car = [BSI, f"{run}/climate.sock", "--run-dir", f"{run}/car"]
        if os.environ.get("NAC_BSI"):
            # another virtual car (same options as ../car/bsi.py), put in its place for the car's sandbox only
            car = ["bwrap", "--dev-bind", "/", "/", "--ro-bind", os.path.abspath(os.environ["NAC_BSI"]),
                   os.path.join(os.path.dirname(BSI), "bsi.py"), "--", *car]
        self.spawn("car", car)
        self.spawn("screen", [f"{BUILD}/screend", f"{run}/screen"])
        self.wait_for("virtual car", lambda: os.path.exists(f"{run}/car/ready")
                      and os.path.exists(f"{run}/screen/ctl"))
        with open(f"{run}/car/sf.pid") as f:
            car_pid = int(f.read())
        info, info_w = os.pipe()
        if settings:
            self.spawn("settingsd", [f"{HERE}/../tools/nac-shell.sh", f"{BUILD}/nac", f"exec {SETTINGS}/nacu51-settingsd"])
        if gpu is None:
            gpu, what = graphics_card(f"{run}/virgl.sock")
            print(f"drawing {'with the graphics card' if gpu else 'in software'}: {what}", flush=True)
        if gpu:
            # the programs' Mesa sends its drawing commands to this server of the PC, which draws with the graphics
            # card (virgl); the path of the socket is fixed in that Mesa, and src/virglcaps.c says why the preload
            self.spawn("gpu", ["virgl_test_server", "--use-egl-surfaceless", "--socket-path", f"{run}/virgl.sock"],
                       env={**os.environ, "LD_PRELOAD": virgl_caps()})
            self.wait_for("graphics server", lambda: os.path.exists(f"{run}/virgl.sock"))
            binds = [*binds, (f"{run}/virgl.sock", "/tmp/.virgl_test")]
            ENV["GALLIUM_DRIVER"] = "virpipe"
            # one drawing thread per program: that Mesa talks to the server on one socket without a lock, and
            # the programs with several windows (one thread each) mixed their commands on it
            ENV["QSG_RENDER_LOOP"] = "basic"
        self.spawn("sandbox", sandbox(run, car_pid, settings, binds) + ["--info-fd", str(info_w), "--chdir", "/tmp", "--",
                                                      "/host/qemu", "/bin/sleep", "2147483647"], pass_fds=[info_w])
        os.close(info_w)
        with os.fdopen(info) as f:
            text = ""
            while not text.rstrip().endswith("}"):      # bwrap keeps the descriptor open
                line = f.readline()
                if not line:
                    raise RuntimeError(f"sandbox failed, see {self.run}/log/sandbox.log")
                text += line
            holder = json.loads(text)["child-pid"]

        def mounted():      # bwrap reports the pid before the root is set up: wait for its exec
            with open(f"/proc/{holder}/cmdline", "rb") as f:
                return f.read().startswith(b"/host/qemu\0")
        self.wait_for("sandbox", mounted)
        if settings:        # the car tab of the settings feature (not published) reads the virtual car as the factory programs do
            self.spawn("card", inside(holder, [f"{SETTINGS}/nacu51-card"],
                                      {"DBUS_SYSTEM_BUS_ADDRESS": ENV["DBUS_SYSTEM_BUS_ADDRESS"]}))
        for number, command in enumerate(commands, 1):
            self.spawn(f"run-{number}", inside(holder, command.split()))
        built("lib/libsprites", "-target", "arm-linux-gnueabihf.2.18", "-mcpu=cortex_a9", "-s", "-Wl,-z,lazy")
        first, unit = PAGES[page]
        later = [name for name in programs if name in LATER and name != first]
        for name in [name for name in programs if name not in later]:
            self.spawn(name, program(holder, name, unit + ".service", preloads))
            if name == "core":
                self.wait_for("application framework",
                              lambda: '"com.ovip.afw.ApplicationExecutionControl"' in self.bus_names())
            else:
                end = time.monotonic() + 1.0
                while time.monotonic() < end:
                    self.serve(0.1)
        print(f"programs started after {time.monotonic() - started:.1f} s", flush=True)
        # The page's window comes first, its content and the programs of LATER after it: for a minute the run then
        # takes several processors, and a key pressed in that minute waits for it. So "ready" is written only once
        # the programs have been quiet for QUIET seconds in a row, or SETTLE seconds after the last one was started.
        # Quiet: less than a fifth of one processor used together (about 5 % at rest), and at most one thread
        # that wants a processor: on a PC busy with something else they get little of it and still have work.
        shown, ready, retry, quiet, limit, before = False, False, time.monotonic(), 0, None, None
        decided = open(f"{run}/log/ready.log", "w", buffering=1)
        while True:
            self.serve(0.2)
            now = time.monotonic()
            if shown and later and now >= retry:
                retry = now + 1.0
                name = later.pop(0)
                self.spawn(name, program(holder, name, unit + ".service", preloads))
            elif not shown and now >= retry:
                retry = now + 0.5
                if any(row.startswith("1280x720+320+0 ") for row in self.surfaces()):
                    shown = True
                    print(f"page shown after {now - started:.1f} s", flush=True)
            elif shown and not ready and now >= retry:
                retry = now + 1.0
                limit = limit or now + SETTLE
                used, wanting = self.activity()
                share = None if before is None else (used - before[0]) / (now - before[1])
                before, quiet = (used, now), quiet + 1 if share is not None and share <= 0.2 and wanting <= 1 else 0
                decided.write(f"{now - started:.1f} s: {'-' if share is None else format(share, '.2f')} processors "
                              f"used, {wanting} threads wanting one, quiet for {quiet} s\n")
                if quiet >= QUIET or now >= limit:
                    ready = True
                    print(f"ready after {now - started:.1f} s" + ("" if quiet >= QUIET else
                          f": the programs are still busy {SETTLE} s after the last one was started"), flush=True)
                    decided.close()
                    with open(f"{run}/ready", "w") as f:
                        f.write(f"{now - started:.1f}\n")
            for name, proc in list(self.procs.items()):
                if proc.poll() is not None:
                    print(f"{name} ended with status {proc.returncode}", flush=True)
                    del self.procs[name]
                    if name in ("car", "screen", "sandbox"):
                        return

    def activity(self):
        """(processor time used so far, threads that want a processor now) of every program of this run: the
        descendants of this process."""
        used, children = {}, {}
        for pid in filter(str.isdigit, os.listdir("/proc")):
            try:
                with open(f"/proc/{pid}/stat") as f:
                    fields = f.read().rpartition(")")[2].split()
            except OSError:
                continue                    # gone since the listing
            used[int(pid)] = (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")
            children.setdefault(int(fields[1]), []).append(int(pid))
        total, wanting, todo = 0.0, 0, children.get(os.getpid(), [])
        while todo:
            pid = todo.pop()
            total += used[pid]
            todo += children.get(pid, [])
            try:
                for thread in os.listdir(f"/proc/{pid}/task"):
                    with open(f"/proc/{pid}/task/{thread}/stat") as f:
                        wanting += f.read().rpartition(")")[2].split()[0] == "R"
            except OSError:
                pass                        # ended meanwhile
        return total, wanting

    def surfaces(self):
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(2)
            s.connect(f"{self.run}/screen/ctl")
            s.sendall(b"surfaces\n")
            out = b""
            while not out.endswith(b".\n"):
                chunk = s.recv(4096)
                if not chunk:       # screend gone mid-reply: recv gives b"" at once, forever
                    raise ConnectionError(f"the compositor closed screen/ctl, see {self.run}/log/screen.log")
                out += chunk
        return out.decode().splitlines()[:-1]

    def clean(self):
        """What only a running NAC uses: the screen (its picture is 5.5 MB of RAM in $XDG_RUNTIME_DIR), the sockets,
        ready. log/, the car's logs and coding.txt stay."""
        for name in ("screen", "vuc", "shm", "nac-run"):
            shutil.rmtree(f"{self.run}/{name}", ignore_errors=True)
        for name in ("keys.sock", "climate.sock", "virgl.sock", "ready"):
            with contextlib.suppress(FileNotFoundError):
                os.unlink(f"{self.run}/{name}")
        with contextlib.suppress(FileNotFoundError):
            for entry in os.scandir(f"{self.run}/car"):
                if not entry.name.endswith(".log"):
                    os.unlink(entry.path)

    def stop(self):
        # a second Ctrl-C (or a SIGTERM) during a stop of 5 to 20 s aborted it, and the programs not yet
        # signalled kept running
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(number, signal.SIG_IGN)

        def signal_group(proc, number):
            with contextlib.suppress(ProcessLookupError):
                os.killpg(proc.pid, number)

        def end(names):
            end_by = time.monotonic() + 5
            procs = [(name, self.procs.pop(name)) for name in names if name in self.procs]
            for name, proc in procs:
                # unshare ignores SIGTERM; its --kill-child then ends the daemon
                signal_group(proc, signal.SIGKILL if name == "settingsd" else signal.SIGTERM)
            for _, proc in procs:
                try:
                    proc.wait(max(0, end_by - time.monotonic()))
                except subprocess.TimeoutExpired:
                    signal_group(proc, signal.SIGKILL)
                    proc.wait()

        # applications first and together, the car (bus, /tmp) last
        end([name for name in self.procs if name not in ("car", "screen", "sandbox")])
        for name in ("sandbox", "screen", "car"):
            end([name])
        self.clean()


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--run-dir", default=f"{os.environ.get('XDG_RUNTIME_DIR', '/tmp')}/nac-emu-hmi", metavar="DIR",
                   help="run directory: screen, keys.sock, car/, log/ (default $XDG_RUNTIME_DIR/nac-emu-hmi)")
    p.add_argument("--page", default="apps", choices=list(PAGES), help="first application on screen")
    p.add_argument("--stock", action="store_true", help="the applications menu without feature 51")
    p.add_argument("--bind", action="append", default=[], metavar="HOST:NAC",
                   help="file or directory of the PC shown at this path of the NAC, read only (repeatable)")
    p.add_argument("--preload", action="append", default=[], metavar="[PROGRAM=]LIB",
                   help="library (path in the NAC) put first in LD_PRELOAD of PROGRAM, or of every program (repeatable)")
    p.add_argument("--run", action="append", default=[], metavar="CMD",
                   help="ARM command line started in the NAC once its sandbox is up (repeatable)")
    p.add_argument("--car", default=os.environ.get("NAC_CAR"), metavar="CHOICE",
                   help="another car, BRAND/MODEL/POWERTRAIN (nac-emu cars); dump: the dump's again")
    p.add_argument("--coding", action="append", default=[], metavar="NAME=HEX",
                   help="one key of the car's coding with another value (repeatable; NAME= removes it)")
    p.add_argument("--gpu", action="store_true", default={"0": False, "1": True}.get(os.environ.get("NAC_GPU")),
                   help="insist on drawing with virgl_test_server (of virglrenderer); also NAC_GPU=1. By default it is "
                        "used when it has a graphics card; NAC_GPU=0: never")
    p.add_argument("programs", nargs="*", metavar="PROGRAM", help=f"among {', '.join(PROGRAMS)}")
    args = p.parse_args()
    for name in args.programs:
        if name not in PROGRAMS:
            p.error(f"unknown program {name}")
    binds = [(os.path.abspath(host), path) for host, _, path in (b.rpartition(":") for b in args.bind)]
    for host, path in binds:
        if not os.path.exists(host) or not path.startswith("/"):
            p.error(f"--bind {host}:{path}: HOST must exist and NAC be an absolute path")
    for item in args.coding:
        name, _, value = item.partition("=")
        if not name or not all(c in "0123456789abcdefABCDEF" for c in value) or len(value) % 2:
            p.error(f"--coding {item}: NAME=HEX")
    if args.car is not None:
        try:
            models.parse(args.car)
        except ValueError as e:
            p.error(f"--car: {e}")
    preloads = [(name or None, lib) for name, _, lib in (x.rpartition("=") for x in args.preload)]
    for name, _ in preloads:
        if name and name not in PROGRAMS:
            p.error(f"--preload: unknown program {name}")
    if not os.path.exists(f"{BUILD}/sysroot"):
        sys.exit("build/sysroot is missing: run src/sysroot.py")
    if os.environ.get("FACTORY_IPC") != "private":
        # Qt's shared memory is System V, keyed by file inodes of /tmp: segments of a previous run would be
        # found again, full of stale data. A private IPC namespace drops them all when this process ends.
        os.execvpe("unshare", ["unshare", "--user", "--map-current-user", "--ipc",
                               sys.executable, os.path.abspath(__file__), *sys.argv[1:]],
                   {**os.environ, "FACTORY_IPC": "private"})
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    signal.signal(signal.SIGHUP, lambda *_: sys.exit(0))
    os.nice(10)
    # factory programs segfault on SIGTERM: without this, each leaves 100 MB of core in the car's /tmp
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    factory = Factory(os.path.abspath(args.run_dir))
    # one instance per run directory: a restart waits for the previous one to have stopped everything
    os.makedirs(factory.run, exist_ok=True)
    lock = open(f"{factory.run}.lock", "w")
    fcntl.flock(lock, fcntl.LOCK_EX)
    try:
        factory.start(args.programs or DEFAULT, args.page, not args.stock and os.path.exists(f"{BUILD}/nac"),
                    binds, preloads, args.run, args.coding, args.gpu, args.car)
    except KeyboardInterrupt:
        pass
    finally:
        factory.stop()


if __name__ == "__main__":
    main()
