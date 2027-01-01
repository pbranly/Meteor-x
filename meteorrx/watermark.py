"""Optional pass and station plaque for saved decoded images."""
from __future__ import annotations

import os
from datetime import datetime, timezone

import numpy as np
from PySide6.QtCore import Qt, QRect
from PySide6.QtGui import (QBrush, QColor, QFont, QFontDatabase, QFontMetrics,
                           QGuiApplication, QImage, QLinearGradient, QPainter, QPen)

from . import enhance, weather

_standalone_app = None
_fonts_loaded = False


def pass_details(folder: str | None, prefix: str | None, fallback: dict | None = None) -> dict:
    """Use the metadata recorded with a pass, including when a CADU is reopened."""
    info = dict(fallback or {})
    if folder and prefix:
        path = os.path.join(folder, prefix + "_info.json")
        try:
            import json
            with open(path, encoding="utf-8") as source:
                recorded = json.load(source)
            if isinstance(recorded, dict):
                info.update(recorded)
        except (OSError, ValueError, TypeError):
            pass
    info.setdefault("prefix", prefix or "")
    return info


def _utc(value) -> datetime | None:
    try:
        dt = datetime.fromisoformat(str(value))
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def lines(cfg, info: dict) -> tuple[str, ...]:
    """Short plaque lines from decoded channels, pass details, and station settings."""
    lat = cfg.getf("station", "latitude", 0.0)
    lon = cfg.getf("station", "longitude", 0.0)
    alt = cfg.getf("station", "altitude_m", 0.0)
    callsign = cfg.get("station", "callsign", "").strip() or "GROUND STATION"
    place = weather.location_name(lat, lon, cfg.get("station", "town", ""))
    station = " · ".join(part for part in (callsign, place) if part)
    sat = str(info.get("satellite") or "METEOR-M").replace("METEOR-M2 ", "METEOR-M2-")
    pass_name = sat
    freq = info.get("frequency_hz")
    if isinstance(freq, (float, int)) and freq > 0:
        pass_name += f" · {freq / 1e6:.3f} MHz"
    chains = info.get("chains") or []
    if isinstance(chains, list):
        best = max((c for c in chains if isinstance(c, dict)),
                   key=lambda c: c.get("frames_ok", 0), default=None)
        if best and best.get("frames_ok", 0) and best.get("mode"):
            pass_name += f" · LRPT {best['mode']}"
    pas = info.get("pass") or {}
    if not isinstance(pas, dict):
        pas = {}
    start = _utc(pas.get("aos") or info.get("start_utc"))
    end = _utc(pas.get("los") or info.get("end_utc"))
    period = ""
    if start and end:
        period = (f"{start:%d %b %Y} · {start:%H:%M}–{end:%H:%M} UTC" if start.date() == end.date()
                  else f"{start:%d %b %H:%M}–{end:%d %b %H:%M} UTC")
    elif start:
        period = f"{start:%d %b %Y · %H:%M} UTC"
    elevation = pas.get("max_elevation")
    if isinstance(elevation, (int, float)):
        period += f" · Max elevation {elevation:.0f}°"
    if "northbound" in pas:
        period += " · Northbound" if pas["northbound"] else " · Southbound"
    coords = (f"Station {abs(lat):.4f}°{'N' if lat >= 0 else 'S'}, "
              f"{abs(lon):.4f}°{'E' if lon >= 0 else 'W'} · {alt:.0f} m")
    channels = info.get("channels")
    received = (sorted({channel for channel in channels
                        if isinstance(channel, int) and not isinstance(channel, bool)
                        and 1 <= channel <= 6})
                if isinstance(channels, (list, tuple, set)) else [])
    channel_line = (f"Received channels: {', '.join(map(str, received))}"
                    if received else "")
    return tuple(line for line in (station, pass_name, channel_line,
                                   period.strip(" ·"), coords) if line)


def prepare() -> None:
    """Load a usable font before worker threads begin writing images."""
    global _standalone_app, _fonts_loaded
    if QGuiApplication.instance() is None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        _standalone_app = QGuiApplication([])
    if not _fonts_loaded:
        font_dir = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
        for filename in ("arial.ttf", "arialbd.ttf"):
            path = os.path.join(font_dir, filename)
            if os.path.isfile(path):
                QFontDatabase.addApplicationFont(path)
        _fonts_loaded = True


def draw(image: np.ndarray, cfg, info: dict) -> np.ndarray:
    """Return an RGB image with a centred, 40%-white plaque over its lower edge."""
    if not cfg.getb("recording", "pass_watermark", True):
        return image
    prepare()
    source = np.asarray(image, dtype=np.uint8)
    if source.ndim == 2:
        source = np.repeat(source[:, :, None], 3, axis=2)
    if source.ndim != 3 or source.shape[2] != 3:
        return image
    source = np.ascontiguousarray(source)
    h, w = source.shape[:2]
    if w < 320 or h < 320:
        return image
    canvas = QImage(source.data, w, h, w * 3, QImage.Format_RGB888).copy()
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.TextAntialiasing, True)
    text_lines = lines(cfg, info)
    scale = min(100, max(40, cfg.geti("recording", "pass_watermark_size", 65))) / 100
    panel_w = min(w - 24, round(w * .76 * scale))
    panel_h = round((max(108, w * .125) if len(text_lines) == 5
                     else max(86, w * .108)) * scale)
    panel_x = (w - panel_w) // 2
    panel_y = h - panel_h - max(10, round(w * .018))
    panel = QRect(panel_x, panel_y, panel_w, panel_h)
    painter.fillRect(panel, QColor(255, 255, 255, 102))
    painter.setPen(QPen(QColor(255, 255, 255, 235), max(1, round(w / 700))))
    painter.drawRect(panel)

    size = max(8, round(w * .015 * scale))
    brand_width = round(panel_h * .67)
    brand_x = panel_x + round(panel_h * .1)
    icon_size = round(panel_h * .40)
    icon_x = brand_x + (brand_width - icon_size) // 2
    icon_y = panel_y + round(panel_h * .15)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(2, 25, 18, 235))
    painter.drawRoundedRect(QRect(icon_x, icon_y, icon_size, icon_size),
                            max(3, icon_size // 5), max(3, icon_size // 5))
    painter.setPen(QPen(QColor(76, 255, 154), max(2, icon_size // 15)))
    pad = icon_size // 4
    painter.drawLine(icon_x + pad, icon_y + pad,
                     icon_x + icon_size - pad, icon_y + icon_size - pad)
    painter.drawLine(icon_x + icon_size - pad, icon_y + pad,
                     icon_x + pad, icon_y + icon_size - pad)
    painter.setPen(QColor(5, 25, 17))
    brand_font = QFont("Arial", max(9, round(size * .64)), QFont.Bold)
    painter.setFont(brand_font)
    painter.drawText(QRect(brand_x, icon_y + icon_size + 3, brand_width, size + 10),
                     Qt.AlignCenter, "METEOR-X")

    text_x = panel_x + brand_width + round(panel_h * .25)
    text_w = panel_x + panel_w - text_x - round(panel_h * .08)
    line_h = round(panel_h / (len(text_lines) + .8))
    top = panel_y + (panel_h - len(text_lines) * line_h) // 2
    for n, text in enumerate(text_lines):
        f = QFont("Arial", size + (2 if n == 0 else 0),
                  QFont.Bold if n == 0 else QFont.Normal)
        if text.startswith("Received channels: "):
            if QFontMetrics(f).horizontalAdvance(text) > text_w:
                text = text.replace("Received channels: ", "Channels: ", 1)
            while f.pointSize() > 8 and QFontMetrics(f).horizontalAdvance(text) > text_w:
                f.setPointSize(f.pointSize() - 1)
        painter.setFont(f)
        metrics = QFontMetrics(f)
        while f.pointSize() > 5 and (metrics.horizontalAdvance(text) > text_w or
                                     metrics.height() > line_h):
            f.setPointSize(f.pointSize() - 1)
            metrics = QFontMetrics(f)
        painter.setFont(f)
        shown = metrics.elidedText(text, Qt.ElideRight, text_w)
        painter.drawText(QRect(text_x, top + n * line_h, text_w, line_h),
                         Qt.AlignCenter, shown)
    painter.end()
    stride = canvas.bytesPerLine()
    pixels = np.frombuffer(canvas.constBits(), np.uint8).reshape(h, stride)
    return pixels[:, :w * 3].reshape(h, w, 3).copy()


def draw_precipitation_scale(image: np.ndarray) -> np.ndarray:
    """Add the relative cloud-colour key to the Precipitation display view."""
    source = np.ascontiguousarray(image, dtype=np.uint8)
    if source.ndim != 3 or source.shape[2] != 3:
        return image
    h, w = source.shape[:2]
    if w < 320 or h < 160:
        return image
    prepare()
    canvas = QImage(source.data, w, h, w * 3, QImage.Format_RGB888).copy()
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.TextAntialiasing, True)
    margin = max(10, round(w * .012))
    panel_w = min(w - 2 * margin, max(240, min(610, round(w * .25))))
    panel_h = max(76, min(130, round(w * .065)))
    panel = QRect(margin, margin, panel_w, panel_h)
    painter.fillRect(panel, QColor(5, 7, 27, 220))
    pad = max(12, round(panel_w * .035))
    font = QFont("Arial")
    font.setPixelSize(max(12, min(23, round(w * .009))))
    font.setBold(True)
    painter.setFont(font)
    painter.setPen(QColor(255, 255, 255))
    painter.drawText(QRect(margin + pad, margin + 4, panel_w - 2 * pad, panel_h // 3),
                     Qt.AlignLeft | Qt.AlignVCenter, "PRECIPITATION · CLOUD PROXY")
    bar = QRect(margin + pad, margin + panel_h // 3 + 5,
                panel_w - 2 * pad, max(14, panel_h // 5))
    gradient = QLinearGradient(bar.left(), 0, bar.right(), 0)
    for position, value in ((0.0, 150), (.25, 175), (.5, 205), (.75, 235), (1.0, 255)):
        gradient.setColorAt(position, QColor(*map(int, enhance.PRECIP_VIEW_LUT[value])))
    painter.fillRect(bar, QBrush(gradient))
    label_y = bar.bottom() + 2
    label_h = panel.bottom() - label_y - 3
    painter.drawText(QRect(bar.left(), label_y, bar.width() // 2, label_h),
                     Qt.AlignLeft | Qt.AlignVCenter, "WHITE / GREEN")
    painter.drawText(QRect(bar.left() + bar.width() // 2, label_y,
                           bar.width() - bar.width() // 2, label_h),
                     Qt.AlignRight | Qt.AlignVCenter, "RED / DARK")
    painter.end()
    stride = canvas.bytesPerLine()
    pixels = np.frombuffer(canvas.constBits(), np.uint8).reshape(h, stride)
    return pixels[:, :w * 3].reshape(h, w, 3).copy()
