"""Live world tracker for Meteor-M2-3 and Meteor-M2-4."""
from __future__ import annotations

import math
import os
import time
from datetime import datetime, timedelta, timezone

import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QImage, QImageReader, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import QApplication, QGroupBox, QLabel, QVBoxLayout, QWidget
from sgp4.api import jday

from . import i18n, orbit, overlay


TRACKED = ((57166, "M2-3", QColor("#ffd867")),
           (59051, "M2-4", QColor(91, 204, 255)))
MAP_WIDTH, MAP_HEIGHT = 2560, 1280
EARTH_RADIUS_KM = 6371.0
MAJOR_CITY_POPULATION = 5_000_000
MAX_MAJOR_CITY_LABELS = 15
MAP_LOOKS = {
    "classic": ("#081f2c", "#274e5c", "#4f7580", "#b5d2d7", "#071822", "#ffd867"),
}
IMAGE_STATE_COLOURS = {"receiving": "#2dff41", "none": "#ff3737", "waiting": "#3cc7ff"}
_EARTH_TEXTURE = None


def _earth_globe(radius: float, latitude: float, longitude: float,
                 image_state: str) -> QPixmap | None:
    """Orthographic Earth from the bundled map, centred on the live station/view."""
    global _EARTH_TEXTURE
    if _EARTH_TEXTURE is None:
        path = os.path.join(os.path.dirname(__file__), "data", "earth_underlay.jpg")
        reader = QImageReader(path)
        reader.setScaledSize(QSize(2048, 1024))
        source = reader.read()
        if source.isNull():
            return None
        source = source.convertToFormat(QImage.Format_RGB888)
        rows = np.frombuffer(source.bits(), dtype=np.uint8).reshape(source.height(), source.bytesPerLine())
        _EARTH_TEXTURE = rows[:, :source.width() * 3].reshape(source.height(), source.width(), 3).copy()
    texture = _EARTH_TEXTURE
    size = max(64, min(900, round(2 * radius)))
    x = np.linspace(-1, 1, size, dtype=np.float32)
    xx, yy = np.meshgrid(x, -x)
    distance = np.sqrt(xx * xx + yy * yy)
    inside = distance <= 1
    safe = np.maximum(distance, 1e-6)
    arc = np.arcsin(np.minimum(distance, 1))
    sin_arc, cos_arc = np.sin(arc), np.cos(arc)
    origin = math.radians(latitude)
    lat = np.arcsin(np.clip(cos_arc * math.sin(origin) +
                            yy * sin_arc * math.cos(origin) / safe, -1, 1))
    lon = math.radians(longitude) + np.arctan2(xx * sin_arc,
            safe * math.cos(origin) * cos_arc - yy * math.sin(origin) * sin_arc)
    col = (((np.degrees(lon) + 180) % 360) / 360 * (texture.shape[1] - 1)).astype(np.int32)
    row = np.clip(((90 - np.degrees(lat)) / 180 * (texture.shape[0] - 1)).astype(np.int32),
                  0, texture.shape[0] - 1)
    pixels = np.zeros((size, size, 4), dtype=np.uint8)
    illumination = np.clip(0.85 - 0.30 * xx + 0.22 * yy - 0.22 * distance, 0.32, 1.0)
    earth = texture[row[inside], col[inside]].astype(np.float32)
    luminance = earth @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    brightness = (0.40 + 0.60 * luminance / 255) * illumination[inside]
    colour = np.array({"receiving": (45, 255, 65),
                       "waiting": (60, 199, 255),
                       "none": (255, 55, 55)}[image_state], dtype=np.float32)
    pixels[inside, :3] = np.clip(brightness[:, None] * colour, 0, 255).astype(np.uint8)
    pixels[inside, 3] = 255
    image = QImage(pixels.data, size, size, size * 4, QImage.Format_RGBA8888)
    return QPixmap.fromImage(image.copy())


def position(sat: orbit.Satellite, when: datetime) -> tuple[float, float, float]:
    """WGS84 subpoint latitude/longitude and height in km from the current TLE."""
    jd, fr = jday(when.year, when.month, when.day, when.hour, when.minute,
                  when.second + when.microsecond * 1e-6)
    error, r, _ = sat.sat.sgp4(jd, fr)
    if error:
        raise ValueError(f"SGP4 error {error}")
    theta = orbit._gmst(jd + fr)
    c, s = math.cos(theta), math.sin(theta)
    x, y, z = c * r[0] + s * r[1], -s * r[0] + c * r[1], r[2]
    lon = (math.degrees(math.atan2(y, x)) + 180) % 360 - 180
    p = math.hypot(x, y)
    e2 = orbit.WGS84_F * (2 - orbit.WGS84_F)
    lat = math.atan2(z, p * (1 - e2))
    for _ in range(5):
        n = orbit.WGS84_A / math.sqrt(1 - e2 * math.sin(lat) ** 2)
        lat = math.atan2(z + e2 * n * math.sin(lat), p)
    height = p / math.cos(lat) - n
    return math.degrees(lat), lon, height


def pass_preview(pas: orbit.Pass) -> tuple[list[tuple[float, float]], tuple[float, float, float]]:
    """Ground track from AOS to LOS and subpoint at maximum elevation."""
    steps = max(24, min(90, round(pas.duration_s / 15)))
    track = [position(pas.sat, pas.aos + (pas.los - pas.aos) * (step / steps))[:2]
             for step in range(steps + 1)]
    return track, position(pas.sat, pas.tca)


def footprint_boundary(lat_deg: float, lon_deg: float, height_km: float,
                       samples: int = 144) -> list[tuple[float, float]]:
    """Ground points where a satellite is on the geometric 0-degree horizon."""
    if not math.isfinite(height_km) or height_km <= 0:
        return []
    radius = math.acos(EARTH_RADIUS_KM / (EARTH_RADIUS_KM + height_km))
    lat0, lon0 = math.radians(lat_deg), math.radians(lon_deg)
    result = []
    for step in range(samples):
        bearing = 2 * math.pi * step / samples
        lat = math.asin(max(-1.0, min(1.0,
            math.sin(lat0) * math.cos(radius) +
            math.cos(lat0) * math.sin(radius) * math.cos(bearing))))
        lon = lon0 + math.atan2(math.sin(bearing) * math.sin(radius) * math.cos(lat0),
                                 math.cos(radius) - math.sin(lat0) * math.sin(lat))
        result.append((math.degrees(lat), math.degrees(lon)))
    return result


class TrackerMap(QWidget):
    def __init__(self, station: tuple[float, float], station_name: str = "HOME",
                 text_scale: float = 1.3, parent=None):
        super().__init__(parent)
        self.station = station
        self.station_name = station_name
        self.text_scale = text_scale
        self.positions: dict[int, tuple[float, float]] = {}
        self.heights: dict[int, float] = {}
        self.above_horizon: dict[int, bool] = {}
        self.active_sat_norad: int | None = None
        self.tracks: dict[int, tuple[list[tuple[float, float]], list[tuple[float, float]]]] = {}
        self.preview_track: list[tuple[float, float]] = []
        self.preview_peak: tuple[float, float, float] | None = None
        self.preview_colour = QColor(255, 216, 103)
        self.theme = "classic"
        self.image_state = "waiting"
        policy = self.sizePolicy()
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self._world_pixmap = None
        self._globe_pixmap = None
        self._globe_key = None
        self.zoom = 1.0
        self.pan_x = 0.0
        self.pan_y = 0.0
        self._drag_last = None
        try:
            self.major_cities = sorted(
                (city for city in overlay.load_cities() if city[4] >= MAJOR_CITY_POPULATION),
                key=lambda city: city[4], reverse=True)
        except (OSError, ValueError):
            self.major_cities = []
        self.setCursor(Qt.OpenHandCursor)

    def set_theme(self, preset: str):
        self.theme = "classic"
        self._world_pixmap = None
        self._globe_key = None
        self.setToolTip("Flat world map centred on home · Drag to pan · Wheel to zoom · "
                        "Double-click: home\nM2-3 yellow / M2-4 blue out of range; "
                        "red in range without packets; green receiving packets")
        self.update()

    def set_image_state(self, state: str, active_sat_norad: int | None = None):
        if self.image_state == state and self.active_sat_norad == active_sat_norad:
            return
        self.image_state = state
        self.active_sat_norad = active_sat_norad
        self._globe_key = None
        self.update()

    def range_ring_colour(self, norad: int) -> QColor:
        state = (self.image_state if norad == self.active_sat_norad else
                 "none" if self.above_horizon.get(norad, False) else "waiting")
        if state == "waiting" and norad == 57166:
            return QColor("#ffd867")  # M2-3 is yellow when out of range.
        return QColor(IMAGE_STATE_COLOURS[state])

    def heightForWidth(self, width: int) -> int:
        return max(130, width // 2)

    def sizeHint(self) -> QSize:
        return QSize(580, 290)

    def minimumSizeHint(self) -> QSize:
        return QSize(260, 130)

    def _text_size(self, base: int) -> int:
        return max(6, round(base * self.text_scale / 1.3))

    def _point(self, lat: float, lon: float, rect: QRectF) -> QPointF:
        """Flat world map with home longitude at the horizontal centre."""
        delta_lon = (lon - self.station[1] + 180) % 360 - 180
        return QPointF(rect.center().x() + delta_lon / 360 * rect.width(),
                       rect.top() + (90 - lat) / 180 * rect.height())

    def _map_rect(self) -> QRectF:
        width = max(1, min(self.width() - 12, 2 * (self.height() - 12)))
        height = width / 2
        return QRectF((self.width() - width) / 2, (self.height() - height) / 2,
                      width, height)

    def _draw_background(self) -> QPixmap:
        rect = QRectF(0, 0, MAP_WIDTH, MAP_HEIGHT)
        pix = QPixmap(MAP_WIDTH, MAP_HEIGHT)
        water, grid, coast, _city, _outside, _station = MAP_LOOKS[self.theme]
        pix.fill(QColor(water))
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(grid), 2))
        p.setBrush(Qt.NoBrush)
        for fraction in range(1, 6):
            y = rect.top() + fraction * rect.height() / 6
            p.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
        for fraction in range(1, 12):
            x = rect.left() + fraction * rect.width() / 12
            p.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
        p.setPen(QPen(QColor(coast), 2.5))
        try:
            for part in overlay.load_coastline():
                previous = None
                for lon, lat in part:
                    if not math.isfinite(lon) or not math.isfinite(lat):
                        previous = None
                        continue
                    here = self._point(float(lat), float(lon), rect)
                    # Do not join coastlines across the map's wrapped edge.
                    if previous is not None and abs(here.x() - previous.x()) < rect.width() * 0.4:
                        p.drawLine(previous, here)
                    previous = here
        except (OSError, ValueError):
            pass  # the tracker still works if the optional coastline file is absent
        p.end()
        return pix

    def _view_point(self, point: QPointF, rect: QRectF, copy: int = 0) -> QPointF:
        center = rect.center()
        return QPointF(center.x() + self.pan_x +
                       (point.x() - center.x() + copy * rect.width()) * self.zoom,
                       center.y() + self.pan_y + (point.y() - center.y()) * self.zoom)

    def _clamp_pan(self, rect: QRectF):
        if self.theme != "classic":
            return
        world_width = self.zoom * rect.width()
        self.pan_x = (self.pan_x + world_width / 2) % world_width - world_width / 2
        limit_y = (self.zoom - 1) * rect.height() / 2
        self.pan_y = max(-limit_y, min(limit_y, self.pan_y))

    def _draw_track(self, p: QPainter, positions: list[tuple[float, float]], rect: QRectF,
                    copy: int):
        previous = None
        for lat, lon in positions:
            base = self._point(lat, lon, rect)
            if previous is not None and abs(base.x() - previous.x()) < rect.width() * 0.4:
                p.drawLine(self._view_point(previous, rect, copy),
                           self._view_point(base, rect, copy))
            previous = base

    def _draw_footprint(self, p: QPainter, lat: float, lon: float, height_km: float,
                        rect: QRectF, copy: int):
        boundary = footprint_boundary(lat, lon, height_km)
        if not boundary:
            return
        points = []
        previous = None
        for edge_lat, edge_lon in boundary:
            # Unwrap longitude so the outline cannot cut across the date line.
            delta = (edge_lon - self.station[1] + 180) % 360 - 180
            if previous is not None:
                while delta - previous > 180:
                    delta -= 360
                while delta - previous < -180:
                    delta += 360
            previous = delta
            points.append(QPointF(rect.center().x() + delta / 360 * rect.width(),
                                  rect.top() + (90 - edge_lat) / 180 * rect.height()))
        path = QPainterPath(self._view_point(points[0], rect, copy))
        for point in points[1:]:
            path.lineTo(self._view_point(point, rect, copy))
        angle_deg = math.degrees(math.acos(EARTH_RADIUS_KM / (EARTH_RADIUS_KM + height_km)))
        if lat + angle_deg >= 90 or lat - angle_deg <= -90:
            # A polar footprint includes the pole; close along the map edge.
            edge_y = rect.top() if lat > 0 else rect.bottom()
            for x in (points[-1].x(), points[0].x()):
                path.lineTo(self._view_point(QPointF(x, edge_y), rect, copy))
        path.closeSubpath()
        p.drawPath(path)

    def _draw_major_cities(self, p: QPainter, rect: QRectF):
        """Label only large cities, keeping labels apart at every zoom level."""
        p.setFont(QFont("Consolas", self._text_size(8)))
        metrics = p.fontMetrics()
        occupied = []
        home = self._view_point(self._point(*self.station, rect), rect)
        occupied.append(QRectF(home.x() - 8, home.y() - metrics.height(),
                               metrics.horizontalAdvance(self.station_name) + 16,
                               metrics.height() * 2))
        drawn = set()
        home_lat, home_lon = self.station
        closest = sorted(self.major_cities, key=lambda city:
                         (city[1] - home_lat) ** 2 +
                         (math.cos(math.radians(home_lat)) *
                          ((city[2] - home_lon + 180) % 360 - 180)) ** 2)[:3]
        ordered = closest + [city for city in self.major_cities if city not in closest]
        for name, lat, lon, _, _population in ordered:
            if len(drawn) >= MAX_MAJOR_CITY_LABELS:
                break
            base = self._point(lat, lon, rect)
            for copy in (-1, 0, 1):
                point = self._view_point(base, rect, copy)
                if name in drawn or not rect.contains(point):
                    continue
                width = metrics.horizontalAdvance(name) + 4
                left = point.x() + 5 if point.x() + width + 5 < rect.right() else point.x() - width - 5
                label = QRectF(left, point.y() - metrics.height() / 2, width, metrics.height())
                if not rect.contains(label) or any(label.adjusted(-4, -3, 4, 3).intersects(box)
                                                   for box in occupied):
                    continue
                city = QColor(MAP_LOOKS[self.theme][3])
                p.setPen(city)
                p.setBrush(city)
                p.drawEllipse(point, 1.5, 1.5)
                p.drawText(label, Qt.AlignLeft | Qt.AlignVCenter, name)
                occupied.append(label.adjusted(-4, -3, 4, 3))
                drawn.add(name)

    def paintEvent(self, _event):
        if self.theme != "classic":
            self._paint_globe()
            return
        rect = self._map_rect()
        water, grid, coast, city, outside, station_colour = MAP_LOOKS[self.theme]
        if self._world_pixmap is None:
            self._world_pixmap = self._draw_background()
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(outside))
        p.setClipRect(rect)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        for copy in (-1, 0, 1):
            top_left = self._view_point(QPointF(rect.left(), rect.top()), rect, copy)
            target = QRectF(top_left.x(), top_left.y(),
                            rect.width() * self.zoom, rect.height() * self.zoom)
            if target.intersects(rect):
                p.drawPixmap(target, self._world_pixmap, QRectF(self._world_pixmap.rect()))
        self._draw_major_cities(p, rect)
        p.setFont(QFont("Consolas", self._text_size(8), QFont.Bold))
        for norad, name, colour in TRACKED:
            if norad in self.positions and norad in self.heights:
                fill = self.range_ring_colour(norad)
                fill.setAlpha(26)
                edge = self.range_ring_colour(norad)
                edge.setAlpha(235)
                p.setBrush(fill)
                p.setPen(QPen(edge, 2.2))
                lat, lon = self.positions[norad]
                for copy in (-1, 0, 1):
                    self._draw_footprint(p, lat, lon, self.heights[norad], rect, copy)
                p.setBrush(Qt.NoBrush)
            if norad in self.tracks:
                past, future = self.tracks[norad]
                faded = QColor(colour)
                faded.setAlpha(90)
                p.setPen(QPen(faded, 1.6))
                for copy in (-1, 0, 1):
                    self._draw_track(p, past, rect, copy)
                bright = QColor(colour)
                bright.setAlpha(245)
                p.setPen(QPen(bright, 2))
                for copy in (-1, 0, 1):
                    self._draw_track(p, future, rect, copy)
            if norad not in self.positions:
                continue
            base = self._point(*self.positions[norad], rect)
            for copy in (-1, 0, 1):
                point = self._view_point(base, rect, copy)
                if not rect.contains(point):
                    continue
                p.setPen(QPen(colour, 2))
                p.setBrush(QColor(water))
                p.drawEllipse(point, 5, 5)
                p.setPen(colour)
                label_width = p.fontMetrics().horizontalAdvance(name)
                label_x = point.x() + 7 if point.x() < rect.center().x() else point.x() - label_width - 7
                label_y = point.y() - 7 if point.y() > rect.center().y() else point.y() + 13
                label_x = max(rect.left() + 2, min(label_x, rect.right() - label_width - 2))
                label_y = max(rect.top() + 11, min(label_y, rect.bottom() - 2))
                p.drawText(QPointF(label_x, label_y), name)
        if self.preview_track:
            p.setPen(QPen(self.preview_colour, 3))
            p.setBrush(Qt.NoBrush)
            for copy in (-1, 0, 1):
                self._draw_track(p, self.preview_track, rect, copy)
        if self.preview_peak is not None:
            lat, lon, _height = self.preview_peak
            for copy in (-1, 0, 1):
                peak = self._view_point(self._point(lat, lon, rect), rect, copy)
                if rect.contains(peak):
                    p.setPen(QPen(self.preview_colour, 2))
                    p.setBrush(self.preview_colour)
                    p.drawEllipse(peak, 7, 7)
        p.setFont(QFont("Consolas", self._text_size(7)))
        station_base = self._point(*self.station, rect)
        for copy in (-1, 0, 1):
            station = self._view_point(station_base, rect, copy)
            if rect.contains(station):
                p.setPen(QPen(QColor(station_colour), 1.5))
                p.setBrush(QColor(station_colour))
                p.drawEllipse(station, 4, 4)
                p.setPen(QColor(station_colour))
                p.drawText(QPointF(station.x() + 6, station.y() - 5), self.station_name)
        p.setClipping(False)
        p.setPen(QPen(QColor(grid), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRect(rect)
        p.setPen(QColor(city))
        p.setFont(QFont("Consolas", self._text_size(8)))
        p.drawText(QPointF(rect.left() + 8, rect.top() + 17), f"{self.zoom:.1f}×")
        p.end()

    def _globe_geometry(self):
        rect = QRectF(self.rect()).adjusted(6, 6, -6, -6)
        center = rect.center()
        radius = min(rect.width() * 0.43, rect.height() * 0.43) * self.zoom
        latitude = max(-75.0, min(75.0, self.station[0] + math.degrees(self.pan_y / max(radius, 1))))
        longitude = (self.station[1] - math.degrees(self.pan_x / max(radius, 1)) + 180) % 360 - 180
        return rect, center, radius, latitude, longitude

    @staticmethod
    def _globe_point(lat: float, lon: float, center: QPointF, radius: float,
                     lat0: float, lon0: float) -> QPointF | None:
        latitude, longitude = math.radians(lat), math.radians(lon - lon0)
        origin = math.radians(lat0)
        visible = (math.sin(origin) * math.sin(latitude) +
                   math.cos(origin) * math.cos(latitude) * math.cos(longitude))
        if visible < 0:
            return None
        x = math.cos(latitude) * math.sin(longitude)
        y = math.cos(origin) * math.sin(latitude) - math.sin(origin) * math.cos(latitude) * math.cos(longitude)
        return QPointF(center.x() + radius * x, center.y() - radius * y)

    def _globe_line(self, p: QPainter, points, center, radius, lat0, lon0):
        previous = None
        for lat, lon in points:
            point = self._globe_point(lat, lon, center, radius, lat0, lon0)
            if point is not None and previous is not None and (point - previous).manhattanLength() < radius * 0.25:
                p.drawLine(previous, point)
            previous = point

    def _draw_globe_background(self, rect, center, radius, lat0, lon0):
        water, grid, coast, city, outside, station_colour = MAP_LOOKS[self.theme]
        pix = QPixmap(self.size())
        pix.fill(QColor(outside))
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(grid), 1))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(center, radius + 9, radius + 9)
        p.drawEllipse(center, radius + 17, radius + 17)
        sphere = QPainterPath()
        sphere.addEllipse(center, radius, radius)
        if self.theme == "orbital_2050":
            earth = _earth_globe(radius, lat0, lon0, self.image_state)
            if earth is not None:
                target = QRectF(center.x() - radius, center.y() - radius, radius * 2, radius * 2)
                p.drawPixmap(target, earth, QRectF(earth.rect()))
            else:
                p.fillPath(sphere, QColor(water))
        else:
            gradient = QRadialGradient(center.x() - radius * 0.35, center.y() - radius * 0.35,
                                       radius * 1.7, center.x() - radius * 0.35, center.y() - radius * 0.35)
            gradient.setColorAt(0, QColor(water).lighter(160))
            gradient.setColorAt(0.65, QColor(water))
            gradient.setColorAt(1, QColor(outside))
            p.fillPath(sphere, gradient)
        p.save()
        p.setClipPath(sphere)
        p.setPen(QPen(QColor(grid), 1))
        for lat in range(-60, 90, 30):
            self._globe_line(p, ((lat, lon) for lon in range(-180, 181, 3)), center, radius, lat0, lon0)
        for lon in range(-180, 180, 30):
            self._globe_line(p, ((lat, lon) for lat in range(-90, 91, 3)), center, radius, lat0, lon0)
        p.setPen(QPen(QColor(coast), 1.25))
        try:
            for part in overlay.load_coastline():
                if len(part) < 2:
                    continue
                self._globe_line(p, ((float(lon_lat[1]), float(lon_lat[0]))
                                     for lon_lat in part[::3]), center, radius, lat0, lon0)
        except (OSError, ValueError):
            pass
        p.restore()
        state_colour = {"receiving": "#2dff41", "waiting": "#3cc7ff",
                        "none": "#ff3737"}[self.image_state]
        p.setPen(QPen(QColor(state_colour), 2))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(center, radius, radius)
        p.setPen(QColor(city))
        p.setFont(QFont("Consolas", self._text_size(8), QFont.Bold))
        p.drawText(QPointF(rect.left() + 12, rect.top() + 20), "ORBITAL VIEW  /  EARTH")
        if self.theme == "orbital_2050":
            p.setPen(QColor(state_colour))
            status = {"receiving": "IMAGE RECEIVING", "waiting": "SATELLITES BELOW HORIZON",
                      "none": "NO IMAGE PACKETS"}[self.image_state]
            p.drawText(rect.adjusted(0, 0, -12, 0), Qt.AlignTop | Qt.AlignRight, status)
            p.setPen(QColor(city))
        p.setFont(QFont("Consolas", self._text_size(7)))
        p.drawText(QPointF(rect.left() + 12, rect.bottom() - 10), f"{lat0:+.1f}°  {lon0:+.1f}°")
        if self.theme == "neon_circuit":
            p.setPen(QPen(QColor(station_colour), 2))
            for x, direction in ((rect.left(), 1), (rect.right(), -1)):
                for y, vertical in ((rect.top(), 1), (rect.bottom(), -1)):
                    p.drawLine(QPointF(x, y), QPointF(x + 18 * direction, y))
                    p.drawLine(QPointF(x, y), QPointF(x, y + 18 * vertical))
        elif self.theme in ("ion_violet", "orbital_2050"):
            p.setPen(QPen(QColor(station_colour), 1, Qt.DashLine))
            p.drawEllipse(center, radius + 28, radius * 0.46)
        else:
            p.setPen(QPen(QColor(station_colour), 2))
            for index in range(20):
                x = rect.left() + 10 + index * (rect.width() - 20) / 20
                p.drawLine(QPointF(x, rect.bottom() - 3), QPointF(x, rect.bottom() - (10 if index % 5 == 0 else 6)))
        p.end()
        return pix

    def _paint_globe(self):
        rect, center, radius, lat0, lon0 = self._globe_geometry()
        key = (self.size().width(), self.size().height(), self.theme, self.image_state,
               round(radius, 2), round(lat0, 2), round(lon0, 2))
        if key != self._globe_key:
            self._globe_pixmap = self._draw_globe_background(rect, center, radius, lat0, lon0)
            self._globe_key = key
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.drawPixmap(0, 0, self._globe_pixmap)
        for norad, name, colour in TRACKED:
            if norad in self.positions and norad in self.heights:
                lat, lon = self.positions[norad]
                footprint = footprint_boundary(lat, lon, self.heights[norad])
                edge = QColor(colour)
                edge.setAlpha(140)
                p.setPen(QPen(edge, 1.2, Qt.DashLine))
                self._globe_line(p, footprint + footprint[:1], center, radius, lat0, lon0)
            if norad in self.tracks:
                past, future = self.tracks[norad]
                faded = QColor(colour)
                faded.setAlpha(90)
                p.setPen(QPen(faded, 1.5))
                self._globe_line(p, past, center, radius, lat0, lon0)
                p.setPen(QPen(colour, 2.2))
                self._globe_line(p, future, center, radius, lat0, lon0)
            if norad in self.positions:
                point = self._globe_point(*self.positions[norad], center, radius, lat0, lon0)
                if point is not None:
                    p.setPen(QPen(colour, 2))
                    p.setBrush(QColor(colour))
                    p.drawEllipse(point, 4.5, 4.5)
                    p.setFont(QFont("Consolas", self._text_size(8), QFont.Bold))
                    p.drawText(point + QPointF(8, -7), name)
        if self.preview_track:
            p.setPen(QPen(self.preview_colour, 2.5))
            self._globe_line(p, self.preview_track, center, radius, lat0, lon0)
        station = self._globe_point(*self.station, center, radius, lat0, lon0)
        if station is not None:
            p.setPen(QPen(QColor(MAP_LOOKS[self.theme][5]), 2))
            p.setBrush(QColor(MAP_LOOKS[self.theme][5]))
            p.drawEllipse(station, 4, 4)
            p.setFont(QFont("Consolas", self._text_size(7), QFont.Bold))
            p.drawText(station + QPointF(8, 14), self.station_name)
        p.end()

    def wheelEvent(self, event):
        rect = QRectF(self.rect()) if self.theme != "classic" else self._map_rect()
        if not rect.contains(event.position()):
            event.ignore()
            return
        old_zoom = self.zoom
        wheel_steps = event.angleDelta().y() / 120
        if not wheel_steps:
            wheel_steps = event.pixelDelta().y() / 120
        self.zoom = max(1.0, min(5.0, old_zoom * 1.25 ** wheel_steps))
        cursor = event.position()
        center = rect.center()
        ratio = self.zoom / old_zoom
        self.pan_x = cursor.x() - center.x() - (cursor.x() - center.x() - self.pan_x) * ratio
        self.pan_y = cursor.y() - center.y() - (cursor.y() - center.y() - self.pan_y) * ratio
        self._clamp_pan(rect)
        self.update()
        event.accept()

    def mousePressEvent(self, event):
        hit = QRectF(self.rect()) if self.theme != "classic" else self._map_rect()
        if event.button() == Qt.LeftButton and hit.contains(event.position()):
            self._drag_last = event.position()
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag_last is not None:
            delta = event.position() - self._drag_last
            self.pan_x += delta.x()
            self.pan_y += delta.y()
            self._drag_last = event.position()
            self._clamp_pan(self._map_rect())
            self.update()
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self._drag_last is not None:
            self._drag_last = None
            self.setCursor(Qt.OpenHandCursor)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        hit = QRectF(self.rect()) if self.theme != "classic" else self._map_rect()
        if event.button() == Qt.LeftButton and hit.contains(event.position()):
            self.zoom = 1.0
            self.pan_x = self.pan_y = 0.0
            self.update()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class SatelliteTracker(QGroupBox):
    """Refreshes SGP4 positions once a second and TLEs in a worker thread."""

    def __init__(self, cfg, parent=None):
        texts = i18n.texts(cfg.get("gui", "language", "en"), "gui")
        super().__init__(texts["tracker_title"], parent)
        self.t = texts
        self.cfg = cfg
        self.sats = {}
        self.satellites_above_horizon = False
        self._horizon_history: dict[int, bool] = {}
        self._replay_sat: orbit.Satellite | None = None
        self._replay_observer: orbit.Observer | None = None
        self._replay_time: datetime | None = None
        self._replay_fraction = 0.0
        self._replay_track_time: datetime | None = None
        self.next_cache_check = 0.0
        self._cache_mtime = None
        self.next_track = 0.0
        self.cache_path = os.path.join(cfg.data_dir, "tle.txt")
        self.legacy_cache_path = os.path.join(cfg.data_dir, "tracker_tle.txt")
        self.observer = orbit.Observer(cfg.getf("station", "latitude", 35.88),
                                       cfg.getf("station", "longitude", 14.45),
                                       cfg.getf("station", "altitude_m", 50))
        self.setMinimumWidth(275)
        self.setMaximumWidth(620)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(7, 12, 7, 7)
        layout.setSpacing(4)
        legend = QLabel("<span style='color:#ffd867'>● M2-3</span>  ·  "
                        "<span style='color:#5bccff'>● M2-4</span>  ·  "
                        "<span style='color:#8faab3'>Dim: past · Bright: next 45 min</span>")
        legend.setStyleSheet("font-size:10px")
        layout.addWidget(legend)
        hint = QLabel("Rings: yellow M2-3 / blue M2-4 out of range · red in range · green receiving")
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#829ca6;font-size:10px")
        self.hint = hint
        layout.addWidget(hint)
        # Tracker labels stay at their normal size; the INI scale is for received imagery.
        self.map = TrackerMap((self.observer.lat, self.observer.lon),
                              cfg.get("station", "callsign", "").strip() or "HOME")
        self.map.setToolTip(f"{self.observer.lat:.4f}°, {self.observer.lon:.4f}°\n"
                            "Flat world map centred on home longitude\n"
                            "City labels: population 5 million or more\n"
                            "Range rings: M2-3 yellow and M2-4 blue out of range; red without packets; green receiving packets\n"
                            "Dim: previous 45 minutes · Bright: next 45 minutes\n"
                            "Wheel to zoom · Drag to pan · Double-click to return home")
        layout.addWidget(self.map, 1)
        home_detail = QLabel(f"Home  {self.observer.lat:+.4f}°, "
                             f"{self.observer.lon:+.4f}°  "
                             f"{self.observer.alt:.0f} m")
        home_detail.setStyleSheet("color:#e1bf67;font:9pt Consolas")
        layout.addWidget(home_detail)
        self.labels = {}
        for norad, name, colour in TRACKED:
            label = QLabel(f"{name}  ·  {self.t['tracker_wait']}")
            label.setStyleSheet(f"color:{colour.name()};font:9pt Consolas")
            layout.addWidget(label)
            self.labels[norad] = label
        self.note = QLabel(self.t["tracker_home_time"])
        self.note.setStyleSheet("color:#9fb3a8;font-size:10px")
        self.note.setToolTip(self.t["tracker_source"])
        layout.addWidget(self.note)
        self.preview_label = QLabel(self.t["tracker_no_pass"])
        self.preview_label.setObjectName("trackerNextPass")
        self.preview_label.setWordWrap(True)
        layout.addWidget(self.preview_label)
        self._style_preview_label()
        self._preview_key = None
        self._load_cache()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(1000)
        self._tick()

    def set_theme(self, preset: str):
        self.map.set_theme(preset)
        layout = self.layout()
        layout.removeWidget(self.preview_label)
        layout.insertWidget(1 if self.map.theme == "orbital_2050" else layout.count(),
                            self.preview_label)
        self._style_preview_label()
        if self.map.theme == "classic":
            self.hint.setText("Rings: yellow M2-3 / blue M2-4 out of range · red in range · green receiving")
        else:
            self.hint.setText("Dashed: satellite receiving horizon · Drag to rotate globe · Wheel to zoom · Double-click: home")

    def _style_preview_label(self):
        colour = self.map.preview_colour.name()
        if self.map.theme == "orbital_2050":
            self.preview_label.setStyleSheet(
                f"color:{colour};font:700 10pt Consolas;"
                f"background:#102b3b;border-left:3px solid {colour};padding:5px 8px")
        else:
            self.preview_label.setStyleSheet(f"color:{colour};font:9pt Consolas")

    def _alert_new_arrivals(self, above_horizon_by_sat: dict[int, bool]):
        arrived = any(above and self._horizon_history.get(norad) is False
                      for norad, above in above_horizon_by_sat.items())
        self._horizon_history.update(above_horizon_by_sat)
        if arrived:
            self._play_arrival_alert()

    def _play_arrival_alert(self):
        sound = os.path.join(os.path.dirname(__file__), "data", "pass_alert.wav")
        if os.name == "nt" and os.path.isfile(sound):
            try:
                import winsound
                winsound.PlaySound(sound, winsound.SND_FILENAME | winsound.SND_ASYNC |
                                   winsound.SND_NODEFAULT)
                return
            except (OSError, RuntimeError):
                pass
        QApplication.beep()

    def set_replay(self, sat: orbit.Satellite | None = None,
                   observer: orbit.Observer | None = None,
                   when: datetime | None = None, fraction: float = 0.0):
        """Show the recorded orbit and clock while IQ samples are being decoded."""
        if sat is None or when is None:
            if self._replay_sat is None:
                return
            self._replay_sat = self._replay_observer = self._replay_time = None
            self._replay_track_time = None
            self.map.station = (self.observer.lat, self.observer.lon)
            self.map.station_name = self.cfg.get("station", "callsign", "").strip() or "HOME"
            self.map._world_pixmap = None
            self.map._globe_key = None
            self.map.positions = {}
            self.map.heights = {}
            self.map.tracks = {}
            self.map.above_horizon = {}
            self.map.preview_track = []
            self.map.preview_peak = None
            self._horizon_history.clear()
            self._preview_key = None
            self.preview_label.setText(self.t["tracker_no_pass"])
            self._tick()
            return
        entering = self._replay_sat is None
        self._replay_sat = sat
        self._replay_observer = observer or self.observer
        self._replay_time = when
        self._replay_fraction = fraction
        if entering:
            self._replay_track_time = None
            self.map.station = (self._replay_observer.lat, self._replay_observer.lon)
            self.map.station_name = "RECORDED HOME"
            self.map._world_pixmap = None
            self.map._globe_key = None
            self.map.preview_track = []
            self.map.preview_peak = None
            self._play_arrival_alert()
        self._render_replay()

    def _render_replay(self):
        sat, when, observer = self._replay_sat, self._replay_time, self._replay_observer
        if sat is None or when is None or observer is None:
            return
        self.map.positions = {}
        self.map.heights = {}
        self.map.above_horizon = {}
        self.satellites_above_horizon = False
        for norad, name, _colour in TRACKED:
            self.labels[norad].setText(f"{name}  ·  IQ REPLAY" if norad == sat.norad
                                       else f"{name}  ·  live view paused")
        if sat.sat is not None and sat.norad in self.labels:
            try:
                lat, lon, height = position(sat, when)
                az, el, _rng, _rr, _lat = observer.look(sat, when)
                self.map.positions[sat.norad] = (lat, lon)
                self.map.heights[sat.norad] = height
                self.map.above_horizon[sat.norad] = el >= 0
                self.satellites_above_horizon = el >= 0
                self.labels[sat.norad].setText(
                    f"{sat.name}  REPLAY · Az {az:03.0f}°  El {el:+.0f}°")
                if (self._replay_track_time is None or
                        abs((when - self._replay_track_time).total_seconds()) >= 15):
                    past = [position(sat, when + timedelta(minutes=n))[:2]
                            for n in range(-45, 1)]
                    future = [position(sat, when + timedelta(minutes=n))[:2]
                              for n in range(0, 46)]
                    self.map.tracks = {sat.norad: (past, future)}
                    self._replay_track_time = when
            except (ValueError, TypeError, OverflowError):
                self.map.tracks = {}
        else:
            self.map.tracks = {}
            if sat.norad in self.labels:
                self.labels[sat.norad].setText(f"{sat.name}  ·  orbit unavailable in IQ file")
        self.preview_label.setText(f"IQ REPLAY · {sat.name} · {self._replay_fraction:.0%}")
        self.note.setText(f"RECORDED PASS · {when.astimezone():%d/%m/%Y %H:%M:%S %Z}")
        self.map.update()

    def show_pass(self, pas: orbit.Pass | None, *, selected: bool = False):
        if self._replay_sat is not None:
            return
        key = ((pas.sat.norad, pas.aos, pas.tca, pas.los, selected)
               if pas is not None else None)
        if key == self._preview_key:
            return
        self._preview_key = key
        self.map.preview_track = []
        self.map.preview_peak = None
        self.map.preview_colour = next(
            (QColor(colour) for norad, _name, colour in TRACKED
             if pas is not None and norad == pas.sat.norad),
            QColor(255, 216, 103))
        self._style_preview_label()
        if pas is None:
            self.preview_label.setText(self.t["tracker_no_pass"])
        else:
            try:
                self.map.preview_track, self.map.preview_peak = pass_preview(pas)
            except (ValueError, TypeError, OverflowError):
                pass
            template = self.t["tracker_pass_selected" if selected else "tracker_pass_next"]
            self.preview_label.setText(template.format(
                sat=pas.sat.name, time=pas.tca.astimezone().strftime("%a %H:%M"),
                elevation=pas.max_el))
        self.map.update()

    def _load_cache(self):
        cache = orbit.read_tle_file(self.cache_path)
        for norad, tle in orbit.read_tle_file(self.legacy_cache_path).items():
            if norad not in cache or orbit.tle_age_days(tle[0]) < orbit.tle_age_days(cache[norad][0]):
                cache[norad] = tle
        self._accept_cache(cache)
        try:
            self._cache_mtime = os.path.getmtime(self.cache_path)
        except OSError:
            self._cache_mtime = None

    def _accept_cache(self, cache: dict[int, tuple[str, str]]):
        for norad, name, _ in TRACKED:
            tle = cache.get(norad)
            current = self.sats.get(norad)
            if tle is None or (current is not None and current.tle == tle):
                continue
            if current is not None and orbit.tle_age_days(tle[0]) > orbit.tle_age_days(current.tle[0]):
                continue
            sat = orbit.Satellite(name, norad, [])
            try:
                sat.load(*tle)
                self.sats[norad] = sat
                self.next_track = 0.0
            except (ValueError, TypeError):
                pass

    def _reload_cache_if_changed(self):
        if time.monotonic() < self.next_cache_check:
            return
        self.next_cache_check = time.monotonic() + 10
        try:
            mtime = os.path.getmtime(self.cache_path)
        except OSError:
            return
        if mtime != self._cache_mtime:
            self._cache_mtime = mtime
            self._accept_cache(orbit.read_tle_file(self.cache_path))

    def _tick(self):
        self._reload_cache_if_changed()

        if self._replay_sat is not None:
            self._render_replay()
            return

        now = datetime.now(timezone.utc)
        if time.monotonic() >= self.next_track:
            tracks = {}
            for norad, _name, _colour in TRACKED:
                sat = self.sats.get(norad)
                if sat is None:
                    continue
                try:
                    past = [position(sat, now + timedelta(minutes=n))[:2]
                            for n in range(-45, 1)]
                    future = [position(sat, now + timedelta(minutes=n))[:2]
                              for n in range(0, 46)]
                    tracks[norad] = (past, future)
                except (ValueError, TypeError, OverflowError):
                    pass
            self.map.tracks = tracks
            self.next_track = time.monotonic() + 30
        positions = {}
        heights = {}
        above_horizon = False
        above_horizon_by_sat = {}
        for norad, name, _ in TRACKED:
            sat = self.sats.get(norad)
            if sat is None:
                self.labels[norad].setText(f"{name}  ·  {self.t['tracker_wait']}")
                continue
            try:
                lat, lon, height = position(sat, now)
                az, el, _rng, _rr, _lat = self.observer.look(sat, now)
                if el >= 0:
                    above_horizon = True
                above_horizon_by_sat[norad] = el >= 0
                positions[norad] = (lat, lon)
                heights[norad] = height
                age = orbit.tle_age_days(sat.tle[0])
                stale = f"  ⚠ {self.t['tracker_stale']}" if age > 7 else ""
                visible = self.t["tracker_above"] if el >= 0 else self.t["tracker_below"]
                self.labels[norad].setText(f"{name}  Az {az:03.0f}°  El {el:+.0f}° · {visible}{stale}")
                self.labels[norad].setToolTip(f"{name} (NORAD {norad})\n"
                                                 f"{self.t['tracker_subpoint']} {lat:.2f}°, {lon:.2f}°\n"
                                                 f"{self.t['tracker_age']} {age:.1f} d")
            except (ValueError, TypeError, OverflowError):
                self.labels[norad].setText(f"{name}  ·  {self.t['tracker_unavailable']}")
        self.map.positions = positions
        self.map.heights = heights
        self.map.above_horizon = above_horizon_by_sat
        self.satellites_above_horizon = above_horizon
        self._alert_new_arrivals(above_horizon_by_sat)
        self.map.update()
        local = now.astimezone()
        offset = local.strftime("%z")
        zone = f"UTC{offset[:3]}:{offset[3:]}" if offset else local.tzname() or "local"
        self.note.setText(f"{self.t['tracker_home_time']} · {local:%d/%m %H:%M:%S} {zone}")
