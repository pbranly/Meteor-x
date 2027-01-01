"""Map overlays drawn on a decoded pass: coastlines and city labels, placed by real geolocation.

Every point is placed through `geo.pixel_of`, which inverts the instrument geometry from the TLE and the
MSU-MR line timestamps, so the overlay follows the real scan rather than a guessed affine fit. The same
geometry is what makes the overlay survive the panoramic correction: `pixel_of` always works on the
decoded 1568-pixel grid, and the column is mapped afterwards through whatever resampling was applied.

Bundled data, all redistributable:

- `data/coastline.bin.gz` : Natural Earth 1:10m coastline, public domain (naturalearthdata.com).
- `data/cities.tsv.gz`    : GeoNames cities of 50 000 inhabitants or more, CC BY 4.0 (geonames.org).
- `data/font.bin.gz`      : DejaVu Sans Bold fallback for command-line use without a GUI.

Nothing here touches the decoded products: the caller passes a copy and gets a new RGB image back.
"""
from __future__ import annotations

import gzip
import os
import struct
from functools import lru_cache

import numpy as np
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetrics, QGuiApplication, QImage, QPainter

from . import geo, geometry

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")

ATTRIBUTION = "Coastline: Natural Earth (public domain). Cities: GeoNames, CC BY 4.0."

# Overlay colours offered in the interface. The keys are stored in window.json and never translated; the
# names shown to the user come from i18n. Chosen to stay legible on a grey infrared scene, where pure red
# is the one that reads worst: cyan and yellow sit furthest from the greys of cloud, sea and land.
PALETTE: dict[str, tuple[int, int, int]] = {
    "cyan":    (0, 230, 255),
    "yellow":  (255, 225, 60),
    "green":   (80, 255, 110),
    "orange":  (255, 150, 40),
    "magenta": (255, 90, 220),
    "white":   (255, 255, 255),
    "black":   (0, 0, 0),
    "red":     (255, 70, 70),
}
DEFAULT_COAST = "cyan"
DEFAULT_CITY = "yellow"


def colour(key: str | None, fallback: str = DEFAULT_COAST) -> tuple[int, int, int]:
    """Palette colour for a stored key, tolerant of an unknown or missing one."""
    return PALETTE.get(key or "", PALETTE[fallback])


def _outline(rgb: tuple[int, int, int]) -> tuple[int, int, int]:
    """Halo that keeps a label readable: dark behind a light colour, light behind a dark one."""
    luma = 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]
    return (0, 0, 0) if luma > 90 else (255, 255, 255)

_coast: list[np.ndarray] | None = None
_cities: list[tuple[str, float, float, str, int]] | None = None
_font: "Font | None" = None


def load_coastline() -> list[np.ndarray]:
    """Coastline parts as (N, 2) float32 arrays of longitude / latitude. Cached."""
    global _coast
    if _coast is None:
        path = os.path.join(DATA_DIR, "coastline.bin.gz")
        with gzip.open(path, "rb") as f:
            raw = f.read()
        magic, ver, nparts = struct.unpack_from("<4sHI", raw, 0)
        if magic != b"MRXC" or ver != 1:
            raise ValueError(f"{path}: not a MeteorRX coastline file")
        out, pos = [], 10
        for _ in range(nparts):
            n = struct.unpack_from("<I", raw, pos)[0]
            pos += 4
            out.append(np.frombuffer(raw, "<f4", n * 2, pos).reshape(-1, 2))
            pos += n * 8
        _coast = out
    return _coast


def load_cities() -> list[tuple[str, float, float, str, int]]:
    """(name, lat, lon, country, population), largest first. Cached."""
    global _cities
    if _cities is None:
        out = []
        with gzip.open(os.path.join(DATA_DIR, "cities.tsv.gz"), "rt", encoding="utf-8") as f:
            for line in f:
                if line.startswith("#"):
                    continue
                p = line.rstrip("\n").split("\t")
                if len(p) >= 5:
                    out.append((p[0], float(p[1]), float(p[2]), p[3], int(p[4])))
        _cities = out
    return _cities


class Font:
    """The baked 1-bit label font."""

    def __init__(self, path: str):
        with gzip.open(path, "rb") as f:
            raw = f.read()
        magic, ver, self.height, self.ascent, n = struct.unpack_from("<4sHHHH", raw, 0)
        if magic != b"MRXF" or ver != 1:
            raise ValueError(f"{path}: not a MeteorRX font file")
        self.glyphs: dict[str, tuple[int, np.ndarray]] = {}
        pos = 12
        for _ in range(n):
            code, adv, w, nb = struct.unpack_from("<HBBH", raw, pos)
            pos += 6
            bits = np.unpackbits(np.frombuffer(raw, np.uint8, nb, pos))
            pos += nb
            self.glyphs[chr(code)] = (adv, bits[: self.height * w].reshape(self.height, w).astype(bool))

    def mask(self, text: str) -> np.ndarray:
        """Boolean (height, width) mask of a rendered string."""
        gl = [self.glyphs.get(c) or self.glyphs.get("?") for c in text]
        gl = [g for g in gl if g]
        if not gl:
            return np.zeros((self.height, 0), bool)
        total = sum(a for a, _ in gl) + 2
        m = np.zeros((self.height, total), bool)
        x = 0
        for adv, bm in gl:
            w = min(bm.shape[1], total - x)
            if w > 0:
                m[:, x:x + w] |= bm[:, :w]
            x += adv
        return m


def font() -> Font:
    global _font
    if _font is None:
        _font = Font(os.path.join(DATA_DIR, "font.bin.gz"))
    return _font


def scaled_mask(mask: np.ndarray, scale: float) -> np.ndarray:
    """Enlarge the baked city font while keeping its pixel edges crisp."""
    h, w = mask.shape
    if h == 0 or w == 0 or scale == 1:
        return mask
    ys = np.minimum((np.arange(round(h * scale)) / scale).astype(int), h - 1)
    xs = np.minimum((np.arange(round(w * scale)) / scale).astype(int), w - 1)
    return mask[np.ix_(ys, xs)]


@lru_cache(maxsize=512)
def label_mask(text: str, scale: float = 1.0) -> np.ndarray:
    """Render a smooth bold city label, with a baked headless fallback."""
    if QGuiApplication.instance() is None:
        return scaled_mask(font().mask(text), scale * 2).astype(np.uint8) * 255
    family = ("Arial" if QFontDatabase.hasFamily("Arial") else
              "Segoe UI" if QFontDatabase.hasFamily("Segoe UI") else None)
    if family is None:
        return scaled_mask(font().mask(text), scale * 2).astype(np.uint8) * 255
    face = QFont(family)
    # Render at twice the target size and reduce with a box filter. This also
    # smooths text on Windows setups where Qt disables font antialiasing.
    face.setPixelSize(2 * max(14, round(40 * scale)))
    face.setWeight(QFont.Black)
    metrics = QFontMetrics(face)
    width = max(2, metrics.horizontalAdvance(text) + 12)
    height = metrics.height() + 12
    width += width % 2
    height += height % 2
    canvas = QImage(width, height, QImage.Format_ARGB32_Premultiplied)
    canvas.fill(0)
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.TextAntialiasing, True)
    painter.setPen(QColor(255, 255, 255))
    painter.setFont(face)
    painter.drawText(6, 6 + metrics.ascent(), text)
    painter.end()
    pixels = np.frombuffer(canvas.constBits(), np.uint8).reshape(
        height, canvas.bytesPerLine() // 4, 4)
    alpha = pixels[:, :width, 3].copy()
    return np.rint(alpha.reshape(height // 2, 2, width // 2, 2).mean(axis=(1, 3))).astype(np.uint8)


def track_for(satellite: str | None, tle, row_times) -> tuple[geo.Track, float] | None:
    """(track, scan angle) for a decoded pass, or None when it cannot be geolocated.

    Needs the two TLE lines the pass was received with and the per-row times from
    `lrpt.MsuMrImager.row_times`; without either there is nothing to place an overlay against."""
    if not tle or len(tle) < 2 or row_times is None or len(row_times) < 2:
        return None
    try:
        from sgp4.api import Satrec
        sat = Satrec.twoline2rv(tle[0], tle[1])
        scan_deg, roll_deg = geo.scan_params(satellite)
        track = geo.Track(sat, np.asarray(row_times, dtype=np.float64), roll_deg)
        if not np.isfinite(track.r).all():   # twoline2rv accepts rubbish; SGP4 only fails when propagated
            return None
        return track, scan_deg
    except Exception:  # noqa: BLE001  (a bad TLE must cost the overlay, not the picture)
        return None


def _as_rgb(img: np.ndarray) -> np.ndarray:
    return np.ascontiguousarray(img if img.ndim == 3 else np.dstack([img] * 3), dtype=np.uint8)


def _blit(rgb: np.ndarray, mask: np.ndarray, y: int, x: int, colour,
          outline=(0, 0, 0)) -> None:
    """Blend antialiased text, optionally with an outline."""
    h, w = mask.shape
    H, W = rgb.shape[:2]
    y, x = int(y), int(x)
    radius = min(12, max(2, round(h * .09))) if outline is not None else 0
    y0, x0 = max(0, y - radius), max(0, x - radius)
    y1, x1 = min(H, y + h + radius), min(W, x + w + radius)
    if y1 <= y0 or x1 <= x0:
        return
    # A label beside a city near any edge hangs off the picture. Copy only the part of it that lands
    # inside: assuming it fits raised, and because the caller treats a failed overlay as "draw nothing",
    # one city at the top of the image took the whole overlay down on every refresh.
    i0, i1 = max(0, y0 - y), min(h, y1 - y)
    j0, j1 = max(0, x0 - x), min(w, x1 - x)
    if i1 <= i0 or j1 <= j0:
        return
    big = np.zeros((y1 - y0, x1 - x0), np.uint8)
    source = mask[i0:i1, j0:j1]
    big[(y + i0) - y0:(y + i1) - y0, (x + j0) - x0:(x + j1) - x0] = (
        source.astype(np.uint8) * 255 if source.dtype == bool else source)
    view = rgb[y0:y1, x0:x1]
    if outline is not None:
        # Separable dilation keeps the outline inexpensive on long names.
        ink = big > 12
        wide = np.zeros_like(ink)
        padded = np.pad(ink, ((0, 0), (radius, radius)))
        for dx in range(2 * radius + 1):
            wide |= padded[:, dx:dx + ink.shape[1]]
        halo = np.zeros_like(ink)
        padded = np.pad(wide, ((radius, radius), (0, 0)))
        for dy in range(2 * radius + 1):
            halo |= padded[dy:dy + ink.shape[0], :]
        view[halo] = outline
    alpha = big.astype(np.float32)[:, :, None] / 255.0
    view[:] = np.rint(view * (1.0 - alpha) + np.asarray(colour) * alpha).astype(np.uint8)


def _footprint(track: geo.Track, src_width: int, scan_deg: float, east_left: bool, margin: float = 2.0):
    """(lat_min, lat_max, lon_min, lon_max, wraps) covered by the pass, from its corners and edges.

    `wraps` is set when the swath crosses the 180th meridian or covers a pole, in which case longitude
    cannot be bounded and only the latitude test is applied."""
    n = len(track)
    rows = np.unique(np.clip(np.linspace(0, n - 1, min(n, 64)).astype(int), 0, n - 1))
    ang = geo.scan_angles(src_width, scan_deg, east_left)[[0, src_width // 2, src_width - 1]]
    lat, lon = geo.look_latlon(track, ang, rows)
    lat, lon = lat[np.isfinite(lat)], lon[np.isfinite(lon)]
    if lat.size == 0:
        return None
    la0, la1 = lat.min() - margin, lat.max() + margin
    wraps = la1 > 88.0 or la0 < -88.0 or (lon.max() - lon.min()) > 180.0
    return la0, la1, lon.min() - margin, lon.max() + margin, wraps


def _touches(box, pts: np.ndarray) -> bool:
    """Could this polyline reach the swath? Deliberately generous: it only has to reject the far side."""
    if box is None:
        return True
    la0, la1, lo0, lo1, wraps = box
    lat, lon = pts[:, 1], pts[:, 0]
    if lat.max() < la0 or lat.min() > la1:
        return False
    return True if wraps else not (lon.max() < lo0 or lon.min() > lo1)


def _column_map(src_width: int, out_width: int, corrected: bool):
    """Maps a decoded column onto the column of the image actually being drawn on."""
    if not corrected:
        if out_width == src_width:
            return lambda c: c
        k = (out_width - 1) / (src_width - 1)
        return lambda c: c * k
    cols = geometry.source_columns(src_width)
    idx = np.arange(len(cols), dtype=np.float64) * (out_width - 1) / (len(cols) - 1)
    return lambda c: np.interp(c, cols, idx)


def _display_point(y, x, height, width, rotated=False, mirror=False, turns=0):
    """Map base-image coordinates to the displayed image, before drawing text."""
    if rotated:
        y, x = height - 1 - y, width - 1 - x
    if mirror:
        x = width - 1 - x
    turns %= 4
    if turns == 1:
        return x, height - 1 - y
    if turns == 2:
        return height - 1 - y, width - 1 - x
    if turns == 3:
        return width - 1 - x, y
    return y, x


def thick_mask(mask, thickness):
    """Expand a coastline mask by the requested number of pixels."""
    h, w = mask.shape
    thickness = min(6, max(1, int(thickness)))
    if thickness == 1:
        return mask
    thick = mask.copy()
    offsets = range(-(thickness // 2), thickness - thickness // 2)
    for dy in offsets:
        for dx in offsets:
            sy, ey = max(0, -dy), min(h, h - dy)
            sx, ex = max(0, -dx), min(w, w - dx)
            if sy < ey and sx < ex:
                thick[sy + dy:ey + dy, sx + dx:ex + dx] |= mask[sy:ey, sx:ex]
    return thick


def station_dot(img: np.ndarray, track: geo.Track, scan_deg: float, src_width: int,
                latitude: float, longitude: float, callsign: str = "", label_scale: float = 1.3, *,
                corrected: bool = False, rotated: bool = False,
                mirror: bool = False, turns: int = 0) -> np.ndarray:
    """Place one station dot on a geolocated image when its pixel was received."""
    if not np.isfinite(latitude) or not np.isfinite(longitude):
        return img
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        return img
    # The public package uses (0, 0) as an unset station placeholder.
    if latitude == 0 and longitude == 0:
        return img
    row, col = geo.pixel_of(track, [latitude], [longitude], src_width, scan_deg)
    if not (np.isfinite(row[0]) and np.isfinite(col[0])):
        return img
    height, width = img.shape[:2]
    if turns % 2:
        height, width = width, height
    y = int(np.rint(row[0]))
    x = int(np.rint(_column_map(src_width, width, corrected)(col[0])))
    y, x = _display_point(y, x, height, width, rotated, mirror, turns)
    return dot_at_pixel(img, x, y, callsign, label_scale)


def dot_at_pixel(img: np.ndarray, x: int, y: int, callsign: str = "",
                 label_scale: float = 1.3) -> np.ndarray:
    """Draw the station dot at a verified image pixel, preserving empty pixels."""
    height, width = img.shape[:2]
    if not (0 <= y < height and 0 <= x < width):
        return img
    if not np.any(img[y, x]):
        return img
    rgb = np.array(_as_rgb(img), copy=True)
    yy, xx = np.ogrid[max(0, y - 9):min(height, y + 10),
                       max(0, x - 9):min(width, x + 10)]
    patch = rgb[max(0, y - 9):min(height, y + 10),
                max(0, x - 9):min(width, x + 10)]
    received = np.any(patch != 0, axis=2)
    d2 = (yy - y) ** 2 + (xx - x) ** 2
    patch[(d2 <= 81) & received] = (3, 18, 25)
    patch[(d2 <= 49) & received] = (125, 220, 255)
    label = callsign.strip()
    if label:
        mask = label_mask(label, label_scale)
        lx = x - 13 - mask.shape[1] if x - 13 - mask.shape[1] >= 0 else x + 13
        ly = y - mask.shape[0] // 2
        x0, x1 = max(0, lx - 2), min(width, lx + mask.shape[1] + 2)
        y0, y1 = max(0, ly - 2), min(height, ly + mask.shape[0] + 2)
        if x0 < x1 and y0 < y1:
            label_patch = rgb[y0:y1, x0:x1]
            valid = np.any(label_patch != 0, axis=2)
            _blit(rgb, mask, ly, lx, (125, 220, 255), (3, 18, 25))
            label_patch[~valid] = 0
    return rgb


def draw(img: np.ndarray, track: geo.Track, scan_deg: float, src_width: int, *,
         east_left: bool = geo.EAST_ON_LEFT,
         corrected: bool = False, rotated: bool = False, mirror: bool = False, turns: int = 0,
         coastlines: bool = True, cities: bool = False, min_pop: int = 200_000,
         max_cities: int = 60, label_gap: int = 90,
         coast_colour=DEFAULT_COAST, city_colour=DEFAULT_CITY, coast_width: int = 1,
         city_scale: float = 1.3,
         station: tuple[float, float] | None = None,
         callsign: str = "", label_scale: float = 1.3) -> np.ndarray:
    """Return a new RGB copy of `img` with the requested overlays drawn on it.

    `src_width` is the width of the decoded image the geolocation refers to (1568 for MSU-MR); set
    `corrected` when `img` has been through `geometry.correct`, and `rotated` / `mirror` to match the
    flips the viewer applied, so the overlay lands on the same pixels the user is looking at."""
    rgb = _as_rgb(img).copy()
    # The geolocation track spans rows even when the receiver lost their image packets.
    # Keep map marks off those empty pixels, including gaps inside a live pass.
    received = np.any(rgb != 0, axis=2)
    H, W = rgb.shape[:2]
    base_h, base_w = (W, H) if turns % 2 else (H, W)
    cmap = _column_map(src_width, base_w, corrected)
    # a palette key or a ready-made (r, g, b), so a caller can pass either
    coast_rgb = coast_colour if isinstance(coast_colour, tuple) else colour(coast_colour, DEFAULT_COAST)
    city_rgb = city_colour if isinstance(city_colour, tuple) else colour(city_colour, DEFAULT_CITY)
    # rows are never resampled - the correction and the enhancements only change the width - so an image
    # row is a track row. A composite truncated to its shortest channel simply ends early, and the points
    # past its last row fall outside and are dropped.

    def place(lat, lon):
        """Pixel (row, col) of each point, NaN-padded so the result lines up with the input: a vertex
        that fell outside the swath must break the line, never be joined to the next one that did not."""
        rr, c = geo.pixel_of(track, lat, lon, src_width, scan_deg, east_left)
        cc = np.where(np.isfinite(c), cmap(np.nan_to_num(c)), np.nan)
        # round to whole pixels BEFORE the flips, so that turning mirror on moves the overlay exactly
        # the way it moves the picture instead of shifting it by a pixel
        rr, cc = np.rint(rr), np.rint(cc)
        return _display_point(rr, cc, base_h, base_w, rotated, mirror, turns)

    # Ground footprint of the pass, with a margin for the swath. `pixel_of` costs O(points x rows), and
    # the world coastline is 400 000 vertices against a few thousand rows: without this the overlay takes
    # ten seconds and blocks the interface at every preview refresh. Almost all of the world is nowhere
    # near the pass, and a cheap box test removes it.
    box = _footprint(track, src_width, scan_deg, east_left)

    if coastlines:
        coast_mask = np.zeros((H, W), dtype=bool)
        parts = [p for p in load_coastline() if len(p) >= 2 and _touches(box, p)]
        if parts:
            # One projection for every kept vertex at once: pixel_of costs O(points x rows) and its fixed
            # cost is the row dimension, so calling it per part made it ten times slower than it needs
            # to be. The parts are sliced back out afterwards, which keeps the line breaks exact.
            ends = np.cumsum([len(p) for p in parts])
            allpts = np.concatenate(parts)
            all_rr, all_cc = place(allpts[:, 1].astype(np.float64), allpts[:, 0].astype(np.float64))
        for i, part in enumerate(parts):
            lo = 0 if i == 0 else ends[i - 1]
            rr, cc = all_rr[lo:ends[i]], all_cc[lo:ends[i]]
            ok = np.isfinite(rr) & np.isfinite(cc)
            if not ok.any():
                continue
            ri, ci = np.nan_to_num(rr).astype(int), np.nan_to_num(cc).astype(int)
            # join consecutive vertices, but only where both ends were actually inside the swath
            joinable = np.flatnonzero(ok[:-1] & ok[1:])
            for a in joinable:
                dr, dc = ri[a + 1] - ri[a], ci[a + 1] - ci[a]
                n = int(max(abs(dr), abs(dc)))
                if n == 0:
                    ys, xs = ri[a:a + 1], ci[a:a + 1]
                else:
                    k = np.arange(n + 1)
                    ys = ri[a] + np.rint(dr * k / n).astype(int)
                    xs = ci[a] + np.rint(dc * k / n).astype(int)
                m = (ys >= 0) & (ys < H) & (xs >= 0) & (xs < W)
                coast_mask[ys[m], xs[m]] = True
            lone = np.flatnonzero(ok & ~np.r_[False, ok[:-1]] & ~np.r_[ok[1:], False])
            if lone.size:
                ys, xs = ri[lone], ci[lone]
                m = (ys >= 0) & (ys < H) & (xs >= 0) & (xs < W)
                coast_mask[ys[m], xs[m]] = True
        coast_mask = thick_mask(coast_mask, coast_width)
        rgb[coast_mask] = coast_rgb

    if cities:
        effective_gap = max(label_gap, round(city_scale * 55))
        pick = [c for c in load_cities()
                if c[4] >= min_pop and _touches(box, np.array([[c[2], c[1]]]))]
        if pick:
            lat = np.array([c[1] for c in pick])
            lon = np.array([c[2] for c in pick])
            rr, cc = place(lat, lon)
            names = [c[0] for c in pick]
            pops = [c[4] for c in pick]
            sel = np.flatnonzero(np.isfinite(rr) & np.isfinite(cc))
            order = np.argsort([-pops[i] for i in sel])
            drawn: list[tuple[int, int]] = []
            for j in order:
                i = sel[j]
                y, x, name = int(rr[i]), int(cc[i]), names[i]
                if not (0 <= y < H and 0 <= x < W):
                    continue
                if any(abs(y - py) < effective_gap and abs(x - px) < effective_gap * 3
                       for py, px in drawn):
                    continue
                for dy in (-2, -1, 0, 1, 2):     # the marker dot
                    for dx in (-2, -1, 0, 1, 2):
                        if dy * dy + dx * dx <= 5 and 0 <= y + dy < H and 0 <= x + dx < W:
                            rgb[y + dy, x + dx] = city_rgb
                m = label_mask(name, city_scale)
                lx = x + 6 if x + 6 + m.shape[1] < W else x - 6 - m.shape[1]
                _blit(rgb, m, y - m.shape[0] // 2, lx, city_rgb, outline=None)
                drawn.append((y, x))
                if len(drawn) >= max_cities:
                    break
    rgb[~received] = 0
    if station is not None:
        rgb = station_dot(rgb, track, scan_deg, src_width, *station,
                          corrected=corrected, rotated=rotated, mirror=mirror, turns=turns,
                          callsign=callsign, label_scale=label_scale)
    return rgb
