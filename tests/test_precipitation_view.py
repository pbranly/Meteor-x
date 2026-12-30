"""The Precipitation display palette keeps gaps black and has radar colours."""
import numpy as np

from meteorrx import enhance, view_products


def test_precipitation_view_palette_and_label():
    levels = np.array([[0, 125, 180, 205, 235, 255]], dtype=np.uint8)
    colours = enhance.precipitation_style(levels)[0]
    assert view_products.HEAT_STYLE == "Precipitation"
    assert tuple(colours[0]) == (0, 0, 0)
    assert max(colours[1]) - min(colours[1]) < 15  # neutral gray base
    assert colours[2, 1] > colours[2, 0]           # green
    assert colours[3, 0] > 200 and colours[3, 1] > 200  # yellow
    assert colours[4, 0] > 200 and colours[4, 1] < 100  # red
    assert max(colours[5]) < 20                    # darkest high end


def test_precipitation_view_renders_from_decoded_channels():
    ch = np.full((4, 5), 205, dtype=np.uint8)
    rendered = view_products.render({1: ch, 2: ch}, view_products.HEAT_STYLE)
    assert rendered.shape == (4, 5, 3)
