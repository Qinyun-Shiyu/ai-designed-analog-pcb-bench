#!/usr/bin/env bash
# WSL launcher for T1-T8 bench suite.
# Real VISA/COM hardware lives on Windows, so non-mock runs invoke the Windows gateway venv Python
# while translating WSL paths automatically. Mock runs use local python3 directly.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WIN_PY="<WINDOWS-PYTHON>"

IS_MOCK=0
for arg in "$@"; do
  if [[ "$arg" == "--mock" ]]; then
    IS_MOCK=1
    break
  fi
done

if [[ "$IS_MOCK" -eq 1 || ! -x "$WIN_PY" ]]; then
  exec python3 -u "$SCRIPT_DIR/run_bench.py" "$@"
fi

# Convert --out WSL path to Windows UNC path when needed
ARGS=()
NEXT_IS_OUT=0
for arg in "$@"; do
  if [[ "$NEXT_IS_OUT" -eq 1 ]]; then
    if [[ "$arg" == /* ]]; then
      ARGS+=("$(wslpath -w "$arg")")
    else
      ARGS+=("$arg")
    fi
    NEXT_IS_OUT=0
  elif [[ "$arg" == "--out" ]]; then
    ARGS+=("$arg")
    NEXT_IS_OUT=1
  elif [[ "$arg" == --out=/* ]]; then
    VAL="${arg#--out=}"
    ARGS+=("--out=$(wslpath -w "$VAL")")
  else
    ARGS+=("$arg")
  fi
done

WIN_SCRIPT="$(wslpath -w "$SCRIPT_DIR/run_bench.py")"
exec "$WIN_PY" -u "$WIN_SCRIPT" "${ARGS[@]}"
