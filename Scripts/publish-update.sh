#!/bin/zsh
set -euo pipefail

# Phát hành bản cập nhật:
# 1) (tuỳ chọn) tăng version
# 2) build .app + zip
# 3) ghi dist/update/latest.json + CleanMac.py
# 4) App đã cài sẽ tự phát hiện / auto_apply

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PY="$ROOT/CleanMac.py"
UPDATE_DIR="$ROOT/dist/update"
LIVE_UPDATE_DIR="$HOME/Library/Application Support/CleanMac/update"
CHANNEL="$HOME/Library/Application Support/CleanMac/channel.json"

BUMP="${1:-}"  # patch|minor|major|x.y.z|empty=keep

current="$(/usr/bin/python3 - <<PY
import re
from pathlib import Path
text = Path(r"""$PY""").read_text(encoding="utf-8")
m = re.search(r'APP_VERSION\s*=\s*"([^"]+)"', text)
print(m.group(1) if m else "0.0.0")
PY
)"

bump_version() {
  local cur="$1" kind="$2"
  if [[ "$kind" == "" ]]; then
    echo "$cur"; return
  fi
  if [[ "$kind" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    echo "$kind"; return
  fi
  /usr/bin/python3 - "$cur" "$kind" <<'PY'
import sys
cur, kind = sys.argv[1], sys.argv[2]
parts = [int(x) for x in cur.split(".")] + [0,0,0]
parts = parts[:3]
if kind == "major":
    parts = [parts[0]+1, 0, 0]
elif kind == "minor":
    parts = [parts[0], parts[1]+1, 0]
else:  # patch
    parts = [parts[0], parts[1], parts[2]+1]
print(".".join(map(str, parts)))
PY
}

NEW_VERSION="$(bump_version "$current" "$BUMP")"
NOTES="${UPDATE_NOTES:-Cập nhật CleanMac $NEW_VERSION}"

echo "→ Version: $current → $NEW_VERSION"

# Write version into source
/usr/bin/python3 - "$PY" "$NEW_VERSION" <<'PY'
import re, sys
from pathlib import Path
path, ver = Path(sys.argv[1]), sys.argv[2]
text = path.read_text(encoding="utf-8")
text2, n = re.subn(r'APP_VERSION\s*=\s*"[^"]+"', f'APP_VERSION = "{ver}"', text, count=1)
if n != 1:
    raise SystemExit("Không tìm thấy APP_VERSION trong CleanMac.py")
path.write_text(text2, encoding="utf-8")
PY

# Build app + zip
"$ROOT/Scripts/make-app.sh"

# Patch Info.plist version inside dist app
PLIST="$ROOT/dist/CleanMac.app/Contents/Info.plist"
if [[ -f "$PLIST" ]]; then
  /usr/bin/python3 - "$PLIST" "$NEW_VERSION" <<'PY'
import re, sys
from pathlib import Path
plist, ver = Path(sys.argv[1]), sys.argv[2]
text = plist.read_text(encoding="utf-8")
text = re.sub(r'(<key>CFBundleShortVersionString</key>\s*<string>)[^<]+', r'\g<1>'+ver, text)
text = re.sub(r'(<key>CFBundleVersion</key>\s*<string>)[^<]+', r'\g<1>'+ver, text)
plist.write_text(text, encoding="utf-8")
PY
fi

mkdir -p "$UPDATE_DIR" "$LIVE_UPDATE_DIR"
cp "$PY" "$UPDATE_DIR/CleanMac.py"
cp "$PY" "$LIVE_UPDATE_DIR/CleanMac.py"
SHA="$(/usr/bin/shasum -a 256 "$UPDATE_DIR/CleanMac.py" | awk '{print $1}')"
SIZE="$(/usr/bin/stat -f%z "$UPDATE_DIR/CleanMac.py")"

write_manifest() {
  local out="$1"
  /usr/bin/python3 - "$out" "$NEW_VERSION" "$SHA" "$SIZE" "$NOTES" <<'PY'
import json, sys
from pathlib import Path
from datetime import datetime, timezone
out, ver, sha, size, notes = sys.argv[1:6]
Path(out).write_text(json.dumps({
    "version": ver,
    "released": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    "notes": notes,
    "package": "CleanMac.py",
    "sha256": sha,
    "size": int(size),
}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
PY
}

write_manifest "$UPDATE_DIR/latest.json"
write_manifest "$LIVE_UPDATE_DIR/latest.json"

# Channel ưu tiên feed trong Application Support (app đọc được)
mkdir -p "$(dirname "$CHANNEL")"
/usr/bin/python3 - "$CHANNEL" "$LIVE_UPDATE_DIR/latest.json" "$UPDATE_DIR/latest.json" <<'PY'
import json, sys
from pathlib import Path
channel = Path(sys.argv[1])
feeds = [sys.argv[2], sys.argv[3]]
data = {}
if channel.exists():
    try:
        data = json.loads(channel.read_text(encoding="utf-8"))
    except Exception:
        data = {}
old = data.get("feeds") if isinstance(data.get("feeds"), list) else []
merged = []
for f in feeds + old:
    if f not in merged:
        merged.append(f)
data["feeds"] = merged
data["auto_check"] = True
data["auto_apply"] = True
channel.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
PY

# Push into /Applications if present (không bắt buộc mở lại thủ công)
if [[ -d /Applications/CleanMac.app ]]; then
  echo "→ Đồng bộ /Applications/CleanMac.app ..."
  /usr/bin/ditto "$ROOT/dist/CleanMac.app" /Applications/CleanMac.app
  xattr -dr com.apple.quarantine /Applications/CleanMac.app 2>/dev/null || true
  codesign --force --deep --sign - /Applications/CleanMac.app 2>/dev/null || true
fi

# Bản Windows cùng phiên bản
"$ROOT/Scripts/make-windows.sh"

echo
echo "✓ Đã phát hành v$NEW_VERSION"
echo "  Feed: $UPDATE_DIR/latest.json"
echo "  SHA:  $SHA"
echo
echo "App đang chạy sẽ tự kiểm tra sau vài giây (auto_apply)."
echo "Hoặc trong UI bấm “Kiểm tra cập nhật” → “Cập nhật ngay”."
echo
echo "Tăng bản tiếp theo:"
echo "  ./Scripts/publish-update.sh patch   # 1.3.0 → 1.3.1"
echo "  ./Scripts/publish-update.sh minor   # 1.3.0 → 1.4.0"
echo "  ./Scripts/publish-update.sh 1.5.0"
