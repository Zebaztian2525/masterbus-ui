import sys
import math
import subprocess
import re
import json
import os
import time
import mido
from PyQt5.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QLabel, QFrame, QPushButton, QLineEdit, QShortcut, QFileDialog, QSizePolicy,
    QGraphicsView, QGraphicsScene
)
from PyQt5.QtCore import Qt, QPointF, QRectF, pyqtSignal, QTimer
from PyQt5.QtGui import (
    QPainter, QColor, QPen, QBrush, QFont, QFontMetrics, QLinearGradient, QRadialGradient, QIcon, QKeySequence,
    QTransform
)

PORT_NAME = "Masterbus UI"
METER_IN_NAME = "Masterbus UI Meter In"
# The Masterbus UI Meter script (MasterbusUIMeter.control.js) sends the master
# track level on channel 15 (mido counts from 0): CC 1/2 = VU left/right,
# CC 3/4 = peak left/right, all 0-127.
METER_CHANNEL = 14
PEAK_HOLD_SECONDS = 2.0
# Peak values 0-127 -> dBFS. Checked in Bitwig with a steady tone against its
# K-20 meter: 100 = -6 dBFS, 80 = -12 dBFS, 50 = -24 dBFS, which fits
# dBFS = 60 * log10(value / 127). 127 means the signal reaches 0 dBFS.
PEAK_FULL_SCALE = 127


def peak_dbfs(value):
    """Peak value 0-127 -> dBFS, or None for silence (value 0)."""
    if value <= 0:
        return None
    return 60 * math.log10(value / PEAK_FULL_SCALE)


def peak_text(value):
    db = peak_dbfs(value)
    return "-∞" if db is None else f"{db:.1f}"
CONFIG_DIR = os.path.join(os.path.expanduser("~"), ".config", "masterbus-ui")
os.makedirs(os.path.join(CONFIG_DIR, "presets"), exist_ok=True)
STATE_FILE = os.path.join(CONFIG_DIR, "default.json")
# Display names for CHAIN, per device key (the Bitwig name, "EQ+ #2" for the
# second device with the same name), shared by all presets and projects:
# {"TB_Sibalance_v4": "Sibilance", "EQ+ #2": "Air EQ", ...}
DISPLAY_NAMES_FILE = os.path.join(CONFIG_DIR, "display-names.json")
PROJECT_DIR = os.path.join(CONFIG_DIR, "presets")
LAST_FILE = os.path.join(CONFIG_DIR, "last.txt")
WINDOW_FILE = os.path.join(CONFIG_DIR, "window.json")  # window size, for next start

# MIDI: everything on channel 4 (mido counts from 0). Triband UI uses channels
# 1-3 and its Focus script does not listen to channel 4.
MIDI_CHANNEL = 3
TOOL_ON_CC = 40     # Control Room Tool on/off
TOOL_GAIN_CC = 41   # Control Room Tool Gain (MATCH LEVEL)

# GROUPS: solo and mute for the top-level group tracks, handled by the
# Masterbus UI Meter script (no mapping). The lamps show what the script
# reports, not what was clicked.
NUM_GROUPS = 8
GROUP_REQUEST_CC = 49    # out, channel 4: ask the script for the whole group state
GROUP_SOLO_CC = 50       # out, channel 4: toggle solo of group 1-8 (CC 50-57)
GROUP_MUTE_CC = 60       # out, channel 4: toggle mute of group 1-8 (CC 60-67)
GROUP_EXISTS_CC = 70     # in, channel 15: group 1-8 exists (CC 70-77);
                         # solo and mute come back on CC 50-57 and 60-67
# Group names come from the script as SysEx: F0 7D 4D 42 01 <group 0-7> <name> F7
# (mido gives the data without F0 and F7). Each character is two 7-bit bytes,
# high and low 7 bits of its code, so å, ä and ö come through. Empty name =
# no such group.
GROUP_NAME_SYSEX = (0x7D, 0x4D, 0x42, 0x01)
# Group colours: F0 7D 4D 42 03 <group 0-7> <r> <g> <b> F7, r/g/b 0-127,
# drawn as a thin stripe above the group's name
GROUP_COLOR_SYSEX = (0x7D, 0x4D, 0x42, 0x03)
GROUP_STRIPE = 3         # pixels at the original window size; scales with it
# CHAIN: on/off for the devices at the top level of the master track, also
# handled by the Masterbus UI Meter script (no mapping). Out on channel 4,
# CC 80-91 = switch device 1-12 on (127) or off (0); back on channel 15,
# CC 80-91 = device 1-12 is on. The lamps show what the script reports.
# Device names come as SysEx type 02: F0 7D 4D 42 02 <device 0-11> <name> F7,
# coded like the group names. Empty name = no device in that place.
CHAIN_CC = 80
DEVICE_NAME_SYSEX = (0x7D, 0x4D, 0x42, 0x02)
GROUP_NAME_WIDTH = 54    # pixels available for a name above S and M
SOLO_COLOR = "#CDB866"   # muted yellow
MUTE_COLOR = "#C98F6E"   # muted terracotta

NUM_SLOTS = 12
EMPTY_NAME = "—"
# Slot names of presets from 1.1 and earlier, used when such a file has none
OLD_DEFAULT_NAMES = [
    "EQ+", "Mid-Side Split", "Sibilance", "Triband", "Sculpt", "ReelBus",
    "StereoFX", "Peak Limiter", "Tool", "", "", "",
]
SPACING = 14  # between all boxes and around the edge
MODE_COMPOSE, MODE_MASTER = 0, 1
MODE_NAMES = ("COMPOSE", "MASTER")
# MATCH LEVEL sets the Gain of a Tool in Bitwig's Control Room. Bitwig spreads
# CC 0-127 over Tool's whole Gain range, -36 dB to +36 dB. MATCH LEVEL uses the
# lower half: CC 0 = -36 dB up to CC 64 = exactly 0 dB, steps of 0.5625 dB.
# Checked in Bitwig: the scale is linear, dB = CC * 72 / 128 - 36
# (CC 42 = -12.4 dB, CC 53 = -6.2 dB, CC 64 = 0 dB, as Tool shows them).
MATCH_MIN_CC, MATCH_MAX_CC = 0, 64
MATCH_MIN_DB, MATCH_MAX_DB = -36.0, 0.0


def cc_tool_db(cc):
    """CC value -> dB on Tool's Gain, as Bitwig shows it."""
    return cc * 72 / 128 - 36


def draw_lit_button(painter, rect, on, color, text, text_off="#9CA3AF", text_on="#111214"):
    """Square hardware-style button: dark when off, glowing colour when on."""
    painter.setRenderHint(QPainter.Antialiasing)
    # Dark well around the button
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor("#0D0E10"))
    painter.drawRoundedRect(rect, 6, 6)
    face = rect.adjusted(5, 5, -5, -5)
    base = QColor(color)
    if on:
        # Soft glow spilling into the well
        for i, alpha in enumerate((40, 28, 16)):
            glow = QColor(base)
            glow.setAlpha(alpha)
            painter.setBrush(glow)
            painter.drawRoundedRect(face.adjusted(-2 - i, -2 - i, 2 + i, 2 + i), 6, 6)
        grad = QRadialGradient(face.center(), face.width() * 0.75)
        grad.setColorAt(0.0, base.lighter(135))
        grad.setColorAt(0.7, base)
        grad.setColorAt(1.0, base.darker(125))
        painter.setBrush(QBrush(grad))
        painter.setPen(QPen(base.lighter(150), 1))
        pen_text = QColor(text_on)
    else:
        grad = QLinearGradient(face.topLeft(), face.bottomLeft())
        grad.setColorAt(0.0, QColor("#2E3237"))
        grad.setColorAt(1.0, QColor("#212428"))
        painter.setBrush(QBrush(grad))
        painter.setPen(QPen(QColor("#3E4349"), 1))
        pen_text = QColor(text_off)
    painter.drawRoundedRect(face, 4, 4)
    painter.setPen(pen_text)
    painter.drawText(face.adjusted(3, 2, -3, -2), Qt.AlignCenter | Qt.TextWordWrap, text)


def draw_locked_button(painter, rect, text):
    """Locked button: flat, dark and dim (empty CHAIN place, missing group)."""
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor("#111214"))
    painter.drawRoundedRect(rect, 6, 6)
    face = rect.adjusted(5, 5, -5, -5)
    painter.setBrush(QColor("#1C1E21"))
    painter.setPen(QPen(QColor("#2A2D31"), 1))
    painter.drawRoundedRect(face, 4, 4)
    painter.setPen(QColor("#3B3F45"))
    painter.drawText(face, Qt.AlignCenter, text)


class ChainSlot(QWidget):
    """One place in the master chain. Name and lamp come from Bitwig; an empty
    place (no device there) is grey and locked."""
    clicked = pyqtSignal(int)
    COLOR = "#C5E88A"
    SELECT_COLOR = "#F4D03F"

    def __init__(self, index, name="", parent=None):
        super().__init__(parent)
        self.index = index
        self.name = ""      # the device's name in Bitwig
        self.display = ""   # own short name from the EDIT row, "" = none
        self.on = False
        self.selected = False
        self.setFixedSize(78, 66)
        self.setContextMenuPolicy(Qt.PreventContextMenu)
        self.setName(name)

    def is_empty(self):
        return not self.name

    def setOn(self, v):
        # Kept as reported even while the place is empty: the script sends the
        # lamp before the name, so a new device that is already on stays lit
        if bool(v) != self.on:
            self.on = bool(v)
            self.update()

    def setSelected(self, v):
        if bool(v) != self.selected:
            self.selected = bool(v)
            self.update()

    def setName(self, name):
        self.name = name.strip()
        self.updateCursor()
        self.update()

    def setDisplay(self, display):
        if display != self.display:
            self.display = display
            self.update()

    def shown_name(self):
        """The display name if there is one, otherwise the Bitwig name with _ as
        spaces, so names like TB_ReelBus_v4 can wrap onto two lines."""
        return self.display or self.name.replace("_", " ")

    def updateCursor(self, edit=False):
        # Empty places are locked, also while EDIT is on
        self.setCursor(Qt.ArrowCursor if self.is_empty() else Qt.PointingHandCursor)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.index)
            event.accept()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setFont(QFont("Arial", 9, QFont.Bold))
        rect = QRectF(0, 0, self.width(), self.height())
        if self.is_empty():
            draw_locked_button(painter, rect, EMPTY_NAME)
        else:
            draw_lit_button(painter, rect, self.on, self.COLOR, self.shown_name())
        if self.selected:
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor(self.SELECT_COLOR), 1.5))
            painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 6, 6)


class ModeButton(QWidget):
    """Large square mode button (COMPOSE / MASTER / MATCH)."""
    clicked = pyqtSignal()

    def __init__(self, text, color, text_off="#9CA3AF", parent=None):
        super().__init__(parent)
        self.text = text
        self.color = color
        self.text_off = text_off
        self.on = False
        self.setFixedSize(92, 80)
        self.setCursor(Qt.PointingHandCursor)
        self.setContextMenuPolicy(Qt.PreventContextMenu)

    def setOn(self, v):
        v = bool(v)
        if v != self.on:
            self.on = v
            self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
            event.accept()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setFont(QFont("Arial", 10, QFont.Bold))
        draw_lit_button(painter, QRectF(0, 0, self.width(), self.height()),
                        self.on, self.color, self.text, text_off=self.text_off)


class GroupButton(QWidget):
    """Small S or M button for one group. Lit = what Bitwig reports.
    A group that does not exist is grey and locked."""
    clicked = pyqtSignal()

    def __init__(self, text, color, parent=None):
        super().__init__(parent)
        self.text = text
        self.color = color
        self.on = False
        self.enabled = False
        self.setMinimumSize(44, 36)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setContextMenuPolicy(Qt.PreventContextMenu)
        self.setCursor(Qt.ArrowCursor)

    def setState(self, enabled, on):
        enabled, on = bool(enabled), bool(on) and bool(enabled)
        if (enabled, on) != (self.enabled, self.on):
            self.enabled, self.on = enabled, on
            self.setCursor(Qt.PointingHandCursor if enabled else Qt.ArrowCursor)
            self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.enabled:
            self.clicked.emit()
        event.accept()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setFont(QFont("Arial", 11, QFont.Bold))
        rect = QRectF(0, 0, self.width(), self.height())
        if self.enabled:
            draw_lit_button(painter, rect, self.on, self.color, self.text)
        else:
            draw_locked_button(painter, rect, self.text)


class LevelKnob(QWidget):
    """Big MATCH LEVEL knob, -36 dB to 0 dB, with a yellow pointer and dB scale.
    Its value is the CC sent for Tool's Gain, 0-64."""
    valueChanged = pyqtSignal(int)

    def __init__(self, label="MATCH LEVEL", default_value=MATCH_MAX_CC, parent=None):
        super().__init__(parent)
        self.label = label
        self.default_value = default_value
        self.value = default_value  # CC 0 - 64
        self.knob_size = 96
        self._last_y = 0
        self._drag_rest = 0.0
        self.setFixedSize(190, 178)  # tight: the lowest scale numbers end just above the label
        self.setCursor(Qt.PointingHandCursor)
        self.setContextMenuPolicy(Qt.PreventContextMenu)

    def setValue(self, val, force_emit=False):
        val = max(MATCH_MIN_CC, min(MATCH_MAX_CC, int(val)))
        if val != self.value or force_emit:
            self.value = val
            self.update()
            self.valueChanged.emit(self.value)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._last_y = event.y()
            self._drag_rest = 0.0
            event.accept()
        elif event.button() == Qt.RightButton:
            self.setValue(self.default_value, force_emit=True)
            event.accept()

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton:
            dy = self._last_y - event.y()
            self._last_y = event.y()
            # Ctrl = fine adjustment: half speed (one step per two pixels).
            # Leftover half steps are kept so slow drags still move the knob.
            fine = event.modifiers() & Qt.ControlModifier
            self._drag_rest += dy * (0.5 if fine else 1.0)
            steps = int(self._drag_rest)
            self._drag_rest -= steps
            if steps:
                self.setValue(self.value + steps)
            event.accept()

    def wheelEvent(self, event):
        # One notch = 2 steps (about 1.1 dB); Ctrl + wheel = 1 step (0.5625 dB)
        step = 1 if event.modifiers() & Qt.ControlModifier else 2
        if event.angleDelta().y() > 0:
            self.setValue(self.value + step)
        elif event.angleDelta().y() < 0:
            self.setValue(self.value - step)
        event.accept()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        w = self.width()
        r = self.knob_size / 2
        cx = w / 2
        cy = r + 34

        # Scale: minor ticks every 1.5 dB, major ticks with numbers every 6 dB
        # (the knob is linear in dB, so the ticks are evenly spaced)
        steps = 24
        for i in range(steps + 1):
            rad = math.radians(225 - (i / steps) * 270)
            major = i % 4 == 0
            r1 = r + 6
            r2 = r + (14 if major else 10)
            color = QColor("#F4D03F") if major else QColor("#8A9096")
            painter.setPen(QPen(color, 2.0 if major else 1.2))
            painter.drawLine(QPointF(cx + r1 * math.cos(rad), cy - r1 * math.sin(rad)),
                             QPointF(cx + r2 * math.cos(rad), cy - r2 * math.sin(rad)))
            if major:
                db = int(MATCH_MIN_DB + (MATCH_MAX_DB - MATCH_MIN_DB) * i / steps)
                tr = r + 26
                tx = cx + tr * math.cos(rad)
                ty = cy - tr * math.sin(rad)
                painter.setPen(QColor("#D1D5DB"))
                painter.setFont(QFont("Arial", 8, QFont.Bold))
                painter.drawText(QRectF(tx - 16, ty - 8, 32, 16), Qt.AlignCenter, str(db))

        # Drop shadow
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(0, 0, 0, 140))
        painter.drawEllipse(QPointF(cx + 2, cy + 3), r, r)

        # Knob body
        grad = QRadialGradient(cx - r * 0.3, cy - r * 0.3, r * 1.4)
        grad.setColorAt(0, QColor("#3A3D40"))
        grad.setColorAt(1, QColor("#141517"))
        painter.setBrush(QBrush(grad))
        painter.setPen(QPen(QColor("#0D0E10"), 1.5))
        painter.drawEllipse(QPointF(cx, cy), r, r)

        inner_r = r * 0.68
        inner_grad = QLinearGradient(cx - inner_r, cy - inner_r, cx + inner_r, cy + inner_r)
        inner_grad.setColorAt(0, QColor("#2B2D30"))
        inner_grad.setColorAt(1, QColor("#18191B"))
        painter.setBrush(QBrush(inner_grad))
        painter.setPen(QPen(QColor("#505458"), 0.8))
        painter.drawEllipse(QPointF(cx, cy), inner_r, inner_r)

        # Yellow pointer
        norm = (self.value - MATCH_MIN_CC) / (MATCH_MAX_CC - MATCH_MIN_CC)
        rad = math.radians(225 - norm * 270)
        painter.setPen(QPen(QColor("#F4D03F"), 4, Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(QPointF(cx + r * 0.25 * math.cos(rad), cy - r * 0.25 * math.sin(rad)),
                         QPointF(cx + r * 0.92 * math.cos(rad), cy - r * 0.92 * math.sin(rad)))

        # Label and current value
        painter.setPen(QColor("#E5E7EB"))
        painter.setFont(QFont("Arial", 10, QFont.Bold))
        painter.drawText(QRectF(0, self.height() - 34, w, 16), Qt.AlignCenter, self.label)
        painter.setPen(QColor("#9CA3AF"))
        painter.setFont(QFont("Arial", 8, QFont.Bold))
        # Exactly what Tool shows
        painter.drawText(QRectF(0, self.height() - 17, w, 14), Qt.AlignCenter,
                         f"{cc_tool_db(self.value):.1f} dB")


class VUMeter(QWidget):
    """Analog-style VU meter with warm amber backlight (same as Triband UI)."""
    def __init__(self, label="LEFT", parent=None):
        super().__init__(parent)
        self.label = label
        self.needle_pos = 0.35  # 0.0 to 1.0
        self.setFixedSize(195, 115)

    def setLevel(self, val_0_to_1):
        self.needle_pos = max(0.0, min(1.0, val_0_to_1))
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        rect = QRectF(4, 4, self.width() - 8, self.height() - 22)
        painter.setBrush(QColor("#111214"))
        painter.setPen(QPen(QColor("#3E4246"), 2))
        painter.drawRoundedRect(rect, 4, 4)

        inner = rect.adjusted(5, 5, -5, -5)
        grad = QRadialGradient(inner.center().x(), inner.bottom(), inner.width() * 0.85)
        grad.setColorAt(0.0, QColor("#FFF3B0"))
        grad.setColorAt(0.5, QColor("#F59E0B"))
        grad.setColorAt(1.0, QColor("#B45309"))
        painter.setBrush(QBrush(grad))
        painter.setPen(Qt.NoPen)
        painter.drawRoundedRect(inner, 2, 2)

        cx = inner.center().x()
        cy = inner.bottom() + 28
        radius = 78

        painter.setPen(QPen(QColor("#222222"), 1.3))
        scale_rect = QRectF(cx - radius, cy - radius, radius * 2, radius * 2)
        painter.drawArc(scale_rect, 52 * 16, 76 * 16)

        painter.setPen(QPen(QColor("#B91C1C"), 2.5))
        painter.drawArc(scale_rect, 52 * 16, 22 * 16)

        painter.setPen(QColor("#1F2937"))
        painter.setFont(QFont("Arial", 7, QFont.Bold))
        painter.drawText(QRectF(inner.left() + 14, inner.top() + 12, 150, 15), Qt.AlignCenter, "20  10  7  5  3   0    3")
        painter.setFont(QFont("Arial", 9, QFont.Bold))
        painter.drawText(QRectF(inner.left(), inner.top() + 36, inner.width(), 20), Qt.AlignCenter, "VU")

        angle_deg = 126 - (self.needle_pos * 72)
        rad = math.radians(angle_deg)
        nx = cx + (radius + 6) * math.cos(rad)
        ny = cy - (radius + 6) * math.sin(rad)
        painter.setPen(QPen(QColor("#111111"), 1.8))
        painter.drawLine(QPointF(cx, inner.bottom()), QPointF(nx, ny))

        painter.setBrush(QColor("#181A1C"))
        painter.setPen(Qt.NoPen)
        painter.drawRect(QRectF(inner.left(), inner.bottom() - 8, inner.width(), 10))

        painter.setPen(QColor("#D1D5DB"))
        painter.setFont(QFont("Arial", 8, QFont.Bold))
        painter.drawText(QRectF(0, self.height() - 16, self.width(), 16), Qt.AlignCenter, self.label)


class PeakMeter(QWidget):
    """Digital peak readout for L and R with a peak hold of PEAK_HOLD_SECONDS.
    Values arrive as 0-127 and are shown in dBFS. Click resets the hold."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.current = [0, 0]   # latest peak value from Bitwig, per channel
        self.hold = [0, 0]      # value shown
        self.hold_time = [0.0, 0.0]
        self.setFixedSize(96, 115)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Peak hold in dBFS. Click to reset.")

    def setPeak(self, ch, value, now=None):
        now = time.monotonic() if now is None else now
        self.current[ch] = value
        if value >= self.hold[ch]:
            self.hold[ch] = value
            self.hold_time[ch] = now
            self.update()

    def tick(self, now=None):
        """Let a held peak fall back to the current value after the hold time."""
        now = time.monotonic() if now is None else now
        for ch in (0, 1):
            if now - self.hold_time[ch] > PEAK_HOLD_SECONDS and self.hold[ch] != self.current[ch]:
                self.hold[ch] = self.current[ch]
                self.hold_time[ch] = now
                self.update()

    def reset(self):
        now = time.monotonic()
        self.hold = list(self.current)
        self.hold_time = [now, now]
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.reset()
            event.accept()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        # Same dark frame as the VU meters
        rect = QRectF(4, 4, self.width() - 8, self.height() - 22)
        painter.setBrush(QColor("#111214"))
        painter.setPen(QPen(QColor("#3E4246"), 2))
        painter.drawRoundedRect(rect, 4, 4)

        inner = rect.adjusted(5, 5, -5, -5)
        painter.setBrush(QColor("#0A0B0C"))
        painter.setPen(Qt.NoPen)
        painter.drawRoundedRect(inner, 2, 2)

        row_h = inner.height() / 2
        for ch, label in enumerate(("L", "R")):
            row = QRectF(inner.left() + 4, inner.top() + ch * row_h, inner.width() - 8, row_h)
            painter.setPen(QColor("#6B7280"))
            painter.setFont(QFont("Arial", 8, QFont.Bold))
            painter.drawText(row, Qt.AlignLeft | Qt.AlignVCenter, label)
            clip = self.hold[ch] >= PEAK_FULL_SCALE  # 0 dBFS
            painter.setPen(QColor("#EF4444") if clip else QColor("#F4D03F"))
            painter.setFont(QFont("DejaVu Sans Mono", 12, QFont.Bold))
            painter.drawText(row, Qt.AlignRight | Qt.AlignVCenter, peak_text(self.hold[ch]))
        painter.setPen(QPen(QColor("#2A2D31"), 1))
        mid = inner.top() + row_h
        painter.drawLine(QPointF(inner.left() + 4, mid), QPointF(inner.right() - 4, mid))

        painter.setPen(QColor("#D1D5DB"))
        painter.setFont(QFont("Arial", 8, QFont.Bold))
        painter.drawText(QRectF(0, self.height() - 16, self.width(), 16), Qt.AlignCenter, "PEAK")


class MainPanel(QWidget):
    """Main window: CHAIN slots, MODE buttons, MATCH LEVEL, meters and preset bar."""
    def __init__(self):
        super().__init__()
        self.mode = MODE_MASTER
        # Which devices are on, remembered separately for COMPOSE and MASTER,
        # by device name (see device_key), not by place in the chain
        self.mode_devices = {MODE_COMPOSE: {}, MODE_MASTER: {}}
        self.display_names = self.load_display_names()
        self.match_on = False
        self.slots = []
        self.edit_mode = False
        self.selected_slot = None
        self._level_sent = None
        self.groups = [{"exists": False, "solo": False, "mute": False, "name": "",
                        "color": None} for _ in range(NUM_GROUPS)]
        self.state_path = self.read_last_file()
        self.host_window = None  # the ScaledWindow that shows the panel
        self.midi_out = None
        self.init_midi()
        self.init_meter_in()
        self.init_ui()
        self.setFixedSize(self.layout().sizeHint())
        loaded = self.load_state()
        self.apply_mode()
        self.set_edit(False)
        if loaded:
            self.send_all()
            # The device names arrive from the script just after the request
            # in send_all; then the chain can be set by name
            QTimer.singleShot(500, self.send_chain)
        else:
            self.request_groups()
        self.update_title()

    def add_shortcuts(self, window):
        """Keyboard shortcuts, on the window that has the keyboard focus."""
        QShortcut(QKeySequence("F5"), window, activated=self.send_all)
        QShortcut(QKeySequence("Ctrl+S"), window, activated=self.save_now)
        QShortcut(QKeySequence("Ctrl+Shift+S"), window, activated=self.save_as)
        QShortcut(QKeySequence("Ctrl+O"), window, activated=self.open_file)

    def win(self):
        """The real window: the panel itself is drawn inside a ScaledWindow."""
        return self.host_window or self

    # --- MIDI --------------------------------------------------------------

    def init_midi(self):
        try:
            self.midi_out = mido.open_output(PORT_NAME, virtual=True, client_name=PORT_NAME)
            print(f"Virtual MIDI port '{PORT_NAME}' created.")
        except Exception as e:
            print(f"Warning: could not create MIDI port ({e}). Running without MIDI.")
            return
        self.auto_connect()

    def find_virmidi_link(self, port_name, our_side_is_source):
        """Find the ALSA client numbers of our port and the first 'Virtual Raw MIDI' device."""
        out = subprocess.run(["aconnect", "-l"], capture_output=True, text=True).stdout
        ours = virmidi = None
        current = None
        for line in out.splitlines():
            m = re.match(r"client (\d+): '([^']*)'", line)
            if m:
                current = m.group(1)
                if "Virtual Raw MIDI" in m.group(2) and virmidi is None:
                    virmidi = current
            elif re.search("'" + re.escape(port_name) + r"\s*'", line) and current is not None:
                ours = current
        if our_side_is_source:
            return ours, virmidi
        return virmidi, ours

    def auto_connect(self):
        """Connect our output port to the first 'Virtual Raw MIDI' device, if any."""
        try:
            src, dst = self.find_virmidi_link(PORT_NAME, our_side_is_source=True)
            if src and dst:
                subprocess.run(["aconnect", f"{src}:0", f"{dst}:0"])
                print(f"Connected {src}:0 to {dst}:0")
            else:
                print("No Virtual Raw MIDI device found to connect to.")
        except Exception as e:
            print(f"Could not connect automatically: {e}")

    def init_meter_in(self):
        """Meter input: the Masterbus UI Meter script sends the master level on
        channel 15 (VU on CC 1/2, peak on CC 3/4), out through Virtual Raw MIDI."""
        self.midi_in = None
        self.meter_target = [0.0, 0.0]
        self.meter_level = [0.0, 0.0]
        try:
            self.midi_in = mido.open_input(METER_IN_NAME, virtual=True, client_name=METER_IN_NAME)
        except Exception as e:
            print(f"Could not create meter input ({e}).")
            return
        try:
            src, dst = self.find_virmidi_link(METER_IN_NAME, our_side_is_source=False)
            if src and dst:
                subprocess.run(["aconnect", f"{src}:0", f"{dst}:0"])
                print(f"Meter: connected {src}:0 to {dst}:0")
            else:
                print("Meter: nothing found to connect to.")
        except Exception as e:
            print(f"Could not connect the meter: {e}")
        self.meter_timer = QTimer(self)
        self.meter_timer.timeout.connect(self.poll_meter)
        self.meter_timer.start(30)

    def poll_meter(self):
        if not self.midi_in or not hasattr(self, "vu_left"):
            return
        for msg in self.midi_in.iter_pending():
            if msg.type == "sysex":
                self.on_sysex(msg.data)
                continue
            if msg.type != "control_change" or msg.channel != METER_CHANNEL:
                continue
            if msg.control in (1, 2):
                self.meter_target[msg.control - 1] = msg.value / 127.0
            elif msg.control in (3, 4):
                self.peak_meter.setPeak(msg.control - 3, msg.value)
            elif CHAIN_CC <= msg.control < CHAIN_CC + NUM_SLOTS:
                self.slots[msg.control - CHAIN_CC].setOn(msg.value >= 64)
            else:
                self.on_group_cc(msg.control, msg.value)
        self.peak_meter.tick()
        for i, vu in enumerate((self.vu_left, self.vu_right)):
            t = self.meter_target[i]
            lv = self.meter_level[i]
            lv += (t - lv) * (0.35 if t > lv else 0.12)
            self.meter_level[i] = lv
            vu.setLevel(lv)

    def send_cc(self, cc_num, value, save=True):
        if save:
            self.schedule_save()
        if self.midi_out:
            try:
                self.midi_out.send(mido.Message("control_change", channel=MIDI_CHANNEL,
                                                control=cc_num, value=value))
            except Exception as e:
                print(f"MIDI error: {e}")

    def send_device(self, index, on):
        """Ask the script to switch device 1-12 on or off. Empty places send nothing."""
        if not self.slots[index].is_empty():
            self.send_cc(CHAIN_CC + index, 127 if on else 0, save=False)

    def send_chain(self):
        """Set every device the current mode remembers. Devices it has no memory
        of (never clicked in this mode) are left as they are in Bitwig."""
        memory = self.mode_devices[self.mode]
        for i in range(NUM_SLOTS):
            key = self.device_key(i)
            if key in memory:
                self.send_device(i, memory[key])

    def send_tool(self):
        self.send_cc(TOOL_ON_CC, 127 if self.tool_active() else 0)

    def send_level(self, force=False):
        cc = self.level_knob.value
        if force or cc != self._level_sent:
            self.send_cc(TOOL_GAIN_CC, cc)
            self._level_sent = cc
        else:
            self.schedule_save()

    def send_all(self):
        self.send_chain()
        self.send_tool()
        self.send_level(force=True)
        self.request_groups()
        print("Sent all values.")

    # --- GROUPS ------------------------------------------------------------

    def request_groups(self):
        """Ask the Bitwig script to send the whole group state (CC 49)."""
        self.send_cc(GROUP_REQUEST_CC, 127, save=False)

    def on_group_clicked(self, index, kind):
        # Only asks Bitwig to toggle; the lamp changes when the script answers
        if self.groups[index]["exists"]:
            base = GROUP_SOLO_CC if kind == "solo" else GROUP_MUTE_CC
            self.send_cc(base + index, 127, save=False)

    def on_group_cc(self, cc, value):
        for base, key in ((GROUP_SOLO_CC, "solo"), (GROUP_MUTE_CC, "mute"), (GROUP_EXISTS_CC, "exists")):
            if base <= cc < base + NUM_GROUPS:
                i = cc - base
                self.groups[i][key] = value >= 64
                self.update_group(i)
                return

    def on_sysex(self, data):
        data = tuple(data)
        n = len(GROUP_NAME_SYSEX)
        if len(data) <= n:
            return
        if data[:n] == GROUP_COLOR_SYSEX and data[n] < NUM_GROUPS and len(data) >= n + 4:
            # 0-127 from the script -> 0-255
            rgb = [min(255, round(v * 255 / 127)) for v in data[n + 1:n + 4]]
            self.groups[data[n]]["color"] = "#%02X%02X%02X" % tuple(rgb)
            self.update_group(data[n])
            return
        body = data[n + 1:]
        name = "".join(chr((body[k] << 7) | body[k + 1]) for k in range(0, len(body) - 1, 2)).strip()
        if data[:n] == GROUP_NAME_SYSEX and data[n] < NUM_GROUPS:
            self.groups[data[n]]["name"] = name
            self.update_group(data[n])
        elif data[:n] == DEVICE_NAME_SYSEX and data[n] < NUM_SLOTS:
            i = data[n]
            changed = name != self.slots[i].name
            self.slots[i].setName(name)  # empty name: locked and off
            self.update_slot_names()
            if changed and i == self.selected_slot:
                # Another device took the selected place, or it became empty
                self.select_slot(None if not name else i)

    def short_name(self, name):
        """Upper case, cut to fit above the S and M buttons."""
        name = name.upper()
        fm = QFontMetrics(self.group_font)
        while name and fm.horizontalAdvance(name) > GROUP_NAME_WIDTH:
            name = name[:-1].rstrip()
        return name

    def update_group(self, i):
        g = self.groups[i]
        self.solo_buttons[i].setState(g["exists"], g["solo"])
        self.mute_buttons[i].setState(g["exists"], g["mute"])
        label = self.group_labels[i]
        name = g["name"] if g["exists"] else ""
        label.setText(self.short_name(name) or str(i + 1))
        # The stripe is always there, transparent without a colour, so the
        # names do not move when colours arrive
        stripe = g["color"] if g["exists"] and g["color"] else "transparent"
        label.setStyleSheet("border: none; border-radius: 0; border-top: %dpx solid %s; padding-top: 2px; "
                            "background: transparent; color: %s;"
                            % (GROUP_STRIPE, stripe, "#D1D5DB" if g["exists"] else "#4B5563"))
        if not g["exists"]:
            label.setToolTip(f"Group {i + 1}: not in the project")
        else:
            label.setToolTip(f"Group {i + 1}: {name}" if name else f"Group {i + 1}")

    # --- state -------------------------------------------------------------

    def device_key(self, index):
        """Name under which COMPOSE and MASTER remember the device in place
        index. A second device with the same name is "EQ+ #2", and so on, counted
        from the start of the chain. Empty places have no key."""
        name = self.slots[index].name
        if not name:
            return None
        n = sum(1 for s in self.slots[:index] if s.name == name)
        return name if n == 0 else f"{name} #{n + 1}"

    def update_slot_names(self):
        """Display names and tooltips. The tooltip always gives the Bitwig name,
        as COMPOSE and MASTER remember it ("EQ+ #2")."""
        for i, slot in enumerate(self.slots):
            key = self.device_key(i)
            slot.setDisplay(self.display_names.get(key, "") if key else "")
            slot.setToolTip(f"Device {i + 1}: {key}" if key else f"Device {i + 1}: empty")

    def on_slot_clicked(self, index):
        slot = self.slots[index]
        if slot.is_empty():
            return  # empty places are locked: no toggle, no MIDI, no EDIT
        if self.edit_mode:
            self.select_slot(index)
            return
        # Only asks Bitwig to switch; the lamp changes when the script answers
        on = not slot.on
        self.mode_devices[self.mode][self.device_key(index)] = on
        self.send_device(index, on)
        self.schedule_save()

    # --- EDIT row ----------------------------------------------------------

    def set_edit(self, on):
        self.edit_mode = bool(on)
        self.btn_edit.setChecked(self.edit_mode)
        for slot in self.slots:
            slot.updateCursor(self.edit_mode)
        if not self.edit_mode:
            self.select_slot(None)
        self.update_edit_row()

    def select_slot(self, index):
        self.selected_slot = index
        for slot in self.slots:
            slot.setSelected(slot.index == index)
        key = self.device_key(index) if index is not None else None
        self.name_edit.setText(self.display_names.get(key, "") if key else "")
        self.update_edit_row()
        if index is not None:
            self.name_edit.setFocus()
            self.name_edit.selectAll()

    def update_edit_row(self):
        has_slot = self.edit_mode and self.selected_slot is not None
        self.name_edit.setEnabled(has_slot)
        self.btn_rename.setEnabled(has_slot)
        self.btn_clear.setEnabled(has_slot)
        if not self.edit_mode:
            self.name_edit.setPlaceholderText("")
        elif self.selected_slot is None:
            self.name_edit.setPlaceholderText("Click a slot to select it")
        else:
            self.name_edit.setPlaceholderText(
                f"Short name for {self.device_key(self.selected_slot)}")

    def rename_slot(self):
        if self.selected_slot is not None:
            self.set_display_name(self.device_key(self.selected_slot), self.name_edit.text())

    def clear_slot(self):
        if self.selected_slot is not None:
            self.name_edit.clear()
            self.set_display_name(self.device_key(self.selected_slot), "")

    def set_display_name(self, key, display):
        """Give a device key ("EQ+", "EQ+ #2") a display name, or take it away
        with "". Applies in all presets and projects. COMPOSE and MASTER still
        remember devices by the key, never by the display name."""
        display = display.strip()
        if not key or display == self.display_names.get(key, ""):
            return
        if display:
            self.display_names[key] = display
        else:
            self.display_names.pop(key, None)
        self.save_display_names()
        self.update_slot_names()
        if self.selected_slot is not None:
            self.name_edit.setText(display)

    def load_display_names(self):
        try:
            with open(DISPLAY_NAMES_FILE) as f:
                data = json.load(f)
            return {str(k): str(v).strip() for k, v in data.items() if str(v).strip()}
        except FileNotFoundError:
            return {}
        except Exception as e:
            print(f"Could not read display names {DISPLAY_NAMES_FILE}: {e}")
            return {}

    def save_display_names(self):
        try:
            with open(DISPLAY_NAMES_FILE, "w") as f:
                json.dump(self.display_names, f, indent=1, ensure_ascii=False, sort_keys=True)
        except Exception as e:
            print(f"Could not save display names: {e}")

    def set_mode(self, mode):
        if mode == self.mode:
            return
        self.mode = mode
        self.apply_mode()
        # Switching mode sets every device the new mode remembers, and the Tool
        self.send_chain()
        self.send_tool()
        self.schedule_save()
        print("Mode:", MODE_NAMES[mode])

    def apply_mode(self):
        self.btn_compose.setOn(self.mode == MODE_COMPOSE)
        self.btn_master.setOn(self.mode == MODE_MASTER)
        self.btn_match.setOn(self.match_on)

    def toggle_match(self):
        self.match_on = not self.match_on
        self.btn_match.setOn(self.match_on)
        self.send_tool()

    def tool_active(self):
        """The Control Room Tool is on only with MATCH on in MASTER mode."""
        return self.match_on and self.mode == MODE_MASTER

    # --- preset files ------------------------------------------------------

    def read_last_file(self):
        try:
            with open(LAST_FILE) as f:
                path = f.read().strip()
            if path and os.path.exists(path):
                return path
        except Exception:
            pass
        return STATE_FILE

    def remember_file(self):
        try:
            with open(LAST_FILE, "w") as f:
                f.write(self.state_path)
        except Exception as e:
            print(f"Could not remember last file: {e}")

    def preset_name(self):
        if self.state_path == STATE_FILE:
            return "Default"
        return os.path.splitext(os.path.basename(self.state_path))[0]

    def update_title(self):
        name = self.preset_name()
        self.win().setWindowTitle("Masterbus UI - Master Chain Control for Bitwig - " + name)
        if hasattr(self, "file_label"):
            self.file_label.setText("Preset: " + name)

    def save_now(self):
        if self.state_path == STATE_FILE:
            self.save_as()
            return
        self.save_state()
        self.file_label.setText("Saved ✓")
        QTimer.singleShot(1200, self.update_title)
        print("Saved:", self.state_path)

    def save_as(self):
        os.makedirs(PROJECT_DIR, exist_ok=True)
        path, _ = QFileDialog.getSaveFileName(self.win(), "Save preset as", PROJECT_DIR,
                                              "Masterbus UI presets (*.json)")
        if not path:
            return
        if not path.lower().endswith(".json"):
            path += ".json"
        self.state_path = path
        self.save_state()
        self.remember_file()
        self.update_title()
        print("Saved:", path)

    def open_file(self):
        os.makedirs(PROJECT_DIR, exist_ok=True)
        path, _ = QFileDialog.getOpenFileName(self.win(), "Open preset", PROJECT_DIR,
                                              "Masterbus UI presets (*.json)")
        if path:
            self.open_path(path)

    def open_path(self, path):
        self.save_state()
        old = self.state_path
        self.state_path = path
        if self.load_state():
            self.set_edit(False)
            self.apply_mode()
            self.remember_file()
            self.update_title()
            print("Opened:", path, "- press F5 to send the values to Bitwig")
        else:
            self.state_path = old
            self.update_title()

    def save_state(self):
        data = {
            "mode": MODE_NAMES[self.mode].lower(),
            "devices": {MODE_NAMES[m].lower(): dict(v) for m, v in self.mode_devices.items()},
            "match": self.match_on,
            "match_level": self.level_knob.value,  # CC 0-64
        }
        try:
            with open(self.state_path, "w") as f:
                json.dump(data, f, indent=1, ensure_ascii=False)
        except Exception as e:
            print(f"Could not save settings: {e}")

    def load_state(self):
        if not os.path.exists(self.state_path):
            return False
        try:
            with open(self.state_path) as f:
                data = json.load(f)
            mode_devices = {}
            for m, mode_name in enumerate(MODE_NAMES):
                key = mode_name.lower()
                if "devices" in data:
                    mode_devices[m] = {str(k): bool(v) for k, v in data["devices"].get(key, {}).items()}
                else:
                    # Preset from 1.1 or earlier: slot names plus on/off per place
                    names = [str(n).strip() for n in data.get("names", OLD_DEFAULT_NAMES)]
                    states = data.get("slots", {}).get(key, [])
                    mode_devices[m] = {}
                    for name, on in zip(names, states):
                        if name and name not in mode_devices[m]:
                            mode_devices[m][name] = bool(on)
            mode = MODE_NAMES.index(str(data.get("mode", "master")).upper())
            match_on = bool(data.get("match", False))
            level = max(MATCH_MIN_CC, min(MATCH_MAX_CC,
                                          int(data.get("match_level", self.level_knob.default_value))))
        except Exception as e:
            print(f"Could not read settings {self.state_path}: {e}")
            return False
        self.mode_devices = mode_devices
        self.mode = mode
        self.match_on = match_on
        self.level_knob.value = level
        self.level_knob.update()
        self._level_sent = None
        return True

    def schedule_save(self):
        if not hasattr(self, "_save_timer"):
            self._save_timer = QTimer(self)
            self._save_timer.setSingleShot(True)
            self._save_timer.timeout.connect(self.save_state)
        self._save_timer.start(600)

    def shutdown(self):
        self.save_state()
        if self.midi_out:
            self.midi_out.close()
        if self.midi_in:
            self.midi_in.close()

    def closeEvent(self, event):
        self.shutdown()
        event.accept()

    # --- layout ------------------------------------------------------------

    def init_ui(self):
        # Three rows shared by both columns, so the boxes line up:
        #   1: GROUPS | CHAIN
        #   2: MODE (with MATCH LEVEL) | EDIT row + METERS
        #   3: preset bar across the whole window
        main = QGridLayout(self)
        main.setContentsMargins(SPACING, SPACING, SPACING, SPACING)
        main.setHorizontalSpacing(SPACING)
        main.setVerticalSpacing(SPACING)

        main.addWidget(self.create_groups_box(), 0, 0)
        main.addWidget(self.create_chain_box(), 0, 1)
        main.addWidget(self.create_mode_box(), 1, 0)

        right = QWidget()
        right_col = QVBoxLayout(right)
        right_col.setContentsMargins(0, 0, 0, 0)
        right_col.setSpacing(SPACING)
        right_col.addWidget(self.create_edit_bar())
        right_col.addWidget(self.create_meters_box(), 1)
        main.addWidget(right, 1, 1)

        main.addWidget(self.create_preset_bar(), 2, 0, 1, 2)

    def create_chain_box(self):
        box = self.create_section_box("CHAIN")
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(10)
        for i in range(NUM_SLOTS):
            slot = ChainSlot(i)  # empty until the script sends the names
            slot.clicked.connect(self.on_slot_clicked)
            self.slots.append(slot)
            grid.addWidget(slot, i // 6, i % 6)
        box.layout().addLayout(grid)
        return box

    def create_mode_box(self):
        box = self.create_section_box("MODE")
        row = QHBoxLayout()
        row.setSpacing(12)
        self.btn_compose = ModeButton("COMPOSE", "#9BE36A")
        self.btn_master = ModeButton("MASTER", "#F5A25A")
        self.btn_match = ModeButton("MATCH", "#7AA7F0", text_off="#7AA7F0")
        self.btn_compose.clicked.connect(lambda: self.set_mode(MODE_COMPOSE))
        self.btn_master.clicked.connect(lambda: self.set_mode(MODE_MASTER))
        self.btn_match.clicked.connect(self.toggle_match)
        for b in (self.btn_compose, self.btn_master, self.btn_match):
            row.addWidget(b, alignment=Qt.AlignVCenter)
        self.level_knob = LevelKnob("MATCH LEVEL")
        self.level_knob.valueChanged.connect(lambda v: self.send_level())
        row.addWidget(self.level_knob, alignment=Qt.AlignVCenter)
        box.layout().addLayout(row, 1)
        return box

    def create_meters_box(self):
        box = self.create_section_box("METERS")
        row = QHBoxLayout()
        row.setSpacing(16)
        row.addStretch()
        self.peak_meter = PeakMeter()
        self.vu_left = VUMeter("LEFT")
        self.vu_right = VUMeter("RIGHT")
        for w in (self.peak_meter, self.vu_left, self.vu_right):
            row.addWidget(w, alignment=Qt.AlignVCenter)
        row.addStretch()
        box.layout().addLayout(row, 1)
        return box

    BAR_STYLE = ("QFrame { border: 1px solid #6B7280; border-radius: 6px; "
                 "background-color: rgba(255, 255, 255, 0.02); }")
    BUTTON_STYLE = ("QPushButton { background-color: #181A1D; color: #D1D5DB; border: 1px solid #4B5563; "
                    "border-radius: 4px; font-size: 10px; font-weight: bold; } "
                    "QPushButton:hover { background-color: #23262B; } "
                    "QPushButton:checked { background-color: #F4D03F; color: #111214; border-color: #FDE68A; } "
                    "QPushButton:disabled { background-color: #1A1C1F; color: #4B5563; border-color: #2F3338; }")

    def make_bar_button(self, text, slot=None, checkable=False):
        b = QPushButton(text)
        b.setFixedSize(80, 26)
        b.setCursor(Qt.PointingHandCursor)
        b.setFocusPolicy(Qt.NoFocus)
        b.setCheckable(checkable)
        b.setStyleSheet(self.BUTTON_STYLE)
        if slot is not None:
            b.clicked.connect(slot)
        return b

    def create_edit_bar(self):
        bar = QFrame()
        bar.setStyleSheet(self.BAR_STYLE)
        row = QHBoxLayout(bar)
        row.setContentsMargins(8, 6, 8, 6)
        row.setSpacing(8)
        self.btn_edit = self.make_bar_button("EDIT", checkable=True)
        self.btn_edit.toggled.connect(self.set_edit)
        self.btn_edit.setToolTip("Give a device in CHAIN a shorter display name")
        row.addWidget(self.btn_edit)
        self.name_edit = QLineEdit()
        self.name_edit.setFixedHeight(26)
        self.name_edit.setMaxLength(24)
        self.name_edit.setStyleSheet(
            "QLineEdit { background-color: #111214; color: #F3F4F6; border: 1px solid #4B5563; "
            "border-radius: 4px; font-size: 12px; font-weight: bold; padding: 0 6px; "
            "selection-background-color: #F4D03F; selection-color: #111214; } "
            "QLineEdit:focus { border-color: #F4D03F; } "
            "QLineEdit:disabled { background-color: #1A1C1F; color: #4B5563; border-color: #2F3338; }")
        self.name_edit.returnPressed.connect(self.rename_slot)
        row.addWidget(self.name_edit, 1)
        self.btn_rename = self.make_bar_button("RENAME", self.rename_slot)
        self.btn_clear = self.make_bar_button("CLEAR", self.clear_slot)
        row.addWidget(self.btn_rename)
        row.addWidget(self.btn_clear)
        return bar

    def create_preset_bar(self):
        bar = QFrame()
        bar.setStyleSheet(self.BAR_STYLE)
        row = QHBoxLayout(bar)
        row.setContentsMargins(12, 6, 8, 6)
        row.setSpacing(8)
        brand = QLabel("MASTERBUS")
        brand.setStyleSheet("border: none; color: #9CA3AF; font-family: 'Arial Black', Arial; font-size: 13px; "
                            "font-style: italic; letter-spacing: 2px; background: transparent;")
        row.addWidget(brand)
        row.addSpacing(18)
        self.file_label = QLabel("Preset: Default")
        self.file_label.setStyleSheet("border: none; color: #D1D5DB; font-size: 12px; "
                                      "font-weight: bold; background: transparent;")
        row.addWidget(self.file_label)
        row.addStretch()
        for text, slot in (("OPEN", self.open_file), ("SAVE", self.save_now), ("SAVE AS", self.save_as)):
            row.addWidget(self.make_bar_button(text, slot))
        return bar

    def create_groups_box(self):
        box = self.create_section_box("GROUPS")
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        grid.setRowStretch(1, 1)
        grid.setRowStretch(2, 1)
        self.group_labels, self.solo_buttons, self.mute_buttons = [], [], []
        self.group_font = QFont("Arial")
        self.group_font.setPixelSize(11)
        self.group_font.setBold(True)
        for i in range(NUM_GROUPS):
            lbl = QLabel(str(i + 1))
            lbl.setAlignment(Qt.AlignCenter)
            lbl.setFont(self.group_font)
            lbl.setMinimumWidth(GROUP_NAME_WIDTH)
            solo = GroupButton("S", SOLO_COLOR)
            mute = GroupButton("M", MUTE_COLOR)
            solo.clicked.connect(lambda i=i: self.on_group_clicked(i, "solo"))
            mute.clicked.connect(lambda i=i: self.on_group_clicked(i, "mute"))
            grid.addWidget(lbl, 0, i)
            grid.addWidget(solo, 1, i)
            grid.addWidget(mute, 2, i)
            self.group_labels.append(lbl)
            self.solo_buttons.append(solo)
            self.mute_buttons.append(mute)
        box.layout().addLayout(grid, 1)
        for i in range(NUM_GROUPS):
            self.update_group(i)
        return box

    def create_section_box(self, title, size=13):
        box = QFrame()
        box.setStyleSheet("""
            QFrame {
                border: 1px solid #6B7280;
                border-radius: 6px;
                background-color: rgba(255, 255, 255, 0.02);
            }
        """)
        lay = QVBoxLayout(box)
        lay.setContentsMargins(14, 6, 14, 14)
        lay.setSpacing(8)
        lbl = QLabel(title)
        lbl.setAlignment(Qt.AlignCenter)
        lbl.setStyleSheet(f"border: none; color: #F3F4F6; font-weight: bold; font-size: {size}px; "
                          "letter-spacing: 1px; background: transparent;")
        lay.addWidget(lbl)
        return box

    def paintEvent(self, event):
        """Dark grey metal chassis, same as Triband UI."""
        painter = QPainter(self)
        bg_grad = QLinearGradient(0, 0, 0, self.height())
        bg_grad.setColorAt(0.0, QColor("#26292E"))
        bg_grad.setColorAt(0.5, QColor("#1E2024"))
        bg_grad.setColorAt(1.0, QColor("#17191C"))
        painter.fillRect(self.rect(), bg_grad)


class ScaledWindow(QGraphicsView):
    """The window around the panel. The panel is laid out once, at its original
    size, and drawn scaled, from 60 % up: dragging a corner scales buttons, knob, meters and
    text in the same proportion. The window keeps the panel's shape, and its
    size is remembered for the next start."""
    BACKGROUND = "#17191C"  # around the panel while a corner is being dragged
    MIN_SCALE = 0.6         # smallest size: text is still readable
    MAX_SCALE = 4.0

    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.base = panel.size()
        scene = QGraphicsScene(self)
        self.proxy = scene.addWidget(panel)
        self.setScene(scene)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
        self.setBackgroundBrush(QColor(self.BACKGROUND))
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumSize(self.base * self.MIN_SCALE)
        # Snap back to the panel's shape shortly after a corner is let go
        self._shape_timer = QTimer(self)
        self._shape_timer.setSingleShot(True)
        self._shape_timer.timeout.connect(self.keep_shape)
        panel.host_window = self
        panel.add_shortcuts(self)
        panel.update_title()
        self.resize(self.saved_size())

    def scale(self):
        return min(self.width() / self.base.width(), self.height() / self.base.height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        s = max(self.MIN_SCALE, self.scale())
        self.setTransform(QTransform.fromScale(s, s))
        self.setSceneRect(self.proxy.sceneBoundingRect())
        self._shape_timer.start(250)

    def keep_shape(self):
        if self.isMaximized() or self.isFullScreen():
            return  # the window manager decides; the panel is centred
        s = max(self.MIN_SCALE, self.scale())
        w, h = round(self.base.width() * s), round(self.base.height() * s)
        if abs(w - self.width()) > 1 or abs(h - self.height()) > 1:
            self.resize(w, h)

    def saved_size(self):
        try:
            with open(WINDOW_FILE) as f:
                s = float(json.load(f).get("scale", 1.0))
        except Exception:
            s = 1.0
        s = max(self.MIN_SCALE, min(s, self.MAX_SCALE))
        return self.base * s

    def save_size(self):
        try:
            with open(WINDOW_FILE, "w") as f:
                json.dump({"scale": round(self.scale(), 4)}, f)
        except Exception as e:
            print(f"Could not save the window size: {e}")

    def closeEvent(self, event):
        self.save_size()
        self.panel.shutdown()
        event.accept()


if __name__ == '__main__':
    app = QApplication(sys.argv)
    app.setDesktopFileName("masterbus-ui")
    app.setWindowIcon(QIcon.fromTheme("masterbus-ui"))
    window = ScaledWindow(MainPanel())
    window.show()
    sys.exit(app.exec_())
