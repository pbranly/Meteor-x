"""Inspect and launch the clean portable ZIP without SDR reception."""
from __future__ import annotations

import configparser
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from meteorrx import __build__, __version__, config


def main():
    archive = ROOT / "dist" / (
        f"METEOR-X-{__version__}-build-{__build__}-Clean-Portable-win64.zip")
    if not archive.is_file():
        raise SystemExit(f"Missing clean portable ZIP: {archive}")
    with ZipFile(archive) as source:
        names = source.namelist()
        if source.testzip() is not None:
            raise SystemExit("Portable ZIP failed its integrity check")
        if not names or any(not name.startswith("METEOR-X Clean/") or ".." in Path(name).parts
                            for name in names):
            raise SystemExit("Unexpected archive paths")
        if any(name.startswith("METEOR-X Clean/data/") or
               name == "METEOR-X Clean/window.json" for name in names):
            raise SystemExit("Saved user data was included in the clean ZIP")
        if len(sys.argv) > 1:
            original = configparser.ConfigParser(interpolation=None)
            original.read(sys.argv[1], encoding="utf-8")
            station = original["station"]
            sensitive = [station.get(key, "").strip() for key in
                         ("latitude", "longitude", "callsign", "town")]
            sensitive += [Path.home().name]
            needles = [value.encode("utf-8").lower() for value in sensitive if len(value) >= 4]
            for name in names:
                data = source.read(name).lower()
                if any(needle in data for needle in needles):
                    raise SystemExit(f"Personal detail found in clean ZIP entry: {name}")
        with tempfile.TemporaryDirectory() as temporary:
            stage = Path(temporary)
            source.extractall(stage)
            app_dir = stage / "METEOR-X Clean"
            ini = app_dir / "meteorx.ini"
            cfg = config.load(str(ini))
            if (cfg.getf("station", "latitude") != 0 or
                    cfg.getf("station", "longitude") != 0 or
                    cfg.get("station", "callsign", "").strip() or
                    cfg.get("station", "town", "").strip()):
                raise SystemExit("Clean portable station fields are not blank")
            if cfg.getb("gui", "auto_start", True):
                raise SystemExit("Clean portable must not schedule passes at startup")
            if (cfg.get("gui", "theme_preset", "") != "classic" or
                    cfg.get("gui", "accent_color", "").lower() != "#4cff9a" or
                    cfg.get("gui", "view_mode", "") != "night"):
                raise SystemExit("Clean portable must start in Classic green")
            screenshot = stage / "clean-smoke.png"
            env = os.environ.copy()
            env["QT_QPA_PLATFORM"] = "offscreen"
            env["METEORRX_UI_SMOKE"] = str(screenshot)
            result = subprocess.run([str(app_dir / "METEOR-X.exe")], cwd=app_dir,
                                    env=env, timeout=120, check=False)
            if result.returncode != 0 or not screenshot.is_file():
                raise SystemExit(f"Frozen clean build smoke failed (exit {result.returncode})")
            print(f"Clean portable verified and launched: {archive}")


if __name__ == "__main__":
    main()
