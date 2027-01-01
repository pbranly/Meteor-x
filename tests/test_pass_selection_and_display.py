from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import numpy as np

from meteorrx import overlay, pass_policy


def make_pass(norad, start, end, elevation):
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    return SimpleNamespace(sat=SimpleNamespace(norad=norad),
                           aos=base + timedelta(minutes=start),
                           los=base + timedelta(minutes=end), max_el=elevation)


def test_selection_and_overlap():
    low = make_pass(57166, 0, 10, 25)
    high = make_pass(59051, 3, 12, 65)
    later = make_pass(57166, 15, 25, 30)
    assert pass_policy.select_passes([later, low, high], "both") == [high, later]
    assert pass_policy.select_passes([later, low, high], "m2-3") == [low, later]
    assert pass_policy.select_passes([later, low, high], "m2-4") == [high]


def test_display_coordinates_match_numpy_rotation():
    image = np.arange(15).reshape(3, 5)
    for rotated in (False, True):
        for mirror in (False, True):
            for turns in range(4):
                result = image[::-1, ::-1] if rotated else image
                result = result[:, ::-1] if mirror else result
                result = np.rot90(result, -turns)
                for y in range(3):
                    for x in range(5):
                        dy, dx = overlay._display_point(y, x, 3, 5, rotated, mirror, turns)
                        assert result[dy, dx] == image[y, x]


def test_coastline_thickness_respects_edges():
    mask = np.zeros((5, 5), dtype=bool)
    mask[0, 0] = True
    assert overlay.thick_mask(mask, 1).sum() == 1
    assert overlay.thick_mask(mask, 3).sum() == 4
    assert not mask[1, 1]


def test_banner_can_be_hidden_and_resized():
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from meteorrx import watermark
    app = QApplication.instance() or QApplication([])

    class Settings:
        def __init__(self, enabled, size):
            self.enabled, self.size = enabled, size

        def getb(self, section, key, default=False):
            return self.enabled

        def geti(self, section, key, default=0):
            return self.size

        def get(self, section, key, default=""):
            return default

        def getf(self, section, key, default=0):
            return default

    image = np.full((500, 800, 3), 30, dtype=np.uint8)
    assert np.array_equal(watermark.draw(image, Settings(False, 65), {}), image)
    small = watermark.draw(image, Settings(True, 40), {})
    large = watermark.draw(image, Settings(True, 100), {})
    assert 0 < np.any(small != image, axis=2).sum() < np.any(large != image, axis=2).sum()
