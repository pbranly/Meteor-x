"""Check that a recorded CADU can place city labels without changing its source files.

Usage: py tools/check_cadu_cities.py <home-ini> <recorded-cadu>
"""
from __future__ import annotations

import queue
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from meteorrx import config, imaging, lrpt, overlay
from meteorrx.gui import MainWindow, recorded_cadu_info


def main():
    cfg = config.load(sys.argv[1])
    path = Path(sys.argv[2])
    imager = lrpt.MsuMrImager()
    count = lrpt.process_cadu_file(str(path), imager)
    assert count > 0 and imager.packets > 0 and imager.channels_present
    info = recorded_cadu_info(str(path))
    context = SimpleNamespace(
        cfg=cfg, engine=SimpleNamespace(sats=[]), logq=queue.Queue(),
        _cadu_times_match_recording=MainWindow._cadu_times_match_recording,
        _cadu_clock_offset=lambda *_args: None,
    )
    satellite, tle = MainWindow._cadu_geodata(context, str(path), info, imager)
    assert tle, "The CADU's valid recorded pass time should retain its TLE"
    shifted = imager.row_times(imager.channels_present[0]) + 86400
    assert not MainWindow._cadu_times_match_recording(info, shifted), (
        "An unrelated day's scan times must not be accepted as the recorded pass")
    while not context.logq.empty():
        print(context.logq.get_nowait())
    channel = imager.channels_present[0]
    row_times = imager.row_times(channel) + getattr(imager, "geo_time_offset_s", 0.0)
    result = overlay.track_for(satellite, tle, row_times)
    assert result is not None, "Could not geolocate the CADU"
    track, scan_deg = result
    image = imager.get_channel(channel)
    with_cities = overlay.draw(
        image, track, scan_deg, image.shape[1], coastlines=False, cities=True,
        min_pop=cfg.geti("recording", "city_min_population", 200_000),
        city_colour="yellow", city_scale=cfg.map_text_scale,
    )
    original_rgb = np.repeat(image[:, :, None], 3, axis=2)
    changed = np.count_nonzero(np.any(with_cities != original_rgb, axis=2))
    assert changed > 100, f"No city labels were drawn ({changed} changed pixels)"
    output = ROOT / "design" / "theme_previews" / "cadu_cities_restored.png"
    output.parent.mkdir(parents=True, exist_ok=True)
    imaging.write_png(str(output), with_cities)
    print(f"CADU {count}, packets {imager.packets}, city overlay pixels {changed}")
    print(output)


if __name__ == "__main__":
    main()
