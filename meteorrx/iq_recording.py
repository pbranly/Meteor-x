"""SigMF complex-int16 IQ capture and file source for offline LRPT decoding."""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone

import numpy as np

from .sdr import Source


def _paths(path: str) -> tuple[str, str]:
    stem = path.removesuffix(".sigmf-data").removesuffix(".sigmf-meta")
    return stem + ".sigmf-data", stem + ".sigmf-meta"


class IqRecorder:
    """Write SDR samples before DSP changes them. One complex sample takes four bytes."""

    def __init__(self, path: str, sample_rate: float, center_hz: float,
                 start_utc: datetime, details: dict):
        self.data_path, self.meta_path = _paths(path)
        if os.path.exists(self.meta_path):
            raise FileExistsError(self.meta_path)
        self.file = open(self.data_path, "xb", buffering=1024 * 1024)
        self.samples = 0
        self.meta = {
            "global": {
                "core:datatype": "ci16_le", "core:sample_rate": float(sample_rate),
                "core:version": "1.2.0", "core:description": "METEOR-X raw SDR IQ capture",
            },
            "captures": [{"core:sample_start": 0, "core:frequency": float(center_hz),
                          "core:datetime": start_utc.astimezone(timezone.utc).isoformat()}],
            "annotations": [], "meteorx": details,
        }
        self._write_meta()

    def _write_meta(self):
        temp = self.meta_path + ".tmp"
        with open(temp, "w", encoding="utf-8") as f:
            json.dump(self.meta, f, indent=2)
        os.replace(temp, self.meta_path)

    def write(self, samples: np.ndarray):
        if not len(samples):
            return
        out = np.empty((len(samples), 2), dtype="<i2")
        out[:, 0] = np.rint(np.clip(samples.real, -1, 1) * 32767).astype("<i2")
        out[:, 1] = np.rint(np.clip(samples.imag, -1, 1) * 32767).astype("<i2")
        self.file.write(out.tobytes())
        self.samples += len(samples)

    def flush(self):
        self.file.flush()
        self.meta["meteorx"]["samples_written"] = self.samples
        self._write_meta()

    def close(self):
        if not self.file.closed:
            self.flush()
            self.file.close()


class FileIqSource(Source):
    """Read a SigMF ci16_le recording in the same blocks as an SDR."""

    def __init__(self, path: str):
        self.data_path, self.meta_path = _paths(path)
        with open(self.meta_path, "r", encoding="utf-8") as f:
            self.meta = json.load(f)
        glob = self.meta["global"]
        if glob.get("core:datatype") != "ci16_le":
            raise ValueError("IQ replay requires SigMF ci16_le samples")
        self.sample_rate = float(glob["core:sample_rate"])
        self.center_hz = float(self.meta["captures"][0]["core:frequency"])
        if self.sample_rate <= 0 or self.center_hz <= 0:
            raise ValueError("Invalid IQ sample rate or centre frequency")
        size = os.path.getsize(self.data_path)
        if size == 0 or size % 4:
            raise ValueError("IQ file is empty or contains an incomplete complex sample")
        self.total_samples = size // 4
        self.samples_read = 0
        self.details = self.meta.get("meteorx", {})
        self.start_utc = datetime.fromisoformat(self.meta["captures"][0]["core:datetime"])
        self.name = "IQ replay: " + os.path.basename(self.data_path)
        self.file = None

    def start(self):
        self.file = open(self.data_path, "rb", buffering=1024 * 1024)

    def read(self, max_samples: int) -> np.ndarray | None:
        raw = self.file.read(max(1, int(max_samples)) * 4)
        if not raw:
            return None
        pairs = np.frombuffer(raw, dtype="<i2").reshape(-1, 2)
        self.samples_read += len(pairs)
        return ((pairs[:, 0].astype(np.float32) + 1j * pairs[:, 1].astype(np.float32))
                / 32767.0).astype(np.complex64)

    def stop(self):
        if self.file is not None:
            self.file.close()
            self.file = None
