"""Set the application and installer versions for a release build."""
import argparse
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("version")
    parser.add_argument("build")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if not re.fullmatch(r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}", args.version):
        parser.error("version must be three numeric parts, for example 2027.1.0")
    if not re.fullmatch(r"[0-9]{4}\.[0-9]{2}\.[0-9]{2}\.[0-9]{4}", args.build):
        parser.error("build must use YYYY.MM.DD.HHMM")
    files = {
        ROOT / "meteorrx/__init__.py": [
            (r'(?m)^__version__ = "[^"]*"', f'__version__ = "{args.version}"'),
            (r'(?m)^__build__ = "[^"]*"', f'__build__ = "{args.build}"'),
        ],
        ROOT / "installer.iss": [
            (r'(?m)^#define AppVersion "[^"]*"', f'#define AppVersion "{args.version}"'),
            (r'(?m)^#define AppBuild "[^"]*"', f'#define AppBuild "{args.build}"'),
        ],
    }
    updates = {}
    for path, replacements in files.items():
        content = path.read_text(encoding="utf-8")
        for pattern, replacement in replacements:
            content, count = re.subn(pattern, replacement, content)
            if count != 1:
                raise SystemExit(f"Expected one version field in {path}")
        updates[path] = content
    if not args.check:
        for path, content in updates.items():
            path.write_text(content, encoding="utf-8")


if __name__ == "__main__":
    main()
