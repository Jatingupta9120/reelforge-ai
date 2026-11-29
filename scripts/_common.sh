# shared by run.sh / run_daily.sh / register_task.sh
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
export PYTHONUTF8=1 PYTHONIOENCODING=utf-8
export MALLOC_ARENA_MAX=${MALLOC_ARENA_MAX:-2}   # fewer glibc heaps: lets unloaded whisper models return their memory

case "${MSYSTEM:-}" in
  UCRT64|MSYS|CLANG64|CLANG32|CLANGARM64)
    echo "STOP: this is an MSYS2 ${MSYSTEM} shell. Open Git Bash (Git for Windows) instead." >&2; exit 1;;
esac

if [ -x .venv/Scripts/python.exe ]; then PY=.venv/Scripts/python.exe
elif [ -x .venv/bin/python ]; then PY=.venv/bin/python
else
  echo "No .venv yet. Create it:" >&2
  echo "  py -3.12 -m venv .venv && source .venv/Scripts/activate && pip install -r requirements.txt" >&2
  exit 1
fi
