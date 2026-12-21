#!/bin/zsh
set -euo pipefail

# Đóng gói bản Windows: dist/CleanMac-Windows.zip
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAGE="$ROOT/dist/windows/CleanMac"
ZIP="$ROOT/dist/CleanMac-Windows.zip"

rm -rf "$ROOT/dist/windows" "$ZIP"
mkdir -p "$STAGE/update"

cp "$ROOT/CleanMac.py" "$STAGE/CleanMac.py"
cp "$ROOT/CleanMac.py" "$STAGE/update/CleanMac.py"
cp "$ROOT/Scripts/windows/"* "$STAGE/"

/usr/bin/python3 - "$STAGE" "${UPDATE_NOTES:-}" <<'PY'
import hashlib, json, re, sys
from datetime import datetime, timezone
from pathlib import Path

stage, notes = Path(sys.argv[1]), sys.argv[2]
# Windows: .bat/.txt cần CRLF, .ps1 cần UTF-8 BOM cho PowerShell 5
for f in stage.iterdir():
    if f.suffix in {".bat", ".txt"}:
        f.write_bytes(f.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    elif f.suffix == ".ps1":
        data = f.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        if not data.startswith(b"\xef\xbb\xbf"):
            data = b"\xef\xbb\xbf" + data
        f.write_bytes(data)

pkg = stage / "update" / "CleanMac.py"
text = pkg.read_text(encoding="utf-8")
ver = re.search(r'APP_VERSION\s*=\s*"([^"]+)"', text).group(1)
(stage / "update" / "latest.json").write_text(json.dumps({
    "version": ver,
    "released": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    "notes": notes or f"Cập nhật CleanMac {ver}",
    "package": "CleanMac.py",
    "sha256": hashlib.sha256(pkg.read_bytes()).hexdigest(),
    "size": pkg.stat().st_size,
}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(f"→ Windows v{ver}")
PY

(
  cd "$ROOT/dist/windows"
  /usr/bin/zip -qr -X "$ZIP" CleanMac
)

echo "✓ Windows zip: $ZIP"
echo "  Trên Windows: giải nén → nhấp đúp “Cai dat CleanMac.bat”"
