"""Station engine: pass scheduling, SDR session, signal trigger, recording and product saving.

Runs in its own thread; the GUI sends commands through a queue and reads snapshots."""
from __future__ import annotations

import json
import os
import queue
import threading
import time
import traceback
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import numpy as np

from . import audio, dc_filter, imaging, lna_agc, orbit, outputs, pass_policy, sdr
from .iq_recording import FileIqSource, IqRecorder
from .receiver import Receiver, ReceiverConfig, dsp_from_config, warm_up


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class Snapshot:
    state: str = "idle"              # idle | waiting | armed | recording | saving
    message: str = ""
    source: str = ""
    sat: str = ""
    sat_norad: int | None = None
    mode: str = ""
    pass_info: orbit.Pass | None = None
    passes: list = None
    elevation: float | None = None
    azimuth: float | None = None
    snr_db: float = -99.0
    freq_hz: float = 0.0
    doppler_hz: float = 0.0
    loop_hz: float = 0.0
    signal: bool = False
    carrier_detected: bool = False
    vit_locked: bool = False
    vit_ber: float = 0.5
    frame_lock: bool = False
    frames_ok: int = 0
    frames_bad: int = 0
    packets: int = 0
    lrpt_mode: str = ""
    eye: tuple | None = None
    syms: np.ndarray | None = None
    spectrum: tuple | None = None
    preview: tuple | None = None
    preview_rev: int = 0
    image_imager: object | None = None  # identity of the current reception's image
    recording: bool = False
    rec_seconds: float = 0.0
    replay_fraction: float | None = None
    replay_sat: orbit.Satellite | None = None
    replay_observer: orbit.Observer | None = None
    replay_time: datetime | None = None
    out_folder: str = ""
    tle_info: str = ""
    level_dbfs: float = -999.0        # Meteor channel power (noise removed)
    n0_dbfs_hz: float = -999.0
    cal_k: float | None = None        # dBm = dBFS + cal_k when a calibration matches the settings
    lna_state: int | None = None
    lna_best_snr: float | None = None
    lna_signal_valid: bool = False
    stream_ratio: float | None = None # delivered / nominal sample rate of the SDR (1.00 = no loss)
    stream_dropped: int = 0           # samples dropped because the processing did not keep up


class Session:
    def __init__(self, engine: "Engine", sat: orbit.Satellite | None, pas: orbit.Pass | None, mode: str,
                 manual: bool, replay_source: FileIqSource | None = None):
        self.e = engine
        cfg = engine.cfg
        self.sat, self.pas, self.manual = sat, pas, manual
        self.replay = replay_source is not None
        self.source = replay_source if replay_source is not None else sdr.open_source(cfg)
        if hasattr(self.source, "set_logger"):
            self.source.set_logger(self.e.log)
        freqs = [f * 1e6 for f in (sat.freqs_hz if sat else [137.9])]
        dsp = dsp_from_config(cfg)
        rc = ReceiverConfig(sample_rate=self.source.sample_rate, center_hz=self.source.center_hz, freqs_hz=freqs,
                            mode=mode, trigger_snr_db=cfg.getf("decoder", "trigger_snr_db", 3.0),
                            ppm=(float(replay_source.details.get("ppm", 0)) if replay_source else
                                 cfg.getf("sdr", "ppm", 0.0)), dsp=dsp)
        self.rx = Receiver(rc, cadu_sink=self._cadu)
        self.dc_spike_removal = cfg.getb("decoder", "dc_spike_removal", False)
        self.dc_filter = dc_filter.DcOffsetRemover(self.source.sample_rate)
        mon = getattr(engine, "audio", None)
        self.rx.audio_sink = mon.push if mon is not None else None
        self.mode = mode
        self.start_utc = replay_source.start_utc if replay_source else utcnow()
        self.recording = self.replay
        self.rec_start: float | None = None
        self.last_signal = time.monotonic()
        self._below_horizon_since: float | None = None
        self.cadu_f = None
        self.iq_recorder: IqRecorder | None = None
        self.iq_requested = not self.replay and cfg.getb("recording", "save_raw_iq", False)
        # Folder/prefix are allocated on the first write: 0007_20261027_0912_METEOR-M2-4 (persistent
        # sequence number, never reused, so a restart can never overwrite a previous reception).
        self._stamp = (pas.aos if pas else self.start_utc).strftime("%Y%m%d_%H%M")
        self._tag = (sat.name if sat else "METEOR").replace(" ", "-")
        self.folder: str | None = None
        self.prefix: str | None = None
        self.seq: int | None = None
        self._t_flush = 0.0
        self.health = None
        self._warned_rate = self._warned_drop = False
        self._last_dropped = 0
        self.save_cadu = cfg.getb("recording", "save_cadu", True)
        self.doppler = cfg.getb("decoder", "doppler", True) and sat is not None and sat.sat is not None
        self.replay_observer = (orbit.Observer(*replay_source.details["station"])
                                if replay_source and replay_source.details.get("station") else engine.observer)
        self.preview_rev = 0
        self.cal_k = None if self.replay else self._calibration(cfg)
        self._t_prev = 0.0
        self.lna_agc = None
        self._lna_frame_gate = lna_agc.ValidFrameGate()
        try:
            warm_up(rc)                    # DSP ready before the SDR starts streaming
            self.source.start()
        except Exception:
            self.source.stop()             # also removes antenna power if startup fails
            raise
        if not self.replay and cfg.getb("sdr", "sdrplay_lna_auto", True):
            self.set_lna_auto(True)

    def set_lna_auto(self, enabled):
        limits = getattr(self.source, "lna_limits", None)
        if not limits or self.replay:
            return
        try:
            if enabled:
                control = lna_agc.LnaAgc(*limits, initial=4)
                self.source.set_lna_state(control.initial)
                self.lna_agc = control
                self._lna_frame_gate = lna_agc.ValidFrameGate()
            else:
                self.lna_agc = None
                self.source.set_lna_state(self.e.cfg.geti("sdr", "sdrplay_lna_state", 4))
        except Exception as exc:
            self.lna_agc = None
            self.e.log(f"LNA automatic control unavailable: {exc}")

    def _update_lna(self, now, in_ring, block):
        if self.lna_agc is None:
            return
        frames_ok = sum(st.frames_ok for st in self.rx.chain_stats())
        valid = self._lna_frame_gate.update(now, frames_ok)
        signal = self.sat is not None and in_ring and valid
        clipped = False
        if signal:
            sample = block[::64]
            clipped = bool(np.mean((np.abs(sample.real) >= .98) |
                                   (np.abs(sample.imag) >= .98)) >= .001)
        state = self.lna_agc.update(now, signal, self.rx.snr_db, clipped)
        if state is not None:
            try:
                self.source.set_lna_state(state)
            except Exception as exc:
                self.lna_agc = None
                self.e.log(f"LNA automatic control stopped: {exc}")

    def _check_stream(self):
        """Lost samples are fatal to LRPT (every gap restarts the loops): measure and report them."""
        try:
            h = self.source.health()
        except Exception:  # noqa: BLE001
            h = None
        self.health = h
        if not h:
            return
        r = h.get("ratio")
        if r is not None and r < 0.95 and not self._warned_rate:
            self._warned_rate = True
            self.e.log(f"WARNING: {self.source.name} delivers {h['rate'] / 1e6:.3f} MS/s instead of "
                       f"{h['nominal'] / 1e6:.3f} ({100 * (1 - r):.0f} % of the samples lost on USB/network): "
                       "use another USB port (no hub), close other SDR programs, or lower the sample rate")
        d = h.get("dropped", 0)
        if d > self._last_dropped:
            if not self._warned_drop:
                advice = (" Try 72k mode if this pass uses auto." if self.mode == "auto" else "")
                self.e.log(f"WARNING: SDR samples dropped: {d} "
                           f"(~{d / self.source.sample_rate:.2f} s at this sample rate). "
                           "Reception was interrupted; check simultaneous image/composite work, "
                           "raw-IQ storage, and USB delivery." + advice)
                self._warned_drop = True
            self._last_dropped = d

    def _calibration(self, cfg) -> float | None:
        """S-meter constant of the active receiver profile (None = uncalibrated / other receiver)."""
        from . import calib, profiles
        if getattr(self.source, "warning", ""):
            self.e.log("WARNING: " + self.source.warning)
        store = profiles.ProfileStore(cfg.data_dir)
        prof = store.active
        ident = getattr(self.source, "identity", None)
        if prof is not None and ident is not None and ident.key != prof["identity"]["key"]:
            other = store.find(ident)
            if other is None:
                self.e.log(f"Receiver {ident.label} has no profile: S-meter uncalibrated")
                return None
            prof = other                              # calibration of the receiver actually in use
        c = calib.CalStore(os.path.join(cfg.data_dir, "calibration.json")).get_for(cfg, prof["id"] if prof else None)
        if c is None or not c.ok:
            return None
        g = profiles.ProfileStore.preamp_gain(prof)
        if g:
            self.e.log(f"S-meter referred to the preamplifier input ({prof['preamp'].get('name', '')}, "
                       f"{g:+.1f} dB)")
        return c.k_db - g

    # -- sinks ----------------------------------------------------------------
    def _ensure_folder(self) -> str:
        if self.folder is None:
            self.folder, self.prefix, self.seq = outputs.new_session_dir(
                self.e.cfg.output_dir, self.e.cfg.data_dir, self._stamp, self._tag)
            self.e.log(f"Session #{self.seq:04d}: {self.folder}")
        return self.folder

    def _cadu(self, cadu: bytes):
        if not (self.save_cadu and self.recording):
            return
        if self.cadu_f is None:
            self._ensure_folder()
            self.cadu_f = outputs.open_new(os.path.join(self.folder, self.prefix + ".cadu"))
        self.cadu_f.write(cadu)

    # -- processing -----------------------------------------------------------
    def step(self) -> bool:
        """Process one block. Returns False when the session must end."""
        # Keep the scheduled receiver alive until the satellite has left the same 0-degree
        # horizon shown by the tracker's receive ring. Check this even during a stream gap.
        in_ring = True
        if self.sat is not None and not self.manual:
            now_utc = utcnow()
            try:
                in_ring = self.e.observer.look(self.sat, now_utc)[1] >= 0
                below = (self.pas is None or now_utc >= self.pas.aos) and not in_ring
            except Exception:
                in_ring = False
                below = self.pas is None or now_utc > self.pas.los
            if below:
                if self._below_horizon_since is None:
                    self._below_horizon_since = time.monotonic()
                elif time.monotonic() - self._below_horizon_since >= 20:
                    self.e.log("Satellite left the receive ring (below 0°) - stopping")
                    return False
            else:
                self._below_horizon_since = None
        blk = self.source.read(int(self.source.sample_rate * 0.1))
        if blk is None:
            return False
        if len(blk) == 0:
            return True
        if self.iq_requested:
            try:
                if self.iq_recorder is None:
                    self._ensure_folder()
                    details = {
                        "satellite": self.sat.name if self.sat else None,
                        "norad": self.sat.norad if self.sat else None,
                        "frequencies_mhz": self.sat.freqs_hz if self.sat else [137.9],
                        "mode": self.mode, "tle": list(self.sat.tle) if self.sat and self.sat.tle else None,
                        "station": [self.e.observer.lat, self.e.observer.lon, self.e.observer.alt],
                        "ppm": self.e.cfg.getf("sdr", "ppm", 0.0),
                        "source": self.source.name,
                        "pass": ({"aos": self.pas.aos.isoformat(), "los": self.pas.los.isoformat(),
                                  "max_elevation": self.pas.max_el, "northbound": self.pas.northbound}
                                 if self.pas else None),
                    }
                    self.iq_recorder = IqRecorder(os.path.join(self.folder, self.prefix),
                                                  self.source.sample_rate, self.source.center_hz,
                                                  utcnow(), details)
                    self.e.log(f"Raw IQ capture: {self.iq_recorder.data_path} "
                               f"(4 bytes/sample, {self.source.sample_rate * 4 / 1e6:.1f} MB/s)")
                self.iq_recorder.write(blk)
            except OSError as exc:
                self.e.log(f"Raw IQ capture stopped: {exc}")
                if self.iq_recorder:
                    try:
                        self.iq_recorder.close()
                    except OSError:
                        pass
                self.iq_recorder = None
                self.iq_requested = False
        if self.dc_spike_removal:
            blk = self.dc_filter.process(blk)
        if self.doppler:
            when = (self.start_utc + timedelta(seconds=self.source.samples_read / self.source.sample_rate)
                    if self.replay else utcnow())
            rr = self.replay_observer.look(self.sat, when)[3]
            self.rx.set_range_rate(rr)
        self.rx.process(blk)
        now = time.monotonic()
        if now - self._t_flush > 2.0:          # data on disk even if the app is killed / PC crashes
            self._t_flush = now
            self._check_stream()
            if self.cadu_f:
                self.cadu_f.flush()
            if self.iq_recorder:
                self.iq_recorder.flush()
        if self.replay:
            return True
        self._update_lna(now, in_ring, blk)
        locked = self.rx.locked_chain is not None
        if (self.rx.signal_present or locked) and in_ring:
            self.last_signal = now
            if not self.recording:
                self.recording = True
                self.rec_start = now
                why = "carrier detected (AFC)" if self.rx.carrier_detected and self.rx.snr_db < \
                    self.rx.rc.trigger_snr_db else f"SNR {self.rx.snr_db:.1f} dB"
                self.e.log(f"Signal detected ({why}, offset {self.rx.total_offset_hz():+.0f} Hz) - recording started")
        # end conditions
        decoded = sum(st.frames_ok for st in self.rx.chain_stats())
        # A recording started on something that never decodes (interference, a spur, a neighbouring
        # emitter) is a false trigger: give up instead of filling the disk and, worse, swallowing the
        # next real pass into this session. Only in automatic mode: a manual recording is someone sitting
        # there on purpose - testing an antenna, chasing an interferer - and must not be cut short.
        false_s = self.e.cfg.getf("recording", "false_trigger_s", 300)
        if self.recording and not decoded and false_s > 0 and not self.manual \
                and self.rec_start is not None \
                and now - self.rec_start > false_s:
            self.e.log(f"Nothing decoded {false_s:.0f} s after the signal was detected "
                       f"- false trigger, stopping")
            return False
        loss = self.e.cfg.getf("recording", "signal_loss_stop_s", 90)
        # In manual mode the session normally runs until the user stops it, but once a pass has actually
        # been decoded, losing the signal means that pass is over: save it rather than let the next one
        # be appended to the same image.
        if self.recording and now - self.last_signal > loss and (not self.manual or decoded):
            self.e.log(f"No signal for {loss:.0f} s - stopping")
            return False
        return True

    def finish(self) -> list[str]:
        try:
            self.source.stop()
        except Exception:
            pass
        if self.cadu_f:
            try:
                self.cadu_f.close()
            except OSError as exc:
                self.e.log(f"Recording close error: {exc}")
        if self.iq_recorder:
            try:
                self.iq_recorder.close()
                self.e.log(f"Raw IQ saved: {self.iq_recorder.samples} samples, "
                           f"{self.iq_recorder.samples / self.source.sample_rate:.1f} s")
            except OSError as exc:
                self.e.log(f"Raw IQ close error: {exc}")
        files = []
        im = self.rx.imager
        if im.packets > 0:
            cfg = self.e.cfg
            comps = [c.strip() for c in (cfg.get("recording", "composites", "221") or "").split(",") if c.strip()]
            rotate = cfg.getb("recording", "rotate_northbound", True) and self.pas is not None and self.pas.northbound
            self._ensure_folder()
            st = [s.__dict__ for s in self.rx.chain_stats()]
            info = {"session": self.seq, "satellite": self.sat.name if self.sat else None,
                    "tle": list(self.sat.tle) if self.sat is not None and self.sat.tle else None,
                    "source": self.source.name,
                    "start_utc": self.start_utc.isoformat(),
                    "end_utc": (self.start_utc + timedelta(seconds=self.source.samples_read / self.source.sample_rate)
                                if self.replay else utcnow()).isoformat(),
                    "pass": ({"aos": self.pas.aos.isoformat(), "los": self.pas.los.isoformat(),
                              "max_elevation": round(self.pas.max_el, 1), "northbound": self.pas.northbound}
                             if self.pas else None),
                    "frequency_hz": self.rx.active_freq, "rotated": bool(rotate), "chains": st,
                    "replay_source": self.source.data_path if self.replay else None,
                    "channels": [c + 1 for c in im.channels_present], "prefix": self.prefix}
            files = imaging.save_products(im, self.folder, self.prefix, comps,
                                          cfg.getb("recording", "fill_missing", True), rotate,
                                          cfg.getb("recording", "ir_inverted", True),
                                          cfg.getb("recording", "geometric_correction", True),
                                          cfg.getb("recording", "fill_texture", True),
                                          station=cfg.station_marker,
                                          satellite=self.sat.name if self.sat else None,
                                          tle=self.sat.tle if self.sat else None,
                                          watermark_cfg=cfg, watermark_info=info)
            # the TLE is recorded with the pass: replaying the .cadu months later must geolocate with the
            # elements the pass was actually received against, not with whatever is current then
            info["files"] = [os.path.basename(f) for f in files]
            with outputs.open_new(os.path.join(self.folder, self.prefix + "_info.json"), "x") as f:
                json.dump(info, f, indent=2, default=str)
            try:
                report = outputs.save_decode_report(cfg.output_dir, self.prefix, {
                    "kind": "Raw IQ replay" if self.replay else "Live reception", "satellite": info["satellite"],
                    "start_utc": info["start_utc"], "end_utc": info["end_utc"],
                    "receiver": info["source"], "frequency_hz": info["frequency_hz"],
                    "source_file": os.path.join(self.folder, self.prefix + ".cadu")
                    if self.cadu_f else None,
                    "products_folder": self.folder, "cadus": sum(s["frames_ok"] for s in st),
                    "packets": im.packets, "images": len(files), "channels": info["channels"],
                    "pass": info["pass"], "chains": st,
                })
                self.e.log(f"Saved decode report: {report}")
            except OSError as exc:
                self.e.log(f"Could not save decode report: {exc}")
            # Preserve the instrument's true scan-line times for mosaics.
            # RGB 123 and 124 both use channel 2 as their row reference.
            if {0, 1}.issubset(im.channels_present) and ({2, 3} & set(im.channels_present)) \
                    and self.sat and self.sat.tle:
                try:
                    np.save(os.path.join(self.folder, self.prefix + "_mosaic_times.npy"), im.row_times(1))
                except (OSError, ValueError) as exc:
                    self.e.log(f"Mosaic timing unavailable: {exc}")
            if 3 in im.channels_present and self.sat and self.sat.tle:
                try:
                    np.save(os.path.join(self.folder, self.prefix + "_mosaic_times_ch4.npy"), im.row_times(3))
                except (OSError, ValueError) as exc:
                    self.e.log(f"Night IR timing unavailable: {exc}")
        return files


class Engine:
    def __init__(self, cfg, log_cb=None):
        self.cfg = cfg
        self._log_cb = log_cb
        if cfg.getb("recording", "purge_empty", True):       # passes that decoded nothing at all
            for d in outputs.clean_empty_sessions(cfg.output_dir):
                self.log(f"Removed empty session folder: {os.path.basename(d)}")
        _days = cfg.geti("recording", "purge_days", 0)           # 0 = keep everything (default)
        if _days > 0:
            for d in outputs.purge_old_sessions(cfg.output_dir, _days):
                self.log(f"Purged session older than {_days} days: {os.path.basename(d)}")
        self.audio = audio.AudioMonitor(log=self.log)
        self.q: queue.Queue = queue.Queue()
        self.control_events: queue.Queue = queue.Queue()
        self.lock = threading.Lock()
        self.snap = Snapshot(passes=[])
        self.sats = [orbit.Satellite(s.name, s.norad, s.freqs_mhz, s.mode) for s in cfg.satellites]
        self.observer = orbit.Observer(cfg.getf("station", "latitude", 35.88), cfg.getf("station", "longitude", 14.45),
                                       cfg.getf("station", "altitude_m", 50))
        self.passes: list[orbit.Pass] = []
        self.satellite_selection = cfg.get("gui", "satellite_selection", "both")
        self._armed_passes = {}
        self.auto = cfg.getb("gui", "auto_start", True)
        self.session: Session | None = None
        self._quit = False
        self._t_passes = 0.0
        self._t_pub = 0.0
        self._t_tle = 0.0
        self._tle_ok = False
        self.usb_driver_alert = False   # read and cleared by the GUI
        self.last_imager = None
        self.last_pass = None           # what the GUI needs to geolocate the picture on screen
        self.thread = threading.Thread(target=self._run, name="METEOR-X-engine", daemon=True)

    # -- public (GUI thread) ----------------------------------------------------
    def start(self):
        self.thread.start()

    def command(self, name: str, **kw):
        self.q.put((name, kw))

    def snapshot(self) -> Snapshot:
        with self.lock:
            return self.snap

    def log(self, msg: str):
        line = f"{datetime.now().strftime('%H:%M:%S')}  {msg}"
        if self._log_cb:
            self._log_cb(line)
        self._log_file(line)

    def _log_file(self, line: str):
        """data\\meteorrx.log - kept for diagnosis (rotated at 1 MB)."""
        try:
            d = self.cfg.data_dir
            os.makedirs(d, exist_ok=True)
            p = os.path.join(d, "meteorrx.log")
            if os.path.isfile(p) and os.path.getsize(p) > 1_000_000:   # archived, never overwritten
                os.replace(p, outputs.unique_path(os.path.join(d, datetime.now().strftime("meteorrx_%Y%m%d_%H%M%S.log"))))
            with open(p, "a", encoding="utf-8") as f:
                f.write(datetime.now().strftime("%Y-%m-%d ") + line + "\n")
        except OSError:
            pass

    def quit(self):
        self._quit = True
        self.command("noop")
        self.thread.join(timeout=5)
        self.audio.close()

    # -- engine thread -----------------------------------------------------------
    def _run(self):
        self.log(f"Configuration: {self.cfg.path} | station "
                 f"{self.observer.lat:.4f}, {self.observer.lon:.4f} | "
                 f"min elevation {self.cfg.getf('station', 'min_elevation', 15):.0f}°")
        self._update_tles()
        self._refresh_passes(force=True)
        while not self._quit:
            try:
                self._handle_commands()
                if self.session is not None:
                    ok = self.session.step()
                    now = time.monotonic()
                    if now - self._t_pub > 0.1 or not ok:
                        self._t_pub = now
                        self._publish()
                    if not ok:
                        self._end_session()
                else:
                    self._retry_tles()
                    self._refresh_passes()
                    self._maybe_arm()
                    self._publish()
                    time.sleep(0.25)
            except sdr.SdrError as e:
                self.log(f"SDR: {e}")
                self.usb_driver_alert = self.usb_driver_alert or e.usb_driver
                self._end_session(save=True)
            except Exception as e:  # noqa: BLE001
                self.log(f"Error: {e}")
                self.log(traceback.format_exc().splitlines()[-2].strip())
                self._end_session(save=True)
                time.sleep(1)
        if self.session:
            self._end_session()

    def _handle_commands(self):
        while True:
            try:
                name, kw = self.q.get_nowait()
            except queue.Empty:
                return
            if name == "start":
                if self.session:
                    self._end_session()
                sat = next((s for s in self.sats if s.name == kw.get("sat")), None)
                mode = kw.get("mode") or (sat.mode if sat else self.cfg.get("decoder", "mode", "auto"))
                pas = None
                if sat:
                    now = utcnow()
                    pas = next((p for p in self.passes if p.sat is sat and p.aos - timedelta(minutes=5) <= now <= p.los),
                               None)
                self._open_session(sat, pas, mode, manual=True)
            elif name == "stop":
                if self.session:
                    self.log("Stopped by user")
                    self._end_session()
            elif name == "replay_iq":
                if self.session:
                    self.log("Stop the current reception before replaying IQ")
                    continue
                try:
                    source = FileIqSource(kw["path"])
                    d = source.details
                    sat = orbit.Satellite(d.get("satellite") or "METEOR", int(d.get("norad") or 0),
                                          [float(f) for f in d.get("frequencies_mhz", [137.9])],
                                          kw.get("mode") or d.get("mode", "auto"))
                    if d.get("tle"):
                        sat.load(*d["tle"])
                    pas = None
                    if d.get("pass"):
                        p = d["pass"]
                        aos = datetime.fromisoformat(p["aos"])
                        los = datetime.fromisoformat(p["los"])
                        pas = orbit.Pass(sat, aos, los, aos + (los - aos) / 2,
                                         float(p.get("max_elevation", 0)), bool(p.get("northbound")))
                    self.session = Session(self, sat, pas, sat.mode, manual=True, replay_source=source)
                    self.log(f"Raw IQ replay started: {source.data_path} "
                             f"({source.total_samples / source.sample_rate:.1f} s)")
                except (OSError, ValueError, KeyError, TypeError) as exc:
                    self.session = None
                    self.log(f"Could not replay IQ: {exc}")
            elif name == "lna_auto":
                if self.session and not self.session.replay:
                    self.session.set_lna_auto(bool(kw.get("enabled")))
            elif name == "gain":
                if self.session is None:
                    continue
                src = self.session.source
                if getattr(getattr(src, "identity", None), "kind", None) != kw.get("device"):
                    continue
                # a slider drag queues many gain commands: only the newest one of this device is worth applying
                later = []
                while True:
                    try:
                        n2, k2 = self.q.get_nowait()
                    except queue.Empty:
                        break
                    if n2 == "gain" and k2.get("device") == kw.get("device"):
                        kw = k2
                    else:
                        later.append((n2, k2))
                for item in later:
                    self.q.put(item)
                try:
                    values = dict(kw["values"])
                    if getattr(self.session, "lna_agc", None) is not None:
                        if "lna_state" in values:
                            values["lna_state"] = self.session.lna_agc.current
                        if "elements" in values:
                            values["elements"] = dict(values["elements"], RFGR=self.session.lna_agc.current)
                    gain = src.set_gain(**values)
                    now = time.monotonic()
                    if now - getattr(self, "_last_gain_log", 0.0) >= 1.0:
                        self.log(f"Live gain: {gain}")
                        self._last_gain_log = now
                except Exception as exc:  # gain errors must not end a recording
                    self.log(f"Live gain failed: {exc}")
            elif name == "bias_tee":
                enabled = bool(kw.get("enabled"))
                src = self.session.source if self.session and not self.session.replay else None
                ident = getattr(src, "identity", None)
                if (src is None or getattr(ident, "kind", None) != kw.get("device") or
                        (kw.get("identity_key") and getattr(ident, "key", None) != kw["identity_key"])):
                    message = "No matching live receiver for Bias-T switching"
                    self.log(message)
                    self.control_events.put(("bias_tee", enabled, False, message))
                    continue
                try:
                    src.set_bias_tee(enabled)
                    self.log(f"Bias-T {'ON' if enabled else 'OFF'}: {src.identity.label} (driver accepted)")
                    self.control_events.put(("bias_tee", enabled, True, ""))
                except Exception as exc:  # a control error must not stop the reception
                    message = str(exc)
                    self.log(f"Bias-T switch failed: {message}")
                    self.control_events.put(("bias_tee", enabled, False, message))
            elif name == "agc":
                enabled = bool(kw.get("enabled"))
                src = self.session.source if self.session and not self.session.replay else None
                ident = getattr(src, "identity", None)
                if src is None or getattr(ident, "kind", None) != kw.get("device") or not hasattr(src, "set_agc"):
                    self.log("AGC switching is not available for this receiver")
                    continue
                try:
                    values = dict(kw.get("values") or {})
                    if getattr(self.session, "lna_agc", None) is not None:
                        if "lna_state" in values:
                            values["lna_state"] = self.session.lna_agc.current
                        if "elements" in values:
                            values["elements"] = dict(values["elements"], RFGR=self.session.lna_agc.current)
                    desc = src.set_agc(enabled, **values)
                    self.log(f"AGC {'ON' if enabled else 'OFF'}: {src.identity.label} ({desc})")
                except Exception as exc:  # a control error must not stop the reception
                    self.log(f"AGC switch failed: {exc}")
            elif name == "dc_spike_removal":
                enabled = bool(kw.get("enabled"))
                if self.session is not None:
                    self.session.dc_spike_removal = enabled
                    self.session.dc_filter.reset()
                self.log("DC spike removal " + ("ON" if enabled else "OFF"))
            elif name == "auto":
                self.auto = bool(kw.get("enabled"))
                self.log("Automatic scheduling " + ("ON" if self.auto else "OFF"))
            elif name == "satellite_selection":
                self.satellite_selection = kw.get("selection", "both")
                self._refresh_passes(force=True)
            elif name == "reload_tle":
                self._update_tles(force=True)
                self._refresh_passes(force=True)
            elif name == "import_tle":
                try:
                    if orbit.import_tle_file(kw["path"], self.sats, self._tle_cache, log=self.log):
                        self._tle_ok = all(x.sat is not None for x in self.sats)
                        self._refresh_passes(force=True)
                except OSError as e:
                    self.log(f"TLE import failed: {e}")
            elif name == "station":
                self.observer = orbit.Observer(self.cfg.getf("station", "latitude"),
                                               self.cfg.getf("station", "longitude"),
                                               self.cfg.getf("station", "altitude_m"))
                self._refresh_passes(force=True)

    @property
    def _tle_cache(self) -> str:
        return os.path.join(self.cfg.data_dir, "tle.txt")

    def _update_tles(self, force: bool = False):
        urls = [u.strip() for u in (self.cfg.get("tle", "urls", "") or "").split(",") if u.strip()] or None
        try:
            ok = orbit.update_tles(self.sats, self._tle_cache, self.cfg.getf("tle", "max_age_hours", 12),
                                   log=self.log, urls=urls, proxy=(self.cfg.get("tle", "proxy", "") or "").strip(),
                                   force=force)
            # A source can serve an older orbital epoch even after a successful
            # download. The cache was refreshed; its file age controls the next
            # fetch, while the epoch age remains visible in the UI.
            self._tle_ok = ok
        except Exception as e:  # noqa: BLE001
            self.log(f"TLE update error: {e}")
            self._tle_ok = False
        self._t_tle = time.monotonic()

    def _retry_tles(self):
        """Refresh an expired cache or retry failed TLEs while idle."""
        if time.monotonic() - self._t_tle < 900:
            return
        if self._tle_ok:
            try:
                cache_age_h = (time.time() - os.path.getmtime(self._tle_cache)) / 3600
            except OSError:
                cache_age_h = float("inf")
            if cache_age_h < self.cfg.getf("tle", "max_age_hours", 12):
                return
        if self.passes and (self.passes[0].aos - utcnow()).total_seconds() < 300:
            return
        self._update_tles(force=not self._tle_ok)
        self._refresh_passes(force=True)

    def _refresh_passes(self, force: bool = False):
        if not force and time.monotonic() - self._t_passes < 60:
            return
        self._t_passes = time.monotonic()
        try:
            now = utcnow()
            ps = orbit.predict_passes(self.observer, self.sats, now - timedelta(minutes=20), 36,
                                      self.cfg.getf("station", "min_elevation", 15))
            self._armed_passes = {k: end for k, end in self._armed_passes.items() if end > now}
            self.passes = [p for p in pass_policy.select_passes(ps, self.satellite_selection)
                           if p.los > now and (p.sat.name, p.aos) not in self._armed_passes]
        except Exception as e:  # noqa: BLE001
            self.log(f"Pass prediction error: {e}")

    def _maybe_arm(self):
        now = utcnow()
        self.passes = [p for p in self.passes if p.los > now]
        if not self.auto or not self.passes:
            return
        pre = timedelta(seconds=self.cfg.getf("recording", "pre_aos_s", 60))
        p = self.passes[0]
        # A stalled SDR may need reopening near LOS; keep the remaining visible part of
        # the pass available instead of refusing to arm for its final minute.
        if p.aos - pre <= now < p.los:
            self.log(f"Pass {p.sat.name}: AOS {p.aos.astimezone().strftime('%H:%M')} max {p.max_el:.0f} deg - armed")
            mode = (self.cfg.get("decoder", "mode", "auto") if p.sat.mode == "auto"
                    else p.sat.mode)
            self._open_session(p.sat, p, mode, manual=False)
            if not hasattr(self, "_armed_passes"):
                self._armed_passes = {}
            self._armed_passes[(p.sat.name, p.aos)] = p.los
            self.passes.pop(0)

    def _open_session(self, sat, pas, mode, manual: bool):
        try:
            self.session = Session(self, sat, pas, mode, manual)
            src = self.session.source
            extra = f", {src.gain_desc}" if getattr(src, "gain_desc", "") else ""
            extra += f", {src.mode} streaming" if getattr(src, "mode", "") else ""
            self.log(f"Receiver started: {src.name}, {src.sample_rate / 1e6:.3f} MS/s{extra}, mode {mode}")
            if getattr(src, "_bias", False):
                self.log(f"Bias-T ON: {src.identity.label} (driver accepted)")
            for n in getattr(src, "notes", []) or []:
                self.log("  " + n)
        except sdr.SdrError as e:
            self.log(f"SDR: {e}")
            if "bias-t" in str(e).lower():
                self.control_events.put(("bias_tee", True, False, str(e)))
            self.usb_driver_alert = self.usb_driver_alert or e.usb_driver
            self.session = None

    def _end_session(self, save: bool = True):
        s = self.session
        self.session = None
        if s is None:
            return
        with self.lock:
            self.snap.state = "saving"
        try:
            files = s.finish() if save else []
            if files:
                self.log(f"Saved {len(files)} image(s) in {s.folder}")
                if self.cfg.getb("recording", "mosaic_auto", True) and s.sat and s.sat.tle:
                    day = s.start_utc.astimezone().strftime("%Y-%m-%d")
                    def rebuild():
                        try:
                            from . import mosaic
                            with mosaic.BUILD_LOCK:
                                mosaic.build_day(self.cfg.output_dir, day, self.log,
                                                 self.cfg.geti("recording", "city_min_population", 200_000),
                                                 self.cfg.composite_city_scale,
                                                 self.cfg.station_marker)
                        except Exception as exc:  # mosaic failure must not interrupt reception
                            self.log(f"Composite build failed: {exc}")
                    threading.Thread(target=rebuild, name="MeteorX-Mosaic", daemon=True).start()
            elif s.rx.imager.packets == 0:
                self.log("No imagery decoded")
        except Exception as e:  # noqa: BLE001
            self.log(f"Save error: {e}")
        with self.lock:
            self.snap.out_folder = s.folder or self.snap.out_folder
            if s.rx.imager.packets > 0:
                # Always redraw the final rows, even if the two-second preview timer did not fire.
                self.snap.preview_rev += 1
        if s.rx.imager.packets > 0:
            self.last_imager = s.rx.imager
            self._note_pass(s, completed=True)
        self._refresh_passes(force=True)

    def _note_pass(self, s, completed: bool = False):
        """Remember what the picture on screen is, so the GUI can place map overlays on it."""
        # A session that has just been armed has no folder and no imagery yet, while the viewer still
        # shows the pass before it. Clobbering this would hand the overlay an empty track and send an
        # enhanced copy to a file dialog instead of beside the pass it came from.
        if s.folder is None and self.last_pass is not None and s.rx.imager.packets == 0:
            return
        self.last_pass = {
            "satellite": s.sat.name if s.sat else None,
            "tle": list(s.sat.tle) if s.sat is not None and s.sat.tle else None,
            "folder": s.folder, "prefix": s.prefix, "seq": s.seq,
            "rotated": bool(self.cfg.getb("recording", "rotate_northbound", True)
                            and s.pas is not None and s.pas.northbound),
            "completed": completed,
        }

    def _publish(self):
        s = self.session
        now = utcnow()
        snap = Snapshot(passes=[p for p in self.passes if p.los > now][:12])
        snap.tle_info = ", ".join(
            f"{x.name}: {orbit.tle_age_days(x.tle[0]):.1f} d" if x.tle else f"{x.name}: -" for x in self.sats)
        with self.lock:
            old = self.snap
        snap.out_folder = old.out_folder
        snap.preview, snap.preview_rev = old.preview, old.preview_rev
        if s is None:
            snap.state = "waiting" if self.auto and self.passes else "idle"
        else:
            rx = s.rx
            snap.state = "replaying" if s.replay else ("recording" if s.recording else "armed")
            snap.source = s.source.name
            snap.sat = s.sat.name if s.sat else "?"
            snap.sat_norad = s.sat.norad if s.sat else None
            snap.mode = s.mode
            snap.pass_info = s.pas
            if s.sat and s.sat.sat is not None:
                try:
                    when = (s.start_utc + timedelta(seconds=s.source.samples_read / s.source.sample_rate)
                            if s.replay else utcnow())
                    observer = s.replay_observer if s.replay else self.observer
                    az, el, _, _, _ = observer.look(s.sat, when)
                    snap.azimuth, snap.elevation = az, el
                except Exception:
                    pass
            snap.snr_db = rx.snr_db
            if getattr(s, "lna_agc", None) is not None:
                snap.lna_state = s.lna_agc.current
                snap.lna_best_snr = s.lna_agc.best_snr
                snap.lna_signal_valid = s.lna_agc.signal_valid
            if rx.reports:
                rep = rx.reports[rx.active_idx]
                snap.level_dbfs, snap.n0_dbfs_hz = rep.band_dbfs, rep.n0_dbfs_hz
            snap.cal_k = s.cal_k
            h = s.health
            if h:
                snap.stream_ratio, snap.stream_dropped = h.get("ratio"), h.get("dropped", 0)
            snap.freq_hz = rx.active_freq
            snap.doppler_hz = rx.doppler_hz
            snap.loop_hz = rx.total_offset_hz()
            snap.signal = rx.signal_present
            snap.carrier_detected = rx.carrier_detected
            stats = rx.chain_stats()
            lc = rx.locked_chain
            best = lc.stats if lc else min(stats, key=lambda x: x.vit_ber)
            snap.vit_locked = any(x.vit_locked for x in stats)
            snap.vit_ber = best.vit_ber
            snap.frame_lock = any(x.deframer_locked for x in stats)
            snap.frames_ok = sum(x.frames_ok for x in stats)
            snap.frames_bad = sum(x.frames_bad for x in stats)
            snap.packets = rx.imager.packets
            snap.lrpt_mode = lc.mode if lc else ("/".join(x.mode for x in stats))
            snap.eye = rx.eye_traces()
            snap.syms = rx.last_syms.copy()
            spec = rx.monitor.spectrum_db()
            if spec is not None:
                snap.spectrum = (rx.monitor.freqs + s.source.center_hz, spec,
                                 [r.freq_hz + rx.doppler_ratio * r.freq_hz for r in rx.reports])
            snap.recording = s.recording
            snap.rec_seconds = (s.source.samples_read / s.source.sample_rate if s.replay else
                                time.monotonic() - s.rec_start if s.rec_start else 0.0)
            if s.replay:
                snap.replay_fraction = s.source.samples_read / s.source.total_samples
                snap.replay_sat = s.sat
                snap.replay_observer = s.replay_observer
                snap.replay_time = s.start_utc + timedelta(
                    seconds=s.source.samples_read / s.source.sample_rate)
            snap.out_folder = s.folder or snap.out_folder
            if rx.imager.packets > 0:
                snap.image_imager = rx.imager
                self.last_imager = rx.imager
                self._note_pass(s)
            now = time.monotonic()
            if rx.imager.dirty and now - s._t_prev > 2.0:
                s._t_prev = now
                rx.imager.dirty = False
                pv = imaging.preview(rx.imager)
                if pv is not None:
                    snap.preview = pv
                    snap.preview_rev = old.preview_rev + 1
        with self.lock:
            self.snap = snap
