#!/usr/bin/env python3
"""SoapySDR worker process of METEOR-X.

SoapySDR modules are native code (SoapySDRPlay3, UHD, BladeRF ...). Running them in a process of their own keeps
a driver crash from taking the whole program down: METEOR-X sees the worker end and reports why.

    soapy_worker.py '<json config>'      mode "enumerate": prints the devices found, then exits
                                         mode "stream":    opens the receiver, then obeys the commands on stdin

Protocol on stdout, binary frames:  kind (1 byte)  length (uint32 little endian)  payload
    b"J" JSON event      b"D" complex64 samples (little endian)
Commands on stdin, one JSON object per line:  {"cmd": "start"} | {"cmd": "gain", "gain_db": 30} | {"cmd": "stop"}
Everything else (logs, driver output, crash tracebacks) goes to stderr.
"""
import faulthandler
import glob
import importlib
import json
import os
import select
import shutil
import struct
import sys
import tempfile
import threading
import time

faulthandler.enable()                      # a native crash prints the Python stack on stderr

# the protocol owns the real stdout; whatever a native library prints on fd 1 goes to stderr
_OUT = os.fdopen(os.dup(1), "wb", buffering=0)
os.dup2(2, 1)
sys.stdout = sys.stderr

_LOCK = threading.Lock()
_TMP = None                                # directory of module links (restrict_modules)


def cleanup():
    """Drop the module links: once SoapySDR has loaded the modules (first device call) they are no longer needed."""
    global _TMP
    if _TMP:
        shutil.rmtree(_TMP, ignore_errors=True)
        _TMP = None


def bye(code: int):
    """Leave at once: no interpreter shutdown, a driver module may crash while unloading."""
    cleanup()
    os._exit(code)


STREAM_CHUNK = 65536
NO_DATA_S = 4.0


class Err(Exception):
    pass


def send(kind: bytes, payload: bytes):
    with _LOCK:
        try:
            _OUT.write(kind + struct.pack("<I", len(payload)) + payload)
        except (BrokenPipeError, OSError):
            bye(0)                    # METEOR-X is gone


def send_json(obj: dict):
    send(b"J", json.dumps(obj).encode("utf-8"))


def log(msg: str):
    """A line for the METEOR-X log window."""
    send_json({"event": "log", "msg": msg})


def load():
    """The SoapySDR module (METEORX_SOAPY_MODULE=module:attr substitutes another one: tests only). The bindings of
    the distribution live in the system dist-packages, which a virtual environment does not see: look there too."""
    sub = os.environ.get("METEORX_SOAPY_MODULE")
    if sub:
        name, _, attr = sub.partition(":")
        mod = importlib.import_module(name)
        return getattr(mod, attr) if attr else mod
    try:
        import SoapySDR as mod  # noqa: N813
        return mod
    except ImportError:
        pass
    minor = sys.version_info.minor
    dirs = ["/usr/lib/python3/dist-packages", "/usr/local/lib/python3/dist-packages",
            f"/usr/lib/python3.{minor}/dist-packages", f"/usr/local/lib/python3.{minor}/dist-packages"]
    dirs += sorted(glob.glob("/usr/lib/*/python3/dist-packages"))
    for d in dirs:
        if not os.path.isfile(os.path.join(d, "SoapySDR.py")):
            continue
        sys.path.append(d)
        try:
            import SoapySDR as mod  # noqa: N813
            return mod
        except ImportError:
            pass
        finally:
            try:
                sys.path.remove(d)         # keep the system packages (numpy ...) from shadowing ours
            except ValueError:
                pass
    raise Err("SoapySDR Python bindings not found: install them with  sudo apt install python3-soapysdr "
              "soapysdr-tools  plus the SoapySDR module of your receiver (e.g. soapysdr-module-all)")


# driver name -> text found in the file name of its SoapySDR module, where they differ
MODULE_ALIAS = {"lime": "lms7", "pluto": "plutosdr", "redpitaya": "redpitaya", "miri": "miri"}


def restrict_modules(S, names):
    """Make SoapySDR load only the modules of the drivers in use. By default it loads EVERY installed module on
    the first call, and a single faulty one (a UHD or audio module for instance) can abort the whole process.
    Nothing is restricted when no name is given or no module file matches."""
    global _TMP
    if any(str(n).strip() == "*" for n in names):
        return                                             # explicitly: load everything
    names = [MODULE_ALIAS.get(n.strip().lower(), n.strip().lower()) for n in names if n and n.strip()]
    if not names or not hasattr(S, "listModules"):
        return
    try:
        files = [str(f) for f in S.listModules()]
    except Exception:  # noqa: BLE001
        return
    chosen = [f for f in files if any(n in os.path.basename(f).lower() for n in names)]
    if not chosen:
        return
    _TMP = tempfile.mkdtemp(prefix="meteorx-soapy-")
    for f in chosen:
        try:
            os.symlink(f, os.path.join(_TMP, os.path.basename(f)))
        except OSError:
            pass
    os.environ["SOAPY_SDR_PLUGIN_PATH"] = _TMP                       # only these ...
    os.environ["SOAPY_SDR_ROOT"] = os.path.join(_TMP, "none")        # ... and no default module directory
    print(f"[meteorx] SoapySDR modules loaded: {', '.join(os.path.basename(f) for f in chosen)}", file=sys.stderr)


def parse_args(text) -> dict:
    if isinstance(text, dict):
        return {str(k): str(v) for k, v in text.items()}
    out = {}
    for part in (text or "").replace(";", ",").split(","):
        if "=" in part:
            k, v = part.split("=", 1)
            if k.strip():
                out[k.strip()] = v.strip()
    return out


def parse_args_list(text) -> list:
    return [p.strip() for p in (text or "").replace(";", ",").split(",") if p.strip()]


def kw_of(r) -> dict:
    try:
        return {str(k): str(r[k]) for k in r.keys()}
    except Exception:  # noqa: BLE001
        try:
            return {str(k): str(v) for k, v in dict(r).items()}
        except Exception:  # noqa: BLE001
            return {}


def try_(fn, default=None):
    try:
        return fn()
    except Exception:  # noqa: BLE001
        return default


def call(what, fn, *args):
    try:
        return fn(*args)
    except Exception as e:  # noqa: BLE001
        raise Err(f"SoapySDR {what}: {e}") from e


class Receiver:
    def __init__(self, S, cfg: dict):
        import numpy as np
        self.np = np
        self.S = S
        self.RX = S.SOAPY_SDR_RX
        self.notes = []
        self.overflows = 0
        self.stream = None
        self.stop_evt = threading.Event()
        self.sample_rate = float(cfg["sample_rate"])
        self.center_hz = float(cfg["center_hz"])
        self.gain_elements = []
        for k, v in parse_args(cfg.get("gain_elements", "")).items():
            try:
                self.gain_elements.append((k, float(v)))
            except ValueError:
                raise Err(f"soapy_gain_elements: '{k}={v}' is not a number") from None
        self.agc = bool(cfg.get("agc"))
        self.last_gain_db = float(cfg.get("gain_db", 30.0))
        self.applied = {}

        sel = parse_args(cfg.get("device_args", ""))
        sel.update(parse_args(cfg.get("extra_args", "")))          # the user's arguments win
        restrict_modules(S, parse_args_list(cfg.get("modules", "")) or [sel.get("driver", "")])
        if not sel:
            found = [kw_of(r) for r in S.Device.enumerate("")]
            if not found:
                raise Err("No SoapySDR device found (plugged in? SoapySDR module installed? try  SoapySDRUtil "
                          "--find)")
            sel = found[0]
        self.sel = sel
        self.dev = self.open_device(S, sel)
        dev = self.dev
        self.hw = try_(dev.getHardwareKey, "") or ""
        self.drv = try_(dev.getDriverKey, sel.get("driver", "")) or ""
        self.notes.append(f"SoapySDR {try_(S.SoapySDR_getLibVersion, '?')}, driver {self.drv}, "
                          f"hardware {self.hw or '?'} (worker pid {os.getpid()})")
        self.configure(cfg)

    # ------------------------------------------------------------------ open
    @staticmethod
    def open_device(S, sel: dict):
        """Open a receiver, trying the ways that are known to work: the argument string the way SoapySDRUtil gives it,
        the dictionary, the driver alone, and what enumerate() returns, complete (a SoapyRemote device needs more
        than driver / serial / remote). The first one that works wins; every failure is reported."""
        errors, found = [], []
        text = ",".join(f"{k}={v}" for k, v in sel.items())
        try:
            found = [kw_of(r) for r in S.Device.enumerate(sel)]
        except Exception as e:  # noqa: BLE001
            errors.append(f"enumerate: {e}")
        if not found:                                      # filter too strict (serial, prefixed keys ...)
            relaxed = {k: sel[k] for k in ("driver", "remote") if k in sel}
            if relaxed and relaxed != sel:
                try:
                    found = [kw for kw in (kw_of(r) for r in S.Device.enumerate(relaxed))
                             if not sel.get("serial") or kw.get("serial", sel["serial"]) == sel["serial"]]
                except Exception as e:  # noqa: BLE001
                    errors.append(f"enumerate {relaxed}: {e}")
        variants = []
        if sel.get("driver") == "remote":                  # needs the complete enumerated result
            variants += [("enumerated", found[0])] if found else []
            variants += [("string", text), ("dict", sel)]
        else:
            variants += [("string", text), ("dict", sel)]
            if sel.get("driver"):
                variants.append(("driver only", f"driver={sel['driver']}"))
            variants += [("enumerated", found[0])] if found else []
        for name, args in variants:
            try:
                dev = S.Device(args)
                if errors:
                    print(f"[meteorx] opened with '{name}' after: {'; '.join(errors)[:300]}", file=sys.stderr)
                return dev
            except Exception as e:  # noqa: BLE001
                errors.append(f"{name}: {e}")
        hint = ""
        if sel.get("driver") == "remote":
            hint = (" SoapyRemote: the server (SoapySDRServer) must be reachable and able to open the receiver "
                    "itself - not used by another program, SDRplay service running on its host.")
        raise Err(f"SoapySDR cannot open {sel}: " + "; ".join(errors[-4:]) +
                  f" (enumerate found {len(found)} matching device(s)).{hint or ' Used by another program, or the '
                  'SoapySDR module of this receiver is missing? Run  meteor-x-soapy-check  for details.'}")

    # ------------------------------------------------------------------ setup
    def configure(self, cfg):
        dev, RX = self.dev, self.RX
        wanted = self.sample_rate
        rates = try_(lambda: [float(r) for r in dev.listSampleRates(RX, 0)], []) or []
        if rates and not any(abs(r - wanted) < 1 for r in rates):
            wanted = min(rates, key=lambda r: abs(r - wanted))
            self.notes.append(f"sample rate {wanted:.0f} S/s is the nearest the receiver offers "
                              f"(asked {self.sample_rate:.0f})")
        call("sample rate", dev.setSampleRate, RX, 0, wanted)
        actual = float(try_(lambda: dev.getSampleRate(RX, 0), wanted) or wanted)
        if abs(actual - wanted) > 1:
            self.notes.append(f"sample rate {actual:.0f} S/s (asked {wanted:.0f})")
        self.sample_rate = actual
        bw = float(cfg.get("bandwidth") or 0)
        if bw > 0:
            try:
                dev.setBandwidth(RX, 0, bw)
            except Exception as e:  # noqa: BLE001
                self.notes.append(f"bandwidth {bw:.0f} Hz not set ({e})")
        antenna = cfg.get("antenna") or ""
        ants = try_(lambda: list(dev.listAntennas(RX, 0)), []) or []
        if antenna and antenna.lower() not in ("auto", "default"):
            match = next((a for a in ants if a.lower() == antenna.lower()), None)
            if match is None:
                raise Err(f"SoapySDR antenna '{antenna}' not available (choices: {', '.join(ants) or 'none'})")
            call("antenna", dev.setAntenna, RX, 0, match)
        if ants:
            self.notes.append(f"antenna {try_(lambda: dev.getAntenna(RX, 0), '') or '?'} "
                              f"(available: {', '.join(ants)})")
        call("frequency", dev.setFrequency, RX, 0, self.center_hz)
        if try_(lambda: dev.hasGainMode(RX, 0), False):
            try_(lambda: dev.setGainMode(RX, 0, self.agc))
        elif self.agc:
            self.notes.append("this receiver has no automatic gain control")
        stages = []
        for n in try_(lambda: list(dev.listGains(RX, 0)), []) or []:
            r = try_(lambda n=n: dev.getGainRange(RX, 0, n))
            stages.append(f"{n} {r.minimum():g}..{r.maximum():g}" if r is not None else str(n))
        if stages:
            self.notes.append("gain stages: " + ", ".join(stages))
        self.gain_desc = self.agc_text() if self.agc else self.apply_gain(float(cfg["gain_db"]))
        for k, v in parse_args(cfg.get("settings", "")).items():
            try:
                dev.writeSetting(k, v)
                self.notes.append(f"setting {k} = {v}")
            except Exception as e:  # noqa: BLE001
                self.notes.append(f"setting {k} = {v} rejected ({e})")

    def apply_gain(self, gain_db: float) -> str:
        dev, RX = self.dev, self.RX
        if self.gain_elements:
            return self.apply_elements()
        rng = try_(lambda: dev.getGainRange(RX, 0))
        g = float(gain_db)
        if rng is not None:
            g = min(max(g, rng.minimum()), rng.maximum())
        call("gain", dev.setGain, RX, 0, g)
        return f"{g:g} dB"

    def agc_text(self) -> str:
        """AGC on: the receiver sets the IF stage itself; the other stages (the LNA) stay manual."""
        if self.gain_elements:
            rest = self.apply_elements(skip=("IFGR",))
            return "AGC" + (", " + rest if rest else "")
        return "AGC"

    def apply_elements(self, skip=()) -> str:
        """Named gain stages (IFGR / RFGR for SDRplay, LNA / VGA ... elsewhere), each limited to its own range and
        read back from the receiver."""
        dev, RX = self.dev, self.RX
        parts = []
        for name, val in self.gain_elements:
            if name in skip:
                continue
            rng = try_(lambda n=name: dev.getGainRange(RX, 0, n))
            if rng is not None:
                val = min(max(val, rng.minimum()), rng.maximum())
            if self.applied.get(name) != val:                  # the SDRplay module waits for each change: skip no-ops
                call(f"gain {name}", dev.setGain, RX, 0, name, float(val))
                self.applied[name] = val
            got = try_(lambda n=name: dev.getGain(RX, 0, n))
            parts.append(f"{name} {val:g}" + (f" (receiver reports {got:g})"
                                              if got is not None and abs(float(got) - float(val)) > 0.5 else ""))
        return ", ".join(parts)

    def set_gain(self, gain_db=None, elements=None) -> str:
        if elements:                                   # {"IFGR": 40, "RFGR": 4}: change these stages, keep the others
            cur = dict(self.gain_elements)
            for k, v in elements.items():
                cur[str(k)] = float(v)
            self.gain_elements = list(cur.items())
            self.gain_desc = self.agc_text() if self.agc else self.apply_elements()
        elif self.agc or self.gain_elements:
            return self.gain_desc
        elif gain_db is not None:
            self.last_gain_db = float(gain_db)
            self.gain_desc = self.apply_gain(self.last_gain_db)
        return self.gain_desc

    def set_agc(self, enabled: bool, elements=None) -> str:
        dev, RX = self.dev, self.RX
        if not try_(lambda: dev.hasGainMode(RX, 0), False):
            raise Err("this receiver has no automatic gain control")
        if elements:
            cur = dict(self.gain_elements)
            cur.update({str(k): float(v) for k, v in elements.items()})
            self.gain_elements = list(cur.items())
        call("gain mode", dev.setGainMode, RX, 0, bool(enabled))
        self.agc = bool(enabled)
        self.applied = {}                              # the module moved the IF stage by itself: write it again
        self.gain_desc = self.agc_text() if self.agc else self.apply_gain(self.last_gain_db)
        return self.gain_desc

    def info(self) -> dict:
        ident = dict(self.sel)
        if self.hw and "hardware" not in ident:
            ident["hardware"] = self.hw
        stages = {}
        for n in try_(lambda: list(self.dev.listGains(self.RX, 0)), []) or []:
            r = try_(lambda n=n: self.dev.getGainRange(self.RX, 0, n))
            if r is not None:
                stages[str(n)] = [float(r.minimum()), float(r.maximum())]
        return {"event": "ready", "sample_rate": self.sample_rate, "gain_desc": self.gain_desc, "stages": stages,
                "notes": self.notes, "driver_key": self.drv, "hardware_key": self.hw, "sel": self.sel,
                "identity_kw": ident}

    # ------------------------------------------------------------------ streaming
    def start(self):
        S, dev = self.S, self.dev
        self.stream = call("stream setup", dev.setupStream, self.RX, S.SOAPY_SDR_CF32, [0])
        r = dev.activateStream(self.stream)
        if r != 0:
            raise Err(f"SoapySDR stream start: {S.SoapySDR_errToStr(r)} ({r})")
        dev, RX = self.dev, self.RX
        bw = try_(lambda: dev.getBandwidth(RX, 0))
        log(f"SoapySDR stream active: RF {try_(lambda: dev.getFrequency(RX, 0), 0) / 1e6:.4f} MHz "
            f"(asked {self.center_hz / 1e6:.4f}), {try_(lambda: dev.getSampleRate(RX, 0), 0) / 1e6:.3f} MS/s"
            + (f", bandwidth {bw / 1e3:.0f} kHz" if bw else "") + f", gain {self.gain_desc}")
        threading.Thread(target=self._guarded_run, name="soapy-stream", daemon=True).start()

    def _guarded_run(self):
        try:
            self._run()
        except Exception as e:  # noqa: BLE001
            send_json({"event": "error", "msg": str(e) or e.__class__.__name__})
            time.sleep(0.2)
            bye(3)

    def _run(self):
        S, dev, st, np = self.S, self.dev, self.stream, self.np
        mtu = int(try_(lambda: dev.getStreamMTU(st), 0) or 0)
        n_req = min(STREAM_CHUNK, mtu) if mtu > 0 else STREAM_CHUNK
        buf = np.empty(STREAM_CHUNK, np.complex64)
        fails = 0
        t_last = t_stat = t_first = time.monotonic()
        acc = {"n": 0, "pow": 0.0, "peak": 0.0, "zero": 0, "nan": 0}
        reports = [0.8, 12.0]                      # seconds after the start: first look, then once settled
        while not self.stop_evt.is_set():
            sr = dev.readStream(st, [buf], n_req, 0, 500000)
            n = sr.ret
            now = time.monotonic()
            if n > 0:
                fails = 0
                t_last = now
                if reports:
                    x = buf[:n]
                    bad = ~np.isfinite(x)
                    acc["nan"] += int(bad.sum())
                    if bad.any():
                        x = np.where(bad, 0, x)
                    a2 = (x.real.astype(np.float64) ** 2 + x.imag.astype(np.float64) ** 2)
                    acc["n"] += n
                    acc["pow"] += float(a2.sum())
                    acc["peak"] = max(acc["peak"], float(np.sqrt(a2.max())))
                    acc["zero"] += int((a2 == 0).sum())
                    if now - t_first >= reports[0]:
                        reports.pop(0)
                        rms = np.sqrt(acc["pow"] / max(acc["n"], 1))
                        db = 20 * np.log10(rms) if rms > 0 else -200.0
                        zp = 100.0 * acc["zero"] / max(acc["n"], 1)
                        msg = (f"SoapySDR signal level: {db:.1f} dBFS rms, peak {acc['peak']:.4f}, "
                               f"{zp:.1f} % zero samples" + (f", {acc['nan']} invalid samples" if acc["nan"] else ""))
                        if db < -100 or zp > 50 or acc["nan"]:
                            msg = ("WARNING: " + msg + " - the receiver delivers no real signal: check the gain "
                                   "stages (IFGR / RFGR), the antenna, the sample rate")
                        log(msg)
                        acc.update(n=0, pow=0.0, peak=0.0, zero=0, nan=0)
                send(b"D", buf[:n].tobytes())
            elif n == S.SOAPY_SDR_TIMEOUT:
                if now - t_last > NO_DATA_S:
                    raise Err(f"no samples from the SoapySDR receiver for {NO_DATA_S:.0f} s")
            elif n == S.SOAPY_SDR_OVERFLOW:
                self.overflows += 1            # the host was too slow: samples lost, keep going
            else:
                fails += 1
                if fails > 5:
                    raise Err(f"SoapySDR stream read failed: {S.SoapySDR_errToStr(n)} ({n})")
            if now - t_stat >= 2.0:
                t_stat = now
                send_json({"event": "stats", "overflows": self.overflows})

    def close(self):
        self.stop_evt.set()
        time.sleep(0.15)
        try:
            if self.stream is not None:
                self.dev.deactivateStream(self.stream)
                self.dev.closeStream(self.stream)
        except Exception:  # noqa: BLE001
            pass
        self.stream = None
        self.dev = None


def main():
    cfg = json.loads(sys.argv[1])
    try:
        S = load()
        if cfg.get("mode") == "enumerate":
            filt = parse_args(cfg.get("args", ""))
            restrict_modules(S, parse_args_list(cfg.get("modules", "")) or [filt.get("driver", "")])
            found = [kw_of(r) for r in S.Device.enumerate(filt if filt else "")]
            cleanup()
            send_json({"event": "devices", "devices": found})
            bye(0)
        rx = Receiver(S, cfg)
    except Err as e:
        cleanup()
        send_json({"event": "error", "msg": str(e)})
        time.sleep(0.2)
        bye(2)
    except Exception as e:  # noqa: BLE001
        cleanup()
        send_json({"event": "error", "msg": f"{e.__class__.__name__}: {e}"})
        time.sleep(0.2)
        bye(2)
    cleanup()
    send_json(rx.info())
    buf, eof = b"", False
    while not eof:
        chunk = os.read(0, 65536)                  # EOF = METEOR-X has gone: shut down
        if not chunk:
            break
        buf += chunk
        while select.select([0], [], [], 0)[0]:    # whatever else is already waiting
            more = os.read(0, 65536)
            if not more:
                eof = True
                break
            buf += more
        lines = buf.split(b"\n")
        buf = lines.pop()
        cmds = []
        for line in lines:
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if msg.get("cmd") == "gain" and cmds and cmds[-1].get("cmd") == "gain":
                prev = cmds[-1]                    # a slider drag sends many: only the newest state matters
                els = dict(prev.get("elements") or {})
                els.update(msg.get("elements") or {})
                prev["elements"] = els or None
                if msg.get("gain_db") is not None:
                    prev["gain_db"] = msg["gain_db"]
            else:
                cmds.append(msg)
        for msg in cmds:
            cmd = msg.get("cmd")
            try:
                if cmd == "start":
                    rx.start()
                elif cmd == "gain":
                    send_json({"event": "gain", "desc": rx.set_gain(msg.get("gain_db"), msg.get("elements"))})
                elif cmd == "agc":
                    send_json({"event": "gain", "desc": rx.set_agc(bool(msg.get("enabled")), msg.get("elements"))})
                elif cmd == "stop":
                    eof = True
                    break
            except Exception as e:  # noqa: BLE001
                send_json({"event": "gain_error" if cmd == "gain" else "error", "msg": str(e)})
                if cmd != "gain":
                    time.sleep(0.2)
                    bye(3)
    rx.close()
    bye(0)                                # no interpreter shutdown: driver modules may crash while unloading


if __name__ == "__main__":
    main()
