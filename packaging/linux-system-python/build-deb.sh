#!/bin/sh
# Debian package that runs METEOR-X on the SYSTEM Python (a virtual environment is created at install time).
# Unlike packaging/build-deb.sh (PyInstaller bundle), it supports SoapySDR, which needs python3-soapysdr.
#   sh packaging/linux-system-python/build-deb.sh [version]      ->  ./meteor-x_<version>_all.deb
# The default version is  <__version__>+<__build__>-1  taken from meteorrx/__init__.py. Needs dpkg-deb and python3.
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
SRC=$(cd "$HERE/../.." && pwd)
VERSION=${1:-$(cd "$SRC" && python3 -c 'from meteorrx import __version__, __build__; print(f"{__version__}+{__build__}-1")')}
OUT=$(pwd)
B=$(mktemp -d)/meteor-x_${VERSION}_all
mkdir -p "$B/opt/meteor-x" "$B/usr/share/doc/meteor-x"
cp -a "$HERE/debian/." "$B/"
cp -a "$SRC/meteorrx" "$SRC/assets" "$SRC/meteor_x_main.py" "$HERE/soapy_check.py" "$HERE/requirements-linux.txt" "$B/opt/meteor-x/"
find "$B/opt" -name __pycache__ -type d -exec rm -rf {} + 2>/dev/null || true
cp "$SRC/README.md" "$SRC/TUTORIAL.md" "$SRC/THIRD_PARTY_NOTICES.md" "$B/usr/share/doc/meteor-x/"
cp "$SRC/LICENSE" "$B/usr/share/doc/meteor-x/copyright"
# no meteorx.ini is shipped: the program creates its own, so an upgrade never resets the user's settings
SIZE=$(du -sk "$B/opt" "$B/usr" | awk '{s+=$1} END{print s}')
sed -i "s/^Version: .*/Version: $VERSION/; s/^Installed-Size: .*/Installed-Size: $SIZE/" "$B/DEBIAN/control"
find "$B" -type d -exec chmod 755 {} +
find "$B/opt" "$B/usr/share" -type f -exec chmod 644 {} +
chmod 755 "$B/usr/bin/meteor-x" "$B/usr/bin/meteor-x-soapy-check" "$B/DEBIAN/postinst" "$B/DEBIAN/postrm"
dpkg-deb --root-owner-group --build "$B" "$OUT/meteor-x_${VERSION}_all.deb" >/dev/null
echo "built: $OUT/meteor-x_${VERSION}_all.deb"
