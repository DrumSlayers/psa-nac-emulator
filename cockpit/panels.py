# SPDX-License-Identifier: GPL-3.0-or-later
"""The debugging panels: Bus, Vehicle, BSI, Android Auto, Logs."""
import re
import subprocess
import sys
import time
from collections import deque
from pathlib import Path

from PySide6.QtCore import (QAbstractTableModel, QModelIndex, QProcess, QRectF, QSortFilterProxyModel, Qt, QTimer)
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetrics
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout,
                               QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPlainTextEdit,
                               QPushButton, QScrollArea, QSlider, QSpinBox, QSplitter, QStyledItemDelegate,
                               QTabWidget, QTableView, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

import car_chooser
import screens
import signals

HERE = Path(__file__).resolve().parent
MONO = None


def mono():
    global MONO
    if MONO is None:
        MONO = QFontDatabase.systemFont(QFontDatabase.FixedFont)
        MONO.setPointSize(9)
    return MONO


def button(text, action, tip=""):
    b = QPushButton(text)
    b.clicked.connect(lambda _=False: action())
    b.setToolTip(tip)
    return b


def row(*widgets, stretch=False):
    box = QHBoxLayout()
    for w in widgets:
        box.addWidget(w)
    if stretch:
        box.addStretch(1)
    return box


def note(text):
    label = QLabel(text, objectName="note")
    label.setWordWrap(True)
    return label


# --------------------------------------------------------------------------- Bus

class Frames(QAbstractTableModel):
    """One line per (identifier, direction): last frame, period, count, bytes that have just changed."""
    COLUMNS = ("ID", "Dir", "Frame", "Bytes", "Source", "Period", "Count", "Non-zero signals")
    BYTES = 3
    RECENT = 1.5                                  # seconds during which a changed byte stays marked

    def __init__(self, table):
        super().__init__()
        self.table, self.rows, self.index_of = table, [], {}

    def add(self, way, can_id, data, origin, now):
        key = (can_id, way)
        r = self.index_of.get(key)
        if r is None:
            position = len(self.rows)
            self.beginInsertRows(QModelIndex(), position, position)
            r = {"id": can_id, "way": way, "count": 0, "period": None, "at": now, "data": data, "changed": {},
                 "origin": origin}
            self.rows.append(r)
            self.index_of[key] = r
            self.endInsertRows()
        else:
            gap = now - r["at"]
            r["period"] = gap if r["period"] is None else r["period"] * .8 + gap * .2
            old = r["data"]
            if old != data:
                for i, value in enumerate(data):
                    if i >= len(old) or old[i] != value:
                        r["changed"][i] = now
            r["at"], r["data"], r["origin"] = now, data, origin
        r["count"] += 1

    def clear(self):
        self.beginResetModel()
        self.rows, self.index_of = [], {}
        self.endResetModel()

    def refresh(self):
        if self.rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.rows) - 1, len(self.COLUMNS) - 1))

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return len(self.COLUMNS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            return self.COLUMNS[section]

    def name(self, r):
        return self.table.name(r["way"], r["id"]) or "unknown"

    def signals(self, r):
        """The non-zero signals (raw or physical value), or the text of a long frame."""
        if len(r["data"]) > 8:
            text = re.sub(rb"[^ -~]+", b" ", r["data"]).decode().strip()
            return f"{len(r['data'])} bytes" + (f" · \"{text}\"" if text else "")
        return ", ".join(f"{n}={text or value}"
                         for _, n, value, text in self.table.decode(r["way"], r["id"], r["data"]) if value)

    def data(self, index, role=Qt.DisplayRole):
        r = self.rows[index.row()]
        column = index.column()
        if role == Qt.DisplayRole:
            if column == self.BYTES:
                return r["data"][:16].hex(" ") + (" …" if len(r["data"]) > 16 else "")
            if column == 2:
                return self.name(r)
            if column == 7:
                return self.signals(r)
            period = "" if r["period"] is None else f"{r['period'] * 1000:.0f} ms"
            return {0: f"{r['id']:03X}", 1: r["way"], 4: r["origin"], 5: period, 6: r["count"]}[column]
        if role == Qt.UserRole:                  # sorting
            return (r["id"], r["way"], self.name(r), r["data"].hex(), r["origin"], r["period"] or 0, r["count"],
                    r["id"])[column]
        if role == Qt.FontRole and column in (0, self.BYTES):
            return mono()
        if role == Qt.ToolTipRole and column in (2, 7):
            return f"{self.name(r)}\n" + self.signals(r).replace(", ", "\n")
        if role == Qt.ForegroundRole and column in (1, 4):
            colors = {"NAC": "#6fd08c", "simulated car": "#7fb6ff", "simulated cluster": "#b79cff"}
            return QColor(colors.get(r["origin"], "#ffb454"))


class Bytes(QStyledItemDelegate):
    """The bytes of the frame, those that have just changed on a red background."""

    def paint(self, p, option, index):
        model = index.model()
        source = model.mapToSource(index)
        r = source.model().rows[source.row()]
        p.save()
        p.setClipRect(option.rect)
        p.setFont(mono())
        metrics = QFontMetrics(mono())
        step, x, now = metrics.horizontalAdvance("00 "), option.rect.x() + 4, time.monotonic()
        for i, value in enumerate(r["data"][:16]):
            cell = QRectF(x + i * step - 1, option.rect.y() + 2, step - metrics.horizontalAdvance(" ") + 2,
                          option.rect.height() - 4)
            if now - r["changed"].get(i, -1e9) < Frames.RECENT:
                p.fillRect(cell, QColor("#a83a32"))
            p.setPen(QColor("#e8ebf0" if value else "#6b7380"))
            p.drawText(cell, Qt.AlignCenter, f"{value:02x}")
        p.restore()

    def sizeHint(self, option, index):
        hint = super().sizeHint(option, index)
        hint.setWidth(QFontMetrics(mono()).horizontalAdvance("00 " * 8) + 10)
        return hint


class Filter(QSortFilterProxyModel):
    """Filter on the identifier, the name of the frame, the source or the name of a signal."""
    text = ""

    def set_text(self, text):
        self.text = text.strip().lower()
        self.invalidateFilter()

    def filterAcceptsRow(self, line, parent):
        if not self.text:
            return True
        model = self.sourceModel()
        r = model.rows[line]
        msg = model.table.messages.get((r["way"], r["id"]))
        hay = [f"{r['id']:03x}", r["way"], r["origin"], model.table.name(r["way"], r["id"])]
        hay += [s.name for s in msg.signals] if msg else []
        return any(self.text in h.lower() for h in hay)


class BusPanel(QWidget):
    def __init__(self, bus, table, records=HERE / "run/recordings"):
        super().__init__()
        self.bus, self.records = bus, Path(records)
        self.model, self.paused, self.record, self.replaying = Frames(table), False, None, deque()
        root = QVBoxLayout(self)
        self.vuc = QComboBox()
        self.vuc.addItem("Strict", "strict")
        self.vuc.addItem("Permissive", "open")
        tip = ("The VuC is the NAC's microcontroller, between the NAC and the car.\n"
               "Strict: how the real NAC behaves. Frames it refuses do not reach the car,\n"
               "and most frames of the car reach the NAC only when they change.\n"
               "Permissive, to try a mod: every frame passes, both ways. What a real car\n"
               "would refuse from the NAC is logged as \"let through\".")
        label = QLabel("VuC filter")
        for widget in (label, self.vuc):
            widget.setToolTip(tip)
        self.vuc.activated.connect(lambda i: bus.car_command("vuc=" + self.vuc.itemData(i)))
        root.addLayout(row(label, self.vuc, stretch=True))
        search = QLineEdit(placeholderText="Filter: identifier, frame or signal name, source")
        self.pause = QPushButton("Pause", checkable=True)
        self.pause.toggled.connect(self.set_paused)
        self.rec = QPushButton("Record", checkable=True)
        self.rec.toggled.connect(self.set_recording)
        root.addLayout(row(search, self.pause, button("Clear", self.clear), self.rec,
                           button("Replay…", self.choose_replay, "The \"rx\" frames of a recording go to the NAC")))
        self.proxy = Filter()
        self.proxy.setSourceModel(self.model)
        self.proxy.setSortRole(Qt.UserRole)
        search.textChanged.connect(self.proxy.set_text)
        self.view = QTableView()
        self.view.setModel(self.proxy)
        self.view.setSortingEnabled(True)
        self.view.sortByColumn(0, Qt.AscendingOrder)
        self.view.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.view.setSelectionMode(QAbstractItemView.SingleSelection)
        self.view.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.view.setItemDelegateForColumn(Frames.BYTES, Bytes(self.view))
        self.view.verticalHeader().hide()
        self.view.verticalHeader().setDefaultSectionSize(19)
        head = self.view.horizontalHeader()
        head.setSectionResizeMode(QHeaderView.Interactive)
        head.setStretchLastSection(True)
        eight = QFontMetrics(mono()).horizontalAdvance("00 " * 8) + 8
        for column, width in enumerate((36, 32, 128, eight, 100, 54, 44)):
            self.view.setColumnWidth(column, width)
        self.detail = QTableWidget(0, 4)
        self.detail.setHorizontalHeaderLabels(("Signal", "Name", "Raw", "Value"))
        self.detail.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.detail.verticalHeader().hide()
        self.detail.verticalHeader().setDefaultSectionSize(18)
        self.detail.setEditTriggers(QAbstractItemView.NoEditTriggers)
        split = QSplitter(Qt.Vertical)
        split.addWidget(self.view)
        split.addWidget(self.detail)
        split.setSizes([460, 190])
        root.addWidget(split, 1)
        self.ident = QLineEdit(placeholderText="ID (hex)", maxLength=3)
        self.ident.setFixedWidth(70)
        self.payload = QLineEdit(placeholderText="bytes in hexadecimal, e.g. 00 1f 40 00")
        self.keep = QCheckBox("Hold")
        self.keep.setToolTip("Replaces at every heartbeat the frame the car sends under this identifier")
        root.addLayout(row(QLabel("Send to the NAC"), self.ident, self.payload, self.keep,
                           button("Send", self.send), button("Release all", self.release_all)))
        self.status = note("Source of each line: NAC (real), simulated car or cluster, injection, replay. "
                           "Signal names and scales: DEDUCED from PSA-RE.")
        root.addWidget(self.status)
        bus.frame.connect(self.on_frame)
        bus.state.connect(self.load)
        self.load(bus.vehicle)
        self.timer = QTimer(self, interval=200, timeout=self.refresh)
        self.timer.start()

    def load(self, v):
        self.vuc.setCurrentIndex(0 if v["strict"] else 1)

    def on_frame(self, way, can_id, data):
        now = time.monotonic()
        if self.record:
            self.record.write(f"{now:.3f} {way} {can_id:x} {data.hex()} # {self.bus.origin}\n")
        if not self.paused:
            self.model.add(way, can_id, data, self.bus.origin, now)

    def set_paused(self, paused):
        self.paused = paused
        self.pause.setChecked(paused)

    def clear(self):
        self.model.clear()
        self.detail.setRowCount(0)

    def refresh(self):
        if not self.isVisible() or self.paused:
            return
        self.model.refresh()
        chosen = self.view.selectionModel().selectedRows()
        if not chosen:
            return
        r = self.model.rows[self.proxy.mapToSource(chosen[0]).row()]
        decoded = self.model.table.decode(r["way"], r["id"], r["data"])
        self.detail.setRowCount(len(decoded))
        for line, cells in enumerate(decoded):
            for column, value in enumerate(cells):
                self.detail.setItem(line, column, QTableWidgetItem(str(value)))

    def set_recording(self, on):
        self.rec.setChecked(on)
        if on and not self.record:
            self.records.mkdir(parents=True, exist_ok=True)
            path = self.records / time.strftime("%Y%m%d-%H%M%S.log")
            self.record = open(path, "w", buffering=1)
            self.record_path = path
            self.status.setText(f"Recording into {path}")
        elif not on and self.record:
            self.record.close()
            self.record = None
            self.status.setText(f"Recorded: {self.record_path}")

    def choose_replay(self):
        path, _ = QFileDialog.getOpenFileName(self, "Replay a recording", str(self.records), "Frames (*.log)")
        if path:
            self.replay(path)

    def replay(self, path):
        """Replays with the same time gaps."""
        try:
            lines = []
            for line in Path(path).read_text().splitlines():
                t, way, ident, data = line.split("#")[0].split(" ", 3)
                lines.append((float(t), way, int(ident, 16), bytes.fromhex(data)))
        except (OSError, ValueError) as e:
            self.status.setText(f"Recording unreadable: {e}")
            return
        if not lines:
            self.status.setText("Empty recording")
            return
        running = bool(self.replaying)
        self.replaying = deque((t - lines[0][0] + time.monotonic(), *rest) for t, *rest in lines)
        self.status.setText(f"Replaying {len(lines)} frames of {Path(path).name}")
        if not running:
            self._step()

    def _step(self):
        while self.replaying and self.replaying[0][0] <= time.monotonic():
            _, way, can_id, data = self.replaying.popleft()      # pop(0): quadratic on a long recording
            self.bus.replay(way, can_id, data)
        if self.replaying:
            QTimer.singleShot(max(1, int((self.replaying[0][0] - time.monotonic()) * 1000)), self._step)
        else:
            self.status.setText("Replay finished")

    def parsed(self):
        can_id = int(self.ident.text(), 16)
        return can_id, bytes.fromhex(self.payload.text())

    def send(self):
        try:
            can_id, data = self.parsed()
            if self.keep.isChecked():
                self.bus.hold(can_id, data)
            else:
                self.bus.send_rx(can_id, data)
        except ValueError as e:
            self.status.setText(f"Frame refused: {e}")
            return
        held = ", ".join(f"{i:03X}" for i in self.bus.held)
        self.status.setText(f"Sent: {can_id:03X} {data.hex(' ')}" + (f" · held: {held}" if held else ""))

    def release_all(self):
        for can_id in list(self.bus.held):
            self.bus.hold(can_id, None)
        self.status.setText("The car has taken back all its frames")


# --------------------------------------------------------------------------- Vehicle

class VehiclePanel(QWidget):
    """The instruments of the simulated car. Which ones it has depends on the "drivetrain" of its state
    (bus.set_vehicle), not on the choice of the car on the Coding page."""
    SLIDERS = (("speed", "Speed", 0, 260, "km/h"), ("pedal", "Pedal Emulation", -100, 100, "%"),
               ("rpm", "Engine speed", 0, 6500, "rpm"), ("fuel", "Fuel", 0, 100, "%"),
               ("charge", "Charge", 0, 100, "%"), ("coolant", "Coolant", -30, 130, "°C"),
               ("oil_temp", "Oil", -30, 150, "°C"), ("ext_temp", "Outside temp.", -30, 50, "°C"),
               ("range_km", "Range", 0, 1500, "km"), ("ev_range_km", "Range", 0, 500, "km"),
               ("brightness", "Brightness", 0, 15, ""))
    # rows shown with one drivetrain only; the others always
    ROWS = {signals.COMBUSTION: ("rpm", "fuel", "coolant", "oil_temp", "range_km"),
            signals.ELECTRIC: ("drive_mode", "pedal", "power", "charge", "ev_range_km")}
    GEARS = {signals.COMBUSTION: tuple(signals.GEARS), signals.ELECTRIC: signals.ELECTRIC_GEARS}

    def __init__(self, bus):
        super().__init__()
        self.bus, self.sliders, self.boxes, self.combos, self.loading = bus, {}, {}, {}, False
        inner = QWidget()
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setWidget(inner)
        outer = QVBoxLayout(self)
        outer.addWidget(area)
        root = QVBoxLayout(inner)
        root.addWidget(note("Simulated car. Each setting leaves in CAN frames (0B6, 0F6, 128, 036, 161, 221, 236, "
                            "227; electric car: also 1E7, 268, 31A, 361, 3A3, 3E0, 3E1) at the positions of can-table.txt; "
                            "scales DEDUCED from PSA-RE. Starting values invented."))
        self.form = form = QFormLayout()
        self.rows, self.drivetrain = {}, None         # key -> field of its row; the drivetrain shown
        root.addLayout(form)
        for key, label, choices in (("ignition", "Ignition", (("off", "Off"), ("on", "On"),
                                                              ("start", "Starter"), ("run", "Engine running"))),
                                    ("gear", "Gear", ()),                  # show_drivetrain()
                                    ("drive_mode", "Drive mode", (("normal", "Normal"), ("sport", "Sport"),
                                                                  ("eco", "Eco"))),
                                    ("rear_obstacle", "Rear obstacle",
                                     ((0, "None"), (6, "6, far"), (5, "5"), (4, "4"), (3, "3"), (2, "2"),
                                      (1, "1, very close")))):
            combo = QComboBox()
            for value, text in choices:
                combo.addItem(text, value)
            combo.currentIndexChanged.connect(lambda _, k=key, c=combo: self.change(k, c.currentData()))
            self.combos[key] = field = combo
            if key == "gear":
                self.mode_b = QPushButton("B", checkable=True)
                self.mode_b.setToolTip("Mode B, stronger recuperation: only in D, shown as gear B (0x128)")
                self.mode_b.clicked.connect(lambda on: self.change("mode_b", on))
                combo.setSizeAdjustPolicy(QComboBox.AdjustToContents)
                field = QWidget()
                box = row(combo, self.mode_b, stretch=True)
                box.setContentsMargins(0, 0, 0, 0)
                field.setLayout(box)
            self.rows[key] = field
            form.addRow(label, field)
        for key, label, low, high, unit in self.SLIDERS:
            slider, value = QSlider(Qt.Horizontal, minimum=low, maximum=high), QLabel()
            value.setMinimumWidth(80)
            slider.valueChanged.connect(lambda v, k=key: self.change(k, v))
            slider.valueChanged.connect(lambda v, out=value, u=unit: out.setText(f"{v} {u}"))
            self.sliders[key] = (slider, value, unit)
            line = QWidget()
            box = row(slider, value)
            box.setContentsMargins(0, 0, 0, 0)
            line.setLayout(box)
            self.rows[key] = line
            form.addRow(label, line)
            if key == "pedal":
                slider.setToolTip("0: the power that holds the speed. Left: less, then recuperation. Right: more. "
                                  "The speed stays as it is")
                box.addWidget(button("0", lambda: self.change("pedal", 0), "Back to the power that holds the speed"))
                self.rows["power"] = self.power = QLabel()
                form.addRow("Motor power", self.power)
        self.odometer = QDoubleSpinBox(maximum=999999, decimals=1, suffix=" km")
        self.odometer.valueChanged.connect(lambda v: self.change("odometer", v))
        form.addRow("Odometer", self.odometer)
        grid = QGridLayout()
        root.addLayout(grid)
        groups = (("Driving", (("reverse", "Reverse gear"), ("parking_brake", "Parking brake"),
                                ("night", "Night"), ("turn_left", "Left indicator"),
                                ("turn_right", "Right indicator"), ("stop_start_off", "Stop && Start off"),
                                ("rear_defrost", "Rear window heating"))),
                  ("Lights", tuple((f"lights.{n}", t) for n, t in (("side", "Side lights"), ("low", "Dipped beam"),
                                                                   ("high", "Main beam"), ("fog_front", "Front fog"),
                                                                   ("fog_rear", "Rear fog"),
                                                                   ("drl", "Daytime lights")))),
                  ("Doors", (("doors.driver", "Driver door"), ("doors.trunk", "Boot"),
                             ("doors.passenger", "Passenger door"), ("doors.rear_left", "Rear left door"),
                             ("doors.rear_right", "Rear right door"))))
        known = {f"doors.{name}" for name, _ in signals.DOORS}
        for column, (title, boxes) in enumerate(groups):
            group = QGroupBox(title)
            layout = QVBoxLayout(group)
            grid.addWidget(group, 0, column, Qt.AlignTop)
            for key, label in boxes:
                box = QCheckBox(label)
                if key.startswith("doors.") and key not in known:
                    box.setEnabled(False)
                    box.setToolTip("No signal known for this door in the NAC's table (0x236 only has driver and boot)")
                else:
                    box.toggled.connect(lambda on, k=key: self.change(k, on))
                    self.boxes[key] = box
                layout.addWidget(box)
        root.addStretch(1)
        bus.state.connect(self.load)
        self.load(bus.vehicle)

    def change(self, key, value):
        if self.loading:
            return
        if "." in key:
            key, part = key.split(".")
            value = {part: value}
        self.bus.set_vehicle(**{key: value})

    def show_drivetrain(self, drivetrain):
        """The rows and the gears of this drivetrain."""
        self.drivetrain = drivetrain
        for owner, keys in self.ROWS.items():
            for key in keys:
                self.form.setRowVisible(self.rows[key], owner == drivetrain)
        self.mode_b.setVisible(drivetrain == signals.ELECTRIC)
        self.combos["gear"].clear()
        for gear in self.GEARS[drivetrain]:
            self.combos["gear"].addItem(gear, gear)

    def load(self, v):
        self.loading = True
        if v["drivetrain"] != self.drivetrain:
            self.show_drivetrain(v["drivetrain"])
        self.mode_b.setEnabled(v["gear"] == "D")
        self.mode_b.setChecked(v["mode_b"])
        for key, combo in self.combos.items():
            combo.setCurrentIndex(combo.findData(v[key]))
        for key, (slider, label, unit) in self.sliders.items():
            if not slider.isSliderDown():
                slider.setValue(int(round(v[key])))
            label.setText(f"{slider.value()} {unit}")
        power = round(signals.motor_power(v))
        text = f"{power} kW"
        if power < 0:
            text += ", recuperation"
        self.power.setText(text)
        if not self.odometer.hasFocus():
            self.odometer.setValue(v["odometer"])
        for key, box in self.boxes.items():
            group, _, part = key.partition(".")
            box.setChecked(bool(v[group][part] if part else v[group]))
        self.loading = False


# --------------------------------------------------------------------------- BSI

OFFSETS = (-75, -70, -60, -50, -40, -30, -25, -20, -15, -10, -5, 0, 5, 10, 15, 20, 25, 30, 40, 50, 60, 70, 75)


def degrees(code):
    """The car's setpoint code -> temperature shown (middle 21 °C)."""
    return "LO" if code == 0 else "HI" if code == 22 else f"{(210 + OFFSETS[code]) / 10:.1f}" + " °C"


class BsiPanel(QWidget):
    def __init__(self, bus):
        super().__init__()
        self.bus = bus
        root = QVBoxLayout(self)
        root.addWidget(note("Simulated body control unit (../car/bsi.py): it applies the climate buttons the NAC sends "
                            "in 0x364. Its rules are partly ASSUMED (see car/README.md)."))
        grid = QGridLayout()
        root.addLayout(grid)
        self.values = {}
        for i, (key, name) in enumerate((("temp_l", "Driver"), ("temp_r", "Passenger"), ("fan", "Fan"),
                                         ("dir", "Air"), ("ac", "A/C"), ("auto", "Auto"), ("recirc", "Recirculation"),
                                         ("acmax", "A/C MAX"))):
            grid.addWidget(QLabel(name, objectName="note"), i // 4 * 2, i % 4)
            self.values[key] = QLabel("–", objectName="value")
            grid.addWidget(self.values[key], i // 4 * 2 + 1, i % 4)
        for title, keys in (("Temperatures", (("Driver −", lambda: self.step("temp_l", -1)),
                                              ("Driver +", lambda: self.step("temp_l", 1)),
                                              ("Pass. −", lambda: self.step("temp_r", -1)),
                                              ("Pass. +", lambda: self.step("temp_r", 1)))),
                            ("Fan", (("−", lambda: self.fan(-1)), ("+", lambda: self.fan(1)),
                                     ("Auto", lambda: bus.car_command("auto")),
                                     ("Off", lambda: bus.car_command("off")))),
                            ("Modes", (("Front defrost", lambda: bus.car_command("defrost")),
                                       ("A/C MAX", lambda: bus.car_command("acmax")),
                                       ("Recirculation", lambda: bus.car_command("recirc")),
                                       ("Rear window heating", lambda: bus.car_command("rear_defrost"))))):
            group = QGroupBox(title)
            group.setLayout(row(*[button(text, action) for text, action in keys]))
            root.addWidget(group)
        self.mute = QCheckBox("Ignore the NAC's buttons (the BSI no longer answers presses)")
        self.mute.toggled.connect(lambda on: bus.car_command("mute" if on else "unmute"))
        self.cut = QCheckBox("Cut the heartbeat (the car sends no frame at all)")
        self.cut.toggled.connect(bus.set_silent)
        root.addWidget(self.mute)
        root.addWidget(self.cut)
        root.addLayout(row(button("Restart the BSI", lambda: bus.car_command("reset"), "Starting state of bsi.py"),
                           stretch=True))
        self.history = QPlainTextEdit(readOnly=True, maximumBlockCount=500)
        self.history.setFont(mono())
        root.addWidget(self.history, 1)
        bus.note.connect(lambda text: self.history.appendPlainText(f"{time.strftime('%T')}  {text}"))
        bus.state.connect(self.load)
        self.load(bus.vehicle)

    def step(self, key, delta):
        v = self.bus.vehicle
        if v["fan"] == 1:                         # climate off: any key only starts it again
            self.bus.car_command("off")
        else:
            self.bus.set_vehicle(**{key: min(22, max(0, v[key] + delta))})
            self.bus.publish()

    def fan(self, delta):
        level = self.bus.vehicle["fan"]           # 0 auto, 1 off, 2..9 levels 1..8
        if level == 1:
            self.bus.car_command("off")
        else:
            self.bus.set_vehicle(fan=min(9, max(2, (level or 4) + delta)))
            self.bus.publish()

    def load(self, v):
        where = " + ".join(n for bit, n in ((1, "face"), (2, "feet"), (4, "windscreen"))
                           if air_bits(v["dir"]) & bit) or "auto"
        text = {"temp_l": degrees(v["temp_l"]), "temp_r": degrees(v["temp_r"]), "dir": where,
                "fan": "auto" if v["fan"] == 0 else "off" if v["fan"] == 1 else str(v["fan"] - 1),
                "ac": "defrost" if v["ac"] == 1 else "yes" if v["ac"] == 0 else "no",
                "auto": "yes" if v["fan"] == 0 and v["dir"] <= 1 else "no",
                "recirc": "yes" if v["recirc"] else "no", "acmax": "yes" if v["acmax"] else "no"}
        for key, value in text.items():
            self.values[key].setText(value)
        for box, on in ((self.mute, v["muted"]), (self.cut, v["silent"])):
            box.blockSignals(True)
            box.setChecked(on)
            box.blockSignals(False)


def readable(name, sid):
    return name.replace("_", " ").capitalize() if name else f"s{sid}"


class SignalPage(QWidget):
    """The signals of a few frames the car sends, editable: a box per bit, a number otherwise.
    What the NAC changes itself (settings, presets, clock) shows there too."""

    def __init__(self, bus, frames, text):
        super().__init__()
        self.bus, self.store, self.widgets, self.loaded = bus, bus.sim.vehicle, {}, False
        inner = QWidget()
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setWidget(inner)
        outer = QVBoxLayout(self)
        outer.addWidget(note(text))
        outer.addWidget(area, 1)
        root = QVBoxLayout(inner)
        for can_id in frames:
            found = sorted((byte, -bit, sid, length, name) for sid, (frame, byte, bit, length, name)
                           in self.store.signals.items() if frame == can_id)
            group = QGroupBox(f"0x{can_id:03X}  {self.store.names.get(can_id, '')}")
            grid = QGridLayout(group)
            for i, (byte, bit, sid, length, name) in enumerate(found):
                tip = f"s{sid} · byte {byte}, bit {-bit}, {length} bit{'s' if length > 1 else ''} · {name}"
                if length == 1:
                    w = QCheckBox(readable(name, sid))
                    w.toggled.connect(lambda on, s=sid: self.change(s, int(on)))
                    grid.addWidget(w, i // 2, i % 2 * 2, 1, 2)
                else:
                    w = QSpinBox()
                    w.setRange(0, min((1 << length) - 1, 2 ** 31 - 1))
                    w.setKeyboardTracking(False)
                    w.valueChanged.connect(lambda value, s=sid: self.change(s, value))
                    label = QLabel(readable(name, sid))
                    label.setToolTip(tip)
                    grid.addWidget(label, i // 2, i % 2 * 2)
                    grid.addWidget(w, i // 2, i % 2 * 2 + 1)
                w.setToolTip(tip)
                self.widgets[sid] = w
            root.addWidget(group)
        root.addStretch(1)
        self.timer = QTimer(self, interval=400, timeout=self.load)
        self.timer.start()
        self.load()

    def change(self, sid, value):
        self.bus.car_command(f"s{sid}={value}")

    def load(self):
        if self.loaded and not self.isVisible():
            return
        self.loaded = True
        for sid, w in self.widgets.items():
            if w.hasFocus():
                continue
            value = self.store.value(sid)
            w.blockSignals(True)
            w.setChecked(bool(value)) if isinstance(w, QCheckBox) else w.setValue(value)
            w.blockSignals(False)


class AllSignalsPage(QWidget):
    """Every signal the NAC receives from the car, with a filter; the value is edited in the table."""
    COLUMNS = ("Frame", "Signal", "Name", "Bits", "Value")

    def __init__(self, bus):
        super().__init__()
        self.bus, self.store, self.loading = bus, bus.sim.vehicle, False
        root = QVBoxLayout(self)
        root.addWidget(note("Every frame of the simulated car (../car/vehicle.py), signal by signal. A value typed "
                            "here leaves with the next send of the frame; decimal or 0x…"))
        self.filter = QLineEdit(placeholderText="Filter: identifier, signal number or name")
        self.filter.textChanged.connect(self.apply_filter)
        root.addWidget(self.filter)
        self.rows = sorted((frame, byte, -bit, sid, length, name) for sid, (frame, byte, bit, length, name)
                           in self.store.signals.items() if frame in self.store.frames)
        self.table = QTableWidget(len(self.rows), len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.verticalHeader().hide()
        self.table.setFont(mono())
        for r, (frame, byte, bit, sid, length, name) in enumerate(self.rows):
            cells = (f"{frame:03X} {self.store.names.get(frame, '')}", f"s{sid}", name, f"{byte}.{-bit}/{length}", "")
            for c, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if c != 4:
                    item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(r, c, item)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.itemChanged.connect(self.edited)
        root.addWidget(self.table, 1)
        self.timer = QTimer(self, interval=500, timeout=self.load)
        self.timer.start()
        self.load()

    def apply_filter(self, text):
        words = text.lower().split()
        for r in range(len(self.rows)):
            line = " ".join(self.table.item(r, c).text() for c in range(3)).lower()
            self.table.setRowHidden(r, not all(w in line for w in words))

    def edited(self, item):
        if self.loading or item.column() != 4:
            return
        sid = self.rows[item.row()][3]
        try:
            self.bus.car_command(f"s{sid}={int(item.text(), 0)}")
        except ValueError:
            pass
        self.load()

    def showEvent(self, event):
        super().showEvent(event)
        self.load()

    def load(self):
        if not self.isVisible() or self.table.state() == QAbstractItemView.EditingState:
            return
        self.loading = True
        for r, row_ in enumerate(self.rows):
            text = str(self.store.value(row_[3]))
            if self.table.item(r, 4).text() != text:
                self.table.item(r, 4).setText(text)
        self.loading = False


class CodingPage(QWidget):
    """The car's coding (keys of the NAC's registry, read from the dump) and our own values in their place,
    to try a configuration the car does not have: options, applications of the menu."""
    COLUMNS = ("Key", "Bytes", "Car", "Override")
    REGISTRY = "usr/share/ovip/Si/OIP_PSA_NAC_WAVE2_ERG_EmbRegistryIDs.csv"

    def __init__(self, factory):
        super().__init__()
        self.factory, self.rows, self.loading = factory, [], False
        root = QVBoxLayout(self)
        root.addWidget(car_chooser.CarChooser(factory))
        root.addWidget(note("Coding read from the dump (nothing is written to it). A value in the \"Override\" column, "
                            "in hexadecimal, replaces the car's; empty, the car takes its own back. The programs read the "
                            "coding when they start: applying restarts the factory screens; the whole system takes it "
                            "at its next start."))
        self.filter = QLineEdit(placeholderText="Filter: key name (TELECODING_FCT, LANG, CLIM…)")
        self.filter.textChanged.connect(self.apply_filter)
        self.only = QCheckBox("Only the overridden values")
        self.only.toggled.connect(lambda _: self.apply_filter(self.filter.text()))
        root.addLayout(row(self.filter, self.only))
        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.verticalHeader().hide()
        self.table.setFont(mono())
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        root.addWidget(self.table, 1)
        self.status = note("")
        root.addWidget(self.status)
        root.addLayout(row(button("Apply and restart the factory screens", self.apply),
                           button("Give everything back to the car", self.clear), stretch=True))
        self.filled = False

    def showEvent(self, event):
        super().showEvent(event)
        if not self.filled:
            self.filled = True
            self.fill()

    def path(self):
        return self.factory.run / "coding.txt"

    def overrides(self):
        try:
            return dict(line.strip().split("=", 1) for line in self.path().read_text().splitlines() if "=" in line)
        except OSError:
            return {}

    def fill(self):
        erg = screens.EMU / "cluster-media/erg"
        try:
            keys = {}
            for line in (screens.EMU / "data/rootfs" / self.REGISTRY).read_text(errors="replace").splitlines():
                parts = line.split(";")
                if len(parts) > 2 and parts[2].startswith("0x"):
                    keys.setdefault(parts[2][-4:].lower(), parts[1])
            out = subprocess.run([str(erg / "run.sh"), str(erg / "ergread"), *keys], capture_output=True, text=True,
                                 timeout=60).stdout
        except (OSError, subprocess.SubprocessError) as e:
            self.status.setText(f"Coding unreadable: {e} (has setup.sh run?)")
            return
        values = {}
        for m in re.finditer(r"key ([0-9a-f]+) container \d: (\d+) bytes:((?: [0-9a-f]{2})*)", out):
            values.setdefault(m[1].zfill(4), (int(m[2]), m[3].replace(" ", "")))
        overrides = self.overrides()
        self.rows = sorted((name, *values[ident]) for ident, name in keys.items() if ident in values)
        self.loading = True
        self.table.setRowCount(len(self.rows))
        for r, (name, size, value) in enumerate(self.rows):
            shown = value + ("…" if size * 2 > len(value) else "")
            for c, text in enumerate((name, str(size), shown, overrides.get(name, ""))):
                item = QTableWidgetItem(text)
                if c != 3:
                    item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(r, c, item)
        self.loading = False
        self.status.setText(f"{len(self.rows)} keys read from the dump, {len(overrides)} overridden.")
        self.apply_filter(self.filter.text())

    def apply_filter(self, text):
        words = text.lower().split()
        for r in range(self.table.rowCount()):
            name = self.table.item(r, 0).text().lower()
            hidden = not all(w in name for w in words) or (self.only.isChecked() and not self.table.item(r, 3).text())
            self.table.setRowHidden(r, hidden)

    def apply(self):
        lines, bad = [], []
        for r in range(self.table.rowCount()):
            name, value = self.table.item(r, 0).text(), self.table.item(r, 3).text().replace(" ", "")
            if not value:
                continue
            if len(value) % 2 or not re.fullmatch(r"[0-9a-fA-F]+", value):
                bad.append(name)
            else:
                lines.append(f"{name}={value.lower()}\n")
        if bad:
            self.status.setText("Values refused (hexadecimal, whole bytes): " + ", ".join(bad[:4]))
            return
        self.path().parent.mkdir(parents=True, exist_ok=True)
        self.path().write_text("".join(lines))
        self.status.setText(f"{len(lines)} values overridden; factory screens restarted.")
        self.factory.stop()
        QTimer.singleShot(1500, self.factory.start)

    def clear(self):
        for r in range(self.table.rowCount()):
            self.table.item(r, 3).setText("")
        self.apply()


class CarPanel(QTabWidget):
    """The simulated body control unit: climate, options and settings of the car, alerts, all signals, coding."""

    def __init__(self, bus, factory):
        super().__init__()
        self.addTab(BsiPanel(bus), "Climate")
        self.addTab(SignalPage(bus, (0x361, 0x2E1), "What the car says it has (0x361, 0x2E1): the options the NAC "
                               "takes into account in its Driving and Vehicle settings pages."), "Options")
        self.addTab(SignalPage(bus, (0x260, 0x220, 0x267, 0x2A7, 0x276), "The settings as the car keeps them. A "
                               "change made on the NAC's screen (frames 0x15B, 0x21B, 0x19B, 0x1DB, 0x39B) arrives "
                               "here: this is ASSUMED from the symmetry of the frames, not observed."),
                    "Settings")
        self.addTab(SignalPage(bus, (0x168, 0x1A1, 0x120, 0x1E1, 0x3E7, 0x227, 0x0E6, 0x128),
                               "Alerts, message shown (0x1A1: message number, then \"Display message\"), "
                               "tyres, service, lights of the buttons."), "Alerts")
        self.addTab(AllSignalsPage(bus), "All")
        self.addTab(CodingPage(factory), "Coding")


def air_bits(raw):
    """Value 651 -> bits face 1, feet 2, windscreen 4."""
    return {2: 2, 1: 3, 3: 5, 4: 4, 5: 7, 6: 6, 7: 8}.get(raw, 0)


# --------------------------------------------------------------------------- logs

class LogView(QWidget):
    """A log chosen in a list, followed live (reopened if the file is replaced)."""

    def __init__(self, files):
        super().__init__()
        self.combo = QComboBox()
        for label, path in files:
            self.combo.addItem(label, str(path))
        self.combo.currentIndexChanged.connect(self.choose)
        self.text = QPlainTextEdit(readOnly=True, maximumBlockCount=1500)
        self.text.setFont(mono())
        self.text.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.path = QLabel(objectName="note")
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.addWidget(self.combo)
        root.addWidget(self.text, 1)
        root.addWidget(self.path)
        self.follower = None
        self.choose()
        self.timer = QTimer(self, interval=500, timeout=self.poll)
        self.timer.start()

    def choose(self):
        if self.follower:
            self.follower.close()
        self.follower = screens.Follower(self.combo.currentData(), last=20000)
        self.text.clear()
        self.poll()

    def poll(self):
        if not self.isVisible():
            return
        data, fresh = self.follower.read()
        if fresh:
            self.text.clear()
        if data:
            self.text.appendPlainText(data[-60000:].decode(errors="replace").rstrip("\n"))
        missing = not self.follower.file
        self.path.setText(f"{self.follower.path}" + (" — not written yet" if missing else ""))


class AndroidAutoPanel(QWidget):
    STATES = {"absent": ("Not plugged", "#8b95a5"), "starting": ("Plugging…", "#ffb454"),
              "connected": ("Connected", "#6fd08c"), "unplugging": ("Unplugging…", "#ffb454"),
              "error": ("Failed", "#ff6b5e")}

    def __init__(self, aa, music):
        super().__init__()
        self.aa = aa
        root = QVBoxLayout(self)
        root.addWidget(note("Virtual USB phone: the NAC's real Android Auto service (under qemu, "
                            "bench ../android-auto) and the Android Auto application of an emulator. It is a machine apart from the whole "
                            "system, which cannot run Android Auto yet."))
        self.state = QLabel(objectName="value")
        self.message = note("")
        root.addWidget(self.state)
        root.addWidget(self.message)
        self.climate = QCheckBox("With our climate library (libnacu50clim.so) and the daemon")
        self.climate.setChecked(screens.CLIMATE_LIB.exists())
        if not screens.CLIMATE_LIB.exists():
            self.climate.setToolTip(f"Absent: {screens.CLIMATE_LIB} (variable NAC_FEATURES)")
        root.addWidget(self.climate)
        self.plug = button("Plug the phone", lambda: aa.plug(self.climate.isChecked()))
        self.unplug = button("Unplug", aa.unplug, "Closes the session and the bench")
        self.again = button("Restart", aa.relaunch)
        root.addLayout(row(self.plug, self.unplug, self.again, stretch=True))
        root.addWidget(MusicBox(music))
        logs = aa.run / "tmp"
        music = music.factory.run / "music/log"
        root.addWidget(LogView((("Bench (milestones)", aa.log), ("Our climate library", logs / "nacu50-aa.log"),
                                ("Library 06 (cluster)", logs / "nacu06-usb.log"),
                                ("Library 02 (wireless)", logs / "nacu02-wl.log"),
                                ("Android Auto service", aa.run / "service.log"),
                                ("Climate daemon", logs / "climate/climd.log"),
                                ("Music: ExportController", music / "ec.log"),
                                ("Music: ExportProtocol", music / "ep.log"),
                                ("Music: startup", music / "car.log"))), 1)
        aa.changed.connect(self.load)
        self.load()

    def load(self):
        text, color = self.STATES[self.aa.state]
        self.state.setText(text)
        self.state.setStyleSheet(f"color: {color}")
        self.message.setText(self.aa.message)
        idle = self.aa.state in ("absent", "error")
        self.plug.setEnabled(idle)
        self.climate.setEnabled(idle and screens.CLIMATE_LIB.exists())
        self.unplug.setEnabled(self.aa.state in ("starting", "connected"))
        self.again.setEnabled(self.aa.state != "unplugging")


class MusicBox(QGroupBox):
    """A track typed by hand, sent to the cluster by the real ExportController (nac_music.py)."""
    OBJECTS = {0x04: "cover", 0x09: "title", 0x10: "album", 0x11: "artist", 0x12: "app"}

    def __init__(self, music):
        super().__init__("Music to the cluster (without the phone)")
        self.music = music
        form = QFormLayout(self)
        self.title, self.artist, self.album = QLineEdit("Night drive"), QLineEdit("The Emulators"), QLineEdit(
            "Café tapes")
        self.cover = QLineEdit(placeholderText="picture file (optional)")
        browse = button("…", self.choose, "Choose a cover")
        browse.setFixedWidth(30)
        form.addRow("Title", self.title)
        form.addRow("Artist", self.artist)
        form.addRow("Album", self.album)
        form.addRow("Cover", row(self.cover, browse))
        self.fix = QCheckBox("nac_unchained 1.6: Android Auto titles (feature 10)")
        self.fix.toggled.connect(music.set_feature)
        form.addRow(self.fix)
        self.play = button("Play the track", lambda: music.play(
            self.title.text(), self.artist.text(), self.album.text(), self.cover.text().strip()))
        form.addRow(row(self.play, stretch=True))
        self.status = note("")
        form.addRow(self.status)
        music.changed.connect(self.load)
        self.load()

    def choose(self):
        path = QFileDialog.getOpenFileName(self, "Cover", "", "Images (*.png *.jpg *.jpeg)")[0]
        if path:
            self.cover.setText(path)

    def load(self):
        m = self.music
        got = ", ".join(f"{tag:02x} {self.OBJECTS[tag]} ({len(value)} o)"
                        for tag, value in sorted(m.objects.items()) if value)
        names = {0x14: " Android Auto", 0x06: " USB"}
        code = "—" if m.number is None else f"{m.number:02x}{names.get(m.number, '')}"
        self.status.setText(f"{m.message}\nSource code received by the cluster: {code}\n"
                            f"LVDS objects received: {got or '—'}")


class LogsPanel(QWidget):
    def __init__(self, factory, nac):
        super().__init__()
        self.nac, self.console = nac, None
        root = QVBoxLayout(self)
        run = nac.run
        self.power = QPushButton()
        self.power.clicked.connect(lambda: nac.stop() if nac.running() else nac.start())
        self.mods = QCheckBox("System with nac_unchained (data/rootfs-mods)")
        self.mods.setToolTip("The system that setup.sh --mods built, its services left running")
        self.mods.toggled.connect(lambda on: setattr(nac, "mods", on))
        root.addLayout(row(self.power, self.mods, stretch=True))
        self.status = note("")
        root.addWidget(self.status)
        logs = factory.run / "log"
        root.addWidget(LogView((("Factory screens: startup", factory.log), ("Interface (master)", logs / "master.log"),
                                ("Internal applications (hmi)", logs / "hmi.log"),
                                ("Climate", logs / "climate.log"), ("Applications menu", logs / "apps.log"),
                                ("Car of the factory screens", logs / "car.log"),
                                ("Whole system: serial console", run / "serial.log"),
                                ("Whole system: startup", run / "nac.log"),
                                ("Whole system: services", run / "out/services.log"),
                                ("Whole system: car.py", run / "car.log"),
                                ("Whole system: errors of car.py", run / "car.err"))), 2)
        root.addWidget(QLabel("Guest console (command run as root in the whole system)", objectName="note"))
        self.output = QPlainTextEdit(readOnly=True, maximumBlockCount=800)
        self.output.setFont(mono())
        root.addWidget(self.output, 1)
        self.input = QLineEdit(placeholderText="e.g. ps | grep conn")
        self.input.setFont(mono())
        self.input.returnPressed.connect(self.run_command)
        root.addWidget(self.input)
        nac.changed.connect(self.load)
        self.load()

    def load(self):
        self.power.setText("Stop the whole system" if self.nac.running()
                           else "Start the whole system (6 to 9 min, experimental)")
        self.status.setText(f"Whole system: {self.nac.message}" if self.nac.state != "stopped" else
                            "The whole firmware under qemu-system-arm, in a machine apart.")
        self.mods.setEnabled(not self.nac.running() and screens.MODS_ROOTFS.is_dir())
        up = self.nac.running() and (self.console is None)
        self.input.setEnabled(up)
        self.input.setToolTip("" if up else "The whole system is not started" if not self.nac.running()
                              else "A command is running")

    def run_command(self):
        command = self.input.text().strip()
        if not command or self.console:
            return
        self.input.clear()
        self.output.appendPlainText(f"# {command}")
        self.console = QProcess(self)
        self.console.setProcessChannelMode(QProcess.MergedChannels)
        self.console.finished.connect(self.done)
        self.console.start(sys.executable, ["-B", str(screens.SYSTEM_DIR / "guest.py"), "-d", str(self.nac.run), "sh",
                                            command, "30"])
        self.load()

    def done(self):
        text = bytes(self.console.readAll()).decode(errors="replace").rstrip()
        self.output.appendPlainText(text or "(no output)")
        self.console.deleteLater()
        self.console = None
        self.load()

    def stop(self):
        if self.console:
            self.console.kill()
            self.console.waitForFinished(2000)
