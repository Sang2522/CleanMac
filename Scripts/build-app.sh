#!/bin/zsh
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

# Prefer Python .app (works without full Xcode). Optionally try Swift if toolchain is healthy.
if /usr/bin/python3 - <<'PY'
import sys
print(sys.version)
PY
then
  exec "$ROOT/Scripts/make-app.sh"
fi
