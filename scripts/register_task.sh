#!/usr/bin/env bash
# Registers a daily Windows Task Scheduler job that runs run_daily.sh through Git Bash.
# Usage: ./scripts/register_task.sh [HH:MM]      (default: schedule.daily_job_time in config, else 02:00)
#        ./scripts/register_task.sh --remove
source "$(dirname "$0")/_common.sh"
NAME="CreatorAutopilotDaily"
if [ "${1:-}" = "--remove" ]; then schtasks.exe //Delete //TN "$NAME" //F; exit 0; fi
TIME="${1:-$("$PY" -c "from autopilot.config import Config; print(Config.load().get('schedule.daily_job_time','02:00'))")}"
command -v schtasks.exe >/dev/null || { echo "schtasks.exe not found: run this from Git Bash on Windows." >&2; exit 1; }
BASH_EXE="$(cygpath -w "$(command -v bash)")"
case "$BASH_EXE" in *\\usr\\bin\\bash.exe) BASH_EXE="${BASH_EXE%\\usr\\bin\\bash.exe}\\bin\\bash.exe";; esac
WIN_ROOT="$(cygpath -u "$ROOT")"
schtasks.exe //Create //F //SC DAILY //ST "$TIME" //TN "$NAME" \
  //TR "\"$BASH_EXE\" -lc 'cd \"$WIN_ROOT\" && ./run_daily.sh'"
echo
echo "Registered '$NAME' daily at $TIME."
echo "IMPORTANT: the laptop must be plugged in and AWAKE at $TIME (Settings > System > Power: sleep = Never when"
echo "plugged in, or Task Scheduler > task > Conditions: 'Wake the computer to run this task')."
echo "Logs: logs/daily.log.  Remove with: ./scripts/register_task.sh --remove"
