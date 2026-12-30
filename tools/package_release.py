"""Package the current Windows build and public source without local station data."""

from __future__ import annotations

import configparser
import hashlib
import re
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
VERSION_TEXT = (ROOT / "meteorrx" / "__init__.py").read_text(encoding="utf-8")
VERSION = re.search(r'^__version__ = "([^"]+)"', VERSION_TEXT, re.M).group(1)
BUILD = re.search(r'^__build__ = "([^"]+)"', VERSION_TEXT, re.M).group(1)
PREFIX = f"METEOR-X-Overdrive-{VERSION}-build-{BUILD}"

config = configparser.ConfigParser()
config.read(ROOT / "meteorx.ini", encoding="utf-8")
if (config.getfloat("station", "latitude") != 0 or
        config.getfloat("station", "longitude") != 0 or
        config.get("station", "callsign") != "GROUND STATION"):
    raise SystemExit("The public INI must contain only generic station settings")

portable_files = {
    "meteorx.ini": ROOT / "meteorx.ini",
}
app_folder = DIST / "METEOR-X"
if not (app_folder / "METEOR-X.exe").is_file():
    raise SystemExit("Build the METEOR-X application folder with PyInstaller first")
for path in (app_folder / "_internal").rglob("*"):
    if path.is_file():
        portable_files[path.relative_to(app_folder).as_posix()] = path
portable_files["METEOR-X.exe"] = app_folder / "METEOR-X.exe"
for name in ("README.md", "TUTORIAL.md", "LICENSE", "THIRD_PARTY_NOTICES.md"):
    portable_files[name] = ROOT / name
for name in ("README.txt", "rtlsdr/SOURCE.txt", "airspy/SOURCE.txt", "airspy/LICENSE.md",
             "airspy/LIBUSB_LICENSE.txt", "hackrf/SOURCE.txt", "hackrf/LIBUSB_LICENSE.txt",
             "zadig/SOURCE.txt"):
    portable_files[f"drivers/{name}"] = ROOT / "drivers" / name
for name in ("rtlsdr/rtlsdr.dll", "airspy/airspy.dll", "airspy/libusb-1.0.dll", "airspy/pthreadVC3.dll",
             "hackrf/hackrf.dll", "hackrf/libusb-1.0.dll", "hackrf/pthreadVC3.dll",
             "zadig/zadig.exe", "zadig/zadig.ini"):
    portable_files[f"drivers/{name}"] = ROOT / "build" / "installer-drivers" / name

for path in portable_files.values():
    if not path.is_file():
        raise SystemExit(f"Missing portable file: {path}")

portable = DIST / f"{PREFIX}-Portable-win64.zip"
with ZipFile(portable, "w", compression=ZIP_DEFLATED, compresslevel=6) as archive:
    for name, path in sorted(portable_files.items()):
        archive.write(path, f"Meteor-X Overdrive/{name}")

source = DIST / f"{PREFIX}-Source.zip"
root_files = (
    "README.md", "TUTORIAL.md", "LICENSE", "THIRD_PARTY_NOTICES.md",
    "meteorx.ini", "meteor_x_main.py", "METEOR-X.spec",
    "requirements-build.txt", "installer.iss", "build_installer.ps1",
    "patch_frozen_station.py",
)
source_files = [ROOT / name for name in root_files]
for directory in ("assets", "meteorrx", "drivers", "tools"):
    source_files.extend(path for path in (ROOT / directory).rglob("*")
                        if path.is_file() and "__pycache__" not in path.parts
                        and path.suffix not in {".pyc", ".pyo"})
with ZipFile(source, "w", compression=ZIP_DEFLATED, compresslevel=6) as archive:
    for path in sorted(source_files):
        archive.write(path, f"METEOR-X-source/{path.relative_to(ROOT).as_posix()}")

for path in (DIST / f"{PREFIX}-Setup-win64.exe", portable, source):
    if not path.is_file():
        raise SystemExit(f"Missing release file: {path}")
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest().upper()
    print(f"{path.name}\t{path.stat().st_size}\tSHA-256 {digest}")
