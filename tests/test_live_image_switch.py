from types import SimpleNamespace

from meteorrx.gui import MainWindow


def test_new_reception_replaces_opened_image_and_invalidates_old_render():
    events = []
    old, new, later = object(), object(), object()
    window = SimpleNamespace(
        _seen_live_imager=old, _cleared_imager=old, _view_render_generation=4,
        _opened_image_path="previous.png", _pending_cadu_view=True,
        _auto_live_view="RGB 221", _live_view_imager=old, _shown="previous",
        _crop_source="previous", cfg=SimpleNamespace(get=lambda *a: "fr"),
        view=SimpleNamespace(clear_image=lambda: events.append("clear")),
        img_info=SimpleNamespace(setText=lambda *a: None, setToolTip=lambda *a: None),
        btn_full_image=SimpleNamespace(setEnabled=lambda *a: None),
        btn_clear_image=SimpleNamespace(setEnabled=lambda *a: None),
        full_image_dlg=SimpleNamespace(close=lambda: events.append("close")),
    )
    window._set_saved_image_mode = lambda path: setattr(window, "_opened_image_path", path)
    window._begin_live_image = lambda im: MainWindow._begin_live_image(window, im)
    observe = lambda im: MainWindow._observe_live_image(window, im)
    assert not observe(None)
    assert not observe(old)
    assert observe(new)
    assert window._opened_image_path is None
    assert window._shown is None and window._cleared_imager is None
    assert not window._pending_cadu_view
    assert window._view_render_generation == 5
    assert events == ["clear", "close"]
    # Opening an image deliberately during this pass remains possible.
    window._opened_image_path = "chosen.png"
    assert not observe(new)
    assert window._opened_image_path == "chosen.png"
    assert observe(later)
    assert window._opened_image_path is None
    assert window._view_render_generation == 6


def test_old_completed_render_cannot_replace_new_reception():
    window = SimpleNamespace(_view_render_generation=8,
                             engine=SimpleNamespace(last_imager=object()))
    stale = (7, None, 0, object(), {}, "old", (), "", False, False, None)
    MainWindow._finish_completed_view(window, stale)
