#!/bin/bash
# Build the Debian package from the files in the repository root.
# The program, the Bitwig script and the icons are copied into masterbus-ui-deb/
# here, so the repository root holds the only copy.
set -euo pipefail
cd "$(dirname "$0")"

PKG=masterbus-ui-deb
VERSION=$(sed -n 's/^Version: //p' "$PKG/DEBIAN/control")
OUT="masterbus-ui_${VERSION}_all.deb"

python3 -m py_compile masterbus_ui.py
rm -rf __pycache__

install -D -m 644 masterbus_ui.py "$PKG/usr/share/masterbus-ui/masterbus_ui.py"
install -D -m 644 MasterbusUIMeter.control.js "$PKG/usr/share/masterbus-ui/bitwig/MasterbusUIMeter.control.js"
for size in 48 64 128 256; do
    install -D -m 644 "icons/masterbus-ui-$size.png" \
        "$PKG/usr/share/icons/hicolor/${size}x${size}/apps/masterbus-ui.png"
done

# Normalise permissions: directories 755, files 644, the launcher 755
find "$PKG" -type d -exec chmod 755 {} +
find "$PKG" -type f -exec chmod 644 {} +
chmod 755 "$PKG/usr/bin/masterbus-ui"

dpkg-deb --root-owner-group --build "$PKG" "$OUT"
echo "Built $OUT"
