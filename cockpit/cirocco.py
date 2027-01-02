# SPDX-License-Identifier: GPL-3.0-or-later
"""Simulated CIROCCO cluster (QPainter drawing, 1920x720 logical coordinates).

Frame and signal names: PSA-RE (https://github.com/prototux/PSA-RE), Apache-2.0,
taken from its frame database, reformatted and modified. See NOTICE.md.

Three origins of data, kept apart (see `sources()` and `emitted`):
- "rx" frames: the simulated car (speed, engine speed, warning lights...);
- "tx" frames and LVDS objects: what the NAC tells the cluster (media, guidance, phone, speed limit);
- `on_state`: only what no frame carries (passenger and rear doors).
Bit positions: can-table.txt and usdt-table.txt. Scales and meaning of the codes: PSA-RE (deduced).
See cirocco-notes.md for the list of what is proven / deduced / invented.
"""
import math
import re
import sys
import time
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QBrush, QFontMetricsF, QFontDatabase, QColor, QConicalGradient, QFont, QImage, QLinearGradient, QPainter, QPainterPath,
                           QPen, QPixmap, QPolygonF, QRadialGradient)
from PySide6.QtWidgets import QSizePolicy, QWidget

import signals

W, H = 1920, 720
VIEWS = {"dials": "Dials", "navigation": "Navigation", "personal": "Personal", "minimal": "Minimal"}
WIDGETS = {"media": "Media", "navigation": "Navigation", "trip_computer": "Trip computer",
           "tachometer": "Tachometer", "temperatures": "Temperatures"}
# 0x2D7 LVDS_VIDEO_FORMAT asked per view (deduced): 0 no video, 1 full screen, 3 window.
VIDEO_FORMAT = {"dials": 0, "navigation": 1, "minimal": 0}
# Widgets announced to the NAC by 0x2D7: INVENTED (what the real CIROCCO declares is not known).
CAPABILITIES = {"custom_image": False, "tachometer": True, "adas": False, "style_decor": False, "power_gauge": False,
                "g_meter": False, "temp_gauges": True, "hybrid_flow": False, "powermeter": False, "full_media": True,
                "light_media": False, "full_nav": True, "light_nav": False, "trip_computer": True, "daa": False,
                "ecoach": False}
_CAPABILITY_SIDS = dict(zip(CAPABILITIES, range(775, 791)))

# Values read in the car's frames: {identifier: ((signal number, key, conversion), ...)}
_RX = {
    0x0B6: ((366, "rpm", lambda x: None if x == 0xFFFF else x / 8),
            (368, "speed", lambda x: None if x == 0xFFFF else x / 100)),
    0x0F6: ((410, "main_status", int), (409, "powertrain", int), (403, "coolant", lambda x: x - 40),
            (404, "odometer", lambda x: None if x == 0xFFFFFF else x / 10),
            (405, "ext_temp", lambda x: None if x == 0xFF else x / 2 - 40), (406, "reverse", bool)),
    0x128: ((431, "side", bool), (432, "low", bool), (433, "high", bool), (434, "fog_front", bool),
            (435, "fog_rear", bool), (436, "turn_right", bool), (437, "turn_left", bool), (439, "gear_position", int),
            (440, "gearbox_mode", int), (442, "gearbox_type", int), (444, "parking_brake", bool),
            (447, "low_fuel", bool)),
    0x036: ((473, "night", bool), (475, "brightness", int)),
    0x161: ((486, "oil_temp", lambda x: None if x == 0xFF else x - 40),
            (487, "fuel", lambda x: None if x == 0xFF else x)),
    0x221: ((754, "consumption", lambda x: None if x == 0xFFFF else x / 10),
            (755, "range_km", lambda x: None if x == 0xFFFF else x)),
    0x236: ((821, "door_trunk", bool), (822, "door_driver", bool)),
}
# Fields the NAC's table does not list (the NAC does not read them): PSA-RE position.
# "power": HYBRID_POWER_TRACTION, 0.5 % per bit from -50 %
_RX_EXTRA = {0x1E7: (((4, 0, 9), "power"),),
             0x128: (((2, 3, 3), "gear_ratio"), ((6, 6, 1), "seatbelt")),
             0x227: (((4, 3, 2), "stop_start_off"),)}          # position: signals.py

FLOW_CONTROL = {0x328: 0x2DC, 0x229: 0x269, 0x0A9: 0x0E9}     # long frames (PSA-RE isotp)
LVDS_TITLE, LVDS_ALBUM, LVDS_ARTIST, LVDS_APP, LVDS_COVER = 0x09, 0x10, 0x11, 0x12, 0x04
LVDS_CALL_COUNT, LVDS_CALL_TEXT = 0x30, 0x4A
LVDS_CALLERS = (0x25, 0x26, 0x27, 0x28, 0x29, 0x43, 0x36, 0x37, 0x38, 0x44)
_MEDIA_KEYS = {LVDS_TITLE: "title", LVDS_ALBUM: "album", LVDS_ARTIST: "artist"}
_ORIGINS = {0: "Radio", 1: "Phone", 2: "Media", 3: "Off", 4: "Other source"}
_MEDIA_TYPES = ("CD", "CD changer", "iPod", "USB", "Bluetooth streaming", "Auxiliary 1", "Auxiliary 2", "Hard disk")
_BANDS = {1: "FM1", 2: "FM2", 3: "DAB", 4: "FM auto", 5: "MW", 6: "LW"}
_RADARS = {1: "Fixed camera", 2: "Red light camera", 3: "Danger zone", 10: "Camera", 11: "Mobile camera",
           12: "Mobile camera", 13: "Mobile camera", 14: "Average speed", 17: "Red light camera", 19: "Mobile camera"}

WHITE, GREY, DIM = QColor(240, 243, 250), QColor(160, 168, 185), QColor(95, 102, 120)
RED, ORANGE, GREEN, BLUE = QColor(230, 55, 45), QColor(245, 150, 35), QColor(70, 220, 110), QColor(80, 150, 255)
ACCENT, COPPER = QColor(110, 165, 255), QColor(176, 130, 102)


def maneuver_distance(code):
    """Distance code (13 bits of 0x169, 5 bits of 0x229/0x3A1) -> metres; None if invalid."""
    if code < 0 or code >= 8191:
        return None
    if code <= 10:
        return code * 10
    if code <= 16:
        return 100 + (code - 10) * 50
    if code <= 18:
        return (code - 14) * 200
    if code <= 29:
        return 1000 + (code - 19) * 200
    return (code - 26) * 1000


def destination_distance(code):
    """DISTANCE_TO_DESTINATION code (14 bits) -> metres; None if invalid."""
    if code <= 9999:
        return code * 1000
    n = code - 10000
    if n <= 9:
        return (n + 1) * 10
    if n <= 15:
        return 100 + (n - 9) * 50
    return {16: 600, 17: 800, 18: 1200, 19: 1400, 20: 1600, 21: 1800, 22: 2200, 23: 2400, 24: 2600, 25: 2800}.get(n)


# every distance the codes can say (the NAC's navigation rounds to them; ours do the same for the phone's metres)
_MANEUVER_STEPS = sorted({maneuver_distance(c) for c in range(4096)})        # 0x169
_SETPOINT_STEPS = _MANEUVER_STEPS[:27]                                          # 0x229: five bits
_DESTINATION_STEPS = sorted({d for d in map(destination_distance, range(10026)) if d is not None})


def format_distance(metres):
    if metres is None:
        return "--"
    if metres < 1000:
        return f"{metres} m"
    return f"{metres / 1000:g} km"


def decode_text(raw):
    """Text up to the first zero: UTF-8, else Latin-1 (deduced; the encoding on the bus is not established)."""
    try:
        return raw.split(b"\0")[0].decode()
    except UnicodeDecodeError:
        return raw.split(b"\0")[0].decode("latin-1")


class IsoTp:
    """ISO-TP reassembly on the receiving side, as the cluster does on the real CAN bus."""

    def __init__(self, send_flow_control):
        self.send_flow_control = send_flow_control
        self.pending = {}                                       # id -> [total, data, expected no., deadline]

    def feed(self, can_id, data, now=None):
        """Whole payload, or None while it is incomplete (or if the frame is refused)."""
        if not data:
            return None
        now = time.monotonic() if now is None else now
        kind, low = data[0] >> 4, data[0] & 0x0F
        if kind == 0:
            self.pending.pop(can_id, None)
            return data[1:1 + low] if 0 < low <= len(data) - 1 else None
        if kind == 1 and len(data) == 8:
            total = low << 8 | data[1]
            if total < 8:
                return None
            self.pending[can_id] = [total, bytearray(data[2:]), 1, now + 1.0]
            self.send_flow_control(FLOW_CONTROL[can_id], bytes((0x30, 0, 0)))   # continue, no limit, no delay
            return None
        if kind == 2 and can_id in self.pending:
            total, buf, expected, deadline = entry = self.pending[can_id]
            if low != expected or now > deadline:
                del self.pending[can_id]
                return None
            buf += data[1:]
            entry[2], entry[3] = (expected + 1) & 0x0F, now + 1.0
            if len(buf) >= total:
                del self.pending[can_id]
                return bytes(buf[:total])
        return None


class Cirocco(QWidget):
    emit_frame = Signal(int, bytes)

    def __init__(self, parent=None, transport="vuc"):
        """`transport` of the long frames: "vuc" = whole payload (as /dev/vuc_can),
        "can" = 8-byte ISO-TP frames (capture of the real bus)."""
        super().__init__(parent)
        _font(10)                                 # the car's fonts are loaded before the first picture, not during it
        if transport not in ("vuc", "can"):
            raise ValueError(transport)
        self.transport = transport
        self.setMinimumSize(480, 180)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._table = signals.load()
        self._isotp = IsoTp(self.emit_frame.emit)
        self.capabilities = dict(CAPABILITIES)
        self._view = "dials"
        self._left, self._right = "media", "navigation"
        self.car = {}                       # key -> (value, origin)
        self.nav = {}                       # key -> (value, origin)
        self.can_media = None               # last 0x328 decoded
        self.lvds_media = {}                # "title"/"album"/"artist"/"app"/"cover" -> text or picture
        self.lvds_source = None             # source code in the LVDS frame (0x14 Android Auto, 0x06 USB)
        self.phone_lvds = {}                # tag -> text
        self.state = {}
        self.emitted = {}                   # id -> [(field, value, "protocol"|"simulated vehicle"|"invented")]
        self._map = None
        self._shown = {"speed": 0.0, "rpm": 0.0}
        self._cache = {}
        self._blink = False
        self._tick_time = time.monotonic()
        self._animation = QTimer(self, interval=16, timeout=self._animate)
        self._periodic = QTimer(self, interval=100, timeout=self._send_periodic)
        self._periods = 0
        self._animation.start()
        self._periodic.start()

    # ------------------------------------------------------------------ interface
    @property
    def view(self):
        return self._view

    @view.setter
    def view(self, name):
        if name not in VIEWS:
            raise ValueError(name)
        if name != self._view:
            self._view = name
            self._send_settings()
            self.update()

    @property
    def left_widget(self):
        return self._left

    @left_widget.setter
    def left_widget(self, name):
        self._set_widgets(name, self._right)

    @property
    def right_widget(self):
        return self._right

    @right_widget.setter
    def right_widget(self, name):
        self._set_widgets(self._left, name)

    def _set_widgets(self, left, right):
        if left not in WIDGETS or right not in WIDGETS:
            raise ValueError((left, right))
        self._left, self._right = left, right
        self._send_settings()
        self.update()

    def sizeHint(self):
        return QSize(960, 360)

    def heightForWidth(self, width):
        return width * H // W

    def set_map(self, image):
        """Picture of the cluster framebuffer (800x480 on the NAC), or None."""
        self._map = None if image is None or image.isNull() else image
        self.update()

    def on_state(self, state):
        self.state = dict(state)
        self.update()

    def on_frame(self, direction, can_id, data):
        data = bytes(data)
        if direction == "rx":
            self._on_car(can_id, data)
        elif direction == "tx":
            if can_id in FLOW_CONTROL:
                if self.transport == "can":
                    data = self._isotp.feed(can_id, data)
                if data:
                    (self._on_audio if can_id == 0x328 else self._on_guidance)(can_id, data)
            else:
                self._on_short(can_id, data)
        self.update()

    def on_lvds(self, tag, data):
        """An LVDS object; empty, it is no longer shown."""
        data = bytes(data)
        if key := _MEDIA_KEYS.get(tag) or {LVDS_APP: "app", LVDS_COVER: "cover"}.get(tag):
            if not data:
                self.lvds_media.pop(key, None)
            elif tag == LVDS_COVER:
                image = _tga(data) or QImage.fromData(data)
                self.lvds_media[key] = image if not image.isNull() else decode_text(data)
            else:
                self.lvds_media[key] = decode_text(data)
        elif tag == LVDS_CALL_COUNT:
            count = 0 if not data else data[0] - 0x30 if data[:1].isdigit() else data[0]
            if count:
                self.phone_lvds[tag] = str(count)
            else:
                self.phone_lvds.clear()
        elif tag == LVDS_CALL_TEXT or tag in LVDS_CALLERS:
            self.phone_lvds[tag] = decode_text(data)
        self.update()

    def ack_lvds(self, session):
        """Acknowledges a received LVDS picture: the session number it carries."""
        self._send(0x31F, 3, [((1, 7, 3), "LVDS_REQUEST_TYPE (acknowledgement)", 2, "protocol"),
                              ((2, 7, 8), "LVDS_FRAME_ACK", session, "protocol")])

    def set_lvds_source(self, source):
        self.lvds_source = source
        self.update()

    def media(self):
        """What the media widget shows: source, origin (CAN/LVDS), fields as received (None = absent).

        Under code 0x14 (stock Android Auto), the car only shows the cover (observed by the owner).
        Under 0x06, a pre-facelift cluster shows title, album, artist and cover under the name "USB"
        (observed on another 508, nac_unchained#50).
        """
        cover = "cover" in self.lvds_media
        if self.lvds_source == 0x14:
            return {"source": "", "via": "LVDS", "fields": [], "muted": False, "cover_only": True} if cover else None
        lvds = cover or any(k in self.lvds_media for k in _MEDIA_KEYS.values())
        can = self.can_media
        if not lvds and not can:
            return None
        header = "USB" if self.lvds_source == 0x06 else self.lvds_media.get("app") or (can["source"] if can else "")
        if lvds:
            fields = [(k, self.lvds_media.get(k) or None) for k in ("title", "album", "artist")]
            via = "LVDS"
        else:
            texts = can["fields"]
            if can["origin"] in (2, 4):
                texts = texts + [""] * (3 - len(texts))
                fields = [(k, texts[i] or None) for i, k in enumerate(("title", "album", "artist"))]
            else:
                fields = [("", t) for t in texts if t]
            via = "CAN 0x328"
        return {"source": header, "via": via, "fields": fields, "muted": bool(can and can["muted"]),
                "cover_only": False}

    def call(self):
        """Texts of the current call, or None."""
        can = self.can_media
        lines = []
        active = LVDS_CALL_COUNT in self.phone_lvds
        if can and can["origin"] == 1 and can["calls"] in (1, 2):
            active = True
            lines += [t for t in can["fields"] if t]
        for tag, text in sorted(self.phone_lvds.items()):
            if tag != LVDS_CALL_COUNT and text and not text.startswith("/") and text not in lines:
                lines.append(text)
                active = True
        return lines if active else None

    def guidance(self):
        """Current manoeuvre {picto, distance (m), road}, or None."""
        n = self._n
        setpoint, lanes = n("setpoint"), n("lanes")
        if not setpoint and not n("active") and not lanes:
            return None
        picto = n("setpoint_picto") if setpoint else None
        distances = (n("setpoint_distance") if setpoint else None, n("lane_distance") if lanes else None,
                     n("maneuver_distance"))
        return {"picto": picto or n("picto") or 0,
                "distance": next((d for d in distances if d is not None), None),
                "road": n("next_road") or n("exit_name") or ""}

    def sources(self):
        """{quantity: (value, origin)} for the debugging panels."""
        out = dict(self.car)
        out.update(self.nav)
        media = self.media()
        if media:
            out["media"] = (media, f"NAC ({media['via']})")
        for door in ("passenger", "rear_left", "rear_right"):
            if door in self.state.get("doors", {}):
                out[f"door_{door}"] = (self.state["doors"][door], "simulated state (no frame)")
        return out

    def settle(self):
        """Needles straight to their value (screenshots, tests)."""
        for key in self._shown:
            self._shown[key] = self._v(key) or 0.0
        self.update()

    # ------------------------------------------------------------------ decoding
    def _v(self, key):
        entry = self.car.get(key)
        return entry[0] if entry else None

    def _n(self, key):
        entry = self.nav.get(key)
        return entry[0] if entry else None

    def _set_nav(self, can_id, **values):
        origin = f"NAC (frame 0x{can_id:03X})"
        for key, value in values.items():
            self.nav[key] = (value, origin)

    PHONE = "phone (turn file of NAC UNCHAINED's feature 06)"

    def set_phone_turns(self, turns):
        """The manoeuvre of an Android Auto session, as feature 06 hands it to the NAC's navigation (screens.py,
        phone_turns), or None. In the car that program sends it on in the frames read above; here it is put
        straight into the same values. ASSUMED: its pictogram numbers are those of the frames, and its metres
        are rounded as the frames' distance codes would."""
        for key in [k for k, (_, origin) in self.nav.items() if origin == self.PHONE]:
            del self.nav[key]
        if turns and turns.get("status") == 0:
            def coded(key, codes):         # metres, as the frame's distance code can say them
                metres = turns.get(key)
                return None if metres is None else min(codes, key=lambda d: abs(d - metres))
            values = {"active": True, "calculating": bool(turns.get("calc")), "mapped": bool(turns.get("mapped")),
                      "picto": turns.get("pict", 0), "maneuver_distance": coded("dist", _MANEUVER_STEPS),
                      "setpoint": turns.get("dvis") == 0, "setpoint_picto": turns.get("dpict", 0),
                      "setpoint_distance": coded("ddist", _SETPOINT_STEPS), "segments": turns.get("dbar", 0),
                      "next_road": turns.get("dstreet", ""),
                      "destination_distance": coded("dest", _DESTINATION_STEPS), "arrival": turns.get("eta")}
            for key, value in values.items():
                self.nav[key] = (value, self.PHONE)
        self.update()

    def _signals(self, way, can_id, data):
        message = self._table.get((way, can_id))
        if not message:
            return {}
        values = ((s.sid, signals.get(data, s.byte, s.bit, s.length)) for s in message.signals)
        return {sid: value for sid, value in values if value is not None}

    def _on_car(self, can_id, data):
        origin = f"simulated car (frame 0x{can_id:03X})"
        if can_id in _RX:
            raw = self._signals("rx", can_id, data)
            for sid, key, convert in _RX[can_id]:
                if sid in raw:
                    self.car[key] = (convert(raw[sid]), origin)
        for where, key in _RX_EXTRA.get(can_id, ()):
            value = signals.get(data, *where)
            if value is not None:
                self.car[key] = (value, origin)

    def _on_audio(self, can_id, data):
        first = data[0]
        origin = first >> 4
        media = {"origin": origin, "fields": [], "muted": bool(first & 1), "calls": 0, "raw": data,
                 "source": _ORIGINS.get(origin, f"Source {origin}")}
        start = {0: 4, 1: 2, 2: 6, 4: 7}.get(origin)
        if origin == 0 and len(data) > 1:
            media["source"] = " ".join(filter(None, ("Radio", _BANDS.get(data[1] & 7))))
        elif origin == 1 and len(data) > 1:
            media["calls"] = data[1] >> 2 & 3
        elif origin == 2:
            media["source"] = _MEDIA_TYPES[first >> 1 & 7]
        elif origin == 4 and first >> 1 & 7 == 7:
            media["source"] = "Android Auto"        # sub-type 7 = signal MEDIA_2 of AndroidAutoApp
        if start is not None:
            text = data[start:].rstrip(b"\0")
            media["fields"] = [decode_text(f).strip() for f in text.split(b"\0")] if text else []
        self.can_media = None if origin == 3 else media
        if origin in (0, 1, 3):
            self.lvds_media.clear()                 # deduced: the LVDS metadata belonged to another source
        if origin != 1:
            self.phone_lvds.clear()

    def _on_guidance(self, can_id, data):
        """0x229 (and its variant 0x0A9): the information type chooses the layout."""
        kind = data[0] >> 6 if can_id == 0x229 else data[0] >> 4
        d = data + bytes(max(0, 24 - len(data)))
        if kind == 2:
            self._set_nav(can_id, mapped=bool(d[0] & 1), street=decode_text(data[1:]))
        elif kind == 1 and can_id == 0x229:
            self._set_nav(can_id, setpoint=bool(d[0] & 0x20), setpoint_distance=maneuver_distance(d[0] & 0x1F)
                          if d[0] & 0x1F < 27 else None, setpoint_picto=d[6] & 0x3F, segments=bin(d[1]).count("1"),
                          next_road=decode_text(data[7:]))
        elif kind == 1:                             # layout of 0x0A9: usdt-table positions, deduced roles
            code = d[1] >> 3
            self._set_nav(can_id, setpoint=bool(d[0] & 0x08), setpoint_distance=maneuver_distance(code)
                          if code < 27 else None, setpoint_picto=d[11] & 0x3F, segments=bin(d[2]).count("1"),
                          next_road=decode_text(data[23:]), lanes=[n for b in d[12:16] for n in (b >> 4, b & 15)])
        elif kind == 3:
            code = d[7] >> 3
            self._set_nav(can_id, lanes=[n for b in d[1:5] for n in (b >> 4, b & 15)] if d[7] & 1 else None,
                          lane_distance=maneuver_distance(code) if code < 27 else None,
                          exit_name=decode_text(data[8:24]), sign_text=decode_text(data[24:]))
        elif kind == 0:
            for key in ("setpoint", "setpoint_distance", "setpoint_picto", "next_road", "lanes", "lane_distance",
                        "exit_name", "sign_text", "street", "segments"):
                self.nav.pop(key, None)

    def _on_short(self, can_id, data):
        s = self._signals("tx", can_id, data)
        if can_id == 0x169 and 100 in s:
            hour, minute = s[99], s[100]
            self._set_nav(can_id, active=bool(s[91]), calculating=bool(s[92]), picto=s[93],
                          finish_flag=bool(s[95]), maneuver_distance=maneuver_distance(s[98]),
                          destination_distance=destination_distance(s[97]),
                          arrival=(hour, minute) if hour < 24 and minute < 60 else None)
            if not s[91]:
                self.nav.pop("lanes", None)
        elif can_id == 0x1E9 and 157 in s:
            limit = s[154]
            self._set_nav(can_id, speed_limit=limit if s[157] and 0 < limit < 255 else None,
                          advised_speed=s[155] if s[155] < 255 else None, radar=_RADARS.get(s[158] or s[156]))
        elif can_id == 0x3A1 and 328 in s:
            self._set_nav(can_id, setpoint=bool(s[302]), setpoint_distance=maneuver_distance(s[303])
                          if s[303] < 27 else None, setpoint_picto=s[328], segments=sum(s[n] for n in range(304, 312)))
        elif can_id == 0x129 and 30 in s:
            self._set_nav(can_id, camera_distance=s[24] * 10 if s[24] < 255 else None, driving_left=bool(s[26]))
        elif can_id == 0x35A and 252 in s:
            self._set_nav(can_id, speed_sections=[s[n] for n in range(248, 253)])

    # ------------------------------------------------------------------ what the cluster sends
    def _send(self, can_id, length, fields):
        self.emitted[can_id] = [(name, value, origin) for _, name, value, origin in fields]
        self.emit_frame.emit(can_id, signals.frame(length, *[(*where, value) for where, _, value, _ in fields]))

    def _awake(self):
        return self._v("main_status") != 0

    def _send_settings(self):
        if not self._awake():
            return
        video = VIDEO_FORMAT.get(self._view)
        if video is None:
            video = 3 if "navigation" in (self._left, self._right) else 0
        positions = {s.sid: (s.byte, s.bit, s.length) for s in self._table[("rx", 0x2D7)].signals}
        fields = [(positions[772], "IMAGE_STORAGE_STATUS (nothing, OK)", 1, "invented"),
                  (positions[773], "NAV_DATABASE_LOADING (finished)", 1, "invented"),
                  (positions[774], "LVDS_VIDEO_FORMAT", video, "invented")]
        fields += [(positions[_CAPABILITY_SIDS[name]], name.upper() + "_FIELD_AVAILABLE", int(on), "invented")
                   for name, on in self.capabilities.items()]
        self._send(0x2D7, 3, fields)

    def _send_periodic(self):
        """0x217 every 100 ms, 0x2D7 every second (PSA-RE periods), ignition on."""
        if not self._awake():
            return
        brightness, speed = self._v("brightness"), self._v("speed")
        self._send(0x217, 8, [
            ((1, 7, 4), "LUMINOSITY", 12 if brightness is None else brightness,
             "invented" if brightness is None else "simulated vehicle"),
            ((1, 1, 2), "AIRBAG_INHIBITION_STATUS (nothing to report)", 2, "invented"),
            ((2, 7, 2), "AIRBAG_FAULT_STATUS (nothing to report)", 2, "invented"),
            ((2, 0, 1), "DISTANCE_UNIT (km)", 0, "invented"),
            ((6, 7, 8), "SPEED_DISPLAYED_ON_CMB", round(speed or 0), "simulated vehicle"),
            ((8, 7, 8), "CLUSTER_APPEARANCE", 0, "invented")])
        if self._periods % 10 == 0:
            self._send_settings()
        self._periods += 1

    def _animate(self):
        now = time.monotonic()
        step = 1 - math.exp(-(now - self._tick_time) * 9)
        self._tick_time = now
        dirty = False
        for key, shown in self._shown.items():
            target = self._v(key) or 0.0
            if target != shown:
                near = abs(target - shown) < (0.05 if key == "speed" else 2)
                self._shown[key] = target if near else shown + (target - shown) * step
                dirty = True
        blink = bool(self._v("turn_left") or self._v("turn_right")) and int(now * 2.6) % 2 == 0
        if blink != self._blink:
            self._blink = blink
            dirty = True
        if dirty:
            self.update()

    # ------------------------------------------------------------------ drawing
    def paintEvent(self, _):
        painter = QPainter(self)
        painter.fillRect(self.rect(), Qt.GlobalColor.black)
        scale = min(self.width() / W, self.height() / H)
        painter.translate((self.width() - W * scale) / 2, (self.height() - H * scale) / 2)
        painter.scale(scale, scale)
        painter.setClipRect(QRectF(0, 0, W, H))
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing
                               | QPainter.RenderHint.SmoothPixmapTransform)
        if not self._awake():
            _text(painter, 960, 360, "Ignition off", 34, DIM)
            return
        getattr(self, f"_paint_{self._view}")(painter)
        brightness = self._v("brightness")
        if brightness is not None:                  # invented curve
            painter.fillRect(0, 0, W, H, QColor(0, 0, 0, (15 - brightness) * 9))

    def _static(self, key, draw):
        """Fixed layer cached at the widget's resolution."""
        scale = min(self.width() / W, self.height() / H) * self.devicePixelRatioF()
        full = (key, round(scale, 4))
        pixmap = self._cache.get(full)
        if pixmap is None:
            if len(self._cache) > 8:
                self._cache.clear()
            pixmap = QPixmap(max(1, round(W * scale)), max(1, round(H * scale)))
            pixmap.fill(Qt.GlobalColor.transparent)
            p = QPainter(pixmap)
            p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
            p.scale(scale, scale)
            draw(p)
            p.end()
            self._cache[full] = pixmap
        return pixmap

    def _layer(self, painter, key, draw):
        pixmap = self._static(key, draw)
        painter.drawPixmap(QRectF(0, 0, W, H), pixmap, QRectF(pixmap.rect()))

    def _background(self, painter):
        glow = QRadialGradient(960, 430, 900)
        glow.setColorAt(0, QColor(16, 20, 44))
        glow.setColorAt(1, QColor(2, 3, 8))
        painter.fillRect(0, 0, W, H, glow)

    # --- dials view
    def _paint_dials(self, p):
        """Two dials and the speed between them. As in the car, this view shows neither the guidance nor the track
        being played: those belong to the personal and minimal views."""
        def fixed(q):
            self._background(q)
            _stripes(q)
            _dial_face(q, 440, 418, _SPEED_LABELS, "km/h", 92, None, 4, 260)
            _dial_face(q, 1480, 418, _RPM_LABELS, "x 1000", -98, 6, 0.2, 7)
            _trim(q)
        self._layer(p, "dials", fixed)
        speed, rpm = self._v("speed"), self._v("rpm")
        _needle(p, 440, 418, _speed_angle(self._shown["speed"]))
        _needle(p, 1480, 418, _rpm_angle(self._shown["rpm"]))
        if rpm is None:
            _text(p, 1480, 500, "--", 40, DIM)
            self._power(p, 1480, 340)
        self._gauges(p, 70, 1850)
        self._top(p)
        _text(p, 960, 225, "--" if speed is None else str(round(speed)), 138, WHITE, weight=QFont.Weight.ExtraLight, face="speed")
        _text(p, 1085, 262, "km/h", 26, GREY, Qt.AlignmentFlag.AlignLeft)
        self._limit(p, 960, 350, 44)
        call = self.call()
        if call is not None:
            self._call_card(p, QRectF(772, 420, 376, 180), call)
        _text(p, 960, 668, self._odometer(), 34, WHITE)

    def _power(self, p, x, y):
        """An electric car: the power of its motor in per cent, below 0 while it charges the battery. In the dial of
        the engine speed, which such a car does not send; the real cluster has a dial of its own for it."""
        power = self._v("power")
        if self.state.get("drivetrain") != signals.ELECTRIC or power is None:
            return
        power = power / 2 - 50
        color = WHITE
        if power < 0:
            color = BLUE
        _text(p, x, y, "Power", 24, GREY)
        _text(p, x, y + 44, f"{power:.0f} %", 46, color)

    # --- navigation view
    def _paint_navigation(self, p):
        self._map_area(p)
        def fixed(q):
            for left, right in ((0, 560), (W, 1360)):
                shade = QLinearGradient(left, 0, right, 0)
                shade.setColorAt(0, QColor(3, 4, 9, 255))
                shade.setColorAt(0.55, QColor(3, 4, 9, 225))
                shade.setColorAt(1, QColor(3, 4, 9, 0))
                q.fillRect(QRectF(min(left, right), 0, abs(right - left), H), shade)
            brow = _polygon((560, 0), (660, 96), (1260, 96), (1360, 0))
            tab = QPainterPath(QPointF(470, H))
            tab.cubicTo(590, 690, 590, 560, 680, 548)
            tab.lineTo(1240, 548)
            tab.cubicTo(1330, 560, 1330, 690, 1450, H)
            q.setPen(Qt.PenStyle.NoPen)
            q.setBrush(QColor(4, 5, 10, 245))
            q.drawPolygon(brow)
            q.drawPath(tab)
            q.setBrush(Qt.BrushStyle.NoBrush)
            q.setPen(QPen(QColor(COPPER.red(), COPPER.green(), COPPER.blue(), 170), 3))
            q.drawPath(tab)
        self._layer(p, "navigation", fixed)
        _drum(p, True, self._shown["speed"], 20, 260)
        _drum(p, False, self._shown["rpm"] / 1000, 1, 7)
        self._gauges(p, 72, 1848)
        self._top(p, 50)
        speed = self._v("speed")
        _text(p, 470, 300, "--" if speed is None else str(round(speed)), 150, WHITE, weight=QFont.Weight.ExtraLight, face="speed")
        _text(p, 585, 342, "km/h", 26, GREY, Qt.AlignmentFlag.AlignLeft)
        _cruise_icon(p, 410, 445)
        self._limit(p, 552, 445, 46)
        street = self._n("street")
        if street:
            box = QRectF(690, 112, 540, 52)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(205, 232, 250, 235))
            p.drawRoundedRect(box, 14, 14)
            _text(p, 960, 138, _elide(p, street, 28, 520), 28, QColor(20, 40, 80))
        self._nav_column(p, 1420)
        call = self.call()
        if call is not None:
            self._call_card(p, QRectF(690, 380, 540, 150), call)
        _text(p, 960, 615, self._odometer(), 34, WHITE)

    def _map_area(self, p):
        p.fillRect(0, 0, W, H, QColor(3, 4, 9))
        if self._map is None:
            p.setPen(QPen(QColor(30, 44, 80), 2))
            for x in range(560, 1401, 120):
                p.drawLine(x, 0, x, H)
            for y in range(60, H, 120):
                p.drawLine(500, y, 1420, y)
            _text(p, 960, 330, "No map picture received (LVDS video)", 24, DIM)
            return
        source = _visible_video(self._map)
        scale = H / source.height()
        width = source.width() * scale
        p.drawImage(QRectF((W - width) / 2, 0, width, H), self._map, source)

    def _nav_column(self, p, x):
        g = self.guidance()
        if not g:
            _text(p, x, 250, "No guidance", 30, DIM)
            if self._n("calculating"):
                _text(p, x, 295, "Calculating…", 26, GREY)
            return
        box = QRectF(x - 148, 95, 92, 120)
        p.setPen(QPen(BLUE, 3))
        p.setBrush(QColor(8, 14, 34, 220))
        p.drawRoundedRect(box, 14, 14)
        _maneuver(p, box.adjusted(10, 14, -10, -14), g["picto"])
        _distance(p, x - 35, 160, g["distance"])
        p.setPen(QPen(BLUE, 2))
        p.drawLine(x - 40, 215, x + 170, 215)
        _wrapped(p, QRectF(x - 130, 230, 300, 100), g["road"], 34, WHITE)
        self._lanes(p, x + 10, 365)
        if self._n("radar"):
            _text(p, x + 10, 430, self._n("radar"), 28, ORANGE)
        self._arrival(p, x + 10, 540)

    def _arrival(self, p, x, y):
        arrival, rest = self._n("arrival"), self._n("destination_distance")
        parts = []
        if arrival:
            parts.append(f"{arrival[0]:02d}:{arrival[1]:02d}")
        if rest is not None and self._n("active"):
            parts.append(format_distance(rest))
        if parts:
            text = " • ".join(parts)
            width = _width(p, text, 36)
            _flag(p, QRectF(x - width / 2 - 36, y - 14, 30, 24), BLUE)
            _text(p, x + 4, y, text, 36, BLUE)

    def _lanes(self, p, x, y):
        lanes = [n for n in self._n("lanes") or () if 6 <= n <= 15]
        for i, lane in enumerate(lanes):
            # 6/11 straight on, 7/12 left, 8/13 right, 9/14 U-turn right, 10/15 U-turn left
            selected, direction = lane <= 10, (lane - 6) % 5
            picto = (16, 6, 7, 4, 3)[direction]
            left = x + (i - len(lanes) / 2) * 44
            _maneuver(p, QRectF(left, y, 40, 46), picto, WHITE if selected else DIM)

    # --- personal view
    def _paint_personal(self, p):
        def fixed(q):
            self._background(q)
            _stripes(q)
            _trim(q)
            for cx in (410, 1510):
                _podium(q, cx, 566, 250, 84)
        self._layer(p, "personal", fixed)
        self._gauges(p, 62, 1858)
        self._top(p)
        speed = self._v("speed")
        _text(p, 960, 250, "--" if speed is None else str(round(speed)), 170, WHITE, weight=QFont.Weight.ExtraLight, face="speed")
        _text(p, 1100, 295, "km/h", 26, GREY, Qt.AlignmentFlag.AlignLeft)
        self._limit(p, 960, 405, 50)
        for name, cx in ((self._left, 410), (self._right, 1510)):
            getattr(self, f"_widget_{name}")(p, cx)
        call = self.call()
        if call is not None:
            self._call_card(p, QRectF(690, 470, 540, 130), call)
        self._bottom(p)

    def _widget_media(self, p, cx):
        self._media_block(p, QRectF(cx - 215, 130, 430, 300))

    def _widget_navigation(self, p, cx):
        g = self.guidance()
        if g:
            self._maneuver_line(p, cx, 120, g)
            _text(p, cx, 170, _elide(p, g["road"], 30, 480), 30, WHITE)
        circle = QRectF(cx - 165, 200, 330, 330)
        clip = QPainterPath()
        clip.addEllipse(circle)
        p.save()
        p.setClipPath(clip, Qt.ClipOperation.IntersectClip)
        p.fillRect(circle, QColor(10, 18, 44))
        if self._map is not None:
            source = _visible_video(self._map)
            side = source.height()
            p.drawImage(circle, self._map, QRectF(source.center().x() - side / 2, source.top(), side, side))
        else:
            _text(p, cx, 365, "No map received", 22, DIM)
        p.restore()
        p.setPen(QPen(ACCENT, 3))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(circle)

    def _widget_trip_computer(self, p, cx):
        rows = (("Range", self._v("range_km"), "{:.0f} km"),
                ("Instant consumption", self._v("consumption"), "{:.1f} L/100"),
                ("Fuel", self._v("fuel"), "{:.0f} %"), ("Outside temp.", self._v("ext_temp"), "{:.1f} °C"))
        for i, (label, value, form) in enumerate(rows):
            y = 165 + i * 78
            _text(p, cx, y, label, 24, GREY)
            _text(p, cx, y + 36, "--" if value is None else form.format(value), 40, WHITE)

    def _widget_tachometer(self, p, cx):
        p.save()
        p.translate(cx, 320)
        p.scale(0.66, 0.66)
        _dial_face(p, 0, 0, _RPM_LABELS, "x 1000", -98, 6, 0.2, 7)
        _needle(p, 0, 0, _rpm_angle(self._shown["rpm"]))
        p.restore()

    def _widget_temperatures(self, p, cx):
        for i, (label, key) in enumerate((("Coolant", "coolant"), ("Oil", "oil_temp"))):
            y = 200 + i * 130
            value = self._v(key)
            _text(p, cx, y, label, 24, GREY)
            _text(p, cx, y + 44, "--" if value is None else f"{value:.0f} °C", 46, WHITE)
            p.fillRect(QRectF(cx - 150, y + 80, 300, 10), QColor(45, 52, 75))
            if value is not None:
                p.fillRect(QRectF(cx - 150, y + 80, 300 * max(0, min(1, (value - 50) / 80)), 10), ACCENT)

    # --- minimal view
    def _paint_minimal(self, p):
        p.fillRect(0, 0, W, H, QColor(1, 2, 5))
        self._gauges(p, 70, 1850)
        self._top(p)
        speed = self._v("speed")
        _text(p, 960, 310, "--" if speed is None else str(round(speed)), 280, WHITE, weight=QFont.Weight.ExtraLight, face="speed")
        _text(p, 1185, 385, "km/h", 34, GREY, Qt.AlignmentFlag.AlignLeft)
        self._limit(p, 960, 510, 52)
        g, call = self.guidance(), self.call()
        if g:
            self._maneuver_line(p, 1500, 310, g)
            _text(p, 1500, 365, _elide(p, g["road"], 30, 480), 30, WHITE)
        if call is not None:
            self._call_card(p, QRectF(180, 250, 540, 190), call)
        else:
            self._media_block(p, QRectF(150, 260, 540, 200))
        self._bottom(p)

    # --- common elements
    def _top(self, p, y=56):
        v = self._v
        p.save()
        gear = self._gear()
        _text(p, 960, y, gear, 56, RED if gear == "R" else WHITE, face="figures")
        for key, x, side in (("turn_left", 625, -1), ("turn_right", 1295, 1)):
            if v(key) and self._blink:
                _turn_arrow(p, x, y, side)
        if v("low"):
            _headlight(p, 800, y, GREEN)
        elif v("side"):
            _sidelights(p, 800, y)
        if v("high"):
            _headlight(p, 730, y, BLUE, beam=0)
        if v("fog_front"):
            _headlight(p, 865, y, GREEN, beam=8, crossed=True)
        if v("fog_rear"):
            _headlight(p, 1055, y, ORANGE, beam=0, crossed=True, mirrored=True)
        if v("seatbelt"):
            _seatbelt(p, 1125, y)
        engine_off = v("main_status") in (1, 2) and v("powertrain") == 0      # deduced: lamps with ignition on
        warnings = []
        if engine_off:
            warnings.append(lambda x: _engine(p, x, 128))
        if v("parking_brake"):
            warnings.append(lambda x: _parking(p, x, 128))
        if engine_off:
            warnings.append(lambda x: _battery(p, x, 128))
        if self._view != "navigation":
            for i, draw in enumerate(warnings):
                draw(960 + (i - (len(warnings) - 1) / 2) * 90)
        else:
            for i, draw in enumerate(warnings):
                p.save()
                p.translate(0, -78)
                draw(1085 + i * 62)
                p.restore()
        if v("stop_start_off"):
            _stop_start_off(p, 60, 128)
        doors = [name for name, on in (("driver", v("door_driver")), ("boot", v("door_trunk"))) if on]
        others = self.state.get("doors", {})
        doors += [name for key, name in (("passenger", "passenger"), ("rear_left", "rear left"),
                                         ("rear_right", "rear right")) if others.get(key)]
        if doors:
            _text(p, 960, 182 if warnings else 130, "Open: " + ", ".join(doors), 24, RED)
        p.restore()

    def _gear(self):
        position = self._v("gear_position")
        if position is None:
            return "--"
        ratio = self._v("gear_ratio") or 0
        if position == 3:
            letter = "M" if self._v("gearbox_mode") in (4, 5) else "D"
            return f"{letter}{ratio if 0 < ratio < 7 else ''}"
        manual = {9: "1", 8: "2", 7: "3", 6: "4", 5: "5", 4: "6", 12: "7", 13: "8", 14: "9"}
        return {0: "P", 1: "R", 2: "N", 15: "B"}.get(position) or manual.get(position, "")

    def _gauges(self, p, fuel_x, temp_x):
        """Fuel on the left, coolant on the right: two nearly straight scales that lean in at the bottom, as the
        sides of the real screen do (shape from photos of the car, proportions by eye)."""
        for x, side, level, low in ((fuel_x, 1, self._v("fuel"), True), (temp_x, -1, self._v("coolant"), False)):
            at = lambda u, inward=0.0: _gauge_point(x, side, u, inward)
            arc = lambda a, b, inward=0.0: QPolygonF([at(a + (b - a) * i / 16, inward) for i in range(17)])
            p.setPen(_stroke(QColor(120, 130, 160), 3))
            p.drawPolyline(arc(0, 1))
            for u in (0, 0.5, 1):
                p.drawLine(at(u, -9), at(u))
            p.setPen(_stroke(RED, 4, Qt.PenCapStyle.FlatCap))          # reserve at the bottom, overheating at the top
            p.drawPolyline(arc(0, 0.12) if low else arc(0.85, 1))
            if level is None:
                _text(p, at(0).x() + side * 6, _GAUGE_BOTTOM + 82, "--", 22, DIM)
                continue
            # fuel 0..100 %; coolant 50..130 °C with 90 in the middle (deduced from the photo)
            ratio = max(0.0, min(1.0, level / 100 if low else (level - 50) / 80))
            alert = self._v("low_fuel") if low else level >= 115
            p.setPen(_stroke(RED if alert else WHITE, 9, Qt.PenCapStyle.FlatCap))
            p.drawPolyline(arc(0, ratio, 10))
        for u, label, color in ((1, "1", WHITE), (0.5, "1/2", WHITE), (0, "0", RED)):
            at = _gauge_point(fuel_x, 1, u, -30)
            _text(p, at.x(), at.y(), label, 24, color)
        for u, label, color in ((1.08, "°C", RED), (0.5, "90", WHITE), (0, "50", WHITE)):
            at = _gauge_point(temp_x, -1, u, -34)
            _text(p, at.x(), at.y(), label, 24, color)
        _pump(p, _gauge_point(fuel_x, 1, 0).x() + 4, _GAUGE_BOTTOM + 45, ORANGE if self._v("low_fuel") else GREY)
        _thermometer(p, _gauge_point(temp_x, -1, 0).x() - 2, _GAUGE_BOTTOM + 45)

    def _limit(self, p, x, y, radius):
        limit = self._n("speed_limit")
        if limit is None:
            return
        p.setPen(QPen(QColor(215, 30, 30), radius * 0.22))
        p.setBrush(QColor(248, 248, 245))
        p.drawEllipse(QPointF(x, y), radius, radius)
        _text(p, x, y, str(limit), radius * (0.82 if limit < 100 else 0.66), QColor(10, 10, 12))

    def _media_block(self, p, rect):
        media = self.media()
        if not media:
            return
        cover = self.lvds_media.get("cover")
        if media["cover_only"]:
            if isinstance(cover, QImage):
                side = min(rect.width(), rect.height())
                p.drawImage(QRectF(rect.center().x() - side / 2, rect.center().y() - side / 2, side, side), cover)
            return
        if isinstance(cover, QImage):
            side = min(rect.height() - 36, 130)
            p.drawImage(QRectF(rect.left(), rect.top() + 36, side, side), cover)
            rect = rect.adjusted(side + 12, 0, 0, 0)
        header = media["source"] + ("  (muted)" if media["muted"] else "")
        cx = rect.center().x()
        _text(p, cx, rect.top() + 16, _elide(p, header, 27, rect.width()), 27, GREY)
        for i, (_, value) in enumerate(media["fields"][:4]):
            _text(p, cx, rect.top() + 56 + i * 36, "—" if value is None else _elide(p, value, 30, rect.width()), 30,
                  DIM if value is None else WHITE)

    def _call_card(self, p, rect, lines):
        p.setPen(QPen(GREEN, 2))
        p.setBrush(QColor(8, 22, 20, 235))
        p.drawRoundedRect(rect, 18, 18)
        _text(p, rect.center().x(), rect.top() + 28, "Call", 24, GREEN)
        shown = lines[:max(1, int((rect.height() - 55) // 38))]
        for i, line in enumerate(shown or ["(no name received)"]):
            _text(p, rect.center().x(), rect.top() + 68 + i * 38, _elide(p, line, 32, rect.width() - 40), 32,
                  WHITE if shown else DIM)

    def _maneuver_line(self, p, cx, y, g):
        distance = format_distance(g["distance"])
        width = _width(p, distance, 40) + 62
        _maneuver(p, QRectF(cx - width / 2, y - 26, 48, 52), g["picto"])
        _text(p, cx - width / 2 + 62, y, distance, 40, WHITE, Qt.AlignmentFlag.AlignLeft)

    def _odometer(self):
        value = self._v("odometer")
        return "------ km" if value is None else f"{int(value)} km"

    def _bottom(self, p):
        _text(p, 960, 668, self._odometer(), 34, WHITE)
        temp, distance = self._v("ext_temp"), self._v("range_km")
        if distance is not None:
            _text(p, 850, 670, f"{distance} km", 26, GREY, Qt.AlignmentFlag.AlignRight)
        if temp is not None:
            _text(p, 1070, 670, f"{temp:.1f} °C".replace("-", "−"), 26, GREY, Qt.AlignmentFlag.AlignLeft)


# ---------------------------------------------------------------------- drawing primitives
def _tga(data):
    """Cover of the LVDS link: uncompressed 24 or 32-bit TGA, as ExportProtocol sends it; else None."""
    if len(data) < 18 or data[1] or data[2] != 2 or data[16] not in (24, 32):
        return None
    width, height, step = data[12] | data[13] << 8, data[14] | data[15] << 8, data[16] // 8
    pixels = data[18 + data[0]:]
    if not width or not height or len(pixels) < width * height * step:
        return None
    image = QImage(pixels, width, height, width * step,
                   QImage.Format_BGR888 if step == 3 else QImage.Format_ARGB32)
    return image.copy() if data[17] & 0x20 else image.mirrored()


_FACTORY_FONTS = Path(__file__).resolve().parent.parent / "data/rootfs/usr/lib/fonts"
# The cluster's typefaces as photos of the car show them, by the start of their file name in the dump (the rest of
# the name is a version, which differs between firmwares): the large speed, other figures, words.
_FACES = {"speed": "paulettecondensed_thin", "figures": "paulettecondensed_5", "text": "peugeotregular"}
_families = None


_VALUE = re.compile(r"[\d\s.,:/−\-•]+(km/h|km|m|°C|L/100|%)?")


def _face(text):
    """Figures for a value with or without its unit ("23456 km", "1/2", "10:30 • 12 km"), words for the rest: a
    street or a track with a number in its name stays in the typeface of words."""
    return "figures" if _VALUE.fullmatch(text) and any(c.isdigit() for c in text) else "text"


def _font(size, weight=QFont.Weight.Normal, face="text"):
    """A font of the car when the dump has it: the firmware's font files are read from data/rootfs at run time,
    never copied into this project. Without them, a plain sans serif in the weight asked."""
    global _families
    if _families is None:
        _families = {}
        files = sorted(_FACTORY_FONTS.glob("*.ttf"))
        for key, start in _FACES.items():
            for path in files:
                if path.name.lower().startswith(start):
                    loaded = QFontDatabase.addApplicationFont(str(path))
                    if loaded >= 0:
                        _families[key] = QFontDatabase.applicationFontFamilies(loaded)[0]
                        break
        missing = [k for k in _FACES if k not in _families]
        if missing:
            print(f"cluster: no font of the car for {', '.join(missing)} in {_FACTORY_FONTS}, "
                  "a plain sans serif is used", file=sys.stderr)
    family = _families.get(face)
    font = QFont(family or "Inter")
    font.setStyleHint(QFont.StyleHint.SansSerif)
    font.setPixelSize(max(1, round(size)))
    if not family:
        font.setWeight(weight)
    return font


def _text(p, x, y, text, size, color, align=Qt.AlignmentFlag.AlignHCenter, weight=QFont.Weight.Normal, face=None):
    """Text vertically centred on y; x is the left edge, the right edge or the centre according to `align`.
    `face`: "speed", "figures" or "text"; by default what _face() says of the text."""
    if face == "speed":
        return _speed_figures(p, x, y, text, size, color, align)
    p.setFont(_font(size, weight, face or _face(text)))
    p.setPen(color)
    box = 1800
    left = x if align == Qt.AlignmentFlag.AlignLeft else x - box if align == Qt.AlignmentFlag.AlignRight else x - box / 2
    p.drawText(QRectF(left, y - size, box, size * 2), align | Qt.AlignmentFlag.AlignVCenter, text)


def _speed_figures(p, x, y, text, size, color, align):
    """The large speed: the thin figures of the car, their outline drawn a little thicker (on photos the stroke is
    between the thin and the regular form of the typeface). Drawn as a path, the same at every draw."""
    font = _font(size, face="speed")
    path = QPainterPath()
    path.addText(0, 0, font, text)
    box = path.boundingRect()
    metrics = QFontMetricsF(font)
    left = x if align == Qt.AlignmentFlag.AlignLeft else x - box.width() if align == Qt.AlignmentFlag.AlignRight \
        else x - box.width() / 2
    p.save()
    p.translate(left - box.left(), y + (metrics.capHeight() or box.height()) / 2)
    p.setPen(QPen(color, size * 0.022, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(color)
    p.drawPath(path)
    p.restore()


def _width(p, text, size, face=None):
    p.setFont(_font(size, face=face or _face(text)))
    return p.fontMetrics().horizontalAdvance(text)


def _elide(p, text, size, width):
    p.setFont(_font(size, face=_face(text)))
    return p.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, int(width))


def _wrapped(p, rect, text, size, color):
    p.setFont(_font(size, face=_face(text)))
    p.setPen(color)
    p.drawText(rect, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap, text)


def _polygon(*points):
    return QPolygonF([QPointF(x, y) for x, y in points])


def _polar(cx, cy, radius, angle):
    """Angle in degrees from twelve o'clock, clockwise."""
    a = math.radians(angle)
    return QPointF(cx + radius * math.sin(a), cy - radius * math.cos(a))


def _visible_video(image):
    """Part of the 800x480 picture the CIROCCO shows: the top 354 lines (base-cirocco, feature 06)."""
    height = image.height() * 354 / 480 if image.height() * 800 == image.width() * 480 else image.height()
    return QRectF(0, 0, image.width(), height)


def _arc(p, cx, cy, radius, start, end, pen):
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawArc(QRectF(cx - radius, cy - radius, 2 * radius, 2 * radius), round((90 - start) * 16),
              round(-(end - start) * 16))


_speed_angle = lambda speed: -150 + min(260, speed) * 300 / 260          # degrees from twelve o'clock
_rpm_angle = lambda rpm: 120 - min(7000, rpm) * 40 / 1000
_SPEED_LABELS = [(v, _speed_angle(v), str(v)) for v in range(0, 261, 20)]
_RPM_LABELS = [(v, _rpm_angle(v * 1000), str(v)) for v in range(8)]


def _dial_face(p, cx, cy, labels, unit, unit_dx, red_from, minor, maximum):
    """Dial of the "dials" view: a dark ring carrying white figures and fine ticks around a night blue disc, as
    on photos of the car (proportions by eye; our own drawing and font)."""
    outer, inner = 312, 212
    ring = QPainterPath()
    ring.addEllipse(QPointF(cx, cy), outer, outer)
    ring.addEllipse(QPointF(cx, cy), inner, inner)                 # odd-even fill: the band between the two
    shade = QLinearGradient(cx - outer, cy - outer, cx + outer * 0.6, cy + outer)
    for stop, color in ((0.0, QColor(92, 104, 146)), (0.4, QColor(50, 58, 92)), (1.0, QColor(20, 23, 42))):
        shade.setColorAt(stop, color)
    p.setPen(QPen(QColor(150, 168, 226, 150), 2))
    p.setBrush(QBrush(shade))
    p.drawPath(ring)
    disc = QRadialGradient(cx - 50, cy - 70, inner * 1.35)
    for stop, color in ((0, QColor(30, 40, 86)), (0.55, QColor(11, 15, 38)), (1, QColor(3, 4, 11))):
        disc.setColorAt(stop, color)
    p.setPen(QPen(QColor(96, 118, 200, 150), 1.5))
    p.setBrush(QBrush(disc))
    p.drawEllipse(QPointF(cx, cy), inner - 12, inner - 12)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(196, 210, 250, 170))
    for a in range(0, 360, 3):                                     # dotted rim around the disc
        p.drawEllipse(_polar(cx, cy, inner - 5, a), 1.6, 1.6)
    (first, a0, _), (last, a1, _) = labels[0], labels[-1]
    angle = lambda value: a0 + (value - first) * (a1 - a0) / (last - first)
    major = round((labels[1][0] - first) / minor)
    for i in range(round(maximum / minor) + 1):
        red = red_from is not None and i * minor >= red_from
        long = i % major == 0
        p.setPen(QPen(RED if red else QColor(236, 240, 255, 235 if long else 150), 3 if long else 2))
        p.drawLine(_polar(cx, cy, outer - 4, angle(i * minor)),
                   _polar(cx, cy, outer - (24 if long else 13), angle(i * minor)))
    font = _font(35, QFont.Weight.Medium, "figures")
    font.setItalic(True)
    for value, a, label in labels:
        point = _polar(cx, cy, outer - 60, a)
        p.setFont(font)
        p.setPen(RED if red_from is not None and value >= red_from else WHITE)
        p.drawText(QRectF(point.x() - 80, point.y() - 40, 160, 80), Qt.AlignmentFlag.AlignCenter, label)
    if red_from is not None:
        span = sorted((angle(red_from), angle(maximum)))
        _arc(p, cx, cy, inner + 5, *span, QPen(RED, 4))
    _text(p, cx + unit_dx, cy + 36, unit, 26, QColor(170, 185, 235))


def _needle(p, cx, cy, angle):
    """Thin needle, blue near the hub and white at its tip, which passes the ring."""
    start, end = _polar(cx, cy, 34, angle), _polar(cx, cy, 322, angle)
    for width, color in ((18, QColor(90, 150, 255, 40)), (9, QColor(150, 195, 255, 80))):
        p.setPen(_stroke(color, width))
        p.drawLine(start, end)
    a = math.radians(angle)
    dx, dy = math.cos(a) * 5.5, math.sin(a) * 5.5
    blade = QLinearGradient(start, end)
    for stop, color in ((0, QColor(40, 110, 255)), (0.45, QColor(150, 200, 255)), (1, QColor(255, 255, 255))):
        blade.setColorAt(stop, color)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(blade))
    p.drawPolygon(QPolygonF([QPointF(start.x() + dx, start.y() + dy), end,
                             QPointF(start.x() - dx, start.y() - dy)]))


def _stripes(p):
    """Fine blue lines between the two trims, closer together towards the bottom one."""
    for i in range(18):
        y = 628 - 190 * (1 - i / 17) ** 1.7
        half = 215 + 130 * i / 17
        line = QLinearGradient(960 - half, 0, 960 + half, 0)
        for stop, alpha in ((0, 0), (0.25, 16 + 4 * i), (0.75, 16 + 4 * i), (1, 0)):
            line.setColorAt(stop, QColor(70, 130, 255, alpha))
        p.setPen(QPen(QBrush(line), 2))
        p.drawLine(QPointF(960 - half, y), QPointF(960 + half, y))


_GAUGE_TOP, _GAUGE_BOTTOM = 270, 500


def _gauge_point(x, side, u, inward=0.0):
    """Point of a side gauge at height u (0 bottom, 1 top). `side`: 1 for the left of the screen, -1 for the right.
    The scale is 34 px further in at the bottom than at the top and bulges 3 px outwards, hardly a curve; `inward`
    moves the point towards the middle of the screen."""
    lean = 34 * (0.5 - u) - 3 * 4 * u * (1 - u) + 3
    return QPointF(x + side * (lean + inward), _GAUGE_BOTTOM - u * (_GAUGE_BOTTOM - _GAUGE_TOP))


def _drum(p, left, value, step, maximum):
    """Dial of the navigation view: a drum seen at an angle, as on a photo of the car. Its round face is an
    ellipse with a lit rim; its copper tread, as wide all the way round, goes behind the face on the outer side
    and carries the figures, which turn under a fixed mark (angle per graduation and proportions by eye)."""
    mirror = 1 if left else -1
    cx, cy = (352 if left else W - 352), 338
    rx, ry, depth = 150, 262, 72                         # the face; how much of the tread shows beside it
    point = lambda t, back=0.0: QPointF(cx - mirror * (rx * math.cos(t) + back), cy - ry * math.sin(t))
    half = [-math.pi / 2 + i * math.pi / 64 for i in range(65)]
    edge = lambda back: [point(t, back) for t in half]

    # tread: between the edge of the face and the same edge further out; bright where it faces us
    tread = QPainterPath()
    tread.addPolygon(QPolygonF(edge(depth) + edge(0)[::-1]))
    shade = QLinearGradient(0, cy - ry, 0, cy + ry)
    for stop, color in ((0, QColor(30, 20, 17)), (0.25, QColor(128, 88, 73)), (0.5, QColor(214, 160, 136)),
                        (0.75, QColor(128, 88, 73)), (1, QColor(30, 20, 17))):
        shade.setColorAt(stop, color)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(shade))
    p.drawPath(tread)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(255, 232, 220, 150), 2))
    p.drawPolyline(QPolygonF(edge(depth)))

    # graduations: the drum turns, the value stays under the mark at mid-height
    per_step, limit = math.radians(34), math.radians(80)
    fine = step / 5
    first = max(0, math.ceil((value - limit / per_step * step) / fine))
    last = min(round(maximum / fine), int((value + limit / per_step * step) / fine))
    for i in range(first, last + 1):
        t = (i * fine - value) / step * per_step
        facing = math.cos(t)
        if facing < 0.15:
            continue
        p.setPen(QPen(QColor(255, 246, 240, round(50 + 170 * facing)), 2))
        p.drawLine(point(t, depth - 2), point(t, depth - (22 if i % 5 == 0 else 10)))
        if i % 5 == 0 and facing > 0.3:
            at = point(t, depth / 2 - 6)
            p.save()
            p.translate(at)
            p.scale(1, facing)
            _text(p, 0, 0, str(round(i * fine)), 36, QColor(255, 255, 255, round(60 + 195 * facing)),
                  weight=QFont.Weight.Medium)
            p.restore()

    # face: dark glass over the map, lighter near the tread, with a lit rim
    glass = QLinearGradient(cx - mirror * rx, 0, cx + mirror * rx, 0)
    for stop, color in ((0, QColor(34, 44, 84, 245)), (0.35, QColor(12, 17, 40, 225)), (1, QColor(5, 7, 18, 120))):
        glass.setColorAt(stop, color)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(glass))
    p.drawEllipse(QPointF(cx, cy), rx, ry)
    p.setBrush(Qt.BrushStyle.NoBrush)
    for grow, width, alpha in ((0, 7, 40), (0, 2.5, 220), (-13, 1.2, 110)):
        p.setPen(QPen(QColor(150, 180, 255, alpha), width))
        p.drawEllipse(QPointF(cx, cy), rx + grow, ry + grow)

    # the fixed mark: a frame over the tread and a line towards the figures
    a, b = point(0, depth + 8).x(), point(0, -8).x()
    p.setPen(QPen(WHITE, 3.5))
    p.drawRoundedRect(QRectF(min(a, b), cy - 30, abs(b - a), 60), 7, 7)
    p.drawLine(QPointF(b, cy), QPointF(b + mirror * 34, cy))


def _trim(p):
    """Light trims at the top (gear) and at the bottom (odometer)."""
    for points in (((650, 22), (735, 96), (1185, 96), (1270, 22)), ((640, 704), (760, 632), (1160, 632), (1280, 704))):
        for width, alpha in ((9, 40), (3, 210)):
            p.setPen(QPen(QColor(110, 150, 255, alpha), width))
            p.drawPolyline(_polygon(*points))


def _podium(p, cx, cy, rx, ry):
    for dy, alpha in ((0, 220), (34, 130)):
        p.setPen(QPen(QColor(70, 190, 255, alpha), 5))
        p.setBrush(QColor(20, 70, 130, 60))
        p.drawEllipse(QPointF(cx, cy + dy), rx - dy, ry - dy * 0.5)


def _distance(p, x, y, metres):
    value, _, unit = format_distance(metres).partition(" ")
    _text(p, x, y, value, 68, WHITE, Qt.AlignmentFlag.AlignLeft)
    _text(p, x + _width(p, value, 68) + 10, y + 14, unit, 36, WHITE, Qt.AlignmentFlag.AlignLeft)


def _maneuver(p, rect, picto, color=WHITE):
    """Manoeuvre pictogram (MANEUVER_PICTOGRAM_NUMBER codes of PSA-RE, our own drawing)."""
    p.save()
    p.translate(rect.center())
    scale = min(rect.width(), rect.height()) / 100
    p.scale(scale, scale)
    pen = _stroke(color, 13)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    def path(*points, head=True):
        p.setPen(pen)
        p.drawPolyline(_polygon(*points))
        if head:
            (x0, y0), (x1, y1) = points[-2], points[-1]
            a = math.atan2(y1 - y0, x1 - x0)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(color)
            p.drawPolygon(_polygon(*[(x1 + r * math.cos(a + da), y1 + r * math.sin(a + da))
                                     for r, da in ((20, 0), (18, 2.35), (18, -2.35))]))
            p.setBrush(Qt.BrushStyle.NoBrush)

    if picto in (6, 7):
        side = -1 if picto == 6 else 1
        path((-side * 22, 45), (-side * 22, -14), (side * 26, -14))
    elif picto in (1, 2):
        side = -1 if picto == 1 else 1
        path((0, 45), (0, 5), (-side * 28, -28), head=False)
        path((0, 45), (0, 5), (side * 28, -28))
    elif picto in (3, 4):
        side = -1 if picto == 3 else 1
        path((-side * 24, 45), (-side * 24, -22), (-side * 8, -38), (side * 10, -38), (side * 24, -22), (side * 24, 22))
    elif picto == 5:
        p.drawEllipse(QPointF(0, 0), 24, 24)
        path((0, 46), (0, 26), head=False)
        path((17, -17), (36, -36))
    elif 8 <= picto <= 23:
        p.rotate(-(picto - 16) * 22.5)
        path((0, 40), (0, -26))
    elif 24 <= picto <= 53:
        _flag(p, QRectF(-32, -30, 64, 48), color)
    else:                                               # 0 clear road or unknown code
        path((0, 45), (0, -26))
    p.restore()


def _flag(p, rect, color):
    p.save()
    w, h = rect.width() / 4, rect.height() / 3
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    for i in range(4):
        for j in range(3):
            if (i + j) % 2 == 0:
                p.drawRect(QRectF(rect.left() + i * w, rect.top() + j * h, w, h))
    p.setPen(QPen(color, 2))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRect(rect)
    p.restore()


def _stroke(color, width, cap=Qt.PenCapStyle.RoundCap):
    return QPen(color, width, Qt.PenStyle.SolidLine, cap, Qt.PenJoinStyle.RoundJoin)


def _pen(p, color, width=4):
    p.setPen(_stroke(color, width))
    p.setBrush(Qt.BrushStyle.NoBrush)


def _turn_arrow(p, x, y, side):
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(GREEN)
    p.drawPolygon(_polygon(*[(x + side * dx, y + dy) for dx, dy in
                             ((-24, -9), (0, -9), (0, -23), (27, 0), (0, 23), (0, 9), (-24, 9))]))


def _headlight(p, x, y, color, beam=5, crossed=False, mirrored=False):
    side = -1 if mirrored else 1
    _pen(p, color)
    lamp = QPainterPath(QPointF(x + side * 2, y - 17))
    lamp.cubicTo(x + side * 30, y - 17, x + side * 30, y + 17, x + side * 2, y + 17)
    lamp.closeSubpath()
    p.drawPath(lamp)
    for dy in (-12, 0, 12):
        p.drawLine(QPointF(x - side * 6, y + dy), QPointF(x - side * 30, y + dy + beam))
    if crossed:
        p.drawLine(QPointF(x - side * 18, y - 20), QPointF(x - side * 18, y + 22))


def _sidelights(p, x, y):
    _pen(p, GREEN)
    for side in (-1, 1):
        cx = x + side * 14
        p.drawEllipse(QPointF(cx, y), 7, 9)
        for dy in (-9, 0, 9):
            p.drawLine(QPointF(cx + side * 12, y + dy), QPointF(cx + side * 24, y + dy * 1.4))


def _parking(p, x, y):
    _pen(p, RED)
    p.drawEllipse(QPointF(x, y), 17, 17)
    for start in (140, -40):
        p.drawArc(QRectF(x - 26, y - 26, 52, 52), start * 16, 80 * 16)
    _text(p, x, y, "P", 23, RED, weight=QFont.Weight.Bold)


def _battery(p, x, y):
    _pen(p, RED)
    p.drawRect(QRectF(x - 24, y - 12, 48, 30))
    for dx in (-13, 13):
        p.drawLine(QPointF(x + dx - 5, y - 17), QPointF(x + dx + 5, y - 17))
        p.drawLine(QPointF(x + dx - 6, y + 2), QPointF(x + dx + 6, y + 2))
    p.drawLine(QPointF(x + 13, y - 4), QPointF(x + 13, y + 8))


def _engine(p, x, y):
    _pen(p, ORANGE)
    p.drawPolygon(_polygon(*[(x + dx, y + dy) for dx, dy in (
        (-24, -4), (-17, -4), (-17, -13), (8, -13), (16, -5), (24, -5), (24, 17), (14, 17), (8, 21), (-13, 21),
        (-17, 13), (-24, 13))]))
    p.drawLine(QPointF(x - 8, y - 21), QPointF(x + 6, y - 21))
    p.drawLine(QPointF(x - 1, y - 21), QPointF(x - 1, y - 13))


def _seatbelt(p, x, y):
    _pen(p, RED)
    p.drawEllipse(QPointF(x, y - 14), 6, 6)
    p.drawPolyline(_polygon((x - 10, y + 20), (x - 10, y - 2), (x + 10, y - 2), (x + 10, y + 20)))
    p.drawLine(QPointF(x + 12, y - 8), QPointF(x - 10, y + 18))


def _stop_start_off(p, x, y):
    _pen(p, ORANGE, 3)
    p.drawArc(QRectF(x - 17, y - 20, 34, 34), -60 * 16, 300 * 16)
    _text(p, x, y - 3, "A", 20, ORANGE, weight=QFont.Weight.Bold)
    _text(p, x, y + 26, "OFF", 18, ORANGE, weight=QFont.Weight.Bold)


def _pump(p, x, y, color):
    _pen(p, color, 3)
    p.drawRect(QRectF(x - 14, y - 16, 20, 32))
    p.drawRect(QRectF(x - 10, y - 12, 12, 9))
    p.drawPolyline(_polygon((x + 6, y - 2), (x + 13, y), (x + 13, y + 12), (x + 17, y + 12), (x + 17, y - 6),
                            (x + 10, y - 13)))


def _thermometer(p, x, y):
    _pen(p, GREY, 3)
    p.drawLine(QPointF(x, y - 18), QPointF(x, y + 6))
    p.drawEllipse(QPointF(x, y + 9), 6, 6)
    for dy in (-14, -6):
        p.drawLine(QPointF(x, y + dy), QPointF(x + 10, y + dy))
    p.drawLine(QPointF(x - 17, y + 21), QPointF(x + 17, y + 21))


def _cruise_icon(p, x, y):
    """Cruise control with no set speed, as on the photo (no set speed frame is simulated)."""
    _pen(p, GREY, 3)
    p.drawArc(QRectF(x - 20, y - 20, 40, 40), -40 * 16, 260 * 16)
    p.drawLine(QPointF(x, y), QPointF(x - 14, y - 16))
    for dx in (34, 56, 78):
        p.drawLine(QPointF(x + dx - 8, y + 4), QPointF(x + dx + 4, y + 4))
