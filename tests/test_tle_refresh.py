"""The tracker shares the receiver's TLE cache and avoids duplicate downloads."""
import os
import shutil
import time
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from meteorrx import orbit, tracker
from meteorrx.engine import Engine


def test_old_tle_epoch_does_not_refresh_a_recently_downloaded_cache(tmp_path, monkeypatch):
    cache = tmp_path / "tle.txt"
    shutil.copyfile(Path(__file__).parents[1] / "data" / "tle.txt", cache)
    sat = orbit.Satellite("M2-4", 59051, [])
    sat.load(*orbit.read_tle_file(str(cache))[59051])
    engine = Engine.__new__(Engine)
    engine.cfg = SimpleNamespace(data_dir=str(tmp_path),
                                 get=lambda *_args: "",
                                 getf=lambda *_args: 12)
    engine.sats = [sat]
    engine.log = lambda _message: None
    engine.passes = []
    monkeypatch.setattr(orbit, "update_tles", lambda *_args, **_kwargs: True)
    engine._update_tles()
    assert engine._tle_ok

    attempted = []
    engine._update_tles = lambda **_kwargs: attempted.append(True)
    engine._t_tle = time.monotonic() - 901
    engine._retry_tles()
    assert attempted == []


def test_tracker_reads_the_shared_cache_without_downloads(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    shutil.copyfile(Path(__file__).parents[1] / "data" / "tle.txt", tmp_path / "tle.txt")
    monkeypatch.setattr(orbit, "update_tles", lambda *_args, **_kwargs:
                        (_ for _ in ()).throw(AssertionError("tracker downloaded a TLE")))
    cfg = SimpleNamespace(data_dir=str(tmp_path),
                          get=lambda _section, _key, default=None: default,
                          getf=lambda _section, _key, default=0.0: default)
    widget = tracker.SatelliteTracker(cfg)
    widget.timer.stop()
    assert widget.cache_path == str(tmp_path / "tle.txt")
    assert set(widget.sats) == {57166, 59051}
    widget._tick()
    widget.close()
    app.processEvents()
