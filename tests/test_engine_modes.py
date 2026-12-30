"""Automatic pass mode selection and stream warning wording."""
from datetime import timedelta
from types import SimpleNamespace

import pytest

from meteorrx.engine import Engine, Session, utcnow


@pytest.mark.parametrize(("sat_mode", "chosen_mode", "expected"), [
    ("auto", "72k", "72k"),
    ("auto", "auto", "auto"),
    ("80k", "72k", "80k"),
])
def test_automatic_pass_uses_chosen_mode_unless_satellite_is_fixed(sat_mode, chosen_mode, expected):
    sat = SimpleNamespace(name="METEOR-M2 3", mode=sat_mode)
    now = utcnow()
    pas = SimpleNamespace(sat=sat, aos=now - timedelta(seconds=10),
                          los=now + timedelta(minutes=10), max_el=30)
    opened = []
    engine = Engine.__new__(Engine)
    engine.auto = True
    engine.passes = [pas]
    engine.cfg = SimpleNamespace(
        getf=lambda section, key, default: default,
        get=lambda section, key, default: chosen_mode)
    engine.log = lambda message: None
    engine._open_session = lambda *args, **kwargs: opened.append((args, kwargs))

    engine._maybe_arm()

    assert opened[0][0][2] == expected
    assert engine.passes == []


def test_sample_drop_warning_does_not_blame_pc_or_recommend_current_mode():
    messages = []
    session = Session.__new__(Session)
    session.source = SimpleNamespace(sample_rate=1_200_000,
                                     health=lambda: {"ratio": 1.0, "dropped": 2_228_224})
    session.mode = "72k"
    session.e = SimpleNamespace(log=messages.append)
    session._warned_rate = session._warned_drop = False
    session._last_dropped = 0

    session._check_stream()

    assert "1.86 s" in messages[0]
    assert "PC does not keep up" not in messages[0]
    assert "Try 72k" not in messages[0]
