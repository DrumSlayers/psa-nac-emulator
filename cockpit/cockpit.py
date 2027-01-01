#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Virtual cockpit: the screen of the virtual NAC, the keys of the 508, the simulated cluster, the panels.

    ./cockpit.sh                 opens the window, starts the factory screens, plugs the virtual phone if it is there
    ./cockpit.sh --no-hmi        without starting the factory screens
    ./cockpit.sh --no-phone      without plugging the phone (the Android Auto tab does it)
    ./cockpit.sh --car CHOICE    in another car, BRAND/MODEL/POWERTRAIN (../car/models.py; also on the Coding page)
    ./cockpit.sh --photo F.png   no window: plays a scenario and saves F.png and F-<panel>.png
"""
import argparse
import fcntl
import os
import signal
import sys
import time
import traceback
import zlib
from pathlib import Path

from PySide6.QtCore import QPointF, QRect, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (QApplication, QButtonGroup, QComboBox, QDockWidget, QHBoxLayout, QLabel, QMainWindow,
                               QProgressBar, QPushButton, QTabWidget, QVBoxLayout, QWidget)

import screens
import car_chooser
import front_panel
import panels
import signals
from bus import Bus
from nac_music import NacMusic

try:
    import cirocco
    CIROCCO_ERROR = ""
except Exception as e:                            # the cockpit stays usable without the cluster
    traceback.print_exc()
    cirocco, CIROCCO_ERROR = None, f"Cluster unavailable: cirocco.py does not load ({e})"

HERE = Path(__file__).resolve().parent
STYLE = """
QWidget { background: #15181d; color: #dfe3ea; font-size: 12px; }
QToolTip { background: #232830; color: #eef1f6; border: 1px solid #4a5260; }
QPushButton { background: #262b34; border: 1px solid #3a414d; border-radius: 5px; padding: 5px 9px; }
QPushButton:hover { background: #323946; } QPushButton:pressed, QPushButton:checked { background: #465369; }
QPushButton:disabled { color: #5d6572; border-color: #2a2f38; }
QLineEdit, QComboBox, QDoubleSpinBox { background: #0f1115; border: 1px solid #343a45; border-radius: 4px; padding: 3px; }
QPlainTextEdit, QTableView, QTableWidget { background: #0c0e11; border: 1px solid #2a2f38; gridline-color: #222730;
    selection-background-color: #2c3a52; }
QHeaderView::section { background: #1d2128; color: #8b95a5; border: none; padding: 3px; }
QDockWidget::title { background: #1d2128; padding: 5px; }
QTabBar::tab { background: #1d2128; padding: 6px 11px; border: 1px solid #2a2f38; }
QTabBar::tab:selected { background: #313846; }
QLabel#note { color: #8b95a5; font-size: 11px; } QLabel#value { font-size: 21px; }
QLabel#state { background: #1d2128; border-radius: 5px; padding: 6px 9px; }
QGroupBox { border: 1px solid #2a2f38; border-radius: 5px; margin-top: 9px; padding-top: 6px; }
QGroupBox::title { subcontrol-origin: margin; left: 8px; color: #8b95a5; }
"""


class Screen(QWidget):
    """The NAC's screen, 1920 x 720, scaled. `source` is the machine shown."""

    def __init__(self, source):
        super().__init__()
        self.source, self.press, self.at, self.idle_text = source, None, None, ""
        self.setMinimumSize(640, 240)

    def set_source(self, source):
        if source is not self.source:
            self.release()
            self.source = source
        self.update()

    def area(self):
        w = min(self.width(), self.height() * screens.WIDTH // screens.HEIGHT)
        h = w * screens.HEIGHT // screens.WIDTH
        return QRect((self.width() - w) // 2, (self.height() - h) // 2, w, h)

    def to_nac(self, pos):
        r = self.area()
        return (min(screens.WIDTH - 1, max(0, int((pos.x() - r.x()) * screens.WIDTH / r.width()))),
                min(screens.HEIGHT - 1, max(0, int((pos.y() - r.y()) * screens.HEIGHT / r.height()))))

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r, picture = self.area(), self.source.picture
        p.fillRect(r, QColor("black"))
        if picture is not None:
            p.drawImage(r, picture)
        else:
            p.setPen(QColor("#8b95a5"))
            p.setFont(QFont("Sans", 12))
            p.drawText(r.adjusted(30, 20, -30, -20), Qt.AlignCenter | Qt.TextWordWrap, self.idle_text)
        if (age := self.source.stale()) is not None:
            banner = QRect(r.x(), r.y(), r.width(), 30)
            p.fillRect(banner, QColor(190, 60, 40, 215))
            p.setPen(QColor("white"))
            p.setFont(QFont("Sans", 11, QFont.Bold))
            p.drawText(banner, Qt.AlignCenter, f"picture frozen for {age} s")
        if self.at is not None:
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(QPen(QColor(90, 170, 255, 220), 3))
            p.drawEllipse(self.at, 16, 16)

    # On both NACs the finger follows the mouse (a swipe in several steps); the Android Auto bench
    # only does a tap or a straight swipe, sent on release.
    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton or self.source.picture is None or not self.area().contains(e.position().toPoint()):
            return
        self.press, self.at = self.to_nac(e.position()), e.position()
        if hasattr(self.source, "pointer"):
            self.source.pointer(*self.press, 1)
        self.update()

    def mouseMoveEvent(self, e):
        if self.press is None:
            return
        self.at = e.position()
        if hasattr(self.source, "pointer"):
            self.source.pointer(*self.to_nac(self.at), 1)
        self.update()

    def mouseReleaseEvent(self, e):
        self.release(e.position())

    def release(self, pos=None):
        if self.press is None:
            return
        end = self.to_nac(pos or self.at or QPointF())
        if hasattr(self.source, "pointer"):
            self.source.pointer(*end, 0)
        else:
            near = abs(end[0] - self.press[0]) + abs(end[1] - self.press[1]) < 25
            self.source.touch(*(end if near else self.press), *end)
        self.press = self.at = None
        self.update()


class Cockpit(QMainWindow):
    def __init__(self, run, nac_command=None, aa=None, factory_command=None):
        super().__init__()
        self.setWindowTitle("508 cockpit: virtual NAC and simulated car")
        self.setStyleSheet(STYLE)
        run = Path(run).resolve()
        self.bus = Bus(run, self)
        # factory.py wants a short folder in memory; one per run directory of the cockpit
        short = Path(os.environ.get("XDG_RUNTIME_DIR", run)) / f"nac-emu-cockpit-{zlib.crc32(bytes(run)):08x}"
        self.factory = screens.NacFactory(self.bus, short, run / "factory.log", factory_command, self)
        self.nac = screens.NacSystem(self.bus, run / "nac", nac_command, self)
        self.nac.coding = short / "coding.txt"
        self.aa = aa(self.bus, self) if aa else screens.AaBench(self.bus, parent=self)
        self.music = NacMusic(self.factory, self)
        self.music.lvds_object.connect(self.bus.lvds)
        self.mode, self.closed, self._keys = "auto", False, None
        self._restart, self._to_system = None, False          # Reboot NAC: what starts again, and its screen
        self._restart_timer = QTimer(self, singleShot=True, timeout=self._start_again)
        self.left_aa = False                      # a piano key left Android Auto for a page of the NAC

        # ---- central column: status, screen, controls
        central = QWidget()
        column = QVBoxLayout(central)
        bar = QHBoxLayout()
        column.addLayout(bar)
        bar.addWidget(QLabel("Screen:"))
        group = QButtonGroup(self)
        self.choices = {}
        for mode, text, tip in (("auto", "Automatic", "Android Auto when the phone is connected; "
                                                      "a piano key returns to the NAC's pages"),
                                ("nac", "NAC", "The factory screens"),
                                ("aa", "Android Auto", "The bench and its phone"),
                                ("system", "Whole system", "Experimental (Logs tab)")):
            choice = QPushButton(text, checkable=True, checked=mode == "auto")
            choice.setToolTip(tip)
            choice.clicked.connect(lambda _=False, m=mode: self.set_mode(m))
            group.addButton(choice)
            bar.addWidget(choice)
            self.choices[mode] = choice
        bar.addStretch(1)
        reboot = QPushButton("Reboot NAC")
        reboot.setToolTip("Stops the NAC shown (factory screens, or the whole system) and starts it again")
        reboot.clicked.connect(lambda _=False: self.reboot_nac())
        bar.addWidget(reboot)
        self.status = QLabel(objectName="state", wordWrap=True)
        self.status.setMinimumHeight(44)
        column.addWidget(self.status)
        self.progress = QProgressBar(textVisible=True)
        self.progress.setFixedHeight(18)
        column.addWidget(self.progress)
        self.front_panel = front_panel.FrontPanel(self.bus)
        self.front_panel.page.connect(self.to_page)
        self.screen = Screen(self.factory)
        column.addWidget(self.front_panel.top)
        column.addWidget(self.screen, 1)
        column.addWidget(self.front_panel.bottom)
        self.setCentralWidget(central)

        # ---- cluster, detachable
        holder = QWidget()
        inside = QVBoxLayout(holder)
        inside.setContentsMargins(4, 2, 4, 4)
        self.cluster = None
        if cirocco:
            self.cluster = cirocco.Cirocco()
            self.cluster.setMinimumSize(560, 210)
            self.bus.frame.connect(self.cluster.on_frame)
            self.bus.lvds.connect(self.cluster.on_lvds)
            self.music.frame_received.connect(self.cluster.ack_lvds)
            self.music.source.connect(self.cluster.set_lvds_source)
            self.bus.state.connect(self.cluster.on_state)
            self.cluster.emit_frame.connect(self.bus.send_cluster)
            self.aa.map_image.connect(self.cluster.set_map)
            self.aa.turns.connect(self.cluster.set_phone_turns)
            self.cluster.on_state(self.bus.vehicle)
            line = QHBoxLayout()
            line.addWidget(QLabel("View", objectName="note"))
            view = QComboBox()
            for name, label in cirocco.VIEWS.items():
                view.addItem(label, name)
            view.setCurrentIndex(view.findData(self.cluster.view))
            view.currentIndexChanged.connect(lambda _: setattr(self.cluster, "view", view.currentData()))
            self.view_combo = view
            line.addWidget(view)
            for side, label in (("left_widget", "Left"), ("right_widget", "Right")):
                combo = QComboBox()
                for name, text in cirocco.WIDGETS.items():
                    combo.addItem(text, name)
                combo.setCurrentIndex(combo.findData(getattr(self.cluster, side)))
                combo.setToolTip("Side widgets of the Personal view")
                combo.currentIndexChanged.connect(lambda _, c=combo, s=side: setattr(self.cluster, s, c.currentData()))
                line.addWidget(QLabel(label, objectName="note"))
                line.addWidget(combo)
            line.addStretch(1)
            detach = QPushButton("Detach")
            detach.setToolTip("The cluster in its own window (double-click the title to put it back)")
            detach.clicked.connect(lambda: self.cluster_dock.setFloating(not self.cluster_dock.isFloating()))
            line.addWidget(detach)
            inside.addLayout(line)
            inside.addWidget(self.cluster, 1)
        else:
            inside.addWidget(QLabel(CIROCCO_ERROR, objectName="state", wordWrap=True))
        self.cluster_dock = self.dock("CIROCCO cluster (simulated)", holder, Qt.TopDockWidgetArea)
        self.cluster_dock.topLevelChanged.connect(lambda out: out and self.cluster_dock.resize(1200, 500))

        # ---- debugging panels, in tabs
        self.setCorner(Qt.TopRightCorner, Qt.RightDockWidgetArea)
        self.setTabPosition(Qt.RightDockWidgetArea, QTabWidget.North)
        table = signals.Table()
        self.bus_panel = panels.BusPanel(self.bus, table, HERE / "run/recordings")
        self.logs_panel = panels.LogsPanel(self.factory, self.nac)
        self.panels = {}
        for key, title, widget in (("bus", "Bus", self.bus_panel),
                                   ("vehicle", "Vehicle", panels.VehiclePanel(self.bus)),
                                   ("bsi", "BSI", panels.CarPanel(self.bus, self.factory)),
                                   ("android-auto", "Android Auto",
                                    panels.AndroidAutoPanel(self.aa, self.music)),
                                   ("logs", "Logs", self.logs_panel)):
            widget.setMinimumWidth(440)
            dock = self.dock(title, widget, Qt.RightDockWidgetArea)
            if self.panels:
                self.tabifyDockWidget(self.panels["bus"], dock)
            self.panels[key] = dock
        self.panels["bus"].raise_()

        for source in (self.factory, self.nac, self.aa):
            source.changed.connect(self.sync)
            source.image.connect(lambda _, x=source: self.screen.source is x and self.screen.update())
        self.ticker = QTimer(self, interval=500, timeout=self.sync)
        self.ticker.start()
        self.sync()

    def dock(self, title, widget, area):
        dock = QDockWidget(title, self)
        dock.setObjectName(title)
        dock.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable)
        dock.setWidget(widget)
        self.addDockWidget(area, dock)
        return dock

    def reboot_nac(self):
        """Stops the NAC in use and starts it again: the whole system when it is the one shown, else the factory
        screens. The simulated car keeps running, as the car does when the NAC restarts."""
        whole = self.mode == "system"
        nac = self.nac if whole else self.factory
        nac.stop()                                # the whole system stopped: sync() goes back to the automatic screen
        self._restart = nac, whole
        self._restart_timer.start(1500)

    def _start_again(self):
        nac, whole = self._restart
        if self.closed:
            return
        nac.start()
        self._to_system = whole                   # shown again as soon as it runs: sync()

    def set_mode(self, mode):
        self.mode, self.left_aa = mode, False
        self.choices[mode].setChecked(True)
        self.sync()

    def to_page(self):
        """Piano key during Android Auto: the NAC's page comes to the front, as in the car."""
        if self.screen.source is self.aa:
            self.set_mode("auto")
            self.left_aa = True
            self.sync()

    def sync(self):
        """Choice of the screen shown, of who gets the keys, and the status line."""
        if self.aa.state != "connected":
            self.left_aa = False
        full = self.nac.running()
        self.choices["system"].setVisible(full)
        if full and self._to_system:
            self._to_system = False
            self.set_mode("system")
            return
        if self.mode == "system" and not full:
            self.set_mode("auto")
            return
        aa_shown = self.mode == "aa" or self.mode == "auto" and self.aa.state == "connected" and not self.left_aa
        source = self.aa if aa_shown else self.nac if self.mode == "system" else self.factory
        owner = self.nac if source is self.nac else self.factory
        self.bus.key_sink, self.bus.key_reason = owner.keys()

        booting = source is self.factory and self.factory.state == "starting"
        boot = self.nac.boot() if source is self.nac else None
        self.progress.setVisible(booting or boot is not None)
        if booting:
            self.progress.setRange(0, 0)
            self.progress.setFormat(f"Factory screens: starting, {self.factory.elapsed()} s")
        elif boot:
            self.progress.setRange(0, 1000)
            self.progress.setValue(int(boot[0] * 1000))
            self.progress.setFormat(f"Whole system: starting, {boot[1] // 60} min of 6 to 9 (estimate)")
            self.progress.setToolTip(f"Last console line: {boot[2]}")

        phone = f"Phone: {self.aa.message}"
        if self.aa.map:
            phone += " · cluster map: real picture from the phone (feature 06)"
        if source is self.aa:
            lines = ["<b>Screen: Android Auto</b> — the NAC's service alone (bench), another machine than the factory "
                     "screens; same car. A piano key returns to the NAC's pages.", phone]
            self.screen.idle_text = f"Android Auto: {self.aa.message}\n(Android Auto tab to plug)"
        elif source is self.nac:
            lines = [f"<b>Screen: whole system</b> (experimental) · {self.nac.message}", phone]
            self.screen.idle_text = f"Whole system: {self.nac.message}"
        else:
            text = {"stopped": "factory screens stopped", "error": self.factory.message}.get(
                self.factory.state, f"factory screens: {self.factory.message}")
            lines = [f"<b>Screen: NAC</b> (factory programs under qemu) · {text}",
                     phone + (" · Automatic or “Android Auto” to go back to it" if self.left_aa else "")]
            self.screen.idle_text = text
        available, reason = self.bus.key_status()
        if not available:
            lines[1] += f" · Keys to the NAC unavailable: {reason}"
        text = "<br>".join(x.replace("\n", " ") if "<b>" in x else x.replace("<", "&lt;").replace("\n", " ")
                           for x in lines)
        if text != self.status.text():
            self.status.setText(text)
            failed = "error" in (self.factory.state, self.nac.state, self.aa.state)
            self.status.setStyleSheet("color: #ff8a7d" if failed else "")
        if (available, reason) != self._keys:
            self._keys = available, reason
            self.front_panel.refresh()
        self.screen.set_source(source)

    def closeEvent(self, e):
        if not self.closed:
            self.closed = True
            self.ticker.stop()
            self._restart_timer.stop()
            self.hide()
            self.cluster_dock.hide()
            self.bus_panel.set_recording(False)
            self.logs_panel.stop()
            self.aa.stop()
            self.music.stop()
            self.factory.stop()
            self.nac.stop()
            self.bus.close()
        e.accept()


def fit(win, width, height):
    """Window size and sharing of the room: panels on the right, cluster above the screen."""
    win.resize(width, height)
    win.resizeDocks([win.panels["bus"]], [min(640, width // 3)], Qt.Horizontal)
    win.resizeDocks([win.cluster_dock], [min(int(height * .29), (width - min(640, width // 3)) * 3 // 8)], Qt.Vertical)


def scenario(win, photo, wait):
    """Plays a short session and saves the window and each panel."""
    bus, out = win.bus, Path(photo).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    shot = lambda widget, name="": widget.grab().save(str(out.with_name(f"{out.stem}{name}{out.suffix}")))

    def drive():
        bus.set_vehicle(speed=87, rpm=2150, gear="D4", parking_brake=False, fuel=41, ext_temp=4.5,
                        lights={"low": True}, turn_left=True)
        bus.car_command("fan=5")
        bus.car_command("rear_defrost")
        bus.car_command("stop_start")
        bus.send_rx(0x161, bytes(signals.vehicle_frames(bus.vehicle)[0x161]))

    def take_shots():
        shot(win)
        for name, dock in win.panels.items():
            dock.raise_()
            if name == "bus":
                win.bus_panel.view.selectRow(0)
                win.bus_panel.refresh()
            QApplication.processEvents()
            shot(win, f"-{name}")
            pages = dock.widget()
            for i in range(pages.count() if isinstance(pages, panels.CarPanel) else 0):
                pages.setCurrentIndex(i)
                QApplication.processEvents()
                shot(win, f"-{name}-{pages.tabText(i).lower()}")
        if win.cluster:
            win.panels["bus"].raise_()
            for view in ("navigation", "personal", "minimal"):
                win.view_combo.setCurrentIndex(win.view_combo.findData(view))
                QApplication.processEvents()
                shot(win.cluster, f"-cluster-{view}")
            win.view_combo.setCurrentIndex(win.view_combo.findData("dials"))
            win.cluster_dock.setFloating(True)
            QApplication.processEvents()
            shot(win.cluster_dock, "-cluster-detached")
        win.close()
        QApplication.quit()

    def play():
        drive()
        QTimer.singleShot(3000, take_shots)

    QTimer.singleShot(700 + wait * 1000, play)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--photo", help="no window: save pictures and exit")
    ap.add_argument("--wait", type=int, default=0, metavar="S",
                    help="with --photo: start the factory screens and let them run S seconds before the pictures")
    ap.add_argument("--no-hmi", action="store_true", help="do not start the factory screens")
    ap.add_argument("--no-phone", action="store_true", help="do not plug the virtual phone when opening")
    ap.add_argument("--run", default=HERE / "run", type=Path, help="run directory")
    ap.add_argument("--car", default=os.environ.get("NAC_CAR"), metavar="CHOICE",
                    help="another car, BRAND/MODEL/POWERTRAIN (nac-emu cars); dump: the dump's again")
    opts = ap.parse_args()
    if opts.car is not None:
        try:
            car_chooser.models.parse(opts.car)
        except ValueError as e:
            ap.error(f"--car: {e}")
    if opts.photo:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        if opts.run == HERE / "run":
            opts.run = HERE / "run/photo"
    opts.run.mkdir(parents=True, exist_ok=True)
    lock = open(opts.run / "cockpit.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit(f"A cockpit already runs with the directory {opts.run}.")
    app = QApplication(sys.argv[:1])
    win = Cockpit(opts.run)
    car_chooser.choose(win.factory, opts.car)
    signal.signal(signal.SIGINT, lambda *_: win.close() and app.quit())
    signal.signal(signal.SIGTERM, lambda *_: win.close() and app.quit())
    app.aboutToQuit.connect(win.close)
    screen = app.primaryScreen().availableGeometry()
    win.show()
    fit(win, 1900, 1200) if opts.photo else fit(win, min(1900, screen.width()), min(1320, screen.height()))
    if opts.photo:
        if opts.wait:
            win.factory.start()
        scenario(win, opts.photo, opts.wait)
    else:
        if not opts.no_hmi:
            win.factory.start()
        if not opts.no_phone and win.aa.preflight() is None:   # else the tab says why on click
            win.aa.plug()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
