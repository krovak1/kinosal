"""Vyrobí data/kinosal.ico a data/kinosal.png ze SVG (spouští se při sestavení)."""
import os
import sys

from PyQt6.QtCore import QBuffer, QIODevice, Qt
from PyQt6.QtGui import QGuiApplication, QImage, QPainter
from PyQt6.QtSvg import QSvgRenderer

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
app = QGuiApplication(sys.argv)
r = QSvgRenderer(os.path.join(root, "data", "kinosal.svg"))


def render(size):
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    r.render(p)
    p.end()
    return img


render(256).save(os.path.join(root, "data", "kinosal.png"))
# ICO s více velikostmi (PNG uvnitř ICO)
sizes = [16, 24, 32, 48, 64, 128, 256]
blobs = []
for s in sizes:
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    render(s).save(buf, "PNG")
    blobs.append(bytes(buf.data()))
import struct  # noqa: E402
header = struct.pack("<HHH", 0, 1, len(sizes))
offset = 6 + 16 * len(sizes)
entries, data = b"", b""
for s, b in zip(sizes, blobs):
    entries += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(b), offset + len(data))
    data += b
with open(os.path.join(root, "data", "kinosal.ico"), "wb") as f:
    f.write(header + entries + data)
print("ikony hotové")
