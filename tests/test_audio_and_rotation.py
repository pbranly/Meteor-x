import numpy as np
from types import SimpleNamespace

from meteorrx.audio import AUDIO_RATE, AudioMonitor, FmDiscriminator
from meteorrx.gui import MainWindow


def test_display_rotation_moves_pixels_without_changing_source():
    image = np.arange(60, dtype=np.uint8).reshape(4, 5, 3)
    original = image.copy()
    options = dict(fill=False, colour=False, infrared=False, resize=False)
    for automatic in (False, True):
        for mirror in (False, True):
            base, _ = MainWindow._transform_view(image, options, False, automatic, mirror)
            for angle in (0, 90, 180, 270):
                result = MainWindow._rotate_display(base, angle)
                np.testing.assert_array_equal(result, np.rot90(base, -angle // 90))
                assert result.flags.c_contiguous
    np.testing.assert_array_equal(image, original)


def test_finished_view_rotates_image_before_adding_horizontal_labels():
    image = np.arange(60, dtype=np.uint8).reshape(4, 5, 3)
    shown = []
    def overlay(base, *args, **kwargs):
        assert base.flags.c_contiguous
        np.testing.assert_array_equal(base, image[::-1, ::-1])
        result = base.copy()
        result[0, :2] = 255
        return result
    window = SimpleNamespace(
        enh=dict(rotation=180, coast=False, cities=True, home=False, resize=False, watermark=False),
        _rotate_display=MainWindow._rotate_display, _with_overlay=overlay,
        engine=SimpleNamespace(snapshot=lambda: SimpleNamespace(state="idle")),
        view=SimpleNamespace(show_array=lambda img, **kw: shown.append(img.copy())),
        img_info=SimpleNamespace(setText=lambda *a: None, setToolTip=lambda *a: None),
        btn_full_image=SimpleNamespace(setEnabled=lambda *a: None),
        full_image_dlg=None, t={"ch": "Ch"}, _save_auto_enhanced=lambda *a: None)
    MainWindow._finish_view(window, image, 5, SimpleNamespace(packets=1), {}, "Channel 1",
                            (1,), "Channel 1", False, False)
    assert np.all(shown[0][0, :2] == 255)
    np.testing.assert_array_equal(shown[0][1:], image[::-1, ::-1][1:])


def test_fm_audio_produces_tone_across_blocks():
    rate = 250000
    t = np.arange(rate // 2) / rate
    iq = np.exp(1j * 3 * np.sin(2 * np.pi * 1000 * t)).astype(np.complex64)
    demod = FmDiscriminator(rate)
    pcm = np.concatenate([demod.process(block) for block in np.array_split(iq, 5)])
    spectrum = np.abs(np.fft.rfft(pcm.astype(float)))
    peak_hz = np.argmax(spectrum) * AUDIO_RATE / len(pcm)
    assert abs(peak_hz - 1000) < 10
    assert np.max(np.abs(pcm)) > 100


def test_audio_errors_are_reported_and_do_not_escape():
    messages = []
    monitor = AudioMonitor(log=messages.append)
    def fail():
        raise OSError("no output")
    monitor.player_factory = fail
    monitor.set(True)
    assert not monitor.enabled and monitor.error == "no output"
    assert messages == ["Audio: no output"]


def test_audio_writes_pcm_and_reports_output_failure():
    class Output:
        def __init__(self):
            self.closed = False
            self.blocks = []
        def write(self, pcm):
            self.blocks.append(pcm)
            if len(self.blocks) > 1:
                raise OSError("device lost")
        def close(self):
            self.closed = True
    out = Output()
    monitor = AudioMonitor()
    monitor.player_factory = lambda: out
    monitor.set(True)
    iq = np.ones(25000, np.complex64)
    monitor.push(iq, 250000)
    monitor.push(iq, 250000)
    assert len(out.blocks[0]) > 0
    assert out.closed and not monitor.enabled and monitor.error == "device lost"
