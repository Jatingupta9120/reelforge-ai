#!/usr/bin/env bash
# Usage: ./run.sh inbox/video.mp4 [--dry-run] [--from-stage N] [--yes]
#        ./run.sh --watch
#        ./run.sh publish --dry-run       (any run.py command works)
source "$(dirname "$0")/scripts/_common.sh"
echo "Tip: rendering is CPU-heavy. Keep the laptop plugged in."
exec "$PY" run.py "$@"
