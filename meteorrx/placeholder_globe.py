"""Station-centred globe for the empty received-image illustration."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QPainter, QPainterPath,
                           QPen, QPixmap, QRadialGradient)

from . import overlay


def _project(lat: float, lon: float, home_lat: float, home_lon: float,
             cx: float, cy: float, radius: float) -> QPointF | None:
    """Orthographic globe projection; the station is at the centre."""
    phi = math.radians(lat)
    phi0 = math.radians(home_lat)
    delta = math.radians((lon - home_lon + 180.0) % 360.0 - 180.0)
    visible = math.sin(phi0) * math.sin(phi) + math.cos(phi0) * math.cos(phi) * math.cos(delta)
    if visible <= 0:
        return None
    return QPointF(cx + radius * math.cos(phi) * math.sin(delta),
                   cy - radius * (math.cos(phi0) * math.sin(phi)
                                  - math.sin(phi0) * math.cos(phi) * math.cos(delta)))


def _draw_line(p: QPainter, coordinates, home_lat: float, home_lon: float,
               cx: float, cy: float, radius: float) -> None:
    path = QPainterPath()
    previous = None
    for lon, lat in coordinates:
        point = _project(lat, lon, home_lat, home_lon, cx, cy, radius)
        if point is None:
            previous = None
        elif previous is None or (point - previous).manhattanLength() > radius * 0.55:
            path.moveTo(point)
            previous = point
        else:
            path.lineTo(point)
            previous = point
    p.drawPath(path)


def render(base: QPixmap, latitude: float, longitude: float, name: str) -> QPixmap:
    """Return the original illustration with a globe at the configured station."""
    if base.isNull() or not all(map(math.isfinite, (latitude, longitude))):
        return base
    if not (-90.0 <= latitude <= 90.0):
        return base

    art = QPixmap(base)
    painter = QPainter(art)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    scale = base.width() / 836.0
    cx, cy, radius = 244.0 * scale, 296.0 * scale, 142.0 * scale

    # The rendered sphere covers the Australia-specific portion of the photo.
    halo = QRadialGradient(QPointF(cx, cy), radius * 1.12)
    halo.setColorAt(0, QColor(24, 216, 186, 0))
    halo.setColorAt(0.87, QColor(24, 216, 186, 0))
    halo.setColorAt(1, QColor(24, 216, 186, 95))
    painter.setPen(Qt.NoPen)
    painter.setBrush(halo)
    painter.drawEllipse(QPointF(cx, cy), radius * 1.12, radius * 1.12)

    ocean = QRadialGradient(QPointF(cx - radius * 0.30, cy - radius * 0.30), radius * 1.7)
    ocean.setColorAt(0, QColor("#135377"))
    ocean.setColorAt(0.72, QColor("#073047"))
    ocean.setColorAt(1, QColor("#020e1d"))
    painter.setBrush(ocean)
    painter.setPen(QPen(QColor("#61f5d4"), 1.7 * scale))
    painter.drawEllipse(QPointF(cx, cy), radius, radius)

    painter.save()
    clip = QPainterPath()
    clip.addEllipse(QPointF(cx, cy), radius - scale, radius - scale)
    painter.setClipPath(clip)
    painter.setBrush(Qt.NoBrush)
    painter.setPen(QPen(QColor(66, 167, 188, 105), 0.7 * scale))
    for lon in range(-180, 180, 30):
        _draw_line(painter, ((lon, lat) for lat in range(-90, 91, 3)),
                   latitude, longitude, cx, cy, radius)
    for lat in range(-60, 90, 30):
        _draw_line(painter, ((lon, lat) for lon in range(-180, 181, 3)),
                   latitude, longitude, cx, cy, radius)

    painter.setPen(QPen(QColor(139, 216, 193, 220), 1.0 * scale))
    for part in overlay.load_coastline():
        if len(part) < 2:
            continue
        step = max(1, len(part) // 1100)
        _draw_line(painter, part[::step], latitude, longitude, cx, cy, radius)
    painter.restore()

    marker = QColor("#ffdf67")
    painter.setPen(QPen(marker, 2.5 * scale))
    painter.setBrush(Qt.NoBrush)
    painter.drawEllipse(QPointF(cx, cy), 8 * scale, 8 * scale)
    painter.setPen(Qt.NoPen)
    painter.setBrush(marker)
    painter.drawEllipse(QPointF(cx, cy), 2.5 * scale, 2.5 * scale)

    label = (name or "STATION").strip().upper()
    font = QFont("Consolas", max(8, round(12 * scale)), QFont.Bold)
    painter.setFont(font)
    metrics = QFontMetrics(font)
    label = metrics.elidedText(label, Qt.ElideRight, round(146 * scale))
    label_box = QRectF(cx - 79 * scale, cy - 70 * scale, 158 * scale, 29 * scale)
    painter.setPen(QPen(marker, 1 * scale))
    painter.drawLine(QPointF(cx, cy - 10 * scale),
                     QPointF(cx, label_box.bottom()))
    painter.setBrush(QColor("#061f20"))
    painter.drawRoundedRect(label_box, 7 * scale, 7 * scale)
    painter.setPen(marker)
    painter.drawText(label_box, Qt.AlignCenter, label)
    painter.end()
    return art
