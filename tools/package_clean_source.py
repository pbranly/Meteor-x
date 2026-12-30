"""Package the public source for the clean Windows release."""

from __future__ import annotations

import configparser
import hashlib
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from meteorrx import __build__, __version__


def main() -> None:
    ini = configparser.ConfigParser(interpolation=None)
    ini.read(ROOT / "meteorx.ini", encoding="utf-8")
    if (ini.getfloat("station", "latitude") != 0 or
            ini.getfloat("station", "longitude") != 0 or
            ini.get("station", "callsign") != "GROUND STATION" or
            ini.get("station", "town").strip()):
        raise SystemExit("Public source configuration contains station details")

    roots = (
        "README.md", "TUTORIAL.md", "LICENSE", "THIRD_PARTY_NOTICES.md",
        "meteorx.ini", "meteor_x_main.py", "METEOR-X.spec",
        "requirements-build.txt", "installer.iss", "build_installer.ps1",
        "patch_frozen_station.py",
    )
    files = [ROOT / name for name in roots]
    for directory in ("assets", "meteorrx", "drivers", "tools", "tests"):
        files.extend(path for path in (ROOT / directory).rglob("*")
                     if path.is_file() and "__pycache__" not in path.parts
                     and path.suffix not in {".pyc", ".pyo"})
    archive_path = ROOT / "dist" / (
        f"METEOR-X-{__version__}-build-{__build__}-Clean-Source.zip")
    with ZipFile(archive_path, "w", compression=ZIP_DEFLATED, compresslevel=6) as archive:
        for path in sorted(files):
            archive.write(path, f"METEOR-X-source/{path.relative_to(ROOT).as_posix()}")

    with archive_path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest().upper()
    print(f"{archive_path}\n{archive_path.stat().st_size} bytes\nSHA-256 {digest}")


if __name__ == "__main__":
    main()
