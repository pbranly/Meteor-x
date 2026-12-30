"""The world tracker follows the recording clock, then resumes live tracking."""
import os
import shutil
import wave
from datetime import datetime, timezone
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from meteorrx import orbit, tracker


def test_iq_replay_overrides_and_restores_live_map(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    shutil.copyfile(Path(__file__).parents[1] / "data" / "tle.txt", tmp_path / "tle.txt")

    class Config:
        data_dir = str(tmp_path)
        get = staticmethod(lambda section, key, default=None: default)
        getf = staticmethod(lambda section, key, default=0.0: {
            "latitude": -34.4, "longitude": 150.8, "altitude_m": 25,
        }.get(key, default))

    widget = tracker.SatelliteTracker(Config())
    widget.timer.stop()
    alerts = []
    monkeypatch.setattr(widget, "_play_arrival_alert", lambda: alerts.append(True))
    sat = widget.sats[57166]
    recorded_station = orbit.Observer(35.0, -110.0, 90)
    recorded_time = datetime(2026, 12, 19, 12, tzinfo=timezone.utc)

    widget.set_replay(sat, recorded_station, recorded_time, 0.4)
    assert alerts == [True]
    assert widget.map.station == (35.0, -110.0)
    assert widget.map.positions[sat.norad] == tracker.position(sat, recorded_time)[:2]
    assert "IQ REPLAY" in widget.preview_label.text()
    assert "40%" in widget.preview_label.text()

    widget.set_replay(sat, recorded_station, recorded_time.replace(minute=1), 0.5)
    assert alerts == [True]
    assert widget.map.positions[sat.norad] == tracker.position(
        sat, recorded_time.replace(minute=1))[:2]

    widget.set_replay()
    assert widget.map.station == (-34.4, 150.8)
    assert widget._replay_sat is None
    assert "IQ REPLAY" not in widget.preview_label.text()
    assert widget.map.positions[sat.norad] != tracker.position(sat, recorded_time)[:2]

    missing_orbit = orbit.Satellite("M2-4", 59051, [])
    widget.set_replay(missing_orbit, recorded_station, recorded_time, 0.6)
    assert widget.map.positions == {}
    assert "orbit unavailable" in widget.labels[59051].text()
    widget.set_replay()
    widget.close()
    app.processEvents()


def test_pass_alert_is_a_bundled_wav():
    path = Path(tracker.__file__).parent / "data" / "pass_alert.wav"
    with wave.open(str(path), "rb") as sound:
        assert sound.getnchannels() == 1
        assert sound.getframerate() == 24000
        assert sound.getnframes() > 10000


def test_pass_alert_plays_file_on_windows(monkeypatch):
    if os.name != "nt":
        return
    import winsound

    played = []
    monkeypatch.setattr(winsound, "PlaySound", lambda path, flags: played.append((path, flags)))
    tracker.SatelliteTracker._play_arrival_alert(None)
    assert played[0][0].endswith("pass_alert.wav")
    assert played[0][1] & winsound.SND_ASYNC
