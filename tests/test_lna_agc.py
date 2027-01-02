from meteorrx.lna_agc import LnaAgc, ValidFrameGate


def run_sweep(control, scores, seconds=7):
    changes = []
    for i in range(seconds * 10):
        state = control.update(i / 10, True, scores[control.current])
        if state is not None:
            changes.append(state)
    return changes


def test_selects_better_neighbour_and_respects_hysteresis():
    control = LnaAgc(0, 9)
    changes = run_sweep(control, {3: 7, 4: 8, 5: 10, 6: 10})
    assert changes[:2] == [3, 5]
    assert control.stable == 5
    assert control.best_snr == 10
    control = LnaAgc(0, 9)
    run_sweep(control, {3: 8.3, 4: 8, 5: 8.4})
    assert control.stable == 4


def test_loss_restores_default_once_and_limits_are_respected():
    control = LnaAgc(0, 9)
    run_sweep(control, {3: 7, 4: 8, 5: 10, 6: 10})
    assert control.current != 4
    assert control.update(8, False, 0) == 4
    assert control.update(13, False, 0) is None
    assert control.current == 4
    assert control.best_snr is None
    limited = LnaAgc(0, 3)
    assert limited.initial == 3
    assert all(0 <= state <= 3 for state in run_sweep(limited, {2: 5, 3: 6}))


def test_clipping_reduces_gain_and_holds_before_retesting():
    control = LnaAgc(0, 9)
    assert control.update(0, True, 8, clipped=True) == 5
    assert control.update(1, True, 8, clipped=True) is None
    assert control.update(4, True, 8, clipped=True) == 6
    assert control.update(5, True, 8) is None


def test_gate_requires_recent_valid_frames_and_expires():
    gate = ValidFrameGate()
    assert not gate.update(0, 0)
    assert not gate.update(1, 1)
    assert not gate.update(4, 2)
    assert gate.update(4.5, 4)
    assert not gate.update(7, 4)
    assert not gate.update(8, 0)
    assert gate.update(9, 3)


def test_gate_does_not_count_frames_decoded_before_it_started():
    gate = ValidFrameGate()
    assert not gate.update(0, 100)
    assert not gate.update(1, 100)
    assert gate.update(2, 103)


def test_noise_and_clipping_do_not_move_lna_without_valid_signal():
    control = LnaAgc(0, 9)
    for now in range(20):
        assert control.update(now, False, 25, clipped=True) is None
    assert control.current == 4
