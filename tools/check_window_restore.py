"""Exercise Classic green window and panel restore without a receiver."""
from __future__ import annotations

import json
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
        cfg.set("gui", "window", "maximized")
        gui.apply_theme(app)
        first = gui.MainWindow(cfg)
        first.show_initial()
        QTest.qWait(80)
        first.showNormal()
        first.resize(1557, 750)
        QTest.qWait(80)
        key, splitter = first._panel_splitters()[0]
        splitter.setSizes([530, 1025])
        splitter.moveSplitter(600, 1)
        QTest.qWait(450)
        saved = json.loads((Path(tmp) / "data" / "window.json").read_text())
        assert saved[key] == bytes(splitter.saveState().toHex()).decode()
        saved_sizes, saved_size = splitter.sizes(), first.size()
        first.hide()

        second = gui.MainWindow(cfg)
        second.show_initial()
        QTest.qWait(120)
        restored_sizes = dict(second._panel_splitters())[key].sizes()
        assert not second.isMaximized()
        assert abs(second.width() - saved_size.width()) <= 2
        assert all(abs(a - b) <= 2 for a, b in zip(restored_sizes, saved_sizes))
        print(f"Classic green: window {saved_size.width()}x{saved_size.height()}, "
              f"{key} {saved_sizes} -> {restored_sizes}")
        second.hide()
    app.quit()


if __name__ == "__main__":
    main()
