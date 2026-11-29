#!/usr/bin/env bash
# Run by Windows Task Scheduler. Processes new videos in inbox/ up to the review
# gates (it never waits for you, never posts). Then you review with:
#   ./run.sh review out/<video>
source "$(dirname "$0")/scripts/_common.sh"
mkdir -p logs
{
  echo "=== daily run $(date '+%F %T') ==="
  "$PY" run.py --daily || echo "daily run exit code $?"
  # Uploads only happen if publishing.mode is draft/scheduled AND keys are set AND you approved the copy.
  "$PY" run.py publish --due --yes || echo "publish exit code $?"
} >> logs/daily.log 2>&1
