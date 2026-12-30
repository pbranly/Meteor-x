"""Bias-T driver acknowledgements and live receiver control, without USB hardware."""
import queue
from types import SimpleNamespace

import pytest

from meteorrx.engine import Engine
from meteorrx.profiles import DeviceId
from meteorrx.sdr import RtlSdrSource, SdrError


def _rtl_source(result):
    calls = []

    def set_bias(_dev, value):
        calls.append(value)
        return result

    source = object.__new__(RtlSdrSource)
    source.lib = SimpleNamespace(rtlsdr_set_bias_tee=set_bias)
    source.lib_path = "test-rtlsdr.dll"
    source.dev = object()
    source._bias = False
    source.identity = DeviceId("rtlsdr", "RTLSDRBlog", "Blog V4", "unit-test")
    return source, calls


def test_rtl_bias_toggles_only_after_driver_success():
    source, calls = _rtl_source(0)
    source.set_bias_tee(True)
    assert source._bias is True
    source.set_bias_tee(False)
    assert source._bias is False
    assert calls == [1, 0]


def test_rtl_bias_driver_failure_keeps_actual_state():
    source, _ = _rtl_source(-7)
    with pytest.raises(SdrError, match="driver error -7"):
        source.set_bias_tee(True)
    assert source._bias is False


def test_engine_reports_live_bias_result_without_ending_session():
    source, calls = _rtl_source(0)
    events = queue.Queue()
    commands = queue.Queue()
    commands.put(("bias_tee", {"enabled": True, "device": "rtlsdr",
                               "identity_key": source.identity.key}))
    fake = SimpleNamespace(q=commands, control_events=events,
                           session=SimpleNamespace(source=source, replay=False), log=lambda _msg: None)
    Engine._handle_commands(fake)
    assert calls == [1]
    assert events.get_nowait() == ("bias_tee", True, True, "")
    assert fake.session is not None


def test_engine_rejects_wrong_receiver_profile():
    source, calls = _rtl_source(0)
    events = queue.Queue()
    commands = queue.Queue()
    commands.put(("bias_tee", {"enabled": True, "device": "rtlsdr",
                               "identity_key": "another-dongle"}))
    fake = SimpleNamespace(q=commands, control_events=events,
                           session=SimpleNamespace(source=source, replay=False), log=lambda _msg: None)
    Engine._handle_commands(fake)
    assert calls == []
    assert events.get_nowait()[2] is False


def test_gui_checkbox_persists_and_sends_live_command():
    from meteorrx.gui import MainWindow

    settings = []
    commands = []
    store = SimpleNamespace(active={"identity": {"key": "rtlsdr|test"}},
                            active_id="rx1", update_settings=lambda *args: settings.append(args))
    cfg = SimpleNamespace(set=lambda *args: settings.append(args))
    engine = SimpleNamespace(snapshot=lambda: SimpleNamespace(state="recording"),
                             command=lambda *args, **kw: commands.append((args, kw)))
    window = SimpleNamespace(cfg=cfg, engine=engine, _device_kind=lambda: "rtlsdr",
                             _pstore=lambda: store, _save_ini=lambda: settings.append("saved"),
                             logq=queue.Queue())
    MainWindow._bias_toggled(window, True)
    assert ("sdr", "rtl_bias_tee", "yes") in settings
    assert "saved" in settings
    assert commands == [(("bias_tee",), {"device": "rtlsdr", "enabled": True,
                                        "identity_key": "rtlsdr|test"})]
