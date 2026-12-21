#!/bin/zsh
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP_NAME="CleanMac"
DIST="$ROOT/dist"
APP_DIR="$DIST/$APP_NAME.app"
MACOS_DIR="$APP_DIR/Contents/MacOS"
RES_DIR="$APP_DIR/Contents/Resources"
ICONSET="$DIST/AppIcon.iconset"
ICNS="$RES_DIR/AppIcon.icns"
APP_VERSION="$(/usr/bin/python3 - <<PY
import re
from pathlib import Path
text = Path(r"$ROOT/CleanMac.py").read_text(encoding="utf-8")
m = re.search(r'APP_VERSION\\s*=\\s*"([^"]+)"', text)
print(m.group(1) if m else "1.0.0")
PY
)"

echo "→ Đóng gói $APP_NAME.app (v$APP_VERSION) ..."
rm -rf "$APP_DIR" "$ICONSET"
mkdir -p "$MACOS_DIR" "$RES_DIR" "$ICONSET"

cp "$ROOT/CleanMac.py" "$RES_DIR/CleanMac.py"

# ---- Icon (teal disk) via Python + iconutil ----
/usr/bin/python3 - "$ICONSET" <<'PY'
import struct, zlib, sys
from pathlib import Path

def png(size: int, path: Path) -> None:
    raw = bytearray()
    cx = cy = (size - 1) / 2
    r = size * 0.38
    for y in range(size):
        raw.append(0)
        for x in range(size):
            dx, dy = x - cx, y - cy
            d = (dx*dx + dy*dy) ** 0.5
            if d <= r:
                raw.extend((15, 138, 107, 255))
            elif d <= r + max(size * 0.04, 1):
                raw.extend((30, 55, 62, 255))
            else:
                raw.extend((18, 24, 28, 255))
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff)
    ihdr = struct.pack('>IIBBBBB', size, size, 8, 6, 0, 0, 0)
    data = b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', ihdr) + chunk(b'IDAT', zlib.compress(bytes(raw), 9)) + chunk(b'IEND', b'')
    path.write_bytes(data)

out = Path(sys.argv[1])
for s in (16, 32, 128, 256, 512):
    png(s, out / f"icon_{s}x{s}.png")
    png(min(s*2, 1024), out / f"icon_{s}x{s}@2x.png")
PY

# macOS mới (iconutil) hay báo Invalid Iconset với PNG tự tạo → dùng sips
mkdir -p "$RES_DIR"
if command -v sips >/dev/null 2>&1 && [[ -f "$ICONSET/icon_512x512.png" ]]; then
  sips -s format icns "$ICONSET/icon_512x512.png" --out "$ICNS" >/dev/null
elif [[ -f "/Applications/CleanMac.app/Contents/Resources/AppIcon.icns" ]]; then
  cp "/Applications/CleanMac.app/Contents/Resources/AppIcon.icns" "$ICNS"
fi
rm -rf "$ICONSET"

# ---- Launcher (keeps Dock icon alive while server runs) ----
cat > "$MACOS_DIR/$APP_NAME" <<'EOF'
#!/bin/zsh
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RES="$ROOT/Resources"
export CLEANMAC_APP=1
export PYTHONUNBUFFERED=1

# Prefer system Python 3
PY="/usr/bin/python3"
if [[ ! -x "$PY" ]]; then
  PY="$(command -v python3)"
fi

cd "$RES"
exec "$PY" "$RES/CleanMac.py"
EOF
chmod +x "$MACOS_DIR/$APP_NAME"

cat > "$APP_DIR/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleDevelopmentRegion</key>
  <string>vi</string>
  <key>CFBundleDisplayName</key>
  <string>CleanMac</string>
  <key>CFBundleName</key>
  <string>CleanMac</string>
  <key>CFBundleIdentifier</key>
  <string>local.cleanmac.app</string>
  <key>CFBundleVersion</key>
  <string>$APP_VERSION</string>
  <key>CFBundleShortVersionString</key>
  <string>$APP_VERSION</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleExecutable</key>
  <string>CleanMac</string>
  <key>CFBundleIconFile</key>
  <string>AppIcon</string>
  <key>LSMinimumSystemVersion</key>
  <string>13.0</string>
  <key>LSApplicationCategoryType</key>
  <string>public.app-category.utilities</string>
  <key>NSHighResolutionCapable</key>
  <true/>
  <key>NSSupportsAutomaticGraphicsSwitching</key>
  <true/>
  <key>CFBundleInfoDictionaryVersion</key>
  <string>6.0</string>
</dict>
</plist>
PLIST

# PkgInfo
echo -n 'APPL????' > "$APP_DIR/Contents/PkgInfo"

# Ad-hoc sign for Apple Silicon Gatekeeper friendliness (local install)
if command -v codesign >/dev/null 2>&1; then
  codesign --force --deep --sign - "$APP_DIR" 2>/dev/null || true
fi

# Zip for sharing / backup
ZIP="$DIST/CleanMac-macOS.zip"
rm -f "$ZIP"
(
  cd "$DIST"
  /usr/bin/ditto -c -k --sequesterRsrc --keepParent "$APP_NAME.app" "CleanMac-macOS.zip"
)

echo "✓ App:  $APP_DIR"
echo "✓ Zip:  $ZIP"
echo
echo "Cài vào Applications:"
echo "  \"$ROOT/Scripts/install.sh\""
