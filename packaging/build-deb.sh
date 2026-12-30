#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

python -m PyInstaller --noconfirm --clean --onedir --windowed \
  --name METEOR-X --collect-data certifi --hidden-import PySide6.QtNetwork \
  --add-data "assets:assets" --add-data "meteorrx/data:meteorrx/data" \
  meteor_x_main.py

version="$(python -c 'from meteorrx import __version__, __build__; print(f"{__version__}+{__build__}")')"
arch="$(dpkg --print-architecture)"
stage="build/deb-package"
mkdir -p "$stage/DEBIAN" "$stage/opt/meteor-x" "$stage/usr/bin" \
  "$stage/usr/share/applications" "$stage/usr/share/icons/hicolor/256x256/apps" \
  "$stage/usr/share/doc/meteor-x" dist
cp -a dist/METEOR-X/. "$stage/opt/meteor-x/"
cp meteorx.ini "$stage/opt/meteor-x/meteorx.ini"
cp LICENSE THIRD_PARTY_NOTICES.md "$stage/usr/share/doc/meteor-x/"
install -m 0644 assets/meteor-x.png "$stage/usr/share/icons/hicolor/256x256/apps/meteor-x.png"
install -m 0644 packaging/meteor-x.desktop "$stage/usr/share/applications/meteor-x.desktop"
cat > "$stage/usr/bin/meteor-x" <<'EOF'
#!/bin/sh
exec /opt/meteor-x/METEOR-X "$@"
EOF
chmod 0755 "$stage/usr/bin/meteor-x"
cat > "$stage/DEBIAN/control" <<EOF
Package: meteor-x
Version: $version
Architecture: $arch
Maintainer: METEOR-X contributors
Section: hamradio
Priority: optional
Depends: libc6 (>= 2.35), libgl1, libegl1, libdbus-1-3, libxkbcommon-x11-0, libxcb-cursor0, librtlsdr0
Description: Meteor-M LRPT weather satellite image receiver
 Desktop receiver and decoder for Meteor-M weather satellite imagery.
EOF
dpkg-deb --build --root-owner-group "$stage" "dist/meteor-x_${version}_${arch}.deb"
dpkg-deb --info "dist/meteor-x_${version}_${arch}.deb"
