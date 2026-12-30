"""Open a recorded CADU in the Qt viewer without starting SDR hardware or writing products."""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from meteorrx import config, gui
from meteorrx.engine import Engine


def main():
    app = QApplication([])
    Engine.start = lambda self: None
    Engine.quit = lambda self: None
    gui.MainWindow._profiles_detect = lambda self, **_kw: None
    gui.MainWindow._refresh_weather = lambda self: None
    with tempfile.TemporaryDirectory() as tmp:
        config.app_dir = lambda: tmp
        ini = Path(tmp) / "meteorx.ini"
        shutil.copyfile(sys.argv[1], ini)
        cfg = config.load(str(ini))
        cfg.set("gui", "theme_preset", "classic")
        gui.apply_theme(app, "#4cff9a",
                        cfg.geti("gui", "callsign_font_size", 10),
                        "night", cfg.get("gui", "callsign_font", "Consolas"), "classic")
        window = gui.MainWindow(cfg)
        window._save_auto_enhanced = lambda *_args: None
        # Skip the Numba first-run scan-gap compiler; this check targets the
        # CADU -> geolocation -> viewer path and leaves source files untouched.
        window.enh.update(fill=False, colour=True, infrared=True,
                          resize=True, coast=True, cities=True)
        window.showNormal()
        window.resize(1800, 1000)
        window._load_cadu(sys.argv[2], save_products=False)
        for attempt in range(600):
            QTest.qWait(250)
            if attempt % 80 == 79:
                print(f"viewer wait {attempt // 4 + 1}s: {window.img_info.text()}, "
                      f"loading={window._cadu_loading}, rendering={window._view_render_busy}", flush=True)
            if not window._cadu_loading and getattr(window, "_shown", None) is not None:
                break
        assert getattr(window, "_shown", None) is not None, (
            window.img_info.text(), window.logbox.toPlainText()[-1200:])
        assert window._track_cache[1] is not None, "CADU viewer did not geolocate the pass"
        assert "major cities" in window.img_info.text().lower(), window.img_info.text()
        output = ROOT / "design" / "theme_previews" / "cadu_cities_viewer.png"
        assert window.grab().save(str(output)), "Could not capture the viewer"
        print(window.img_info.text())
        print(output)
        window.timer.stop()
        window.hide()
    app.quit()


if __name__ == "__main__":
    main()
