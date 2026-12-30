"""Automatic relative signal baseline for the currently selected SDR."""
from __future__ import annotations

import os
import threading

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QDialog, QLabel, QPushButton, QVBoxLayout

from . import calib, sdr


class AutoSignalCalibrationDialog(QDialog):
    def __init__(self, cfg, profile: dict, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.profile = profile
        self.job = None
        self.setWindowTitle("METEOR-X – Automatic signal calibration")
        self.resize(520, 180)
        layout = QVBoxLayout(self)
        intro = QLabel(
            "Measuring a relative signal baseline for this receiver and its current gain. "
            "Leave the antenna and preamp as normally used. Run this between satellite passes. "
            "This does not calibrate absolute dBm or repair USB sample loss."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.status = QLabel("Connecting to " + profile["name"] + "…")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.close_button = QPushButton("Close")
        self.close_button.setEnabled(False)
        self.close_button.clicked.connect(self.accept)
        layout.addWidget(self.close_button)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._poll)
        QTimer.singleShot(0, self._start)

    def _start(self):
        box = {}

        def work():
            source = None
            try:
                source = sdr.open_source(self.cfg)
                ident = getattr(source, "identity", None)
                if ident is None or ident.key != self.profile["identity"]["key"]:
                    raise ValueError("The connected SDR does not match the selected receiver profile")
                source.start()
                iq = calib.capture(source, 2.0, settle=0.6)
                value = calib.measure_idle_baseline(iq, source.sample_rate, source.center_hz)
                health = source.health() or {}
                box["result"] = (value, health)
            except Exception as exc:  # noqa: BLE001
                box["error"] = str(exc) or exc.__class__.__name__
            finally:
                if source is not None:
                    try:
                        source.stop()
                    except Exception:  # noqa: BLE001
                        pass

        thread = threading.Thread(target=work, name="relative-signal-calibration", daemon=True)
        self.job = (thread, box)
        thread.start()
        self.timer.start(100)

    def _poll(self):
        if self.job is None:
            return
        thread, box = self.job
        if thread.is_alive():
            return
        self.timer.stop()
        self.job = None
        self.close_button.setEnabled(True)
        if "error" in box:
            self.status.setText("Calibration failed: " + box["error"])
            return
        value, health = box["result"]
        try:
            store = calib.CalStore(os.path.join(self.cfg.data_dir, "calibration.json"))
            store.put_relative(calib.relative_key(self.cfg, self.profile), value,
                               health.get("ratio"), health.get("dropped", 0))
        except Exception as exc:  # noqa: BLE001
            self.status.setText("Could not save calibration: " + str(exc))
            return
        note = "" if not health.get("dropped") else f" ({health['dropped']} samples dropped during test)"
        self.status.setText(
            f"Relative baseline saved: {value:.1f} dBFS/Hz for {self.profile['name']}.{note}\n"
            "Use the same gain and preamp settings for comparable readings."
        )

    def reject(self):
        if self.job is None:
            super().reject()
