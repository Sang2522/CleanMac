#!/bin/zsh
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP_SRC="$ROOT/dist/CleanMac.app"
APP_DST="/Applications/CleanMac.app"

if [[ ! -d "$APP_SRC" ]]; then
  echo "Chưa có app — đang build..."
  "$ROOT/Scripts/make-app.sh"
fi

echo "→ Cài CleanMac vào /Applications ..."
# Stop running instance if any
pkill -f 'Resources/CleanMac.py' 2>/dev/null || true
pkill -f '/Applications/CleanMac.app' 2>/dev/null || true
sleep 0.3

rm -rf "$APP_DST"
/usr/bin/ditto "$APP_SRC" "$APP_DST"

# Ad-hoc re-sign at destination
if command -v codesign >/dev/null 2>&1; then
  codesign --force --deep --sign - "$APP_DST" 2>/dev/null || true
fi

# Clear quarantine so first launch isn't blocked (local build)
xattr -dr com.apple.quarantine "$APP_DST" 2>/dev/null || true

# Cấu hình kênh cập nhật (Application Support — app đọc được, không bị TCC)
CHANNEL_DIR="$HOME/Library/Application Support/CleanMac"
mkdir -p "$CHANNEL_DIR/update"
if [[ -f "$ROOT/dist/update/latest.json" ]]; then
  cp "$ROOT/dist/update/latest.json" "$CHANNEL_DIR/update/latest.json"
  cp "$ROOT/dist/update/CleanMac.py" "$CHANNEL_DIR/update/CleanMac.py" 2>/dev/null || true
fi
FEED="$CHANNEL_DIR/update/latest.json"
/usr/bin/python3 - "$CHANNEL_DIR/channel.json" "$FEED" <<'PY'
import json, sys
from pathlib import Path
channel, feed = Path(sys.argv[1]), sys.argv[2]
data = {"feeds": [feed], "auto_check": True, "auto_apply": True}
channel.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
PY

echo "✓ Đã cài: $APP_DST"
echo "→ Đang mở CleanMac..."
open "$APP_DST"
echo
echo "Lần sau mở từ Launchpad / Applications."
echo "Cập nhật bản mới: ./Scripts/publish-update.sh patch"
echo "Nếu macOS cảnh báo: System Settings → Privacy & Security → Open Anyway"
