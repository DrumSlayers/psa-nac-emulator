# SPDX-License-Identifier: GPL-3.0-or-later
"""The physical controls under the screen, laid out as on the dashboard of the 508 II.

They act through keys.py (KEYS, press, release, turn, LEDS). A key whose message is not known yet, or whose
recipient is not there, is greyed and says so in its tooltip.
The icons are drawn here (no Peugeot picture).
"""
import math
import traceback

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QAbstractButton, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

import signals

try:
    import keys
    KEYS_ERROR = ""
except Exception as e:                            # the cockpit stays usable without the keys
    traceback.print_exc()
    keys, KEYS_ERROR = None, f"keys.py does not load: {e}"

PIANO = (("media", "Radio and media"), ("climate", "Climate"), ("nav", "Navigation"), ("vehicle", "Vehicle"),
         ("phone", "Phone"), ("apps", "Applications"), ("amplify", "i-Cockpit Amplify"))
TOUCH_KEYS = (("stop_start", "Stop & Start OFF"), ("defrost_front", "Windscreen demist"), ("recirc", "Recirculation"),
              ("defrost_rear", "Rear window heating"), ("clim_off", "Climate OFF"))
# Lights, read in the car's frames: {key: (identifier, signal, lit value)}
LEDS = keys.LEDS if keys else {}

INK = QColor("#2b2f36")
RED = QColor("#ff4a2e")


def spec(key_id):
    return keys.KEYS.get(key_id) if keys else None


def refusal(bus, key_id):
    """(reason to grey out, or None; tooltip when the key is active)."""
    entry = spec(key_id)
    if entry is None:
        return KEYS_ERROR or "key unknown to keys.py", ""
    if not entry["enabled"]:
        return entry.get("reason") or "no frame known for this key", ""
    if entry["needs_nac"] and not bus.key_status()[0]:
        return bus.key_status()[1], ""
    opens = entry.get("long") or entry.get("short") or ""
    return None, "\n".join(filter(None, (
        f"to {'the NAC' if entry['needs_nac'] else 'the simulated car'} · {entry.get('proof', '')}", opens)))


def icon(p, name, c, r):
    """Draws the icon `name` centred on c, of half-size r, with the current pen."""
    x, y = c.x(), c.y()
    pt = lambda a, b: QPointF(x + a * r, y + b * r)
    line = lambda a, b, d, e: p.drawLine(pt(a, b), pt(d, e))
    poly = lambda *xy, close=True: (p.drawPolygon if close else p.drawPolyline)(QPolygonF([pt(a, b) for a, b in xy]))
    text = lambda s, a, b, size: (p.setFont(QFont("Sans", max(5, int(r * size)), QFont.Bold)),
                                  p.drawText(QRectF(x + (a - 1.5) * r, y + (b - .6) * r, 3 * r, 1.2 * r),
                                             Qt.AlignCenter, s))

    def fan(a, b, s):
        for k in range(3):
            angle = k * 2 * math.pi / 3
            path = QPainterPath(pt(a, b))
            tip = pt(a + s * math.cos(angle), b + s * math.sin(angle))
            side = pt(a + s * math.cos(angle + 1.1), b + s * math.sin(angle + 1.1))
            path.quadTo(side, tip)
            path.quadTo(pt(a + .4 * s * math.cos(angle), b + .4 * s * math.sin(angle)), pt(a, b))
            p.drawPath(path)

    def waves():
        for a in (-.45, 0, .45):
            path = QPainterPath(pt(a, .55))
            path.cubicTo(pt(a - .25, .2), pt(a + .25, -.05), pt(a, -.4))
            p.drawPath(path)
            poly((a - .14, -.22), (a, -.42), (a + .14, -.22), close=False)

    if name == "media":
        line(-.25, .6, -.25, -.6)
        line(.6, .4, .6, -.8)
        line(-.25, -.6, .6, -.8)
        p.drawEllipse(pt(-.48, .6), r * .24, r * .2)
        p.drawEllipse(pt(.37, .4), r * .24, r * .2)
    elif name == "climate":
        fan(-.35, 0, .7)
        line(.65, -.7, .65, .35)
        p.drawEllipse(pt(.65, .55), r * .2, r * .2)
    elif name == "nav":
        poly((-.75, 0), (.75, -.65), (.75, .65))
        text("N", -1.15, -.55, .6)
    elif name == "vehicle":
        poly((-.9, .35), (-.9, .05), (-.55, -.05), (-.3, -.45), (.35, -.45), (.65, -.05), (.9, .05), (.9, .35))
        for a in (-.5, .5):
            p.drawEllipse(pt(a, .4), r * .18, r * .18)
    elif name == "phone":
        path = QPainterPath(pt(-.6, -.55))
        path.quadTo(pt(-.3, -.85), pt(-.1, -.3))
        path.lineTo(pt(-.3, -.1))
        path.quadTo(pt(-.05, .35), pt(.25, .45))
        path.lineTo(pt(.45, .2))
        path.quadTo(pt(.95, .45), pt(.6, .7))
        path.quadTo(pt(-.4, .9), pt(-.6, -.55))
        p.drawPath(path)
    elif name == "apps":
        for a in (-.55, .1):
            for b in (-.55, .1):
                p.drawRect(QRectF(pt(a, b), pt(a + .45, b + .45)))
    elif name == "amplify":
        p.drawEllipse(c, r * .3, r * .3)
        for k in range(8):
            a, b = math.cos(k * math.pi / 4), math.sin(k * math.pi / 4)
            line(.55 * a, .55 * b, .85 * a, .85 * b)
    elif name == "stop_start":
        p.drawEllipse(pt(0, -.4), r * .48, r * .48)
        text("A", 0, -.4, .48)
        text("OFF", 0, .55, .45)
    elif name in ("defrost_front", "defrost_rear"):
        if name == "defrost_front":
            path = QPainterPath(pt(-.95, -.35))
            path.quadTo(pt(0, -.85), pt(.95, -.35))
            path.lineTo(pt(.65, .45))
            path.lineTo(pt(-.65, .45))
            path.closeSubpath()
            p.drawPath(path)
        else:
            p.drawRoundedRect(QRectF(pt(-.85, -.55), pt(.85, .45)), r * .12, r * .12)
        waves()
    elif name == "recirc":
        box = QRectF(pt(-.6, -.6), pt(.6, .6))
        p.drawArc(box, 35 * 16, 120 * 16)
        p.drawArc(box, 215 * 16, 120 * 16)
        poly((.62, -.62), (.5, -.3), (.2, -.45), close=False)
        poly((-.62, .62), (-.5, .3), (-.2, .45), close=False)
    elif name == "clim_off":
        fan(-.3, -.3, .55)
        line(.55, -.8, .55, -.15)
        p.drawEllipse(pt(.55, .02), r * .15, r * .15)
        text("OFF", 0, .6, .45)
    elif name == "hazard":
        poly((0, -.75), (.85, .65), (-.85, .65))
        poly((0, -.3), (.4, .42), (-.4, .42))
    elif name == "lock":
        p.drawRoundedRect(QRectF(pt(-.5, -.05), pt(.5, .7)), r * .1, r * .1)
        p.drawArc(QRectF(pt(-.32, -.65), pt(.32, .2)), 0, 180 * 16)


class Key(QAbstractButton):
    """One key: `kind` is "piano", "touch" (capacitive), "top" or "wheel" (on the steering wheel, with its name)."""

    def __init__(self, bus, key_id, label, kind):
        super().__init__()
        self.bus, self.key_id, self.kind, self.led, self.label = bus, key_id, kind, False, label
        if kind == "piano":                       # tall and narrow, as the real ones
            self.setFixedSize(64, 112)
        else:
            self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            self.setFixedHeight({"touch": 46, "top": 34, "wheel": 22}[kind])
            self.setMinimumWidth(44)
        self.pressed.connect(self._press)
        self.released.connect(self._release)

    def refresh(self):
        """Greyed or not, and why (in the tooltip)."""
        reason, tip = refusal(self.bus, self.key_id)
        self.setEnabled(reason is None)
        label = (spec(self.key_id) or {}).get("label", self.label)
        self.setToolTip(f"{label}\n{'Disabled: ' + reason if reason else tip}")

    def _press(self):
        keys.press(self.bus, self.key_id)
        if self.kind == "piano":
            self.page.emit()

    page = Signal()                               # a piano key leads to its page, as in the car

    def _release(self):
        keys.release(self.bus, self.key_id)

    def wheelEvent(self, e):                      # the steering wheel's knob turns too
        if (spec(self.key_id) or {}).get("rotary") and e.angleDelta().y():
            keys.turn(self.bus, self.key_id, 1 if e.angleDelta().y() > 0 else -1)
        else:
            e.ignore()

    def set_led(self, on):
        if on != self.led:
            self.led = on
            self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h, down, off = self.width(), self.height(), self.isDown(), not self.isEnabled()
        if self.kind == "wheel":
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#3a404a" if down else "#1d2026"))
            p.drawRoundedRect(QRectF(1, 1, w - 2, h - 2), 4, 4)
            p.setPen(QColor("#565c66" if off else "#c9ced8"))
            p.setFont(QFont("Sans", 8))
            p.drawText(self.rect(), Qt.AlignCenter, p.fontMetrics().elidedText(self.label, Qt.ElideRight, w - 6))
            return
        if self.kind == "piano":
            drop = 3 if down else 0
            # metal lever seen from the front: thin at the top, wider towards you, rounded end
            body = QPainterPath(QPointF(w * .29, 2 + drop))
            body.lineTo(w * .71, 2 + drop)
            body.lineTo(w * .91, h - 15 + drop)
            body.quadTo(w * .93, h - 5 + drop, w * .78, h - 5 + drop)
            body.lineTo(w * .22, h - 5 + drop)
            body.quadTo(w * .07, h - 5 + drop, w * .09, h - 15 + drop)
            body.closeSubpath()
            metal = QLinearGradient(0, 0, w, 0)
            edge, middle, light = ("#41444a", "#55595f", "#63676e") if off else ("#878c94", "#c9cdd3", "#f4f5f7")
            for stop, color in ((0, edge), (.3, light), (.55, middle), (1, edge)):
                metal.setColorAt(stop, QColor(color))
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#05060799"))
            p.drawPath(body.translated(0, 5 - drop))
            p.setBrush(metal)
            p.drawPath(body)
            depth = QLinearGradient(0, 0, 0, h)
            depth.setColorAt(0, QColor(0, 0, 0, 120))
            depth.setColorAt(.6, QColor(0, 0, 0, 0))
            p.setBrush(depth)
            p.drawPath(body)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(INK, 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            icon(p, self.key_id, QPointF(w / 2, h - 25 + drop), 13)
            return
        if self.kind == "top":
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#2a2e35" if not down else "#3a404a"))
            p.drawRoundedRect(QRectF(1, 1, w - 2, h - 2), 4, 4)
        color = QColor("#565c66" if off else "#ffffff" if down else "#c9ced8")
        if self.key_id == "hazard" and not off:
            color = QColor("#ff9a3c" if self.led else "#ff5a4a")
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(color, 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        icon(p, self.key_id, QPointF(w / 2, h / 2 - (3 if self.kind == "touch" else 0)), 13 if self.kind == "touch" else 12)
        if self.kind == "touch":
            p.setPen(Qt.NoPen)
            p.setBrush(RED if self.led else QColor("#272a30"))
            p.drawRect(QRectF(w / 2 - 12, h - 6, 24, 4))


class Knob(QWidget):
    """The volume knob: mouse wheel or vertical drag = turn, click = press."""

    def __init__(self, bus):
        super().__init__()
        self.bus, self.angle, self.down, self.drag, self.moved, self.wheel = bus, 0, False, None, False, 0
        self.setFixedSize(86, 86)

    def refresh(self):
        reason, tip = refusal(self.bus, "volume")
        self.setEnabled(reason is None)
        self.setToolTip("Volume: mouse wheel or drag to turn, click to press\n" +
                        (f"Disabled: {reason}" if reason else tip))

    def turn(self, steps):
        self.angle = (self.angle + steps * 15) % 360
        keys.turn(self.bus, "volume", steps)
        self.update()

    def wheelEvent(self, e):
        self.wheel += e.angleDelta().y()
        if steps := int(self.wheel / 120):
            self.wheel -= steps * 120
            self.turn(steps)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.drag, self.moved = e.position().y(), False

    def mouseMoveEvent(self, e):
        if self.drag is not None and (steps := int((self.drag - e.position().y()) / 12)):
            self.drag -= steps * 12
            self.moved = True
            self.turn(steps)

    def mouseReleaseEvent(self, _):
        if self.drag is not None and not self.moved:
            keys.press(self.bus, "volume")
            keys.release(self.bus, "volume")
        self.drag = None

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = QPointF(self.width() / 2, self.height() / 2)
        shade = QLinearGradient(0, 0, self.width(), self.height())
        shade.setColorAt(0, QColor("#d8dbe0" if self.isEnabled() else "#60646b"))
        shade.setColorAt(1, QColor("#3c4047"))
        p.setPen(Qt.NoPen)
        p.setBrush(shade)
        p.drawEllipse(c, 38, 38)
        p.setBrush(QColor("#111317"))
        p.drawEllipse(c, 31, 31)
        a = math.radians(self.angle - 90)
        p.setPen(QPen(QColor("#e4e8ee" if self.isEnabled() else "#565c66"), 3, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(c + QPointF(math.cos(a), math.sin(a)) * 17, c + QPointF(math.cos(a), math.sin(a)) * 27)


class FrontPanel(QWidget):
    """Two strips to put around the screen: `top` (hazard, locking) and `bottom` (knob, keys)."""
    page = Signal()

    def __init__(self, bus):
        super().__init__()
        self.bus, self.table, self.values = bus, signals.Table(), {}
        self.keys = {}
        self.top, self.bottom = QWidget(), QWidget()
        row = QHBoxLayout(self.top)
        row.setContentsMargins(0, 0, 0, 0)
        row.addStretch(1)
        for key_id, label in (("hazard", "Hazard lights"), ("lock", "Door locking")):
            key = self._key(key_id, label, "top")
            key.setFixedWidth(96 if key_id == "hazard" else 60)
            row.addWidget(key)
        row.addStretch(1)
        row = QHBoxLayout(self.bottom)
        row.setContentsMargins(0, 0, 0, 0)
        self.knob = Knob(bus)
        row.addWidget(self.knob, 0, Qt.AlignVCenter)
        columns = QWidget()
        column = QVBoxLayout(columns)
        column.setContentsMargins(0, 0, 0, 0)
        row.addWidget(columns, 1)
        piano, touch = QHBoxLayout(), QHBoxLayout()
        column.addLayout(piano)
        column.addLayout(touch)
        piano.addStretch(1)
        for key_id, label in PIANO:
            piano.addWidget(self._key(key_id, label, "piano"))
            piano.addStretch(1)
        touch.addStretch(1)
        for key_id, label in TOUCH_KEYS:
            touch.addWidget(self._key(key_id, label, "touch"), 2)
        touch.addStretch(1)
        wheel = [(k, e["label"]) for k, e in (keys.KEYS.items() if keys else ()) if e.get("group") == "wheel"]
        if wheel:
            strip = QHBoxLayout()
            strip.setSpacing(3)
            column.addLayout(strip)
            strip.addWidget(QLabel("Wheel"))
            for key_id, label in wheel:            # short name; the whole name is in the tooltip
                short = label.split(" (")[0]
                strip.addWidget(self._key(key_id, short, "wheel"))
        bus.frame.connect(self.on_frame)
        self.refresh()

    def _key(self, key_id, label, kind):
        self.keys[key_id] = Key(self.bus, key_id, label, kind)
        self.keys[key_id].page.connect(self.page)
        return self.keys[key_id]

    def refresh(self):
        """To call again when the key channel appears or disappears."""
        for key in self.keys.values():
            key.refresh()
        self.knob.refresh()

    def on_frame(self, way, can_id, data):
        if way != "rx":
            return
        for key_id, (ident, sid, lit) in LEDS.items():
            if ident == can_id:
                for s, _, value, _ in self.table.decode(way, can_id, data):
                    if s == sid:
                        self.keys[key_id].set_led(value == lit)
        if can_id == 0x128:
            turns = signals.get(data, 1, 2, 1), signals.get(data, 1, 1, 1)
            self.keys["hazard"].set_led(all(turns))
