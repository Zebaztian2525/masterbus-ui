"""Draw the Masterbus UI icon into icons/masterbus-ui-<size>.png.

A dark rounded tile, in the same style as the Triband UI icon, with a row of
small lit square buttons like the CHAIN slots. Run it again after changing
the drawing; build-deb.sh only copies the finished PNG files.
"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt5.QtWidgets import QApplication
from PyQt5.QtCore import Qt, QRectF
from PyQt5.QtGui import QImage, QPainter, QColor, QPen, QBrush, QLinearGradient, QRadialGradient

SIZES = (48, 64, 128, 256)
LIT = QColor("#C5E88A")


def draw(size):
    img = QImage(size, size, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(size / 256.0, size / 256.0)

    # Dark tile with a light rim, as in the Triband UI icon
    tile = QRectF(8, 8, 240, 240)
    grad = QLinearGradient(0, 8, 0, 248)
    grad.setColorAt(0.0, QColor("#2A2D32"))
    grad.setColorAt(1.0, QColor("#17191C"))
    p.setBrush(QBrush(grad))
    p.setPen(QPen(QColor("#4A4F55"), 4))
    p.drawRoundedRect(tile, 44, 44)

    # A row of four lit square buttons
    n, size_b, gap = 4, 44, 10
    x0 = 128 - (n * size_b + (n - 1) * gap) / 2
    y = 128 - size_b / 2
    for i in range(n):
        well = QRectF(x0 + i * (size_b + gap), y, size_b, size_b)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#0D0E10"))
        p.drawRoundedRect(well, 7, 7)
        face = well.adjusted(5, 5, -5, -5)
        for k, alpha in enumerate((60, 35, 18)):
            glow = QColor(LIT)
            glow.setAlpha(alpha)
            p.setBrush(glow)
            p.drawRoundedRect(face.adjusted(-2 - k, -2 - k, 2 + k, 2 + k), 6, 6)
        g = QRadialGradient(face.center(), face.width() * 0.75)
        g.setColorAt(0.0, LIT.lighter(135))
        g.setColorAt(0.7, LIT)
        g.setColorAt(1.0, LIT.darker(125))
        p.setBrush(QBrush(g))
        p.setPen(QPen(LIT.lighter(150), 1.5))
        p.drawRoundedRect(face, 5, 5)
    p.end()
    return img


if __name__ == "__main__":
    app = QApplication(sys.argv)
    out_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons")
    os.makedirs(out_dir, exist_ok=True)
    for s in SIZES:
        path = os.path.join(out_dir, f"masterbus-ui-{s}.png")
        draw(s).save(path)
        print("Wrote", path)
