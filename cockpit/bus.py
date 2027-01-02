# SPDX-License-Identifier: GPL-3.0-or-later
"""The cockpit's bus: the simulated car, and everything that goes between it, the NAC and the cluster.

The car is that of ../car/bsi.py: every frame the NAC receives (../car/vehicle.py), the climate and the
buttons of 0x364, with on top the instruments set in the Vehicle panel (signals.py). The cluster's frames
(0x217, 0x2D7, 0x31F) come from the simulated cluster. The NACs plug in through relay.py, which talks to the
`vuc.sock` socket of this process with the frames of /dev/vuc_can (see ../car/README.md).

Signals: frame(direction, id, data), direction "tx" (sent by the NAC) or "rx" (on the car's bus, for the NAC if
its VuC passes it on: ../car/vuc.py); while they are emitted, `origin` says where the frame comes from.
lvds(tag, data) carries the objects of nac_music.py.
"""
import copy
import heapq
import selectors
import sys
import time
from pathlib import Path
from types import SimpleNamespace

from PySide6.QtCore import QObject, QSocketNotifier, QTimer, Signal, Slot

import consumption
import signals

sys.dont_write_bytecode = True                  # nothing is written in car/
sys.path.insert(0, str(signals.EMU / "car"))
import bsi  # noqa: E402
import models  # noqa: E402
import vuc  # noqa: E402

CLIMATE = ("temp_l", "temp_r", "centre", "fan", "ac", "dir", "recirc")
NAC, CAR, CLUSTER, INJECTED, HELD, REPLAY = ("NAC", "simulated car", "simulated cluster", "manual injection",
                                             "held injection", "replay")


class _SimCar(bsi.Bsi):
    """The car of bsi.py, for several NACs, driven by the Qt loop."""

    def __init__(self, bus, path):
        self.bus = bus
        self.peers = {}                          # socket -> [last 0x364 buttons, plugin ready, vuc.Receiver]
        self.built = False                       # the Bus does not know us yet
        super().__init__(SimpleNamespace(socket=str(path), control=None, log=None, delay=120))
        self.vehicle.drop(0x217, 0x2D7, 0x31F)
        self.built = True

    def add_input(self, fd):                     # no keyboard and no FIFO: commands go through the Bus
        pass

    def log(self, text):
        self.bus.note.emit(text)

    def accept(self, _):
        conn = self.listener.accept()[0]
        self.peers[conn] = [bytes(8), False, copy.deepcopy(self.vuc)]      # self.vuc: listens without a NAC
        self.selector.register(conn, selectors.EVENT_READ, self.receive)

    def drop(self, conn):
        if peer := self.peers.pop(conn, None):
            self.selector.unregister(conn)
            self.watchers.discard(conn)
            conn.close()
            if peer[1]:
                self.log("NAC CAN plugin unplugged from the car")

    def _to(self, conn, message):
        """Whether that NAC has it."""
        try:
            conn.send(message, bsi.socket.MSG_DONTWAIT | bsi.socket.MSG_NOSIGNAL)
            return True
        except BlockingIOError:
            pass                                 # NAC late: frame skipped, forgotten by the caller, so sent again (bsi.Bsi.send)
        except OSError:
            self.drop(conn)
        return False

    def push(self, can_id, data):
        """A frame on the car's bus: the VuC of each NAC passes it on, or not (../car/vuc.py)."""
        self.vuc.message(can_id, data, ready=False, strict=self.strict)
        for conn, (_, ready, receiver) in list(self.peers.items()):
            message = receiver.message(can_id, data, ready, strict=self.strict)
            if message and not self._to(conn, message):
                receiver.forget(can_id)

    def push_defaults(self):
        """What the VuC of each NAC gives for the frames the car has stopped sending."""
        self.vuc.defaults(ready=False, strict=self.strict)
        given = set()
        for conn, (_, ready, receiver) in list(self.peers.items()):
            for can_id, message in receiver.defaults(ready, strict=self.strict):
                if self._to(conn, message):
                    given.add(can_id)
                else:
                    receiver.forget(can_id)
        if given:
            self.log("default values for " + " ".join(f"0x{i:03x}" for i in sorted(given)))

    def transmit(self, can_id, data):            # the command can=ID:HEX
        self.bus.send_rx(can_id, data)

    def receive(self, conn):
        try:
            message = conn.recv(4096)
        except OSError:
            message = b""
        if not message:
            self.drop(conn)
        elif message == vuc.MODE_QUERY:          # system/car.py of a whole system, through relay.py
            self.watchers.add(conn)
            self.tell_mode(conn)
        elif message.startswith(b"cmd "):        # "control" FIFO of a NAC, passed on by relay.py
            self.bus.car_command(message[4:].decode("ascii", "replace"))
        elif len(message) >= 2 and message[0] == 0x42:
            kind = message[1]
            if kind == 0x00:
                self.log("NAC CAN plugin ready")
                self.peers[conn][1] = True
                self._to(conn, bytes((0x02, 0x0E, 0)))
                self.bus.resend()
            elif kind == 0x0D:
                self.log("NAC CAN plugin stopped")
            elif kind in (0x01, 0x02, 0x03, 0x04):
                try:
                    can_id, data, refusal = vuc.gate(message, self.strict)
                except vuc.Refused as why:           # not on the bus: neither the car nor the cluster sees it
                    self.log(f"refused {message.hex()} {why}")
                    return
                if refusal:
                    self.log(f"let through {message.hex()} (a real car refuses it) {refusal}")
                self.bus.from_nac(can_id, data)
                self.vehicle.on_tx(can_id, data)
                if can_id == 0x364 and len(data) == 8 and conn in self.peers:
                    self.buttons = self.peers[conn][0]
                    self.frame_364(data)
                    self.peers[conn][0] = self.buttons

    def send_state(self):
        for can_id, data in self.car.frames(self.vehicle.frames):
            # 0x0F6 is set with the instruments, driver's side and outside temperature included
            if can_id != 0x0F6 and data != self.vehicle.frames.get(can_id):
                self.vehicle.set_frame(can_id, data)
        if self.built:
            self.bus.publish()


class Bus(QObject):
    frame = Signal(str, int, bytes)
    lvds = Signal(int, bytes)
    state = Signal(dict)
    note = Signal(str)                           # buttons, commands and links, for the logs

    def __init__(self, run, parent=None):
        super().__init__(parent)
        run = Path(run)
        run.mkdir(parents=True, exist_ok=True)
        self.socket_path = run / "vuc.sock"
        self.origin = CAR
        self.silent = False                      # "heartbeat cut": the car sends nothing any more
        self.held = {}                           # id -> bytes forced in place of the car's
        self.key_sink, self.key_reason = None, "the factory screens are not started"
        self._v = {k: dict(v) if isinstance(v, dict) else v for k, v in signals.VEHICLE.items()}
        self._published = None
        self._held_only = set()                  # frames that only exist because they are forced
        self._history = consumption.ConsumptionHistory()        # of an electric car
        self.sim = _SimCar(self, self.socket_path)
        self._instruments(self._v)
        self.sim.vehicle.period.update(signals.PERIODS)
        self._notifier = QSocketNotifier(self.sim.selector.fileno(), QSocketNotifier.Read, self)
        self._notifier.activated.connect(self._io)
        self._timer = QTimer(self, interval=20, timeout=self._tick)
        self._timer.start()
        self._driven_at = time.monotonic()
        self._driving = QTimer(self, interval=1000, timeout=self._drive)
        self._driving.start()

    # ------------------------------------------------------------------ frames

    def _emit(self, way, can_id, data, origin):
        self.origin = origin
        self.frame.emit(way, can_id, data)

    def from_nac(self, can_id, data):
        self._emit("tx", can_id, data, NAC)
        if can_id == consumption.REQUEST:
            self._history.request(data)
            self._show_history()

    def from_car(self, can_id, data):
        if self.silent:
            return
        if can_id == 0x350 and self._v["rear_defrost"]:
            buf = bytearray(data)
            signals.put(buf, 1, 5, 1, 1)         # s640 REAR_WINDSHIELD_HEAT
            data = bytes(buf)
        origin = CAR
        if can_id in self.held:
            data, origin = self.held[can_id], HELD
        self.sim.push(can_id, data)
        self._emit("rx", can_id, data, origin)

    def _inject(self, can_id, data, origin):
        data = bytes(data)
        if not 0 <= can_id <= 0x7FF or len(data) > 255:
            raise ValueError("11-bit identifier and 255 bytes at most")
        self.sim.push(can_id, data)
        self._emit("rx", can_id, data, origin)

    @Slot(int, bytes)
    def send_rx(self, can_id, data):
        """Frame received by the NAC, once (the car takes its own back at the next cycle)."""
        self._inject(can_id, data, INJECTED)

    @Slot(int, bytes)
    def send_cluster(self, can_id, data):
        """What the simulated cluster sends to the NAC."""
        self._inject(can_id, data, CLUSTER)

    def hold(self, can_id, data=None):
        """Forces `data` on every send of `can_id`; None hands it back to the car."""
        if data is None:
            self.held.pop(can_id, None)
            if can_id in self._held_only:
                self._held_only.discard(can_id)
                self.sim.vehicle.drop(can_id)
            self.resend()
        else:
            self.held[can_id] = bytes(data)
            self._inject(can_id, data, HELD)
            if can_id not in self.sim.vehicle.frames:
                self._held_only.add(can_id)
                self.sim.vehicle.touch(can_id)

    def replay(self, way, can_id, data):
        """Replay of a recording: "rx" goes to the NAC again, "tx" is only shown (the NAC is not made to speak)."""
        if way == "rx":
            self._inject(can_id, data, REPLAY)
        else:
            self._emit("tx", can_id, data, REPLAY)

    def send_key_raw(self, data, device="vuc_key"):
        """A message read by the NAC on /dev/vuc_key (HMI) or /dev/vuc_key2 (volume, mute).

        With no NAC to take it, it is only noted.
        """
        line = f"{device.replace('_', '')} {bytes(data).hex()}"
        if self.key_sink:
            self.key_sink(line)
        else:
            self.note.emit(f"key not passed on ({self.key_reason}): {line}")

    def key_status(self):
        return self.key_sink is not None, self.key_reason

    # ------------------------------------------------------------------ car

    @property
    def vehicle(self):
        """Copy of the state of the simulated car."""
        car = self.sim.car.state
        v = {k: dict(x) if isinstance(x, dict) else x for k, x in self._v.items()}
        v.update({k: car[k] for k in ("temp_l", "temp_r", "centre", "fan", "ac", "acmax", "dir_l", "dir_r", "recirc")},
                 dir=car["dir_l"], defrost=car["ac"] == bsi.AC_DEFROST, muted=self.sim.muted, silent=self.silent,
                 strict=self.sim.strict)
        return v

    def publish(self):
        v = self.vehicle
        if v != self._published:
            self._published = v
            self.state.emit(v)

    @Slot()
    def resend(self):
        """Send everything again at the next heartbeat (a NAC arriving, end of a held injection)."""
        self.sim.vehicle.resend()

    def choose_car(self, spec):
        """Another car (../car/models.py): the signals that go with it, and its drivetrain."""
        self.set_vehicle(drivetrain=signals.ELECTRIC if models.is_electric(spec) else signals.COMBUSTION)
        self.sim.vehicle.choose(spec)
        # its state may be another car's altogether: the Vehicle panel's instruments go back into it
        self._instruments(self._v)
        self.sim.vehicle.period.update(signals.PERIODS)
        self.resend()

    def _instruments(self, v):
        """Puts the state `v` of the Vehicle panel in the car's frames."""
        store = self.sim.vehicle
        # refuses an impossible state before keeping it
        for can_id, data in signals.vehicle_frames(v, store.frames).items():
            if data != store.frames.get(can_id):
                store.set_frame(can_id, data)
        if v["drivetrain"] == signals.ELECTRIC:
            self._put(self._history.fields())

    def _put(self, frames):
        """Signals given as signals.electric_fields() does, in the car's frames."""
        for can_id, fields in frames.items():
            for field in fields:
                self.sim.vehicle.field(can_id, *field)

    def _show_history(self):
        if self._v["drivetrain"] == signals.ELECTRIC:
            self._put(self._history.fields())

    def _drive(self):
        """The time since the last call, in the consumption history. The frames are only touched when it changes, so
        that a value set by hand in them stays until then."""
        now = time.monotonic()
        elapsed, self._driven_at = now - self._driven_at, now
        if self._v["drivetrain"] != signals.ELECTRIC or self._v["ignition"] == "off":
            return
        before = self._history.fields()
        self._history.drive(elapsed, self._v["speed"], signals.motor_power(self._v))
        if self._history.fields() != before:
            self._show_history()

    def _leave_electric(self):
        """The signals only an electric car sets, back to those of the car's profile."""
        store = self.sim.vehicle
        for can_id, fields in (*signals.electric_fields(self._v).items(), *self._history.fields().items()):
            _, recorded = store.profile.get(can_id, (None, bytes(8)))
            for byte, bit, length, _ in fields:
                store.field(can_id, byte, bit, length, signals.get(recorded, byte, bit, length))

    def set_vehicle(self, **kw):
        """Changes the state of the car (signals.VEHICLE). "drivetrain" is part of it: the frames and the Vehicle
        panel follow it, whoever sets it. Today that is choose_car()."""
        car = self.sim.car
        climate = [(k, int(kw.pop(k))) for k in CLIMATE if k in kw]
        for key, value in climate:
            if key == "dir":
                car.set_dir(value)
            else:
                car.state[key] = value
        if climate:
            self.sim.send_state()
        if "gear" in kw:
            kw.setdefault("reverse", kw["gear"] == "R")
        elif "reverse" in kw:
            kw["gear"] = "R" if kw["reverse"] else "N" if self._v["gear"] == "R" else self._v["gear"]
        for key in ("lights", "doors"):
            if key in kw:
                kw[key] = {**self._v[key], **kw[key]}
        if unknown := kw.keys() - self._v.keys():
            raise KeyError(f"unknown vehicle keys: {sorted(unknown)}")
        v = {**self._v, **kw}
        electric = v["drivetrain"] == signals.ELECTRIC
        if electric and v["gear"] not in signals.ELECTRIC_GEARS:
            v["gear"] = v["gear"][0]             # D4 is D
        if not electric or v["gear"] != "D":
            v["mode_b"] = False
        if self._v["drivetrain"] == signals.ELECTRIC and not electric:
            self._leave_electric()
        self._instruments(v)
        self._v = v
        if "rear_defrost" in kw:
            self.sim.vehicle.touch(0x350)
        self.publish()

    @Slot(str)
    def car_command(self, line):
        """A car-side command: those of bsi.py, plus recirc, rear_defrost and stop_start (toggles)."""
        if line == "recirc":
            self.sim.car.press(262)
            self.sim.send_state()
            self.note.emit("command recirc")
        elif line in ("rear_defrost", "stop_start"):
            key = "rear_defrost" if line == "rear_defrost" else "stop_start_off"
            self.set_vehicle(**{key: not self._v[key]})
            self.note.emit(f"command {line}")
        else:
            self.sim.command(line)
        self.publish()

    def set_silent(self, silent):
        self.silent = bool(silent)
        if not self.silent:
            self.resend()
        self.publish()

    # ------------------------------------------------------------------ loop

    def _io(self):
        for key, _ in self.sim.selector.select(0):
            key.data(key.fileobj)

    def _tick(self):
        car, now = self.sim, time.monotonic()
        while car.timers and car.timers[0][0] <= now:
            button = heapq.heappop(car.timers)[2]
            car.car.press(button)
            car.log(f"applied {button}")
            car.send_state()
        for can_id, data in car.vehicle.due(now):
            self.from_car(can_id, data)
        car.push_defaults()

    def close(self):
        self._timer.stop()
        self._driving.stop()
        self._notifier.setEnabled(False)
        for conn in list(self.sim.peers):
            self.sim.drop(conn)
        self.sim.selector.close()
        self.sim.listener.close()
        self.socket_path.unlink(missing_ok=True)
