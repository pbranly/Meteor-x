"""Raw IQ file compatibility and offline source tests (no SDR required)."""
from datetime import datetime, timezone

import numpy as np
import pytest

from meteorrx.iq_recording import FileIqSource, IqRecorder


def test_sigmf_iq_round_trip_in_blocks(tmp_path):
    when = datetime(2026, 12, 26, 3, 4, tzinfo=timezone.utc)
    original = np.array([0, .25 + .5j, -.75 - .125j, 1 - 1j, 0.03125j], np.complex64)
    path = str(tmp_path / "pass")
    writer = IqRecorder(path, 1_200_000, 137_500_000, when,
                        {"satellite": "METEOR-M2 4", "mode": "auto"})
    writer.write(original[:2])
    writer.write(original[2:])
    writer.close()

    source = FileIqSource(path + ".sigmf-meta")
    assert source.sample_rate == 1_200_000
    assert source.center_hz == 137_500_000
    assert source.start_utc == when
    assert source.details["samples_written"] == len(original)
    source.start()
    chunks = [source.read(2), source.read(2), source.read(2)]
    assert source.read(2) is None
    source.stop()
    np.testing.assert_allclose(np.concatenate(chunks), original, atol=1 / 32767)


def test_replay_rejects_truncated_complex_sample(tmp_path):
    path = str(tmp_path / "pass")
    writer = IqRecorder(path, 1_200_000, 137_500_000,
                        datetime.now(timezone.utc), {})
    writer.write(np.array([.1 + .2j], np.complex64))
    writer.close()
    with open(path + ".sigmf-data", "ab") as f:
        f.write(b"x")
    with pytest.raises(ValueError, match="incomplete"):
        FileIqSource(path + ".sigmf-data")


def test_replay_session_uses_file_and_reaches_eof(tmp_path):
    from meteorrx import orbit
    from meteorrx.engine import Session

    path = str(tmp_path / "replay")
    writer = IqRecorder(path, 1_200_000, 137_500_000,
                        datetime.now(timezone.utc), {"satellite": "METEOR-M2 4"})
    writer.write(np.zeros(4096, np.complex64))
    writer.close()

    class Cfg:
        output_dir = str(tmp_path)
        data_dir = str(tmp_path)

        @staticmethod
        def get(_section, _key, fallback=None):
            return fallback

        @staticmethod
        def getf(_section, _key, fallback=0.0):
            return fallback

        @staticmethod
        def getb(_section, _key, fallback=False):
            return fallback

    class Engine:
        cfg = Cfg()
        observer = orbit.Observer(0, 0, 0)
        audio = None
        log = staticmethod(lambda _msg: None)

    source = FileIqSource(path)
    session = Session(Engine(), orbit.Satellite("METEOR-M2 4", 0, [137.9]),
                      None, "72k", True, replay_source=source)
    try:
        assert session.step() is True
        assert session.step() is False
        assert source.samples_read == 4096
        assert session.recording
    finally:
        session.finish()


def test_live_session_saves_pre_dsp_iq_even_without_frame_lock(tmp_path, monkeypatch):
    from meteorrx import orbit, sdr
    from meteorrx.engine import Session

    block = np.full(4096, .125 + .25j, np.complex64)

    class FakeSource(sdr.Source):
        name = "test SDR"
        sample_rate = 1_200_000
        center_hz = 137_500_000

        def __init__(self):
            self.reads = 0

        def read(self, _max_samples):
            self.reads += 1
            return block if self.reads == 1 else None

    class Cfg:
        output_dir = str(tmp_path / "output")
        data_dir = str(tmp_path / "data")

        @staticmethod
        def get(_section, _key, fallback=None):
            return fallback

        @staticmethod
        def getf(_section, _key, fallback=0.0):
            return fallback

        @staticmethod
        def getb(section, key, fallback=False):
            return True if (section, key) == ("recording", "save_raw_iq") else fallback

    class Engine:
        cfg = Cfg()
        observer = orbit.Observer(0, 0, 0)
        audio = None
        log = staticmethod(lambda _msg: None)

    monkeypatch.setattr(sdr, "open_source", lambda _cfg: FakeSource())
    monkeypatch.setattr(Session, "_calibration", lambda *_: None)
    session = Session(Engine(), orbit.Satellite("METEOR-M2 4", 0, [137.9]), None, "72k", True)
    try:
        assert session.step() is True
        assert session.step() is False
    finally:
        session.finish()
    saved = FileIqSource(session.iq_recorder.data_path)
    assert saved.total_samples == len(block)
    saved.start()
    np.testing.assert_allclose(saved.read(len(block)), block, atol=1 / 32767)
    saved.stop()
