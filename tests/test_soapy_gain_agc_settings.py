"""SoapySDR receivers (isolated worker), SDRplay gain / AGC control and the all-parameters window, without hardware."""
import os
import queue
import sys
import time
from types import SimpleNamespace

import pytest

from meteorrx import config, sdr, settingsdialog, soapy
from meteorrx.engine import Engine

TESTS = os.path.dirname(os.path.abspath(__file__))


def _cfg(**sdr_keys):
    values = {("sdr", k): v for k, v in sdr_keys.items()}
    return SimpleNamespace(get=lambda sec, key, default="": values.get((sec, key), default))


def test_argument_text_and_identity():
    assert soapy.parse_args("driver=sdrplay, serial=1234") == {"driver": "sdrplay", "serial": "1234"}
    assert soapy.parse_args("") == {}
    ident = soapy.identity_of({"driver": "sdrplay", "hardware": "RSP1B", "serial": "2405210760", "label": "x"})
    assert ident.kind == "soapy" and ident.serial == "2405210760"
    assert ident.tuner == "driver=sdrplay,serial=2405210760"
    remote = soapy.identity_of({"driver": "remote", "remote": "tcp://h:55132", "remote:driver": "sdrplay"})
    assert "remote=tcp://h:55132" in remote.tuner


def test_sdrplay_behind_soapy_is_recognised():
    assert sdr.soapy_is_sdrplay(_cfg(soapy_args="driver=sdrplay"))
    assert sdr.soapy_is_sdrplay(_cfg(soapy_device="driver=remote,remote:driver=sdrplay"))
    assert not sdr.soapy_is_sdrplay(_cfg(soapy_args="driver=bladerf"))


def test_packaged_build_does_not_launch_the_worker(monkeypatch):
    """In a PyInstaller build sys.executable is the application: starting the worker with it would open a second window."""
    monkeypatch.setattr(sys, "frozen", True, raising=False)

    def boom(*a, **k):
        raise AssertionError("a process was started")
    monkeypatch.setattr(soapy.subprocess, "run", boom)
    monkeypatch.setattr(soapy.subprocess, "Popen", boom)
    assert soapy.enumerate_soapy("driver=sdrplay") == []
    with pytest.raises(sdr.SdrError, match="not available in the packaged"):
        soapy.SoapySource(2e6, 137.9e6, 30.0)


def test_native_sdrplay_gain_and_agc():
    calls = []
    src = object.__new__(sdr.SdrPlaySource)
    gain = SimpleNamespace(gRdB=40, LNAstate=3)
    ch = SimpleNamespace(tunerParams=SimpleNamespace(gain=gain), ctrlParams=SimpleNamespace(agc=SimpleNamespace(enable=0)))
    src._rx_params = SimpleNamespace(contents=ch)
    src.device = SimpleNamespace(hwVer=6, dev="D")
    src.TUNER_A = 1
    src.lib = SimpleNamespace(sdrplay_api_Update=lambda dev, t, flags, x: calls.append(flags) or 0)
    src._chk = lambda r, what: None
    src._agc_on = False
    src.set_gain(40, 3)
    assert calls == []                                   # nothing changed: nothing sent
    src.set_gain(45, 3)
    assert calls == [0x8000]                             # only the tuner gain
    src.set_agc(True)
    assert ch.ctrlParams.agc.enable == 3 and calls[-1] == 0x01000000
    src.set_gain(59, 5)                                  # the AGC stays on while the LNA state is changed
    assert src._agc_on and gain.LNAstate == 5
    src.set_agc(False, grdb=33, lna_state=2)
    assert ch.ctrlParams.agc.enable == 0 and (gain.gRdB, gain.LNAstate) == (33, 2)
    assert calls[-1] == 0x01000000 | 0x8000


def test_engine_keeps_only_the_newest_gain_command():
    e = object.__new__(Engine)
    e.q = queue.Queue()
    applied = []

    class Source:
        identity = SimpleNamespace(kind="sdrplay")

        def set_gain(self, **values):
            applied.append(values)
            return str(values)
    e.session = SimpleNamespace(source=Source())
    e.log = lambda message: None
    for g in range(30, 45):
        e.q.put(("gain", {"device": "sdrplay", "values": {"grdb": g, "lna_state": 3}}))
    e._handle_commands()
    assert applied == [{"grdb": 44, "lna_state": 3}]


def test_settings_window_reads_the_default_file():
    defaults = settingsdialog.parse_defaults()
    info = dict(defaults[("sdr", "sdrplay_grdb")], has_default=True)       # the window adds has_default per row
    assert "IF gain reduction" in info["desc"] and info["default"] == "40"
    assert settingsdialog.SettingsDialog._problem(info, "abc") == "number"
    assert settingsdialog.SettingsDialog._problem(info, "35") == ""
    boolean = dict(defaults[("sdr", "sdrplay_agc")], has_default=True)
    assert settingsdialog.SettingsDialog._problem(boolean, "maybe") != ""
    assert settingsdialog.SettingsDialog._problem(boolean, "yes") == ""


def test_soapy_receiver_end_to_end(tmp_path, monkeypatch):
    """Worker process + fake SoapySDR module: open, stream, live gain stages, AGC switch, without blocking."""
    log = tmp_path / "fake.log"
    monkeypatch.setenv("METEORX_SOAPY_MODULE", "fake_soapysdr:FakeS")
    monkeypatch.setenv("PYTHONPATH", TESTS + os.pathsep + os.environ.get("PYTHONPATH", ""))
    monkeypatch.setenv("FAKE_LOG", str(log))
    monkeypatch.setenv("FAKE_SLOW_GAIN", "0.3")            # like SoapySDRPlay3, which waits for each change
    cfg = config.load(str(tmp_path / "t.ini"))
    cfg.set("sdr", "device", "soapy")
    cfg.set("sdr", "soapy_device", "driver=sdrplay,serial=2405210760")
    cfg.set("sdr", "sdrplay_grdb", "40")
    cfg.set("sdr", "sdrplay_lna_state", "3")
    src = sdr.open_source(cfg)
    try:
        assert src.identity.kind == "soapy" and src.sample_rate == 2.0e6      # same rate as the native driver
        src.start()
        t = time.monotonic()
        for g in range(30, 40):
            src.set_gain(elements={"IFGR": g, "RFGR": 3})
        assert time.monotonic() - t < 0.2                                    # never waits for the receiver
        assert src.set_gain(elements={"IFGR": 99, "RFGR": 14}) == "IFGR 59, RFGR 9"
        got = 0
        t0 = time.monotonic()
        while time.monotonic() - t0 < 1.0:
            got += len(src.read(20000))
        assert got > 500_000
        assert src.set_agc(True) == "AGC"
        assert src.set_agc(False, elements={"IFGR": 35, "RFGR": 2}) == "IFGR 35, RFGR 2"
        time.sleep(1.5)
    finally:
        src.stop()
    lines = log.read_text().splitlines()
    assert "agc False" in lines and "agc True" in lines
    assert any(l.startswith("activate {'IFGR': 40, 'RFGR': 3}") for l in lines)   # stages written before the stream
    assert lines.count("setGain IFGR 59 (stream active)") <= 1                    # a burst is merged, not replayed
