"""Package a portable METEOR-X with generic settings and no saved user data."""
from __future__ import annotations

import hashlib
import sys
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from meteorrx import __build__, __version__, config


def main():
    app_folder = ROOT / "dist" / "METEOR-X"
    executable = app_folder / "METEOR-X.exe"
    if not executable.is_file():
        raise SystemExit("Build the METEOR-X application folder with PyInstaller first")
    archive_path = ROOT / "dist" / (
        f"METEOR-X-{__version__}-build-{__build__}-Clean-Portable-win64.zip")
    driver_stage = ROOT / "build" / "installer-drivers"
    files = {
        "README.md": ROOT / "README.md",
        "TUTORIAL.md": ROOT / "TUTORIAL.md",
        "LICENSE": ROOT / "LICENSE",
        "THIRD_PARTY_NOTICES.md": ROOT / "THIRD_PARTY_NOTICES.md",
    }
    for source in (app_folder / "_internal").rglob("*"):
        if source.is_file():
            files[source.relative_to(app_folder).as_posix()] = source
    files["METEOR-X.exe"] = executable
    for source in (ROOT / "drivers").rglob("*"):
        if source.is_file() and source.suffix.lower() in {".txt", ".md"}:
            files[f"drivers/{source.relative_to(ROOT / 'drivers').as_posix()}"] = source
    for relative in ("rtlsdr/rtlsdr.dll", "airspy/airspy.dll", "airspy/libusb-1.0.dll",
                     "airspy/pthreadVC3.dll", "hackrf/hackrf.dll", "hackrf/libusb-1.0.dll",
                     "hackrf/pthreadVC3.dll", "zadig/zadig.exe", "zadig/zadig.ini"):
        files[f"drivers/{relative}"] = driver_stage / relative
    for name, source in files.items():
        if not source.is_file():
            raise SystemExit(f"Missing clean portable component {name}: {source}")

    with tempfile.TemporaryDirectory() as temporary:
        ini = Path(temporary) / "meteorx.ini"
        generic_ini = config.DEFAULT_INI.replace(
            "; Station position (decimal degrees, WGS84). Malta JM75FU by default.",
            "; Station position (decimal degrees, WGS84). Set before scheduling passes.")
        ini.write_text(generic_ini, encoding="utf-8")
        cfg = config.load(str(ini))
        for key in ("latitude", "longitude", "altitude_m"):
            cfg.set("station", key, "0")
        for key in ("callsign", "town"):
            cfg.set("station", key, "")
        cfg.set("gui", "language", "en")
        cfg.set("gui", "theme_preset", "classic")
        cfg.set("gui", "accent_color", "#4cff9a")
        cfg.set("gui", "view_mode", "night")
        cfg.set("gui", "auto_start", "no")
        cfg.set("recording", "display_home_location", "no")
        cfg.set("recording", "pass_watermark", "no")
        cfg.save()
        files["meteorx.ini"] = ini
        info = (
            "METEOR-X clean portable build\n"
            "Extract the whole folder, then run METEOR-X.exe.\n"
            "No home location, callsign, receiver profile, pass history, or TLE cache is included.\n"
            "Station coordinates are placeholders (0, 0); automatic scheduling starts off.\n"
            "Set [station] latitude/longitude/altitude_m in meteorx.ini before scheduling passes.\n"
            "Classic green is the only interface look.\n"
            "Share this original ZIP. Running the app creates local profiles and logs beside the EXE.\n"
        )
        with ZipFile(archive_path, "w", compression=ZIP_DEFLATED, compresslevel=6) as archive:
            for name, source in sorted(files.items()):
                archive.write(source, f"METEOR-X Clean/{name}")
            archive.writestr("METEOR-X Clean/START-HERE.txt", info)

    with archive_path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest().upper()
    print(f"{archive_path}\n{archive_path.stat().st_size} bytes\nSHA-256 {digest}")


if __name__ == "__main__":
    main()
