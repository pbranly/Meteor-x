"""SoapySDR receivers: any device driven by a SoapySDR module (SDRplay through SoapySDRPlay3, BladeRF, UHD / USRP,
Airspy HF+, SoapyRemote, ...), through the SoapySDR Python bindings (Debian / Ubuntu: python3-soapysdr).

SoapySDR runs in a worker process of its own (soapy_worker.py): the modules are native code, and a driver that
crashes only ends the worker, METEOR-X stays up and says why. The worker streams the samples back over a pipe.

METEOR-X works without the bindings: the SoapySDR entry is then simply not offered. Receivers that METEOR-X
drives natively (RTL-SDR, SDRplay, HackRF, Airspy, LimeSDR, PlutoSDR) are not listed twice unless
`soapy_list_native` is set, but can always be opened through SoapySDR with `soapy_args` (e.g. driver=sdrplay).
"""
from __future__ import annotations

import json
import os
import queue
import signal
import struct
import subprocess
import sys
import threading
import time
from collections import deque

import numpy as np

from .sdr import SdrError, StreamSource

# SoapySDR drivers whose hardware METEOR-X already supports with its own driver code
NATIVE_DRIVERS = {"rtlsdr", "sdrplay", "hackrf", "airspy", "lime", "plutosdr"}
WORKER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "soapy_worker.py")
OPEN_TIMEOUT_S = 45.0          # opening a receiver (SDRplay API start, network devices ...)
ENUM_TIMEOUT_S = 20.0


def parse_args(text: str) -> dict:
    """'driver=sdrplay, serial=1234' -> {'driver': 'sdrplay', 'serial': '1234'}"""
    out = {}
    for part in (text or "").replace(";", ",").split(","):
        if "=" in part:
            k, v = part.split("=", 1)
            if k.strip():
                out[k.strip()] = v.strip()
    return out


def identity_of(kw: dict, index: int = -1):
    """DeviceId of an enumerated SoapySDR device. `tuner` carries the arguments that select it again."""
    from .profiles import DeviceId
    drv = kw.get("driver", "") or "soapy"
    hw = kw.get("hardware") or kw.get("product") or kw.get("model") or ""
    product = f"{drv} {hw}".strip() if hw and hw.lower() != drv.lower() else drv
    serial = kw.get("serial", "")
    sel = {"driver": drv}
    if serial:
        sel["serial"] = serial
    for k, v in kw.items():                          # SoapyRemote: where the device is
        if k.startswith("remote"):
            sel[k] = v
    return DeviceId("soapy", kw.get("manufacturer", ""), product, serial,
                    ",".join(f"{k}={v}" for k, v in sel.items()), index)


def frozen() -> bool:
    """True in a PyInstaller build: sys.executable is then the application itself, not a Python interpreter (starting
    the worker with it would open a second METEOR-X window), and the SoapySDR bindings of the system are out of reach."""
    return bool(getattr(sys, "frozen", False))


def _worker_cmd(cfg: dict) -> list[str]:
    return [sys.executable, WORKER, json.dumps(cfg)]


def _frames(stream):
    """(kind, payload) frames of the worker protocol; ends at EOF."""
    while True:
        head = stream.read(5)
        if len(head) < 5:
            return
        n = struct.unpack("<I", head[1:])[0]
        payload = stream.read(n) if n else b""
        if len(payload) < n:
            return
        yield head[:1], payload


def enumerate_soapy(extra_args: str = "", include_native: bool = False, modules: str = "") -> list:
    """Receivers found by SoapySDR (empty when the bindings or modules are missing). Done in the worker too."""
    if frozen():
        return []
    filt = parse_args(extra_args)
    try:
        r = subprocess.run(_worker_cmd({"mode": "enumerate", "args": filt, "modules": modules}), capture_output=True,
                           timeout=ENUM_TIMEOUT_S, stdin=subprocess.DEVNULL)
    except Exception:  # noqa: BLE001
        return []
    import io
    out = []
    for kind, payload in _frames(io.BytesIO(r.stdout)):
        if kind != b"J":
            continue
        try:
            msg = json.loads(payload)
        except ValueError:
            continue
        if msg.get("event") != "devices":
            continue
        for i, kw in enumerate(msg.get("devices", [])):
            if not (include_native or filt) and kw.get("driver", "").lower() in NATIVE_DRIVERS:
                continue
            out.append(identity_of(kw, i))
    return out


def _exit_reason(rc) -> str:
    if rc is None:
        return "no exit status"
    if rc < 0:
        try:
            return f"killed by {signal.Signals(-rc).name}"
        except ValueError:
            return f"killed by signal {-rc}"
    return f"exit code {rc}"


class SoapySource(StreamSource):
    def __init__(self, sample_rate: float, center_hz: float, gain_db: float, device_args: str = "",
                 extra_args: str = "", antenna: str = "", bandwidth: float = 0.0, agc: bool = False,
                 gain_elements: str = "", settings: str = "", modules: str = ""):
        if frozen():
            raise SdrError("SoapySDR needs the system Python and python3-soapysdr: it is not available in the packaged "
                           "(PyInstaller) application. Use the Debian package from packaging/linux-system-python, or "
                           "run METEOR-X from the source tree.")
        self.warning = ""
        self.notes: list[str] = []
        self.sample_rate = float(sample_rate)
        self.center_hz = float(center_hz)
        self.name = "SoapySDR"
        self.overflows = 0
        self.gain_desc = ""
        self._agc = bool(agc)
        self._has_stages = bool(parse_args(gain_elements))
        self._stage_ranges: dict = {}
        self._stage_values: dict = {}
        self._stopping = False
        self._logger = None
        self._pending_logs: list[str] = []
        self._msgs: queue.Queue = queue.Queue()
        self._stderr_tail: deque = deque(maxlen=40)
        cfg = {"mode": "stream", "sample_rate": self.sample_rate, "center_hz": self.center_hz, "gain_db": gain_db,
               "device_args": device_args, "extra_args": extra_args, "antenna": antenna, "bandwidth": bandwidth,
               "agc": bool(agc), "gain_elements": gain_elements, "settings": settings, "modules": modules}
        try:
            self.proc = subprocess.Popen(_worker_cmd(cfg), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=subprocess.PIPE)      # buffered: read(n) returns n bytes
        except OSError as e:
            raise SdrError(f"cannot start the SoapySDR worker: {e}") from e
        self._rd = threading.Thread(target=self._reader, name="soapy-reader", daemon=True)
        self._rd_err = threading.Thread(target=self._stderr_reader, name="soapy-stderr", daemon=True)
        self._rd_err.start()
        self._rd.start()
        try:
            msg = self._msgs.get(timeout=OPEN_TIMEOUT_S)
        except queue.Empty:
            self._kill()
            raise SdrError(f"SoapySDR did not open the receiver within {OPEN_TIMEOUT_S:.0f} s") from None
        if msg.get("event") != "ready":
            self._kill()
            if msg.get("event") == "eof":
                raise SdrError(self._death("SoapySDR worker ended while opening the receiver"))
            time.sleep(0.4)                                     # let the stderr reader catch up
            log = [ln for ln in self._stderr_tail if any(w in ln for w in ("ERROR", "WARN", "Fatal", "rror"))][-4:]
            raise SdrError(msg.get("msg", "SoapySDR could not open the receiver")
                           + (" | driver log: " + " | ".join(log) if log else ""))
        self.sample_rate = float(msg["sample_rate"])
        self.gain_desc = msg.get("gain_desc", "")
        self._stage_ranges = {k: (v[0], v[1]) for k, v in (msg.get("stages") or {}).items()}
        for k, v in parse_args(gain_elements).items():
            try:
                self._stage_values[k] = float(v)
            except ValueError:
                pass
        self.notes = list(msg.get("notes", []))
        sel = msg.get("sel", {})
        drv, hw = msg.get("driver_key", ""), msg.get("hardware_key", "")
        self._lna_driver = str(sel.get("driver", drv)).lower() == "sdrplay"
        self.identity = identity_of(msg.get("identity_kw", sel))
        self.name = f"SoapySDR {sel.get('driver', drv)}" + (f" {hw}" if hw and hw != drv else "") \
            + (f" SN {sel['serial'][-8:]}" if sel.get("serial") else "")
        self._init_stream()
        self._thread = self._rd            # read() watches this thread: when it ends, the stream is over

    # ------------------------------------------------------------------ worker I/O
    def _death(self, what: str) -> str:
        try:
            rc = self.proc.wait(timeout=2)
        except Exception:  # noqa: BLE001
            rc = self.proc.poll()
        lines = list(self._stderr_tail)
        head = [ln for ln in lines if "Fatal Python error" in ln][:1]        # what faulthandler says first
        tail = " | ".join(head + [ln for ln in lines[-6:] if ln not in head])
        return f"{what} ({_exit_reason(rc)})" + (f": {tail}" if tail else "")

    def _stderr_reader(self):
        try:
            for raw in iter(self.proc.stderr.readline, b""):
                line = raw.decode("utf-8", "replace").strip()
                if line:
                    self._stderr_tail.append(line)
        except Exception:  # noqa: BLE001
            pass

    def _reader(self):
        try:
            for kind, payload in _frames(self.proc.stdout):
                if kind == b"D":
                    ring = getattr(self, "ring", None)
                    if ring is not None:
                        ring.put(np.frombuffer(payload, np.complex64).copy())
                    continue
                try:
                    msg = json.loads(payload)
                except ValueError:
                    continue
                ev = msg.get("event")
                if ev == "log":
                    self._emit_log(str(msg.get("msg", "")))
                elif ev == "gain":
                    desc = str(msg.get("desc", ""))
                    if "receiver reports" in desc:
                        self._emit_log("WARNING: SoapySDR gain not taken as asked: " + desc)
                elif ev == "gain_error":
                    self._emit_log("WARNING: SoapySDR gain change failed: " + str(msg.get("msg", "")))
                elif ev == "stats":
                    self.overflows = int(msg.get("overflows", 0))
                elif ev == "error" and hasattr(self, "ring"):          # after opening: the stream failed
                    self.error = msg.get("msg", "SoapySDR stream error")
                else:
                    self._msgs.put(msg)
        except Exception as e:  # noqa: BLE001
            if not self._stopping:
                self.error = getattr(self, "error", None) or f"worker pipe: {e}"
        if not self._stopping:
            if hasattr(self, "ring"):
                self.error = self.error or self._death("the SoapySDR worker process ended unexpectedly")
            else:
                self._msgs.put({"event": "eof"})

    def set_logger(self, fn):
        """METEOR-X log function (set by the engine): what the worker reports goes to the log window."""
        self._logger = fn
        for line in self._pending_logs:
            fn(line)
        self._pending_logs = []

    def _emit_log(self, line: str):
        if self._logger is not None:
            try:
                self._logger(line)
            except Exception:  # noqa: BLE001
                pass
        else:
            self._pending_logs.append(line)

    def _send(self, obj: dict):
        try:
            self.proc.stdin.write((json.dumps(obj) + "\n").encode())
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError, ValueError):
            raise SdrError(self._death("the SoapySDR worker process is gone")) from None

    def _kill(self):
        self._stopping = True
        try:
            self.proc.kill()
            self.proc.wait(timeout=3)
        except Exception:  # noqa: BLE001
            pass
        for f in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            try:
                f.close()
            except Exception:  # noqa: BLE001
                pass

    # ------------------------------------------------------------------ Source API
    def start(self):
        self._t_start = time.monotonic()
        self._send({"cmd": "start"})

    @property
    def lna_limits(self):
        bounds = self._stage_ranges.get("RFGR") if self._lna_driver else None
        return (int(bounds[0]), int(bounds[1])) if bounds else None

    def set_lna_state(self, state: int) -> str:
        if self.lna_limits is None:
            raise SdrError("SDRplay LNA state is unavailable")
        return self.set_gain(elements={"RFGR": state})

    def set_gain(self, gain_db: float = 0.0, elements: dict | None = None, **_) -> str:
        """Live gain: `elements` = named stages {"IFGR": 40, "RFGR": 4}, else the overall gain in dB.
        The command is sent and METEOR-X goes on at once: some receivers (SDRplay) take up to half a second per
        change to confirm it, and waiting here would stop the sample flow and drop samples. With the AGC on the
        IF stage belongs to the receiver: only the other stages (the LNA) are sent."""
        if elements:
            for k, v in elements.items():
                lo, hi = self._stage_ranges.get(str(k), (None, None))
                v = float(v)
                if lo is not None:
                    v = min(max(v, lo), hi)
                self._stage_values[str(k)] = v
            if self._agc:
                elements = {k: v for k, v in elements.items() if str(k) != "IFGR"}
                if not elements:
                    return self.gain_desc
                self.gain_desc = "AGC, " + ", ".join(f"{k} {self._stage_values[str(k)]:g}" for k in elements)
            else:
                self.gain_desc = ", ".join(f"{k} {v:g}" for k, v in self._stage_values.items())
        elif self._agc or self._has_stages:              # AGC, or configured stages: stay as they are
            return self.gain_desc
        else:
            self.gain_desc = f"{float(gain_db):g} dB"
        self._send({"cmd": "gain", "gain_db": float(gain_db), "elements": elements or None})
        return self.gain_desc

    def set_agc(self, enabled: bool, elements: dict | None = None, **_) -> str:
        """Automatic gain control on / off while receiving; off: the manual stages come back."""
        self._agc = bool(enabled)
        if elements:
            for k, v in elements.items():
                self._stage_values[str(k)] = float(v)
        self.gain_desc = "AGC" if enabled else ", ".join(f"{k} {v:g}" for k, v in self._stage_values.items()) or "manual"
        self._send({"cmd": "agc", "enabled": bool(enabled), "elements": elements or None})
        return self.gain_desc

    def status(self) -> str:
        return f"overflows {self.overflows}, rate {self.sample_rate:.0f} S/s"

    def stop(self):
        self._stopping = True
        self._stop_evt.set()
        try:
            self._send({"cmd": "stop"})
        except SdrError:
            pass
        try:
            self.proc.wait(timeout=4)
        except Exception:  # noqa: BLE001
            self._kill()
        for f in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            try:
                f.close()
            except Exception:  # noqa: BLE001
                pass


def open_soapy(*args) -> SoapySource:
    """SoapySource, with one more try that loads every SoapySDR module when the restricted attempt ends in
    'no match' (the receiver's module was not among the ones kept). Arguments as SoapySource; the last one is the
    module list."""
    try:
        return SoapySource(*args)
    except SdrError as e:
        explicit = len(args) > 10 and str(args[10]).strip()
        if "no match" not in str(e) or explicit:
            raise
        try:
            return SoapySource(*(list(args[:10]) + ["*"]))
        except SdrError as e2:
            raise SdrError(f"{e2}  [tried with the driver's module only, then with every module]") from e2
