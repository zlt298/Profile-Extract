#!/usr/bin/env bash
# Copy the profile-extraction core from a dokuwap checkout into site/py/dokuwap.
# Usage: tools/sync_from_dokuwap.sh [path-to-dokuwap]   (default: ../dokuwap)
# Only these modules are copied; CAM/G-code, batch, DWG conversion and Flask are not used.
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
src="${1:-$here/../dokuwap}"
dst="$here/site/py/dokuwap"
for f in __init__ geom drawing topology profile export session render; do
  cp "$src/dokuwap/$f.py" "$dst/$f.py"
done
commit="$(git -C "$src" rev-parse --short HEAD 2>/dev/null || echo unknown)"
echo "dokuwap $commit" > "$dst/SOURCE"
echo "Copied dokuwap core at $commit. Bump APP_VERSION in site/app.js (and the ?v= in index.html) so browsers reload it."
