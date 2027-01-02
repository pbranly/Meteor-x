"""Slow, SNR-based LNA selection for receivers exposing an LNA state."""

import math
from collections import deque


class ValidFrameGate:
    """Require several recently decoded good frames before adjusting gain."""

    def __init__(self, window=2.0, minimum=3):
        self.window = window
        self.minimum = minimum
        self._previous = None
        self._events = deque()

    def update(self, now, frames_ok):
        if self._previous is None:
            self._previous = frames_ok
            return False
        if frames_ok < self._previous:
            self._events.clear()
            self._previous = frames_ok
        if frames_ok > self._previous:
            self._events.append((now, frames_ok - self._previous))
        self._previous = frames_ok
        while self._events and now - self._events[0][0] > self.window:
            self._events.popleft()
        return sum(count for _, count in self._events) >= self.minimum


class LnaAgc:
    """Measure adjacent states, retaining changes that improve mean SNR."""

    def __init__(self, low, high, initial=4):
        self.low, self.high = int(low), int(high)
        self.initial = max(self.low, min(self.high, int(initial)))
        self.current = self.stable = self.initial
        self.best_snr = None
        self.signal_valid = False
        self._phase = None
        self._samples = []
        self._scores = {}
        self._pending = []
        self._protect_until = 0.0

    def _move(self, state, now):
        self.current = state
        self._phase = now
        self._samples = []
        return state

    def update(self, now, signal, snr, clipped=False):
        """Return a new LNA state to apply, or None when no change is needed."""
        self.signal_valid = bool(signal and math.isfinite(snr))
        if not self.signal_valid:
            # Return to the default once when valid decoding is lost.
            self.stable = self.initial
            self.best_snr = None
            self._phase = None
            self._samples = []
            self._scores = {}
            self._pending = []
            self._protect_until = 0.0
            if self.current != self.initial:
                state = self._move(self.initial, now)
                self._phase = None
                return state
            return None

        if clipped:
            if now >= self._protect_until and self.current < self.high:
                self.stable = self.current + 1
                self.best_snr = None
                self._protect_until = now + 4
                state = self._move(self.stable, now)
                self._phase = None
                return state
            return None
        if now < self._protect_until:
            return None
        if self._phase is None:
            if self.current != self.stable:
                state = self._move(self.stable, now)
                self._phase = None
                return state
            self._phase = now
            self._scores = {}
            self._pending = [s for s in (self.stable - 1, self.stable + 1)
                             if self.low <= s <= self.high]
        elapsed = now - self._phase
        if elapsed >= 0.5:
            self._samples.append(float(snr))
        if elapsed < 2 or not self._samples:
            return None
        self._scores[self.current] = sum(self._samples) / len(self._samples)
        if self._pending:
            state = self._pending.pop(0)
            return self._move(state, now)
        baseline = self._scores.get(self.stable, float("-inf"))
        winner = max(self._scores, key=self._scores.get)
        self.best_snr = self._scores[winner]
        if self.best_snr >= baseline + 0.5:
            self.stable = winner
        self._phase = None
        if self.current != self.stable:
            state = self._move(self.stable, now)
            self._phase = None
            return state
        return None
